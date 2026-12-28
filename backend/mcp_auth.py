"""Signing in to remote MCP servers (the MCP spec's OAuth), on top of the SDK's client.

Two separate jobs, so a connection never opens a browser by itself:
- `SignIn` runs only when the person presses Sign in: discovery, client registration, PKCE and
  the browser page, whose answer comes back to a short-lived listener on 127.0.0.1.
- `ConnectionAuth` is on every remote connection: it adds the saved token, renews it when it
  runs out, and reports a refusal instead of starting a sign-in.

Tokens live in `config.MODEL_DIR / "mcp-auth.json"`, never in mcp.json, the API's answers, the
logs or anything the model is sent. The file is encrypted for the Windows user (DPAPI) on
Windows and readable only by its owner elsewhere. A saved sign-in belongs to one address: when
a connector's address changes, the old token is never sent to the new one.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import secrets
import sys
import time
from contextlib import suppress
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

import anyio
import httpx2
from mcp.client.auth import (AuthorizationCodeResult, OAuthClientProvider, OAuthFlowError, OAuthRegistrationError,
                             OAuthTokenError)
from mcp.client.auth.utils import (build_oauth_authorization_server_metadata_discovery_urls,
                                   build_protected_resource_metadata_discovery_urls, create_client_registration_request,
                                   create_oauth_metadata_request, extract_field_from_www_auth, handle_auth_metadata_response,
                                   handle_protected_resource_response, union_scopes)
from mcp.shared.auth import (OAuthClientInformationFull, OAuthClientMetadata, OAuthMetadata, OAuthToken,
                             ProtectedResourceMetadata)
from mcp.shared.inbound import MCP_PROTOCOL_VERSION_HEADER
from pydantic import ValidationError

from backend import config

log = logging.getLogger("simpld.mcp.auth")
# The SDK logs failed flows with their full text, which can hold codes, secrets and server replies.
logging.getLogger("mcp.client.auth").setLevel(logging.CRITICAL + 1)

APP_URL = "https://github.com/yashneil75/Simpld"
STEP_TIMEOUT = 45              # seconds for the requests before, and after, the browser page
PERSON_TIMEOUT = 600           # seconds the person has to finish in the browser
REQUEST_TIMEOUT = 20           # one request to a sign-in service
# Where the browser comes back to for a connector with its own client ID, which has to name the
# address in advance. Other sign-ins use any free port.
CALLBACK_PORT = 47823
CALLBACK_PATH = "/callback"
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class SignInError(Exception):
    """A sign-in that didn't work; the text is for the person. `kind` picks what the page offers."""

    def __init__(self, message: str, kind: str = "failed"):
        super().__init__(message)
        self.kind = kind


# ---------------------------------------------------------------- where sign-ins are kept

def auth_path() -> Path:
    return Path(config.MODEL_DIR) / "mcp-auth.json"


def is_private(path: Path) -> bool:
    """Whether `path` is the file with the sign-ins (or a half-written copy): off limits to the AI's file tools."""
    # The tunnel's token too (backend/tunnel.py).
    for private in (auth_path(), auth_path().with_name("tunnel-token.json")):
        if path.name.lower().startswith((private.name, f".{private.name}")):
            return True
        try:
            if path.samefile(private):  # a link, or another spelling of its name
                return True
        except OSError:
            continue
    return False


