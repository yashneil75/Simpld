"""Local inference through a managed mainline llama.cpp server.

Simpld starts one llama-server per loaded model on a private 127.0.0.1 port with a
random API key. Each reply streams from the OpenAI chat route,
/v1/chat/completions, and _chat_stream turns its reasoning, answer and tool-call
deltas back into the raw text tool_chat.py parses (<think>...</think>, the
answer, then Qwen-XML tool calls). A model loaded with its vision projector
(mmproj) also sees the images tools return (with_images).
"""

from __future__ import annotations

import asyncio
import json
import math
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
START_ERROR = "The AI model could not start. Try restarting Simpld."
# GPU memory llama-server's --fit leaves free (MiB). It puts every layer it can on
# the GPU and moves the rest to the CPU; the context size we pass stays as it is.
FIT_TARGET_MIB = 2048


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


def _log_tail(lines: int = 6) -> str:
    try:
        text = (config.MODEL_DIR / LOG_NAME).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.strip().splitlines()[-lines:])


# A model whose GGUF carries its multi-token-prediction head drafts with it:
# llama-server verifies the drafted tokens in one pass, so decoding is faster
# and the answer is the one the model would give anyway.
MTP_ARGS = ["--spec-type", "draft-mtp", "--spec-draft-n-max", "3"]

SERVER_METRICS = {
    "prompt_tokens_total": "prefill_tokens",
    "prompt_seconds_total": "prefill_seconds",
    "tokens_predicted_total": "decode_tokens",
    "tokens_predicted_seconds_total": "decode_seconds",
    "requests_processing": "active_requests",
    "n_tokens_max": "peak_context_tokens",
    "spec_decode_num_draft_tokens_total": "draft_tokens",
    "spec_decode_num_accepted_tokens_total": "accepted_draft_tokens",
}


def _read_metrics(text: str) -> dict[str, float]:
    counters = {}
    for line in text.splitlines():
        if not line.startswith("llamacpp:"):
            continue
        fields = line.removeprefix("llamacpp:").split()
        if len(fields) < 2 or fields[0] not in SERVER_METRICS:
            continue
        try:
            value = float(fields[1])
        except ValueError:
            continue
        if math.isfinite(value) and value >= 0:
            counters[SERVER_METRICS[fields[0]]] = value
    return counters


def server_arguments(path: Path, ctx: int, port: int, key: str, spec: dict,
                     projector: Path | None = None) -> list[str]:
    """Build the command line for mainline llama.cpp's llama-server."""
    mtp_file = spec.get("mtp_file")
    draft = path.with_name(Path(mtp_file).name) if mtp_file else None
    extra = sum(file.stat().st_size for file in (projector, draft) if file is not None)
    tuned = hardware.settings(resident_bytes=spec.get("resident_bytes", 0),
                              kv_cache_bytes=spec.get("kv_cache_bytes", 0), extra_bytes=extra)
    speculative = MTP_ARGS if spec.get("mtp") else []
    if draft is not None:
        speculative = ["--model-draft", str(draft), *MTP_ARGS,
                       "--cache-type-k-draft", "q4_0", "--cache-type-v-draft", "q4_0"]
    return [
        "--model", str(path),
        "--host", "127.0.0.1", "--port", str(port), "--api-key", key,
        "--ctx-size", str(ctx), "--batch-size", str(tuned["n_batch"]),
        "--ubatch-size", str(tuned["n_ubatch"]),
        "--threads", str(tuned["n_threads"]), "--threads-batch", str(tuned["n_threads_batch"]),
        "--parallel", "1", "--flash-attn", "on", "--jinja",
        "--cache-type-k", "q4_0", "--cache-type-v", "q4_0",
        "--no-webui", "--metrics", "--load-mode", "mmap",
        # No -ngl: --fit only adjusts what isn't set, so it chooses the GPU layers.
        "--fit", "on", "--fit-target", str(FIT_TARGET_MIB),
        *(["--mmproj", str(projector)] if projector else []),
        *speculative,
        *spec.get("server_args", []),
    ]


def eco_arguments(path: Path, port: int, spec: dict) -> list[str]:
    """Build the command line for QuestWend's qw-server (Eco mode)."""
    eco = spec["eco"]
    return [
        "-m", str(path),
        "--host", "127.0.0.1", "--port", str(port),
        "--n-ctx", str(eco["ctx"]),
        "--vram-budget", str(eco["vram_budget_gb"]),
        *eco["args"],
        # The vision tower would take GPU memory from the expert cache; Eco
        # mode keeps the measured text-only budget and says images are left out.
        "--no-mmproj",
    ]


