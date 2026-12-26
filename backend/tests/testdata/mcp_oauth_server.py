"""A remote MCP server that wants a sign-in, for backend/tests/test_mcp_auth.py, on 127.0.0.1 only.

Run with `python backend/tests/testdata/mcp_oauth_server.py PORT` (add `sse` for the older transport, at /sse). It is its own sign-in service (discovery,
client registration, PKCE, tokens, revocation, all from the MCP SDK) with a page whose buttons allow or refuse,
so it can be tried by hand too: add http://127.0.0.1:PORT/mcp as a connector and press Sign in.
Tests change how it behaves with `POST /control {"key": value}` and read what it saw from `GET /control`.
"""

import secrets
import sys
import time
from html import escape

import uvicorn
from mcp.server import MCPServer
from mcp.server.auth.provider import (AccessToken, AuthorizationCode, RefreshToken, RegistrationError, TokenError,
                                      construct_redirect_uri)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

PORT = int(sys.argv[1])
SSE = "sse" in sys.argv[2:]
PATH = "/sse" if SSE else "/mcp"
BASE = f"http://127.0.0.1:{PORT}"
OWN_CLIENT = OAuthClientInformationFull(client_id="made-up-id", client_secret="made-up-secret", scope="tools", grant_types=["authorization_code", "refresh_token"],
                                        redirect_uris=["http://127.0.0.1:47999/callback"], token_endpoint_auth_method="client_secret_post")
DEFAULTS = {"lifetime": 3600, "register": "ok", "refresh": "ok", "token": "ok", "banned": False, "refuse_tool": False, "service": "ok", "public": False}
options: dict = {}
seen: dict = {}


class Service:
    def __init__(self):
        self.clear()

    def clear(self):
        options.clear()
        options.update(DEFAULTS)
        seen.clear()
        seen.update(registered=0, refreshed=0, revoked=[], auth_methods=[], tokens=[])
        self.clients, self.codes, self.access, self.refresh = {OWN_CLIENT.client_id: OWN_CLIENT}, {}, {}, {}
        self.waiting = {}

    async def get_client(self, client_id):
        return self.clients.get(client_id)

    async def register_client(self, client):
        if options["register"] == "closed" or (options["register"] == "secret" and client.token_endpoint_auth_method == "none"):
            raise RegistrationError("invalid_client_metadata", "not accepted")
        seen["registered"] += 1
        seen["auth_methods"].append(client.token_endpoint_auth_method)
        self.clients[client.client_id] = client

    async def authorize(self, client, params):
        ticket = secrets.token_urlsafe(16)
        self.waiting[ticket] = (client, params)
        return f"{BASE}/login?ticket={ticket}"

    def finish(self, ticket, allow):
        client, params = self.waiting.pop(ticket)
        if not allow:
            return construct_redirect_uri(str(params.redirect_uri), error="access_denied", state=params.state)
        code = secrets.token_urlsafe(24)
        self.codes[code] = AuthorizationCode(
            code=code, scopes=params.scopes or ["tools"], expires_at=time.time() + 60, client_id=client.client_id,
            code_challenge=params.code_challenge, redirect_uri=params.redirect_uri, resource=params.resource,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly)
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(self, client, code):
        return self.codes.get(code)

    def issue(self, client, scopes, resource):
        access, refresh = f"access-{secrets.token_urlsafe(16)}", f"refresh-{secrets.token_urlsafe(16)}"
        expires = int(time.time() + options["lifetime"])
        self.access[access] = AccessToken(token=access, client_id=client.client_id, scopes=scopes, expires_at=expires, resource=resource)
        self.refresh[refresh] = RefreshToken(token=refresh, client_id=client.client_id, scopes=scopes, resource=resource)
        seen["tokens"] += [access, refresh]
        return OAuthToken(access_token=access, refresh_token=refresh, expires_in=options["lifetime"], scope=" ".join(scopes))

    async def exchange_authorization_code(self, client, code):
        del self.codes[code.code]
        if options["token"] != "ok":
            raise TokenError("invalid_grant", "made-up failure")
        return self.issue(client, code.scopes, code.resource)

    async def load_refresh_token(self, client, token):
        return self.refresh.get(token)

    async def exchange_refresh_token(self, client, token, scopes):
        seen["refreshed"] += 1
        if options["refresh"] != "ok":
            raise TokenError("invalid_grant", "made-up failure")
        del self.refresh[token.token]
        return self.issue(client, scopes or token.scopes, token.resource)

    async def load_access_token(self, token):
        return self.access.get(token)

    async def revoke_token(self, token):
        seen["revoked"].append(token.token)
        self.access.pop(token.token, None)
        self.refresh.pop(token.token, None)