def _dpapi(data: bytes, protect: bool) -> bytes:
    """Encrypt or decrypt for the current Windows user."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32 = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    source = Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    result = Blob()
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    no_prompts = 0x1  # CRYPTPROTECT_UI_FORBIDDEN
    if not function(ctypes.byref(source), None, None, None, None, no_prompts, ctypes.byref(result)):
        raise OSError(ctypes.get_last_error(), "Windows couldn't protect the sign-in file")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel32.LocalFree(result.data)


def _read_file() -> dict:
    try:
        data = json.loads(auth_path().read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("protected") == "dpapi":
            data = json.loads(_dpapi(base64.b64decode(data["data"]), protect=False))
        servers = data.get("servers") if isinstance(data, dict) else None
        return {name: entry for name, entry in servers.items() if isinstance(entry, dict)} if isinstance(servers, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as exc:  # noqa: BLE001 - unreadable (another user's, damaged): sign in again
        log.warning("The saved connector sign-ins couldn't be read (%s).", type(exc).__name__)
        return {}


def _write_file(servers: dict) -> None:
    path = auth_path()
    if not servers:
        path.unlink(missing_ok=True)
        return
    content: dict = {"version": 1, "servers": servers}
    if sys.platform == "win32":
        protected = _dpapi(json.dumps(content).encode(), protect=True)
        content = {"version": 1, "protected": "dpapi", "data": base64.b64encode(protected).decode()}
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.unlink(missing_ok=True)
    # Private from the moment it exists, not after a chmod.
    handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(content, file)
        os.replace(temp, path)
    except BaseException:
        with suppress(OSError):
            temp.unlink()
        raise


class SavedSignIn:
    """One connector's sign-in. A copy replaced or signed out since can no longer save anything."""

    def __init__(self, store: "SignInStore", name: str, url: str, data: dict):
        self.store, self.name, self.url, self.data = store, name, url, data

    def _model(self, key: str, model):
        try:
            return model.model_validate(self.data[key]) if self.data.get(key) else None
        except ValidationError:
            return None

    @property
    def tokens(self) -> OAuthToken | None:
        return self._model("tokens", OAuthToken)

    @property
    def client(self) -> OAuthClientInformationFull | None:
        return self._model("client", OAuthClientInformationFull)

    @property
    def service(self) -> OAuthMetadata | None:
        return self._model("service", OAuthMetadata)

    @property
    def resource(self) -> ProtectedResourceMetadata | None:
        return self._model("resource", ProtectedResourceMetadata)

    @property
    def expires_at(self) -> float | None:
        value = self.data.get("expires_at")
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    @property
    def signed_in(self) -> bool:
        return bool(self.data.get("tokens"))

    @property
    def expired(self) -> bool:
        return not self.signed_in and self.data.get("expired") is True

    def keep_tokens(self, tokens: OAuthToken) -> float | None:
        """Save tokens; returns when to renew them."""
        self.data.pop("expired", None)
        self.data["tokens"] = tokens.model_dump(mode="json", exclude_none=True)
        self.data["expires_at"] = expires_at(tokens)
        self._save()
        return self.data["expires_at"]

    def expire(self, forget_client: bool = False) -> None:
        self.data.pop("tokens", None)
        self.data.pop("expires_at", None)
        if forget_client:
            self.data.pop("client", None)
        self.data["expired"] = True
        self._save()

    def _save(self) -> None:
        if self.store.current(self.name) is self:
            self.store.save()


def expires_at(tokens: OAuthToken) -> float | None:
    if tokens.expires_in is None:
        return None
    return time.time() + tokens.expires_in - min(30, tokens.expires_in * 0.1)  # renew a little early


class SignInStore:
    def __init__(self):
        self._items: dict[str, SavedSignIn] = {}

    def load(self, addresses: dict[str, str], prune: bool) -> None:
        """Read the file. With prune, drop sign-ins whose connector is gone or has another address."""
        self._items = {name: SavedSignIn(self, name, str(data.get("url")), data) for name, data in _read_file().items()}
        stale = [name for name, item in self._items.items() if addresses.get(name) != item.url] if prune else []
        for name in stale:
            del self._items[name]
        if stale:
            self.save()

    def current(self, name: str) -> SavedSignIn | None:
        return self._items.get(name)

    def get(self, name: str, url: Any) -> SavedSignIn | None:
        item = self._items.get(name)
        return item if item is not None and item.url == url else None

    def put(self, name: str, url: str, data: dict) -> SavedSignIn:
        item = self._items[name] = SavedSignIn(self, name, url, {**data, "url": url})
        self.save()
        return item

    def forget(self, name: str) -> SavedSignIn | None:
        item = self._items.pop(name, None)
        if item is not None:
            self.save()
        return item

    def save(self) -> None:
        """Best effort: a full disk must not break a connection that works."""
        try:
            _write_file({name: item.data for name, item in self._items.items()})
        except OSError as exc:
            log.warning("The connector sign-ins couldn't be saved (%s).", type(exc).__name__)