class ModelManager:
    def __init__(self):
        self.name = config.DEFAULT_MODEL
        # Eco mode runs models with an "eco" spec on QuestWend instead of llama.cpp.
        self.eco_mode = False
        self.phase = Phase.UNLOADED
        self.error: str | None = None
        self._load_task: asyncio.Task | None = None
        self._process: subprocess.Popen | None = None
        self._client: httpx.AsyncClient | None = None
        self._runtime_lock = asyncio.Lock()
        self._projector = False
        self._questwend = False
        # QuestWend has no /metrics route; its stream's final timings feed these.
        self._eco_metrics: dict[str, float] = {}
        self._eco_active = 0

    def _uses_eco(self, spec: dict | None = None) -> bool:
        spec = config.MODELS[self.name] if spec is None else spec
        return bool(self.eco_mode and spec.get("eco"))

    async def set_eco_mode(self, enabled: bool) -> dict:
        if enabled == self.eco_mode:
            return self.status()
        spec = config.MODELS[self.name]
        if self._uses_eco(spec) == bool(enabled and spec.get("eco")):
            self.eco_mode = enabled
            return self.status()
        if self.phase in {Phase.LOADING, Phase.UNLOADING} or self._runtime_lock.locked():
            raise RuntimeError("Please wait for Simpld to finish what it is doing, then try switching again.")
        self.phase = Phase.UNLOADING
        try:
            async with self._runtime_lock:
                await self._close_runtime()
                self.eco_mode = enabled
        finally:
            self.phase, self.error = Phase.UNLOADED, None
        return self.status()

    def _check_runtime(self) -> None:
        if self.phase == Phase.READY and (self._process is None or self._process.poll() is not None):
            self.phase = Phase.FAILED
            self.error = "The AI model stopped unexpectedly. Send your message again to restart it."

    def status(self) -> dict:
        self._check_runtime()
        return {
            "current": self.name,
            "phase": self.phase,
            "error": self.error,
            "running": self.phase == Phase.READY,
            "loading": self.phase == Phase.LOADING,
            "eco_mode": self.eco_mode,
            # Lets the UI say "downloading" only when the file is really missing.
            "downloaded": download.is_downloaded(self.name),
            "mock": False,
            "tiers": [
                {"name": name, "label": spec["label"], "description": spec["description"],
                 "reasoning_levels": spec.get("reasoning_levels", list(config.REASONING_LEVELS))}
                for name, spec in config.MODELS.items()
            ],
        }

    @staticmethod
    def _timing(timings: dict, key: str) -> float:
        value = timings.get(key)
        return value if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0 else 0

    def _record_eco_timings(self, timings: dict) -> None:
        prefilled = self._timing(timings, "prompt_n")
        if not prefilled:
            prefilled = max(self._timing(timings, "prompt_tokens") - self._timing(timings, "cached_tokens"), 0)
        completion = self._timing(timings, "completion_tokens")
        metrics = self._eco_metrics
        metrics["prefill_tokens"] = metrics.get("prefill_tokens", 0) + prefilled
        metrics["prefill_seconds"] = metrics.get("prefill_seconds", 0) + self._timing(timings, "prompt_ms") / 1000
        metrics["decode_tokens"] = metrics.get("decode_tokens", 0) + completion
        metrics["decode_seconds"] = metrics.get("decode_seconds", 0) + self._timing(timings, "predicted_ms") / 1000
        peak = self._timing(timings, "prompt_tokens") + completion
        metrics["peak_context_tokens"] = max(metrics.get("peak_context_tokens", 0), peak)

    async def stats(self) -> dict:
        self._check_runtime()
        client = self._client
        metrics = {}
        if self.phase == Phase.READY and client is not None and not self._questwend:
            try:
                response = await client.get("/metrics", timeout=2.5)
                response.raise_for_status()
                metrics = _read_metrics(response.text)
            except (httpx.HTTPError, RuntimeError):
                # The server may be busy, unavailable, or closing during a model switch.
                pass
        self._check_runtime()
        if self._questwend:
            if client is not None and self.phase == Phase.READY:
                metrics = {**self._eco_metrics, "active_requests": self._eco_active}
        elif client is not self._client or self.phase != Phase.READY:
            metrics = {}
        return {"model": config.MODELS[self.name]["label"], "phase": self.phase, "metrics": metrics}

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
        path = path.resolve()
        projector = download.projector_path(self.name, path)
        if projector is not None and not projector.is_file():
            projector = None
        if self._uses_eco(spec):
            self._projector, self._questwend = False, True
            self._eco_metrics, self._eco_active = {}, 0
            self._process = runtime.start_questwend(
                eco_arguments(path, port, spec), config.MODEL_DIR / LOG_NAME)
        else:
            self._projector, self._questwend = projector is not None, False
            arguments = await asyncio.to_thread(
                server_arguments, path, spec["ctx"], port, key, spec, projector)
            self._process = runtime.start(arguments, config.MODEL_DIR / LOG_NAME)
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
                await asyncio.sleep(0.25)
        detail = _log_tail()
        raise RuntimeError(START_ERROR + (f"\n\n{detail}" if detail else ""))

    async def _close_runtime(self) -> None:
        self._questwend = False
        self._eco_metrics, self._eco_active = {}, 0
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
            self.error = str(exc) or START_ERROR
            self.phase = Phase.FAILED

    async def tokens(self, messages: list[dict], reasoning_level: str = "medium", tools=None):
        if reasoning_level not in config.ALL_REASONING_LEVELS:
            raise ValueError("Unknown reasoning level.")
        self.load_in_background()
        if self.phase == Phase.LOADING:
            await asyncio.shield(self._load_task)
        history = [
            {key: value for key, value in message.items()
             if key in {"role", "content", "tool_calls", "tool_call_id", "name", "images"}}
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
            # "off" is not sent as reasoning_effort="off": Qwen4's llama-server
            # template rejects it in chat_template_kwargs.
            if levels and thinking:
                template_options = {"enable_thinking": True, "preserve_thinking": True,
                                    "reasoning_effort": reasoning_level}
            else:
                template_options = {"enable_thinking": thinking, "preserve_thinking": True}
            sampling = spec.get("sampling", {}) if thinking else spec.get("sampling_off", spec.get("sampling", {}))
            messages = with_images(history, self._projector)
            if self._questwend:
                # QuestWend takes OpenAI's top-level reasoning_effort or
                # enable_thinking instead of llama.cpp's chat_template_kwargs.
                body = {"messages": messages, "stream": True,
                        **({"tools": tools} if tools else {}), **sampling}
                if thinking:
                    body["reasoning_effort"] = reasoning_level
                else:
                    body["enable_thinking"] = False
                self._eco_active += 1
                try:
                    async for text in _chat_stream(self._client, body, self._record_eco_timings):
                        yield text
                finally:
                    self._eco_active -= 1
                return
            # The chat route renders the model's own template, keeps the
            # conversation's KV cache and prefills only what is new, and takes images.
            body = {"messages": messages,
                    "chat_template_kwargs": template_options, "stream": True,
                    **({"tools": tools} if tools else {}), **sampling}
            async for text in _chat_stream(self._client, body):
                yield text

    @property
    def sees_images(self) -> bool:
        """True unless the model is known to lack a vision projector.

        Before a load this goes by the catalogue; after one, by whether the
        projector file was there to load.
        """
        if self.phase == Phase.READY:
            return self._projector
        return bool(config.MODELS[self.name].get("mmproj"))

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


def _qwen_call(name: str, arguments: str) -> str:
    """A finished tool call, written as Qwen's XML so tool_chat can parse it."""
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


IMAGE_NOTE = ("(Automatic note from Simpld, not from the person: the image{s} the {tool} tool "
              "returned, shown here because images can only be sent in a user turn.)")
NO_VISION_NOTE = "[image not shown: this AI model cannot see images]"


def with_images(history: list[dict], sees_images: bool) -> list[dict]:
    """The history as llama-server takes it, with images in user turns.

    A message's "images" are data: URLs. An image does not go in a tool message,
    so the images a run of tool results carries follow it in one user message,
    labelled as coming from the tools. A model without its projector gets a short
    note in place of each image.
    """
    result: list[dict] = []
    pending: list[tuple[str, list[str]]] = []

    def flush():
        if not pending:
            return
        parts = []
        for tool, images in pending:
            parts.append({"type": "text", "text": IMAGE_NOTE.format(s="s" if len(images) > 1 else "", tool=tool)})
            parts.extend({"type": "image_url", "image_url": {"url": url}} for url in images)
        result.append({"role": "user", "content": parts})
        pending.clear()

    for message in history:
        images = [url for url in message.get("images") or []
                  if isinstance(url, str) and url.startswith("data:image/")]
        message = {key: value for key, value in message.items() if key != "images"}
        if message["role"] != "tool":
            flush()
        if images and not sees_images:
            message["content"] += "".join("\n" + NO_VISION_NOTE for _ in images)
        elif images and message["role"] == "tool":
            pending.append((message.get("name") or "a", images))
        elif images:
            message["content"] = [{"type": "text", "text": message["content"]},
                                  *({"type": "image_url", "image_url": {"url": url}} for url in images)]
        result.append(message)
    flush()
    return result


async def _chat_stream(client: httpx.AsyncClient, body: dict, on_timings=None):
    """Stream /v1/chat/completions as raw model text: <think>reasoning</think>,
    the answer, then tool calls as Qwen XML, as tool_chat parses it.

    A server that reports llama.cpp-style timings in its final chunk (QuestWend)
    passes them to on_timings.
    """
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
            if on_timings is not None and isinstance(chunk.get("timings"), dict):
                on_timings(chunk["timings"])
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                for field in ("reasoning_content", "content"):
                    piece = delta.get(field)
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
