"""An OpenAI-compatible API for other programs, on a port of its own and off by default.

It serves the model Simpld is using at /v1/models and /v1/chat/completions, and nothing else: the
app's own routes (chats, files, tools, settings) are on another server that other computers can't
reach. Every request needs a key the person made in Settings → API, which has its own limits.

Requests are rebuilt from the fields listed here rather than passed on, because the engines accept
more than is safe from outside: they would fetch an image's web address, for one.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import secrets
import socket
import sys
from collections import deque
from typing import Any, Literal

import httpx
import uvicorn
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from backend import config, tailscale
from backend.tunnel import Tunnel, save_token, saved_token

log = logging.getLogger("simpld.api")

DEFAULT_PORT = 8420
MAX_BODY = 32 * 1024**2
MAX_WAITING = 64
MAX_CONCURRENCY = 16
MIN_CONTEXT = 1024
MODEL_ALIAS = "simpld"
# A stream says it is alive this often, so tunnels and clients don't give up on a slow start.
PING_SECONDS = 15

DEFAULTS = {"enabled": False, "access": "local", "port": DEFAULT_PORT, "concurrency": 2, "context": 0, "hostname": "",
            "provider": "tailscale"}

_NUMBERS = {"temperature": (0, 5), "top_p": (0, 1), "top_k": (0, 1000), "min_p": (0, 1), "presence_penalty": (-2, 2),
            "frequency_penalty": (-2, 2), "repeat_penalty": (0.1, 2), "seed": (-(2**31), 2**32 - 1)}
_PASSED = {"tools": list, "tool_choice": (str, dict), "parallel_tool_calls": bool, "response_format": dict}
_LEVELS = {"none": "off", "minimal": "off", "off": "off", "low": "low", "medium": "medium", "high": "high",
           "xhigh": "xhigh", "max": "xhigh"}


class ApiError(Exception):
    def __init__(self, status: int, message: str, code: str | None = None, headers: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.headers = status, code, headers
        self.kind = {401: "authentication_error", 429: "rate_limit_error"}.get(
            status, "invalid_request_error" if status < 500 else "server_error")

    def body(self) -> dict:
        return {"error": {"message": str(self), "type": self.kind, "param": None, "code": self.code}}

    def response(self) -> JSONResponse:
        return JSONResponse(self.body(), status_code=self.status, headers=self.headers)


# --- limits -------------------------------------------------------------------

class Gate:
    """Lets so many requests run at once; the rest wait their turn. A key past its own limit is refused."""

    def __init__(self, limit):
        self.limit = limit  # called each time, as it depends on the model's engine
        self.running = 0
        self.by_key: dict[int, int] = {}
        self.waiting: deque[asyncio.Future] = deque()

    @contextlib.asynccontextmanager
    async def turn(self, key: dict):
        if self.by_key.get(key["id"], 0) >= key["concurrency"]:
            raise ApiError(429, f"This key can have {key['concurrency']} request(s) at a time. Wait for one to finish.",
                           "concurrency_limit_exceeded", {"Retry-After": "2"})
        if len(self.waiting) >= MAX_WAITING:
            raise ApiError(503, "Too many requests are waiting. Try again soon.", "overloaded", {"Retry-After": "10"})
        self.by_key[key["id"]] = self.by_key.get(key["id"], 0) + 1
        try:
            await self._enter()
            try:
                yield
            finally:
                self.running -= 1
                self._wake()
        finally:
            self.by_key[key["id"]] -= 1
            if not self.by_key[key["id"]]:
                del self.by_key[key["id"]]

    async def _enter(self) -> None:
        if self.running < self.limit() and not self.waiting:
            self.running += 1
            return
        turn = asyncio.get_running_loop().create_future()
        self.waiting.append(turn)
        try:
            await turn
        except asyncio.CancelledError:
            if turn.done() and not turn.cancelled():
                self.running -= 1  # it was let in just as it gave up
                self._wake()
            else:
                self.waiting.remove(turn)
            raise

    def _wake(self) -> None:
        while self.waiting and self.running < self.limit():
            turn = self.waiting.popleft()
            if not turn.done():
                self.running += 1
                turn.set_result(None)


# --- requests -----------------------------------------------------------------

def _message(message: Any) -> dict:
    if not isinstance(message, dict) or message.get("role") not in ("system", "developer", "user", "assistant", "tool"):
        raise ApiError(400, "Each message needs a role: system, user, assistant or tool.")
    kept = {"role": "system" if message["role"] == "developer" else message["role"]}
    content = message.get("content")
    if isinstance(content, list):
        parts = []
        for part in content:
            kind = part.get("type") if isinstance(part, dict) else None
            if kind == "text" and isinstance(part.get("text"), str):
                parts.append({"type": "text", "text": part["text"]})
            elif kind == "image_url":
                image = part.get("image_url")
                url = image.get("url") if isinstance(image, dict) else image
                if not isinstance(url, str) or not url.startswith("data:image/"):
                    raise ApiError(400, "Send images as data: URLs. Web addresses aren't fetched.", "unsupported_image_url")
                parts.append({"type": "image_url", "image_url": {"url": url}})
            else:
                raise ApiError(400, "Message content can be text and images only.")
        kept["content"] = parts
    elif content is None or isinstance(content, str):
        kept["content"] = content
    else:
        raise ApiError(400, "Message content must be text or a list of parts.")
    for name in ("name", "tool_call_id", "reasoning_content"):
        if isinstance(message.get(name), str):
            kept[name] = message[name]
    if isinstance(message.get("tool_calls"), list):
        kept["tool_calls"] = message["tool_calls"]
    return kept


def _has_images(messages: list[dict]) -> bool:
    return any(part["type"] == "image_url" for message in messages if isinstance(message["content"], list)
               for part in message["content"])


def build_request(body: Any, manager) -> tuple[dict, int | None]:
    """(what the engine is sent, the asked output limit) from what a client sent."""
    if not isinstance(body, dict):
        raise ApiError(400, "Send a JSON object.")
    model = body.get("model")
    if model not in (None, "", MODEL_ALIAS, manager.name):
        raise ApiError(404, f"This server is running {manager.name!r}. Use that name, or {MODEL_ALIAS!r}.", "model_not_found")
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        raise ApiError(400, "Send at least one message.")
    if body.get("n") not in (None, 1):
        raise ApiError(400, "Only one answer per request (n = 1) is supported.")
    messages = [_message(message) for message in messages]
    if _has_images(messages) and not manager.sees_images:
        raise ApiError(400, "This model can't see images.", "images_not_supported")
    effort = body.get("reasoning_effort")
    if effort is not None and (not isinstance(effort, str) or effort not in _LEVELS):
        raise ApiError(400, "reasoning_effort must be none, low, medium, high or xhigh.")
    levels = config.MODELS[manager.name].get("reasoning_levels", config.REASONING_LEVELS)
    level = _LEVELS[effort or "medium"]
    if level == "off" and levels and "off" not in levels:
        level = levels[0]  # this model always thinks: the least it can
    elif level == "xhigh" and levels and "xhigh" not in levels:
        level = "high"
    request = {"messages": messages, **manager.chat_options(level)}
    for name, (low, high) in _NUMBERS.items():
        value = body.get(name)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ApiError(400, f"{name} must be a number from {low} to {high}.")
        request[name] = value
    for name, kind in _PASSED.items():
        if body.get(name) is not None:
            if not isinstance(body[name], kind):
                raise ApiError(400, f"{name} has the wrong type.")
            request[name] = body[name]
    stop = body.get("stop")
    if stop is not None:
        stop = [stop] if isinstance(stop, str) else stop
        if not isinstance(stop, list) or len(stop) > 16 or not all(isinstance(item, str) for item in stop):
            raise ApiError(400, "stop must be text, or a list of up to 16.")
        request["stop"] = stop
    asked = body.get("max_completion_tokens", body.get("max_tokens"))
    if asked is not None and (isinstance(asked, bool) or not isinstance(asked, int) or asked < 1):
        raise ApiError(400, "max_tokens must be a whole number of at least 1.")
    return request, asked


async def _prompt_tokens(client: httpx.AsyncClient, request: dict, limit: int) -> int:
    """How long the prompt is, counted by the engine with the model's own template."""
    shape = {key: request[key] for key in ("messages", "tools", "tool_choice", "chat_template_kwargs") if key in request}
    response = await client.post("/v1/chat/completions/input_tokens", json=shape)
    if response.status_code != 404:
        _check(response)
        return int(response.json()["input_tokens"])
    # The Simpld runtime can't count without reading. Writing one token makes it read the prompt, which
    # stays in its cache for the real request. A prompt far past the limit isn't worth reading.
    text = sum(len(part.get("text", "")) if isinstance(part, dict) else 1 for message in shape["messages"]
               for part in message["content"] or "")
    if text / 12 > limit:
        return text // 4
    response = await client.post("/v1/chat/completions", json={**request, "max_tokens": 1}, timeout=httpx.Timeout(None, connect=5))
    _check(response)
    return int(response.json()["usage"]["prompt_tokens"])