# ---------------------------------------------------------------- shared by both flows

def _is_local(host: str | None) -> bool:
    return host in ("127.0.0.1", "::1", "localhost") or (host or "").endswith(".localhost")


def check_address(address: Any, server_url: str) -> None:
    """Sign-in pages and tokens need https, except on this computer or on a plain-http server's own host."""
    parts, server = urlsplit(str(address)), urlsplit(server_url)
    if parts.scheme == "https" or (parts.scheme == "http" and _is_local(parts.hostname)):
        return
    if parts.scheme == "http" and server.scheme == "http" and parts.hostname == server.hostname:
        return
    raise SignInError("Its sign-in page isn't secure (it doesn't use https), so Simpld stopped.")


def _own_request(request: httpx2.Request) -> httpx2.Request:
    """A request the flow makes itself: say who we are, ask for JSON, and don't wait forever."""
    request.headers.setdefault("User-Agent", "Simpld")
    request.headers.setdefault("Accept", "application/json")
    request.extensions = {**request.extensions, "timeout": httpx2.Timeout(REQUEST_TIMEOUT).as_dict()}
    return request


def _error_code(body: bytes) -> str:
    try:
        data = json.loads(body)
    except ValueError:
        return ""
    code = data.get("error") if isinstance(data, dict) else None
    return code if isinstance(code, str) else ""


async def offers_sign_in(client: httpx2.AsyncClient, url: str, challenge: str | None) -> bool:
    """Whether a server that answered 401 describes a sign-in service, rather than wanting a key."""
    refusal = httpx2.Response(401, headers={"WWW-Authenticate": challenge} if challenge else {})
    named = extract_field_from_www_auth(refusal, "resource_metadata")
    try:
        for address in build_protected_resource_metadata_discovery_urls(named, url):
            found = await handle_protected_resource_response(await client.send(_own_request(create_oauth_metadata_request(address))))
            if found:
                return True
        for address in build_oauth_authorization_server_metadata_discovery_urls(None, url):
            _, service = await handle_auth_metadata_response(await client.send(_own_request(create_oauth_metadata_request(address))))
            if service:
                return True
    except Exception:  # noqa: BLE001 - whatever a server answers, the connection must get its verdict
        return bool(named)
    return False


async def revoke(client: httpx2.AsyncClient, saved: SavedSignIn) -> None:
    """Tell the service the tokens are finished with (RFC 7009). Best effort: they are already deleted here."""
    service, tokens, info = saved.service, saved.tokens, saved.client
    if not (service and service.revocation_endpoint and tokens and info):
        return
    auth = OAuthClientProvider(saved.url, OAuthClientMetadata(redirect_uris=["http://127.0.0.1/"]), _NoStorage())
    auth.context.client_info = info
    for token, hint in ((tokens.refresh_token, "refresh_token"), (tokens.access_token, "access_token")):
        if not token:
            continue
        with suppress(httpx2.HTTPError, httpx2.InvalidURL, SignInError, OAuthTokenError):
            check_address(service.revocation_endpoint, saved.url)
            data, headers = auth.context.prepare_token_auth(
                {"token": token, "token_type_hint": hint, "client_id": info.client_id}, {})
            for form in (data, {**data, "client_secret": ""}):
                answer = await client.send(_own_request(httpx2.Request("POST", str(service.revocation_endpoint), data=form, headers=headers)))
                if answer.status_code != 400 or info.client_secret:
                    break      # servers on the Python MCP SDK insist on the field, even for an app without a secret


class _NoStorage:
    async def get_tokens(self):
        return None

    async def set_tokens(self, tokens):
        pass

    async def get_client_info(self):
        return None

    async def set_client_info(self, client_info):
        pass


# ---------------------------------------------------------------- on every remote connection