service = Service()
server = MCPServer("private-echo", auth_server_provider=service, auth=AuthSettings(
    issuer_url=BASE, resource_server_url=f"{BASE}{PATH}", validate_token_resource=True, required_scopes=["tools"],
    client_registration_options=ClientRegistrationOptions(enabled=True, valid_scopes=["tools", "extra"], default_scopes=["tools", "extra"]),
    revocation_options=RevocationOptions(enabled=True)))


@server.tool()
def shout(text: str) -> str:
    """Upper-case the text."""
    return text.upper()


@server.custom_route("/login", methods=["GET"])
async def login(request):
    ticket = escape(request.query_params.get("ticket", ""))
    return HTMLResponse(f"""<!doctype html><title>Test sign-in</title><body style="font:16px system-ui;padding:3rem">
<h1>Test service</h1><p>Let Simpld use your made-up account?</p>
<a href="/answer?ticket={ticket}&allow=1"><button>Allow</button></a> <a href="/answer?ticket={ticket}&allow=0"><button>Cancel</button></a>""")


@server.custom_route("/answer", methods=["GET"])
async def answer(request):
    return RedirectResponse(service.finish(request.query_params["ticket"], request.query_params.get("allow") == "1"), 302)


@server.custom_route("/control", methods=["GET", "POST"])
async def control(request):
    if request.method == "POST":
        change = await request.json()
        if change.pop("reset", False):
            service.clear()
        if change.pop("drop_access", False):
            service.access.clear()
        options.update(change)
    return JSONResponse(seen)


def gate(app):
    """Behaviour the SDK's server doesn't have: banned accounts, outages, a tool that needs more access."""
    async def wrapped(scope, receive, send):
        if scope["type"] != "http" or scope["path"] == "/control":
            return await app(scope, receive, send)
        signed_in = any(key == b"authorization" for key, _ in scope["headers"])
        if scope["path"] == "/.well-known/oauth-authorization-server" and options["public"]:
            return await JSONResponse({   # a service that also takes apps without a secret
                "issuer": BASE, "authorization_endpoint": f"{BASE}/authorize", "token_endpoint": f"{BASE}/token",
                "registration_endpoint": f"{BASE}/register", "revocation_endpoint": f"{BASE}/revoke",
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none", "client_secret_post"]})(scope, receive, send)
        if scope["path"] == "/token" and options["service"] == "down":
            return await JSONResponse({"error": "temporarily_unavailable"}, 503)(scope, receive, send)
        if scope["path"] == "/mcp" and signed_in and options["banned"]:
            return await JSONResponse({}, 403)(scope, receive, send)
        if scope["path"] == "/mcp" and signed_in and options["refuse_tool"]:
            message = await receive()
            if b'"tools/call"' in message.get("body", b""):
                token = service.access.get(dict(scope["headers"])[b"authorization"].decode()[7:])
                if token and "extra" not in token.scopes:
                    header = {"WWW-Authenticate": 'Bearer error="insufficient_scope", scope="extra"'}
                    return await JSONResponse({}, 403, headers=header)(scope, receive, send)
            first = [message]

            async def replay():
                return first.pop() if first else await receive()
            return await app(scope, replay, send)
        await app(scope, receive, send)
    return wrapped


if __name__ == "__main__":
    uvicorn.run(gate(server.sse_app() if SSE else server.streamable_http_app()), host="127.0.0.1", port=PORT, log_level="warning")