def _check(response: httpx.Response) -> None:
    """Turn an engine's refusal into an API error, without the paths and settings it may name."""
    if not response.is_error:
        return
    try:
        error = response.json()["error"]
        message, code = str(error.get("message") or ""), error.get("type")
    except Exception:  # noqa: BLE001 - not the usual shape
        message, code = "", None
    if response.status_code < 500 and message:
        raise ApiError(400, message[:500], code if isinstance(code, str) else None)
    log.warning("The engine refused an API request (%s): %s", response.status_code, message[:500])
    raise ApiError(500, "The AI model couldn't answer that request.")


def _public(chunk: dict, model: str) -> dict:
    """An engine's answer without the file path, timings and cache counts, which say things about other people's requests."""
    chunk = {key: value for key, value in chunk.items() if key not in ("timings", "__verbose", "system_fingerprint")}
    chunk["model"] = model
    if isinstance(chunk.get("usage"), dict):
        chunk["usage"] = {key: chunk["usage"].get(key, 0) for key in ("prompt_tokens", "completion_tokens", "total_tokens")}
    return chunk


async def _read_body(request: Request) -> Any:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BODY:
            raise ApiError(413, "That request is too large.")
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        raise ApiError(400, "The request isn't valid JSON.") from None


async def _unless_gone(request: Request, work):
    """Run `work`, but stop it if the client hangs up first (the body must be read already)."""
    async def gone():
        while (await request.receive())["type"] != "http.disconnect":
            pass

    task, watch = asyncio.ensure_future(work), asyncio.ensure_future(gone())
    try:
        await asyncio.wait({task, watch}, return_when=asyncio.FIRST_COMPLETED)
        if task.done():
            return await task
        raise ClientDisconnect
    finally:
        for item in (task, watch):
            if not item.done():
                item.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await item