class ConnectionAuth(OAuthClientProvider):
    """Adds the saved token and renews it. A final refusal goes to `on_refused(status, challenge, scope)`."""

    def __init__(self, url: str, saved: SavedSignIn | None, on_refused: Callable[[int, str | None, str | None], None]):
        super().__init__(url, OAuthClientMetadata(redirect_uris=["http://127.0.0.1/"]), _NoStorage())
        self.saved, self.on_refused = saved, on_refused
        self.service_down = False     # the sign-in service couldn't renew the token just now
        self.status = 200             # of the last answer, to explain a failed connection
        if saved is not None:
            context = self.context
            context.current_tokens, context.token_expiry_time = saved.tokens, saved.expires_at
            context.client_info, context.oauth_metadata = saved.client, saved.service
            context.protected_resource_metadata = saved.resource

    async def _refresh_token(self) -> httpx2.Request:
        return _own_request(await super()._refresh_token())

    async def _handle_refresh_response(self, response: httpx2.Response) -> bool:
        body = await response.aread()
        if response.status_code >= 500 or response.status_code in (408, 429):
            self.service_down = True   # not the sign-in's fault: keep it and let the connection retry
            raise httpx2.ConnectError("The sign-in service isn't answering.")
        context, prior = self.context, self.context.current_tokens
        try:
            if response.status_code != 200:
                raise ValueError
            tokens = OAuthToken.model_validate_json(body)
        except ValueError:
            context.clear_tokens()
            self.saved.expire(forget_client=_error_code(body) in ("invalid_client", "unauthorized_client"))
            log.info("The sign-in for %s has ended.", self.saved.name)
            return False
        tokens.scope = tokens.scope or prior.scope
        tokens.refresh_token = tokens.refresh_token or prior.refresh_token
        self.service_down = False
        context.current_tokens, context.token_expiry_time = tokens, self.saved.keep_tokens(tokens)
        return True

    def _bearer(self, request: httpx2.Request) -> str | None:
        token = self.context.current_tokens.access_token if self.context.current_tokens else None
        if token:
            request.headers["Authorization"] = f"Bearer {token}"
        elif self.saved is not None:
            request.headers.pop("Authorization", None)
        return token

    async def _auth_flow(self, request: httpx2.Request):
        context = self.context
        async with context.lock:       # one renewal at a time; never held while the server works
            context.protocol_version = request.headers.get(MCP_PROTOCOL_VERSION_HEADER)
            if not context.is_token_valid() and context.can_refresh_token():
                await self._handle_refresh_response((yield await self._refresh_token()))
            token = self._bearer(request)
        response = yield request
        if response.status_code == 401 and token:
            # Refused before it ran out: another request may have renewed it already, else renew it once.
            async with context.lock:
                current = context.current_tokens
                if current and current.access_token == token and context.can_refresh_token():
                    await self._handle_refresh_response((yield await self._refresh_token()))
                renewed = self._bearer(request)
            if renewed and renewed != token:
                response = yield request
            if response.status_code == 401 and self.saved.signed_in:
                context.clear_tokens()
                self.saved.expire()
        self.status = response.status_code
        if response.status_code in (401, 403):
            short = extract_field_from_www_auth(response, "error") == "insufficient_scope"
            scope = (extract_field_from_www_auth(response, "scope") or "") if short else None
            self.on_refused(response.status_code, response.headers.get("WWW-Authenticate"), scope)


# ---------------------------------------------------------------- the browser's way back

