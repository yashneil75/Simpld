"""Local inference through a managed server: llama.cpp's llama-server, or
BigMoeOnEdge's bmoe-server for MoE models whose experts stream from the SSD.

Simpld starts one server per loaded model on a private 127.0.0.1 port with a
random API key. Both speak llama-server's API: each reply renders the model's
own chat template with /apply-template and streams raw text from /completion,
so tool calls and <think> blocks reach tool_chat.py exactly as the model wrote them.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import socket
import subprocess
from contextlib import suppress
from enum import StrEnum
from pathlib import Path

import httpx

from backend import config, download, hardware, runtime

# Loading a large model from a slow disk can take minutes.
LOAD_TIMEOUT = 600
LOG_NAME = "llama-server.log"
BMOE_LOG_NAME = "bmoe-server.log"
# bmoe-server's own state (settings, routing records, measured plans, backend
# packs such as CUDA) lives here.
BMOE_DATA = "bmoe"


class Phase(StrEnum):
    UNLOADED = "unloaded"
    LOADING = "loading"
    READY = "ready"
    FAILED = "failed"
    UNLOADING = "unloading"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _log_tail(name: str = LOG_NAME, lines: int = 6) -> str:
    try:
        text = (config.MODEL_DIR / name).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.strip().splitlines()[-lines:])


# A model whose GGUF carries its multi-token-prediction head drafts with it:
# llama-server verifies the drafted tokens in one pass, so decoding is faster
# and the answer is the one the model would give anyway.
MTP_ARGS = ["--spec-type", "draft-mtp", "--spec-draft-n-max", "3"]

# Most RAM bmoe-server's planner may give the expert cache, in MiB (7 GiB).
# The dense weights, KV cache and compute buffers come on top of it.
BMOE_CACHE_CEIL_MB = 7 * 1024


def server_arguments(path: Path, ctx: int, port: int, key: str, spec: dict | None = None) -> list[str]:
    """llama-server's command line."""
    spec = spec or {}
    # An engram table kept on disk never needs GPU memory: size only the first shard.
    first_shard_only = bool(spec.get("engram_on_disk"))
    tuned = hardware.settings(path, ctx, first_shard_only)
    return [
        "--model", str(path), "--host", "127.0.0.1", "--port", str(port), "--api-key", key,
        "--ctx-size", str(tuned["n_ctx"]), "--batch-size", str(tuned["n_batch"]),
        "--ubatch-size", str(tuned["n_ubatch"]),
        "--threads", str(tuned["n_threads"]), "--threads-batch", str(tuned["n_threads_batch"]),
        # One conversation at a time; --fit places as many layers on the GPU as fit.
        "--parallel", "1", "--fit", "on", "--flash-attn", "on",
        "--cache-type-k", "q4_0", "--cache-type-v", "q4_0",
        # Print special tokens: some models write tool-call tags as special tokens.
        "--special", "--no-webui", "--offline",
        *(MTP_ARGS if spec.get("mtp") else []),
        *spec.get("server_args", []),
    ]


def bmoe_arguments(path: Path, ctx: int, port: int, key_file: Path, data_dir: Path,
                   spec: dict | None = None) -> list[str]:
    """bmoe-server's command line. It plans memory, threads and devices itself."""
    spec = spec or {}
    return [
        "-m", str(path), "--host", "127.0.0.1", "--port", str(port),
        # A key on the command line shows in the process list; a file does not.
        "--api-key-file", str(key_file), "--data-dir", str(data_dir),
        # Stop with the backend, however it exits.
        "--parent-pid", str(os.getpid()),
        # n-predict 0: no output limit beyond the context, as with llama-server.
        "-c", str(ctx), "-n", "0",
        # A ceiling on the cache --auto sizes, not a fixed size: on a smaller
        # machine the plan still sizes it from the free RAM.
        "--cache-ceil-mb", str(BMOE_CACHE_CEIL_MB),
        *spec.get("server_args", []),
    ]