def hash_key(key: str) -> str:
    # The keys are 256 random bits, so a plain hash can't be guessed back.
    return hashlib.sha256(key.encode()).hexdigest()


class Api:
    """The public routes."""

    def __init__(self, manager, store, settings):
        self.manager, self.store, self.settings = manager, store, settings
        self.gate = Gate(self.concurrency)
        self.app = Starlette(
            routes=[Route("/v1/models", self.models), Route("/v1/models/{model:path}", self.models),
                    Route("/v1/chat/completions", self.chat, methods=["POST"])],
            # Keys, not cookies, let a request in, so any web page's own key may be used from it.
            middleware=[Middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])],
            exception_handlers={ApiError: lambda _request, exc: exc.response(),
                                404: lambda _request, _exc: ApiError(404, "There is nothing at this address. Use /v1/chat/completions or /v1/models.").response(),
                                405: lambda _request, _exc: ApiError(405, "That method isn't supported here.").response()})

    def concurrency(self) -> int:
        return 1 if self.manager.one_at_a_time else self.settings()["concurrency"]

    async def _key(self, request: Request) -> dict:
        scheme, _, key = request.headers.get("authorization", "").partition(" ")
        found = None
        if scheme.lower() == "bearer" and key.strip():
            found = await asyncio.to_thread(self.store.api_key, hash=hash_key(key.strip()))
        if found is None:
            raise ApiError(401, "Send a valid API key: Authorization: Bearer sk-simpld-…", "invalid_api_key",
                           {"WWW-Authenticate": "Bearer"})
        return found

    async def models(self, request: Request) -> JSONResponse:
        key = await self._key(request)
        spec = config.MODELS[self.manager.name]
        entry = {"id": self.manager.name, "object": "model", "created": 0, "owned_by": "simpld",
                 "name": spec["label"], "context_length": self._limit(key)}
        asked = request.path_params.get("model")
        if asked is None:
            return JSONResponse({"object": "list", "data": [entry]})
        if asked not in (self.manager.name, MODEL_ALIAS):
            raise ApiError(404, "That model isn't running.", "model_not_found")
        return JSONResponse(entry)

    def _limit(self, key: dict) -> int:
        """The most tokens one of this key's requests may use, prompt and answer together."""
        limits = [config.MODELS[self.manager.name]["ctx"], self.settings()["context"], key["context"]]
        return min(limit for limit in limits if limit)

    async def chat(self, request: Request):
        key = await self._key(request)
        try:
            body = await _read_body(request)
            payload, asked = build_request(body, self.manager)
            turn = self.gate.turn(key)
            if body.get("stream") is True:
                options = body.get("stream_options")
                usage = isinstance(options, dict) and options.get("include_usage") is True
                return await self._stream(request, key, payload, asked, turn, usage)
            return await _unless_gone(request, self._whole(key, payload, asked, turn))
        except ClientDisconnect:
            return JSONResponse({}, status_code=499)

    async def _ready(self, key: dict, payload: dict, asked: int | None) -> httpx.AsyncClient:
        """Start the model if need be, and hold the request to its context limit."""
        try:
            client = await self.manager.client()
        except RuntimeError as exc:
            log.warning("An API request found no model: %s", exc)
            raise ApiError(503, "The AI model isn't ready on this server.", "model_not_ready", {"Retry-After": "30"}) from None
        limit = self._limit(key)
        if limit < config.MODELS[self.manager.name]["ctx"]:
            used = await _prompt_tokens(client, payload, limit)
            if used >= limit:
                raise ApiError(400, f"This request's prompt is {used} tokens, and the limit is {limit} for the prompt and answer together.",
                               "context_length_exceeded")
            asked = min(asked or limit, limit - used)
        if asked is not None:
            payload["max_tokens"] = asked
        return client

    async def _done(self, key: dict, timings: dict) -> None:
        self.manager.count(timings)
        tokens = sum(int(timings.get(name) or 0) for name in ("prompt_n", "cache_n", "predicted_n"))
        try:
            await asyncio.to_thread(self.store.count_api_use, key["id"], tokens)
        except Exception:
            log.exception("Could not record an API key's use.")

    async def _whole(self, key, payload, asked, turn) -> JSONResponse:
        name = self.manager.name
        async with turn:
            try:
                client = await self._ready(key, payload, asked)
                response = await client.post("/v1/chat/completions", json=payload, timeout=httpx.Timeout(None, connect=5))
            except (httpx.HTTPError, RuntimeError) as exc:
                log.warning("An API request lost its model: %s", exc)
                raise ApiError(503, "The AI model stopped before it answered. Try again.", "model_stopped") from None
            _check(response)
            answer = response.json()
            await self._done(key, answer.get("timings") or {})
            return JSONResponse(_public(answer, name))

    async def _stream(self, request, key, payload, asked, turn, usage):
        """Wait briefly for the engine, so an early refusal is a proper HTTP error; then stream."""
        events = self._events(key, payload, asked, turn, usage)
        first = asyncio.ensure_future(anext(events, None))
        try:
            await _unless_gone(request, asyncio.wait({first}, timeout=PING_SECONDS))
            opening = await first if first.done() else None
        except BaseException:
            first.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await first
            await events.aclose()
            raise

        async def lines():
            pending = first
            try:
                if opening is not None:
                    yield opening
                    pending = asyncio.ensure_future(anext(events, None))
                while True:
                    done, _ = await asyncio.wait({pending}, timeout=PING_SECONDS)
                    if not done:
                        yield ": ping\n\n"
                        continue
                    try:
                        line = await pending
                    except ApiError as exc:
                        yield f"data: {json.dumps(exc.body())}\n\n"
                        return
                    if line is None:
                        return
                    yield line
                    pending = asyncio.ensure_future(anext(events, None))
            finally:
                if not pending.done():
                    pending.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await pending
                await events.aclose()

        return _Stream(lines(), media_type="text/event-stream",
                       headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    async def _events(self, key, payload, asked, turn, usage):
        name, timings = self.manager.name, {}
        async with turn:
            try:
                client = await self._ready(key, payload, asked)
                body = {**payload, "stream": True, "stream_options": {"include_usage": True}, "timings_per_token": True}
                async with client.stream("POST", "/v1/chat/completions", json=body,
                                         timeout=httpx.Timeout(None, connect=5)) as response:
                    if response.is_error:
                        await response.aread()
                        _check(response)
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            yield "data: [DONE]\n\n"
                            return
                        chunk = json.loads(data)
                        if chunk.get("error"):
                            log.warning("An API reply failed partway: %s", str(chunk["error"])[:500])
                            raise ApiError(500, "The AI model stopped partway through its answer.")
                        timings = chunk.get("timings") or timings
                        if not chunk.get("choices") and not usage:
                            continue
                        yield f"data: {json.dumps(_public(chunk, name))}\n\n"
                raise ApiError(500, "The AI model stopped partway through its answer.")
            except (httpx.HTTPError, RuntimeError, ValueError) as exc:
                log.warning("An API request lost its model: %s", exc)
                raise ApiError(503, "The AI model stopped before it finished. Try again.", "model_stopped") from None
            finally:
                await self._done(key, timings)


class _Stream(StreamingResponse):
    async def stream_response(self, send):
        # Closed at once when the client leaves, so its turn goes to the next request.
        async with contextlib.aclosing(self.body_iterator):
            await super().stream_response(send)


# --- the server ----------------------------------------------------------------

class _Server(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):
        yield  # the app's own server handles them


def _listen(host: str, port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.listen(128)
        sock.setblocking(False)
        return sock
    except OSError:
        sock.close()
        raise


def network_address() -> str | None:
    """This computer's address on the local network. Nothing is sent to find it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))
            address = sock.getsockname()[0]
        except OSError:
            return None
    return None if address.startswith("127.") or address == "0.0.0.0" else address


class ApiServer:
    """Runs the API as the person's settings say."""

    def __init__(self, manager, store):
        self.manager, self.store = manager, store
        saved = store.setting("api_server")
        self.settings = {**DEFAULTS, **(json.loads(saved) if saved else {})}
        self.api = Api(manager, store, lambda: self.settings)
        self.tunnel = Tunnel()
        self.error: str | None = None
        self._server: _Server | None = None
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        """Bring it up with the app, if it was left on."""
        if self.settings["enabled"]:
            async with self._lock:
                self.manager.slots = self._slots()
                await self._open()

    async def close(self) -> None:
        async with self._lock:
            await self._shut()

    def _slots(self) -> int:
        # One more than the API may use, so the person's own chat never waits behind it.
        return self.settings["concurrency"] + 1 if self.settings["enabled"] else 1

    async def _open(self) -> None:
        host = "0.0.0.0" if self.settings["access"] == "network" else "127.0.0.1"
        self.error = None
        try:
            sock = _listen(host, self.settings["port"])
        except OSError:
            self.error = f"Port {self.settings['port']} is in use by another program. Pick another one."
            return
        self._server = _Server(uvicorn.Config(self.api.app, log_level="warning", access_log=False, lifespan="off",
                                              server_header=False, limit_concurrency=256, timeout_graceful_shutdown=1))
        self._task = asyncio.create_task(self._server.serve(sockets=[sock]))
        access, through = self.settings["access"], self.settings["provider"]
        if access in ("tailnet", "public"):
            private = access == "tailnet"
            self.tunnel = tailscale.Tailscale(public=not private) if private or through == "tailscale" else Tunnel()
            await self.tunnel.start(self.settings["port"], self.settings["hostname"] or None)

    async def _shut(self) -> None:
        await self.tunnel.stop()
        if self._task is not None:
            self._server.should_exit = True
            with contextlib.suppress(Exception):
                await self._task
            self._server = self._task = None

    async def change(self, new: dict) -> None:
        async with self._lock:
            old, self.settings = self.settings, {**self.settings, **new}
            try:
                await self.manager.set_slots(self._slots())
            except RuntimeError:
                self.settings = old
                raise
            self.store.set_setting("api_server", json.dumps(self.settings))
            running = self._task is not None and not self._task.done()
            moved = any(old[name] != self.settings[name] for name in ("access", "port", "hostname", "provider"))
            if running and (moved or not self.settings["enabled"]):
                await self._shut()
                running = False
            if self.settings["enabled"] and not running:
                await self._open()
            if not self.settings["enabled"]:
                self.error = None

    def status(self) -> dict:
        port = self.settings["port"]
        running = self._task is not None and not self._task.done()
        address = {"local": lambda: f"http://127.0.0.1:{port}",
                   "network": lambda: f"http://{network_address() or '127.0.0.1'}:{port}",
                   "tailnet": lambda: self.tunnel.url,
                   "public": lambda: self.tunnel.url}[self.settings["access"]]()
        return {**self.settings, "running": running, "error": self.error,
                "url": f"{address}/v1" if running and address else None, "tunnel": self.tunnel.status(),
                "tailscale_installed": tailscale.program() is not None,
                "has_token": saved_token() is not None, "model": self.manager.name,
                "model_label": config.MODELS[self.manager.name]["label"], "model_context": config.MODELS[self.manager.name]["ctx"],
                "one_at_a_time": self.manager.one_at_a_time, "active": self.api.gate.running,
                "waiting": len(self.api.gate.waiting), "keys": self.store.api_keys()}


# --- the app's routes (Settings → API) ------------------------------------------

class SettingsBody(BaseModel):
    enabled: bool | None = None
    access: Literal["local", "network", "tailnet", "public"] | None = None
    provider: Literal["tailscale", "cloudflare"] | None = None  # who carries a public link
    port: int | None = Field(None, ge=1024, le=65535)
    concurrency: int | None = Field(None, ge=1, le=MAX_CONCURRENCY)
    context: int | None = Field(None, ge=0, le=10_000_000)


class TunnelBody(BaseModel):
    hostname: str = ""
    token: str = ""


class KeyBody(BaseModel):
    name: str
    concurrency: int = Field(1, ge=1, le=MAX_CONCURRENCY)
    context: int = Field(0, ge=0, le=10_000_000)


def _context(value: int | None) -> int | None:
    if value and value < MIN_CONTEXT:
        raise HTTPException(status_code=400, detail=f"A context limit needs to be at least {MIN_CONTEXT:,} tokens.")
    return value


def _name(text: str) -> str:
    name = " ".join(text.split())[:60]
    if not name:
        raise HTTPException(status_code=400, detail="Give the key a name, like the app that will use it.")
    return name


def _hostname(text: str) -> str:
    host = text.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
    labels = host.split(".")
    if len(host) > 253 or len(labels) < 2 or not all(
            label and len(label) <= 63 and label.replace("-", "a").isascii() and label.replace("-", "a").isalnum() for label in labels):
        raise HTTPException(status_code=400, detail="Enter the address you gave your tunnel, like ai.example.com.")
    return host


def router(server: ApiServer) -> APIRouter:
    api = APIRouter(prefix="/api/server")

    async def change(new: dict) -> dict:
        try:
            await server.change(new)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return await asyncio.to_thread(server.status)

    @api.get("")
    def status() -> dict:
        return server.status()

    @api.put("")
    async def update(body: SettingsBody) -> dict:
        _context(body.context)
        return await change(body.model_dump(exclude_none=True))

    @api.put("/tunnel")
    async def use_tunnel(body: TunnelBody) -> dict:
        """The person's own address; an empty one goes back to a free link."""
        host = _hostname(body.hostname) if body.hostname.strip() else ""
        if host and not body.token.strip() and saved_token() is None:
            raise HTTPException(status_code=400, detail="Paste your tunnel's token too.")
        try:
            if not host or body.token.strip():
                await asyncio.to_thread(save_token, body.token if host else "")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if host == server.settings["hostname"] and body.token.strip():
            await change({"hostname": ""})  # the same address with a new token: start again
        return await change({"hostname": host})

    @api.post("/keys")
    def create_key(body: KeyBody) -> dict:
        key = "sk-simpld-" + secrets.token_urlsafe(32)
        entry = server.store.add_api_key(_name(body.name), key[-4:], hash_key(key), body.concurrency, _context(body.context))
        return {**entry, "key": key}  # the only time it is shown

    @api.put("/keys/{key_id}")
    def update_key(key_id: int, body: KeyBody) -> dict:
        entry = server.store.update_api_key(key_id, _name(body.name), body.concurrency, _context(body.context))
        if entry is None:
            raise HTTPException(status_code=404, detail="That key is gone.")
        return entry

    @api.delete("/keys/{key_id}")
    def delete_key(key_id: int) -> dict:
        if not server.store.delete_api_key(key_id):
            raise HTTPException(status_code=404, detail="That key is gone.")
        return {"deleted": key_id}

    return api