_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Simpld</title><style>:root{color-scheme:light dark}body{display:grid;place-content:center;min-height:90vh;
margin:0;padding:0 24px;font:16px/1.5 system-ui,sans-serif;text-align:center}h1{margin:0 0 4px;font-size:20px}
p{margin:0;opacity:.7}</style><h1>%s</h1><p>%s</p></html>"""


class CallbackListener:
    """A one-page web server on 127.0.0.1 for the browser's return trip. Only the right `state` counts:
    any other page on this computer could call it, and must not be able to end or answer a sign-in."""

    def __init__(self):
        self.state = ""
        self.answer: asyncio.Future = asyncio.get_running_loop().create_future()
        self.server: asyncio.Server | None = None
        self.port = 0

    async def open(self, port: int = 0) -> None:
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", port, limit=32768)
        self.port = self.server.sockets[0].getsockname()[1]

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.port}{CALLBACK_PATH}"

    def close(self) -> None:
        if self.server is not None:
            self.server.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async with asyncio.timeout(10):
                line = (await reader.readuntil(b"\n")).decode("latin-1").split()
                host = ""
                while (header := await reader.readuntil(b"\n")).strip():
                    key, _, value = header.decode("latin-1").partition(":")
                    if key.strip().lower() == "host":
                        host = value.strip()
                status, title, text = self._answer(line, host)
                page = (_PAGE % (title, text)).encode()
                writer.write(f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {len(page)}\r\n"
                             "Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'\r\n"
                             "Referrer-Policy: no-referrer\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n".encode() + page)
                await writer.drain()
        except (TimeoutError, OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()

    def _answer(self, line: list[str], host: str) -> tuple[str, str, str]:
        parts = urlsplit(line[1]) if len(line) == 3 and line[0] == "GET" else None
        if parts is None or parts.path != CALLBACK_PATH or host != f"127.0.0.1:{self.port}":
            return "404 Not Found", "Nothing here", "Go back to Simpld."
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        if not self.state or not secrets.compare_digest(query.get("state", "").encode(), self.state.encode()):
            return "400 Bad Request", "This sign-in page is out of date", "Go back to Simpld and press Sign in again."
        if not self.answer.done():
            self.answer.set_result(query)
        if query.get("code"):
            return "200 OK", "You can close this tab", "Simpld is finishing the sign-in."
        return "200 OK", "Sign-in didn’t finish", "Go back to Simpld to try again."


# ---------------------------------------------------------------- the person pressed Sign in

class _SignInProvider(OAuthClientProvider):
    """The SDK's flow with Simpld's checks, keeping what it learns until the whole sign-in has worked."""

    def __init__(self, sign_in: "SignIn", metadata: OAuthClientMetadata, client: OAuthClientInformationFull | None):
        super().__init__(sign_in.url, metadata, self, redirect_handler=sign_in._open_page,
                         callback_handler=sign_in._wait_for_person)
        self.sign_in, self.known_client = sign_in, client

    # The SDK's TokenStorage
    async def get_tokens(self):
        return None           # signing in starts fresh, even when a token still works

    async def set_tokens(self, tokens):
        pass

    async def get_client_info(self):
        return self.known_client

    async def set_client_info(self, client_info):
        if client_info.client_secret and not client_info.token_endpoint_auth_method:
            client_info.token_endpoint_auth_method = "client_secret_basic"   # RFC 7591's default

    async def _perform_authorization_code_grant(self):
        context, service = self.context, self.context.oauth_metadata
        if service is not None:
            for address in (service.authorization_endpoint, service.token_endpoint):
                check_address(address, context.server_url)
            methods = service.code_challenge_methods_supported
            if methods is not None and "S256" not in methods:
                raise SignInError("Its sign-in page doesn't support the protection Simpld needs (PKCE), so Simpld stopped.")
            client = context.client_info
            allowed = service.token_endpoint_auth_methods_supported or []
            if self.sign_in.own_client and client.client_secret and "client_secret_basic" in allowed and "client_secret_post" not in allowed:
                client.token_endpoint_auth_method = "client_secret_basic"
        return await super()._perform_authorization_code_grant()

    def _fit_registration(self, request: httpx2.Request) -> httpx2.Request:
        """Register the way the service says it accepts: some (Supabase) list only apps with a secret."""
        service, metadata = self.context.oauth_metadata, self.context.client_metadata
        methods = service.token_endpoint_auth_methods_supported if service else None
        if (not methods or "none" in methods or metadata.token_endpoint_auth_method != "none"
                or str(request.url) != str(service.registration_endpoint)):
            return request
        metadata.token_endpoint_auth_method = next((item for item in ("client_secret_post", "client_secret_basic") if item in methods), None)
        return create_client_registration_request(service, metadata, self.context.server_url)

    async def _auth_flow(self, request: httpx2.Request):
        flow = super()._auth_flow(request)
        try:
            await flow.__anext__()     # the probe itself
            challenge = self.sign_in.challenge   # known when the connection was refused a moment ago
            if challenge is None:
                response = yield request
                if response.status_code != 401 and not self.sign_in.extra_scope:
                    return
                challenge = response.headers.get("WWW-Authenticate", "")
            refusal = httpx2.Response(401, headers={"WWW-Authenticate": self.sign_in.ask(challenge)}, request=request)
            outgoing = await flow.asend(refusal)
            while True:
                if outgoing is not request:
                    outgoing = self._fit_registration(outgoing)
                    check_address(outgoing.url, self.context.server_url)
                    _own_request(outgoing)
                outgoing = await flow.asend((yield outgoing))
        except StopAsyncIteration:
            return
        finally:
            await flow.aclose()


class SignIn:
    """One attempt. `ready` is set once `page` holds the address to open, or the attempt is over."""

    def __init__(self, name: str, entry: dict, transport: str, challenge: str | None, extra_scope: str | None,
                 saved: SavedSignIn | None):
        options = entry.get("oauth") or {}
        self.name, self.url, self.transport = name, entry["url"], transport
        self.challenge, self.extra_scope = challenge, extra_scope
        self.scopes: str | None = options.get("scopes") or None
        self.own_client = options.get("clientId") or None
        self.own_secret = options.get("clientSecret") or None
        self.port = options.get("callbackPort") or CALLBACK_PORT
        granted = saved.tokens.scope if saved is not None and saved.tokens else None
        self.wanted_scope = union_scopes(granted, extra_scope) if extra_scope else None
        self.saved_client = saved.client if saved is not None and not self.own_client else None
        if self.saved_client and extra_scope and not set(extra_scope.split()) <= set((self.saved_client.scope or "").split()):
            self.saved_client = None     # registered for less than it now needs
        self.headers = dict(entry.get("headers") or {})
        self.page: str | None = None
        self.ready = asyncio.Event()
        self.task: asyncio.Task | None = None
        self.host = urlsplit(self.url).hostname or name
        self._waiting = False

    def ask(self, challenge: str) -> str:
        """The server's challenge, with the access to ask for: what the person set, what the server named,
        and what a tool turned out to need. It has to be known before the app is registered."""
        refusal = httpx2.Response(401, headers={"WWW-Authenticate": challenge})
        scope = union_scopes(self.scopes or extract_field_from_www_auth(refusal, "scope"), self.wanted_scope)
        parts = [f'{key}="{value}"' for key, value in (("resource_metadata", extract_field_from_www_auth(refusal, "resource_metadata")),
                                                       ("scope", scope)) if value]
        return ("Bearer " + ", ".join(parts)).strip()

    async def run(self, client: httpx2.AsyncClient) -> dict | None:
        """Sign in. Returns what to save, or None when the server turns out not to ask. Raises SignInError."""
        try:
            for method in ("none", None):      # a public app first; some services only register with a secret
                try:
                    return await self._attempt(client, method)
                except OAuthRegistrationError as exc:
                    if method is None or self.own_client:
                        raise SignInError(
                            f"{self.host} doesn't let apps like Simpld sign in on their own. If it gave you a client ID, "
                            "add it under Edit, More options. Otherwise look for a key in its settings.", "client") from exc
        except SignInError:
            raise
        except TimeoutError:
            if self._waiting:
                raise SignInError("The sign-in wasn't finished in the browser, so Simpld stopped waiting.") from None
            raise SignInError(f"{self.host} took too long to answer. Try again in a moment.") from None
        except OAuthTokenError as exc:
            extra = " Check the client ID and secret under Edit, More options." if self.own_client else ""
            raise SignInError(f"{self.host} didn't complete the sign-in. Try again.{extra}") from exc
        except (OAuthFlowError, ValueError) as exc:
            raise SignInError(f"The sign-in details from {self.host} don't match up, so Simpld stopped to be safe.") from exc
        except (httpx2.HTTPError, httpx2.InvalidURL) as exc:
            raise SignInError("Simpld couldn't reach the sign-in service. Check your internet connection, then try again.") from exc
        except OSError as exc:
            raise SignInError(f"Another program is using port {self.port}, which this sign-in needs. Close it, then try again.") from exc
        finally:
            self.page = None
            self.ready.set()

    async def _attempt(self, client: httpx2.AsyncClient, method: str | None) -> dict | None:
        self.listener = CallbackListener()
        known = await self._listen()
        try:
            with anyio.CancelScope(deadline=anyio.current_time() + STEP_TIMEOUT) as self._deadline:
                metadata = OAuthClientMetadata(redirect_uris=[self.listener.address], client_name="Simpld",
                                               client_uri=APP_URL, token_endpoint_auth_method=method)
                provider = _SignInProvider(self, metadata, known)
                # Any request makes the server ask for a sign-in; a ping starts nothing on it.
                probe = (client.build_request("GET", self.url, headers={**self.headers, "Accept": "text/event-stream"})
                         if self.transport == "sse" else
                         client.build_request("POST", self.url, json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                                              headers={**self.headers, "Accept": "application/json, text/event-stream"}))
                response = await client.send(probe, auth=provider, stream=True, follow_redirects=False)
                await response.aclose()
                context = provider.context
                if context.current_tokens is None:
                    if response.status_code in (401, 403):
                        raise SignInError(f"{self.host} refused the connection and didn't offer a sign-in page.")
                    return None
                if response.status_code in (401, 403):
                    raise SignInError(f"You signed in, but {self.host} didn't let that account in. "
                                      "Try another account, or ask whoever runs it for access.")
                keep = {"tokens": context.current_tokens, "client": context.client_info, "service": context.oauth_metadata,
                        "resource": context.protected_resource_metadata}
                return {**{key: value.model_dump(mode="json", exclude_none=True) for key, value in keep.items() if value is not None},
                        "expires_at": expires_at(context.current_tokens)}
            raise TimeoutError
        finally:
            self.listener.close()

    async def _listen(self) -> OAuthClientInformationFull | None:
        """Open the way back, on the port the client was registered with. Returns the client to reuse."""
        if self.own_client:
            await self.listener.open(self.port)
            return OAuthClientInformationFull(
                client_id=self.own_client, client_secret=self.own_secret, redirect_uris=[self.listener.address],
                token_endpoint_auth_method="client_secret_post" if self.own_secret else "none")
        client, self.saved_client = self.saved_client, None      # reuse it once; a retry registers again
        port = urlsplit(str(client.redirect_uris[0])).port if client and client.redirect_uris else None
        if port and not (client.client_secret_expires_at and client.client_secret_expires_at < time.time()):
            with suppress(OSError):
                await self.listener.open(port)
                return client
        await self.listener.open()
        return None

    async def _open_page(self, address: str) -> None:
        """The SDK's redirect_handler: hand the page to the app, which opens the person's browser."""
        check_address(address, self.url)
        self.listener.state = parse_qs(urlsplit(address).query).get("state", [""])[-1]
        self._deadline.deadline = anyio.current_time() + PERSON_TIMEOUT
        self._waiting, self.page = True, address
        self.ready.set()

    async def _wait_for_person(self) -> AuthorizationCodeResult:
        query = await self.listener.answer
        self._waiting, self.page = False, None
        self._deadline.deadline = anyio.current_time() + STEP_TIMEOUT
        if query.get("code"):
            return AuthorizationCodeResult(code=query["code"], state=query.get("state"), iss=query.get("iss"))
        if query.get("error") == "access_denied":
            raise SignInError("The sign-in was cancelled in the browser.", "cancelled")
        reason = _CONTROL.sub(" ", query.get("error_description") or query.get("error") or "")[:200].strip()
        raise SignInError(f"{self.host} couldn't sign you in" + (f": {reason}" if reason else "."))