def _write_key(path: Path, key: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(key)


class ModelManager:
    def __init__(self):
        self.name = config.DEFAULT_MODEL
        self.phase = Phase.UNLOADED
        self.error: str | None = None
        self._load_task: asyncio.Task | None = None
        self._process: subprocess.Popen | None = None
        self._client: httpx.AsyncClient | None = None
        self._runtime_lock = asyncio.Lock()

    def status(self) -> dict:
        if self.phase == Phase.READY and (self._process is None or self._process.poll() is not None):
            self.phase = Phase.FAILED
            self.error = "The AI model stopped unexpectedly. Send your message again to restart it."
        return {
            "current": self.name,
            "phase": self.phase,
            "error": self.error,
            "running": self.phase == Phase.READY,
            "loading": self.phase == Phase.LOADING,
            # Lets the UI say "downloading" only when the file is really missing.
            "downloaded": download.is_downloaded(self.name),
            "mock": False,
            "tiers": [
                {"name": name, "label": spec["label"], "description": spec["description"],
                 "reasoning_levels": spec.get("reasoning_levels", list(config.REASONING_LEVELS))}
                for name, spec in config.MODELS.items()
            ],
        }

    async def select(self, name: str) -> dict:
        download.spec_for(name)
        if name == self.name:
            return self.status()
        if self.phase in {Phase.LOADING, Phase.UNLOADING} or self._runtime_lock.locked():
            raise RuntimeError("Please wait for Simpld to finish what it is doing, then try switching again.")
        self.phase = Phase.UNLOADING
        try:
            async with self._runtime_lock:
                await self._close_runtime()
                self.name = name
        finally:
            self.phase, self.error = Phase.UNLOADED, None
        return self.status()

    def load_in_background(self) -> dict:
        self.status()
        if self.phase in {Phase.UNLOADED, Phase.FAILED}:
            self.phase, self.error = Phase.LOADING, None
            self._load_task = asyncio.create_task(self._load())
        return self.status()

    async def _open_runtime(self, path: Path) -> None:
        port, key = _free_port(), secrets.token_urlsafe(32)
        spec = config.MODELS[self.name]
        engine = spec.get("engine", "llama")
        if engine == "bmoe":
            log_name = BMOE_LOG_NAME
            data_dir = config.MODEL_DIR / BMOE_DATA
            key_file = data_dir / "simpld-api-key"
            await asyncio.to_thread(_write_key, key_file, key)
            arguments = bmoe_arguments(path.resolve(), spec["ctx"], port, key_file, data_dir, spec)
        else:
            log_name = LOG_NAME
            arguments = await asyncio.to_thread(
                server_arguments, path.resolve(), spec["ctx"], port, key, spec)
        self._process = runtime.start(arguments, config.MODEL_DIR / log_name, engine)
        self._client = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            headers={"Authorization": f"Bearer {key}"},
            timeout=httpx.Timeout(120, connect=2),
            trust_env=False,
        )
        async with asyncio.timeout(LOAD_TIMEOUT):
            while self._process.poll() is None:
                with suppress(httpx.RequestError, ValueError):
                    health = await self._client.get("/health", timeout=2)
                    if health.status_code == 200:
                        return
                    # bmoe-server keeps running with no model when its load is refused.
                    if health.json().get("code") == "no_model":
                        break
                await asyncio.sleep(0.25)
        detail = _log_tail(log_name)
        raise RuntimeError("The AI model could not start. Try restarting Simpld, or pick a smaller model in Settings."
                           + (f"\n\n{detail}" if detail else ""))

    async def _close_runtime(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        if self._process is not None:
            process, self._process = self._process, None
            if process.poll() is None:
                process.terminate()
                try:
                    await asyncio.to_thread(process.wait, 10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    await asyncio.to_thread(process.wait)

    async def _load(self) -> None:
        try:
            path = await download.download_for_runtime(self.name)
            async with self._runtime_lock:
                await self._close_runtime()
                await self._open_runtime(path)
                self.phase = Phase.READY
        except asyncio.CancelledError:
            async with self._runtime_lock:
                await self._close_runtime()
            raise
        except Exception as exc:
            async with self._runtime_lock:
                await self._close_runtime()
            self.error = str(exc) or "The AI model could not start. Try restarting Simpld, or pick a smaller model in Settings."
            self.phase = Phase.FAILED

    async def tokens(self, messages: list[dict], reasoning_level: str = "medium", tools=None):
        if reasoning_level not in config.ALL_REASONING_LEVELS:
            raise ValueError("Unknown reasoning level.")
        self.load_in_background()
        if self.phase == Phase.LOADING:
            await asyncio.shield(self._load_task)
        history = [
            {key: value for key, value in message.items() if key in {"role", "content", "tool_calls", "tool_call_id", "name"}}
            for message in messages
            if message.get("role") in {"system", "user", "assistant", "tool"}
            and (message.get("role") != "tool" or message.get("tool_call_id"))
            and isinstance(message.get("content"), str)
        ]
        for message in history:
            if message["role"] == "assistant" and message.get("tool_calls"):
                calls = []
                for call in message["tool_calls"]:
                    function = dict(call["function"])
                    arguments = function.get("arguments", {})
                    if isinstance(arguments, str):
                        arguments = json.loads(arguments)
                    if not isinstance(arguments, dict):
                        raise ValueError("Tool call arguments must be a JSON object.")
                    # llama-server takes OpenAI-style calls: arguments as a JSON string.
                    function["arguments"] = json.dumps(arguments)
                    calls.append({**call, "function": function})
                message["tool_calls"] = calls
            if message["role"] == "assistant" and message["content"].startswith("<think>"):
                reasoning, separator, answer = message["content"][len("<think>"):].partition("</think>")
                message["reasoning_content"] = reasoning.strip()
                message["content"] = answer.lstrip() if separator else ""
        async with self._runtime_lock:
            self.status()
            if self.phase != Phase.READY:
                raise RuntimeError(self.error or "The AI model is not ready yet. Please try again in a moment.")
            spec = config.MODELS[self.name]
            levels = spec.get("reasoning_levels", config.REASONING_LEVELS)
            if levels and reasoning_level not in levels:
                # A level this model lacks (chosen for another model): use its default.
                reasoning_level = next(level for level in ("medium", "high", *levels) if level in levels)
            thinking = reasoning_level != "off"
            template_options = {"enable_thinking": thinking, "preserve_thinking": True}
            # "off" is sent as enable_thinking=False alone: Qwen4's template rejects
            # reasoning_effort="off" in chat_template_kwargs.
            if levels and thinking:
                template_options["reasoning_effort"] = reasoning_level
            sampling = spec.get("sampling", {}) if thinking else spec.get("sampling_off", spec.get("sampling", {}))
            if spec.get("engine") == "bmoe":
                # bmoe-server's /completion starts from an empty context every
                # time; its chat route keeps the conversation's KV cache and
                # prefills only what is new.
                async for text in _bmoe_chat(self._client, {
                    "messages": history, "chat_template_kwargs": template_options, "stream": True,
                    **({"tools": tools} if tools else {}), **sampling,
                }):
                    yield text
                return
            response = await self._client.post("/apply-template", json={
                "messages": history, "chat_template_kwargs": template_options,
                **({"tools": tools} if tools else {}),
            })
            if response.is_error:
                raise RuntimeError(_error_text(response.text))
            body = {
                "prompt": response.json()["prompt"], "stream": True,
                # No output limit: a reply runs until the model ends it or the context is full.
                "n_predict": -1,
                # Reuse the KV cache for the shared start of the conversation.
                "cache_prompt": True, "return_tokens": True, **sampling,
            }
            # The template opens <think> before generation starts. Put that
            # marker back so the UI can stream reasoning in its toggle.
            needs_think_marker = spec.get("reasoning", False) and thinking
            # --special keeps tool-call tags that are special tokens, but also
            # prints the end-of-turn token as the last chunk. Hold each chunk back by one so that token can be dropped.
            held = None
            async with self._client.stream("POST", "/completion", json=body, timeout=httpx.Timeout(None, connect=2)) as stream:
                if stream.is_error:
                    await stream.aread()
                    raise RuntimeError(_error_text(stream.text))
                async for line in stream.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    chunk = json.loads(line[5:])
                    if chunk.get("error"):
                        raise RuntimeError(_error_text(chunk["error"]))
                    ended_on_eos = chunk.get("stop") and chunk.get("stop_type") == "eos"
                    if held is not None:
                        text = held["content"]
                        if ended_on_eos and not chunk.get("content"):
                            text = _without_end_token(held)
                        if text:
                            if needs_think_marker:
                                text = "<think>\n" + text
                                needs_think_marker = False
                            yield text
                    held = chunk if chunk.get("content") else None
                    if chunk.get("stop"):
                        if held is not None:
                            # The final chunk carried text itself.
                            text = _without_end_token(held) if ended_on_eos else held["content"]
                            if text:
                                yield ("<think>\n" + text) if needs_think_marker else text
                        return
            raise RuntimeError("The AI model stopped partway through its answer. Please try again.")

    async def delete_weights(self, name: str) -> bool:
        download.spec_for(name)
        if name != self.name:
            return await asyncio.to_thread(download.delete, name)
        if self.phase in {Phase.LOADING, Phase.UNLOADING}:
            raise RuntimeError("Please wait for Simpld to finish what it is doing, then try deleting again.")
        self.phase = Phase.UNLOADING
        try:
            async with self._runtime_lock:
                await self._close_runtime()
                return await asyncio.to_thread(download.delete, name)
        finally:
            self.phase, self.error = Phase.UNLOADED, None

    async def close(self) -> None:
        self.phase = Phase.UNLOADING
        if self._load_task is not None:
            self._load_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._load_task
            self._load_task = None
        async with self._runtime_lock:
            await self._close_runtime()
        self.phase, self.error = Phase.UNLOADED, None


def _new_part(full: str, sent: str) -> str:
    """What `full` adds to the text already sent. A bmoe "reset" chunk resends a
    field whole; text already sent cannot be taken back, so keep only what follows
    the part both agree on."""
    if full.startswith(sent):
        return full[len(sent):]
    common = 0
    for a, b in zip(full, sent):
        if a != b:
            break
        common += 1
    return full[max(common, len(sent)):]


def _qwen_call(name: str, arguments: str) -> str:
    """A finished tool call, written as Qwen's XML so tool_chat parses it as it
    parses llama-server's raw text."""
    try:
        values = json.loads(arguments or "{}")
    except ValueError:
        values = None
    if not isinstance(values, dict):
        raise RuntimeError("The AI model wrote a tool call Simpld could not read. Please try again.")
    parameters = "".join(
        f"<parameter={key}>{value if isinstance(value, str) else json.dumps(value)}</parameter>\n"
        for key, value in values.items())
    return f"<tool_call>\n<function={name}>\n{parameters}</function>\n</tool_call>"


async def _bmoe_chat(client: httpx.AsyncClient, body: dict):
    """Stream bmoe-server's /v1/chat/completions as the raw text llama-server's
    /completion gives: <think>reasoning</think>, the answer, then tool calls."""
    sent = {"reasoning_content": "", "content": ""}
    calls: dict[int, dict] = {}
    thinking = closed = False
    async with client.stream("POST", "/v1/chat/completions", json=body,
                             timeout=httpx.Timeout(None, connect=2)) as stream:
        if stream.is_error:
            await stream.aread()
            raise RuntimeError(_error_text(stream.text))
        async for line in stream.aiter_lines():
            if not line.startswith("data:"):
                continue  # keep-alives (": ping") and blank lines
            data = line[5:].strip()
            if data == "[DONE]":
                break
            chunk = json.loads(data)
            if chunk.get("error"):
                raise RuntimeError(_error_text(chunk["error"]))
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                reset = (chunk.get("bmoe") or {}).get("reset")
                for field in ("reasoning_content", "content"):
                    piece = delta.get(field)
                    if not piece:
                        continue
                    if reset:
                        piece = _new_part(piece, sent[field])
                        sent[field] = delta[field]
                    else:
                        sent[field] += piece
                    if not piece:
                        continue
                    if field == "reasoning_content" and not closed:
                        if not thinking:
                            thinking = True
                            piece = "<think>\n" + piece
                    elif thinking and not closed:
                        closed = True
                        piece = "</think>" + piece
                    yield piece
                for call in delta.get("tool_calls") or []:
                    entry = calls.setdefault(call.get("index", len(calls)), {"name": "", "arguments": ""})
                    function = call.get("function") or {}
                    entry["name"] = function.get("name") or entry["name"]
                    entry["arguments"] += function.get("arguments") or ""
                if choice.get("finish_reason"):
                    if calls:
                        text = "".join(_qwen_call(entry["name"], entry["arguments"])
                                       for _index, entry in sorted(calls.items()))
                        if thinking and not closed:
                            text = "</think>" + text
                        yield text
                    return
    raise RuntimeError("The AI model stopped partway through its answer. Please try again.")


_END_TOKEN = re.compile(r"(?:<\|[^<>|]{1,32}\|>|</s>|<eos>|<end_of_turn>)$")


def _without_end_token(chunk: dict) -> str:
    """A stream chunk's text minus the end-of-turn token that closes it."""
    if len(chunk.get("tokens") or []) == 1:
        return ""  # The usual case: the end token arrives on its own.
    return _END_TOKEN.sub("", chunk["content"])


def _error_text(error) -> str:
    """llama-server errors arrive as {"error": {"message": ...}} or plain text."""
    if isinstance(error, str):
        with suppress(ValueError):
            error = json.loads(error)
    if isinstance(error, dict):
        error = error.get("error", error)
        if isinstance(error, dict):
            error = error.get("message") or json.dumps(error)
    return str(error) or "The AI model returned an error."


manager = ModelManager()
