"""Managed model-server lifecycle, request shape, streaming, images and cancellation."""

import asyncio
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from backend import config, model, tool_chat
from backend.model import ModelManager, Phase
from backend.tests.extra_models import EXTRA_MODELS

LLAMA = "Ornith-1.5-9B"  # a retired llama-server model, patched in for these tests
BMOE_MODELS = {config.DEFAULT_MODEL, "Qwen4-35B-A3B-IQ3_XXS"}


class FakeProcess:
    """Stands in for the llama-server Popen."""

    def __init__(self):
        self.returncode = None
        self.pid = 1234
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 0

    def kill(self):
        self.terminate()

    def wait(self, timeout=None):
        return self.returncode


def chat_sse(*deltas, finish="stop", reset_at=()):
    """A /v1/chat/completions stream: one delta per chunk, then [DONE]."""
    chunks = [{"choices": [{"index": 0, "delta": delta}], **({"bmoe": {"reset": True}} if i in reset_at else {})}
              for i, delta in enumerate(deltas)]
    chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]})
    return (": ping\n\n" + "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
            + "data: [DONE]\n\n").encode()


class ModelTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.runtime = ModelManager()
        # The default model runs on bmoe-server and is text-only; most tests here cover the
        # llama-server path, so they start on a retired llama model (test-only extras).
        self.runtime.name = LLAMA
        self.processes = []
        self.started = []
        self.requests = []
        self.healthy_after = 0
        self.chat = chat_sse({"reasoning_content": "reason"}, {"content": "reply"}, finish="stop")

        self.engines = []

        def start(arguments, log_path, engine="llama"):
            self.started.append(arguments)
            self.engines.append(engine)
            process = FakeProcess()
            self.processes.append(process)
            return process

        def handler(request):
            self.requests.append(request)
            if request.url.path == "/health":
                if self.healthy_after > 0:
                    self.healthy_after -= 1
                    if getattr(self, "no_model", False):
                        return httpx.Response(503, json={"error": "no model", "code": "no_model"})
                    return httpx.Response(503, json={"error": {"message": "Loading model"}})
                return httpx.Response(200, json={"status": "ok"})
            if request.url.path == "/v1/chat/completions":
                if isinstance(self.chat, httpx.Response):
                    return self.chat
                return httpx.Response(200, content=self.chat, headers={"Content-Type": "text/event-stream"})
            return httpx.Response(404)

        real_client = httpx.AsyncClient
        patches = [
            patch.object(config, "MODEL_DIR", Path(directory.name)),
            # Models Simpld no longer ships still exercise the bmoe engine and effort levels.
            patch.dict(config.MODELS, EXTRA_MODELS),
            patch("backend.model.runtime.start", side_effect=start),
            patch("backend.model.httpx.AsyncClient",
                  side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs)),
            patch("backend.model.hardware.settings", return_value={
                "n_ctx": 4096, "n_batch": 2048, "n_ubatch": 512, "n_threads": 4, "n_threads_batch": 4}),
            patch("backend.model.download.download_for_runtime", new=AsyncMock(return_value=Path("model.gguf"))),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addAsyncCleanup(self.runtime.close)

    async def load(self):
        self.runtime.load_in_background()
        await self.runtime._load_task
        self.assertEqual(self.runtime.phase, Phase.READY, self.runtime.error)

    def sent(self, path):
        return [json.loads(request.content) for request in self.requests if request.url.path == path]

    async def reply(self, messages, **kwargs):
        return [token async for token in self.runtime.tokens(messages, **kwargs)]

    async def test_starts_private_server_with_tuned_settings(self):
        self.healthy_after = 3
        await self.load()
        arguments = self.started[0]
        flags = dict(zip(arguments[::2], arguments[1::2]))
        self.assertEqual(flags["--model"], str(Path("model.gguf").resolve()))
        self.assertEqual(flags["--host"], "127.0.0.1")
        self.assertEqual(flags["--ctx-size"], "4096")
        self.assertEqual(flags["--fit"], "on")
        self.assertEqual((flags["--cache-type-k"], flags["--cache-type-v"]), ("q4_0", "q4_0"))
        key = flags["--api-key"]
        self.assertGreater(len(key), 20)
        self.assertTrue(all(request.headers["Authorization"] == f"Bearer {key}" for request in self.requests))
        self.assertIn("--offline", arguments)

    def test_models_with_an_mtp_head_draft_with_it(self):
        args = lambda name: model.server_arguments(Path("m.gguf"), 4096, 1, "k", config.MODELS[name])
        with patch("backend.model.hardware.settings", return_value={
                "n_ctx": 4096, "n_batch": 2048, "n_ubatch": 512, "n_threads": 4, "n_threads_batch": 4}):
            for name in ("Ornith-1.5-9B", "Kintsugi-27b"):
                with self.subTest(name=name):
                    arguments = args(name)
                    after = lambda flag: arguments[arguments.index(flag) + 1]
                    self.assertEqual(after("--spec-type"), "draft-mtp")
                    self.assertEqual(after("--spec-draft-n-max"), "3")
            # Qwen 3.5 4B (retired, test-only) has no MTP head.
            self.assertNotIn("--spec-type", args("Qwen3.5-4B"))

    async def test_failed_start_reports_log_and_can_retry(self):
        def exits(arguments, log_path, engine="llama"):
            log_path.write_text("loading model\nerror: unknown model architecture: 'newarch'\n")
            process = FakeProcess()
            process.returncode = 1
            return process

        with patch("backend.model.runtime.start", side_effect=exits):
            self.runtime.load_in_background()
            await self.runtime._load_task
        status = self.runtime.status()
        self.assertEqual(status["phase"], Phase.FAILED)
        self.assertIn("unknown model architecture", status["error"])
        await self.load()
        self.assertIsNone(self.runtime.status()["error"])

    async def test_load_is_started_once_while_loading(self):
        self.assertEqual(self.runtime.load_in_background()["phase"], Phase.LOADING)
        task = self.runtime._load_task
        self.runtime.load_in_background()
        self.assertIs(self.runtime._load_task, task)
        await task
        self.assertEqual(len(self.started), 1)

    async def test_switch_stops_previous_server_then_loads_new_model(self):
        await self.load()
        status = await self.runtime.select("Kintsugi-27b")
        self.assertTrue(self.processes[0].terminated)
        self.assertEqual((status["current"], status["phase"]), ("Kintsugi-27b", Phase.UNLOADED))
        await self.load()
        self.assertEqual(len(self.started), 2)

    async def test_switch_rejects_unknown_models_and_busy_runtime(self):
        with self.assertRaises(ValueError):
            await self.runtime.select("unknown")
        self.runtime.phase = Phase.LOADING
        with self.assertRaises(RuntimeError):
            await self.runtime.select("Kintsugi-27b")
        self.assertEqual(self.runtime.name, LLAMA)

    async def test_crashed_server_is_reported_and_restarted(self):
        await self.load()
        self.processes[0].returncode = -1
        self.assertEqual(self.runtime.status()["phase"], Phase.FAILED)
        self.assertEqual(await self.reply([{"role": "user", "content": "hi"}]), ["<think>\nreason", "</think>reply"])
        self.assertEqual(len(self.started), 2)

    async def test_request_carries_history_template_options_and_sampling(self):
        self.runtime.name = "Kintsugi-27b"  # The model with selectable effort levels.
        tools = [{"type": "function", "function": {"name": "read_file"}}]
        history = [
            {"role": "system", "content": "system", "extra": "ignored"},
            {"role": "user", "content": "prompt"},
            {"role": "assistant", "content": "<think>\nplanning</think>Checking.",
             "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": {"path": "a.txt"}}}]},
            {"role": "tool", "tool_call_id": "c1", "name": "read_file", "content": '{"text": "x"}'},
            {"role": "tool", "content": "no id, dropped"},
            {"role": "user", "content": None},
        ]
        original = copy.deepcopy(history)
        reply = await self.reply(history, reasoning_level="xhigh", tools=tools)
        self.assertEqual("".join(reply), "<think>\nreason</think>reply")
        self.assertEqual(history, original)
        body = self.sent("/v1/chat/completions")[0]
        self.assertEqual(body["chat_template_kwargs"],
                         {"enable_thinking": True, "preserve_thinking": True, "reasoning_effort": "xhigh"})
        self.assertEqual(body["tools"], tools)
        self.assertEqual(body["messages"], [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "prompt"},
            {"role": "assistant", "content": "Checking.", "reasoning_content": "planning",
             "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a.txt"}'}}]},
            {"role": "tool", "tool_call_id": "c1", "name": "read_file", "content": '{"text": "x"}'},
        ])
        self.assertTrue(body["stream"])
        self.assertNotIn("max_tokens", body)  # no output token limit
        self.assertEqual(body["temperature"], config.MODELS["Kintsugi-27b"]["sampling"]["temperature"])
        # Only the chat route: it keeps the KV cache and takes images.
        self.assertEqual(self.sent("/apply-template") + self.sent("/completion"), [])

    async def test_model_without_effort_levels_gets_no_effort_option(self):
        await self.runtime.select("Ornith-1.5-9B")
        await self.reply([{"role": "user", "content": "hello"}])
        self.assertNotIn("reasoning_effort", self.sent("/v1/chat/completions")[0]["chat_template_kwargs"])
        self.assertEqual(self.sent("/v1/chat/completions")[0]["temperature"], 0.6)

    async def test_qwen4_native_effort_levels(self):
        self.runtime.name = "Qwen4-35B-A3B-IQ3_XXS"
        tier = next(item for item in self.runtime.status()["tiers"] if item["name"] == self.runtime.name)
        self.assertEqual(tier["reasoning_levels"], ["off", "low", "high", "xhigh"])
        for level in ("low", "high", "xhigh"):
            self.requests.clear()
            await self.reply([{"role": "user", "content": "hi"}], reasoning_level=level)
            self.assertEqual(self.sent("/v1/chat/completions")[0]["chat_template_kwargs"],
                             {"enable_thinking": True, "preserve_thinking": True, "reasoning_effort": level})
            self.assertEqual(self.sent("/v1/chat/completions")[0]["temperature"], 1.0)
        # A level Qwen4 lacks falls back to its default, high.
        self.requests.clear()
        await self.reply([], reasoning_level="medium")
        self.assertEqual(self.sent("/v1/chat/completions")[0]["chat_template_kwargs"]["reasoning_effort"], "high")

    async def test_off_disables_thinking_and_uses_non_thinking_sampling(self):
        self.runtime.name = "Qwen4-35B-A3B-IQ3_XXS"
        self.chat = chat_sse({"content": "reply"})  # no reasoning with thinking off
        reply = await self.reply([{"role": "user", "content": "hi"}], reasoning_level="off")
        self.assertFalse(reply[0].startswith("<think>"))
        # Never reasoning_effort="off": Qwen4's template rejects it in chat_template_kwargs.
        self.assertEqual(self.sent("/v1/chat/completions")[0]["chat_template_kwargs"],
                         {"enable_thinking": False, "preserve_thinking": True})
        completion = self.sent("/v1/chat/completions")[0]
        self.assertEqual((completion["temperature"], completion["top_p"], completion["presence_penalty"]), (0.7, 0.8, 1.5))

    async def test_other_models_map_unsupported_levels_to_medium(self):
        self.runtime.name = "Kintsugi-27b"
        await self.reply([], reasoning_level="high")
        self.assertEqual(self.sent("/v1/chat/completions")[0]["chat_template_kwargs"]["reasoning_effort"], "medium")
        with self.assertRaises(ValueError):
            await self.reply([], reasoning_level="max")

    async def test_qwen4_streams_experts_on_bmoe_server(self):
        self.runtime.name = "Qwen4-35B-A3B-IQ3_XXS"
        await self.load()
        self.assertEqual(self.engines, ["bmoe"])
        arguments = self.started[0]
        flags = dict(zip(arguments, arguments[1:]))
        self.assertEqual(flags["-m"], str(Path("model.gguf").resolve()))
        self.assertEqual(flags["--host"], "127.0.0.1")
        self.assertEqual(flags["-c"], str(config.MODELS["Qwen4-35B-A3B-IQ3_XXS"]["ctx"]))
        self.assertEqual(flags["-n"], "0")  # no output limit
        # The plan sizes the expert cache itself, with no ceiling; it decides MTP drafting too.
        self.assertNotIn("--cache-ceil-mb", arguments)
        self.assertNotIn("--mtp", arguments)
        # The plan decides streaming: --moe-stream by hand clashes with it.
        self.assertIn("--auto", arguments)
        self.assertNotIn("--moe-stream", arguments)
        # llama-server's own flags are not passed to bmoe-server.
        self.assertNotIn("--fit", arguments)
        self.assertNotIn("--api-key", arguments)
        # The key goes through a file, never the process list.
        key = Path(flags["--api-key-file"]).read_text()
        self.assertGreater(len(key), 20)
        self.assertNotIn(key, arguments)
        self.assertTrue(all(request.headers["Authorization"] == f"Bearer {key}" for request in self.requests))
        self.assertEqual(flags["--data-dir"], str(config.MODEL_DIR / "bmoe"))
        self.assertIn("--parent-pid", arguments)
        # Chat goes through bmoe's chat route, which keeps the conversation's KV
        # cache, never /completion, which starts from an empty context.
        reply = await self.reply([{"role": "user", "content": "hi"},
                                  {"role": "assistant", "content": "<think>\nr</think>ok"},
                                  {"role": "user", "content": "more"}], reasoning_level="low")
        self.assertEqual("".join(reply), "<think>\nreason</think>reply")
        self.assertEqual(self.sent("/apply-template") + self.sent("/completion"), [])
        body = self.sent("/v1/chat/completions")[0]
        self.assertTrue(body["stream"])
        self.assertEqual(body["temperature"], 1.0)
        self.assertNotIn("max_tokens", body)  # no output limit beyond the context
        # Earlier reasoning goes back as reasoning_content, as llama-server is sent it.
        self.assertEqual(body["messages"][1], {"role": "assistant", "content": "ok", "reasoning_content": "r"})

    async def test_bmoe_chat_rebuilds_raw_text(self):
        self.runtime.name = "Qwen4-35B-A3B-IQ3_XXS"
        await self.load()
        # Tool calls stream as OpenAI deltas and come back as Qwen XML that tool_chat parses.
        self.chat = chat_sse(
            {"reasoning_content": "look it up"},
            {"tool_calls": [{"index": 0, "id": "a", "type": "function",
                             "function": {"name": "search_web", "arguments": '{"query": "pa'}}]},
            {"tool_calls": [{"index": 0, "function": {"arguments": 'ris"}'}}]},
            {"tool_calls": [{"index": 1, "id": "b", "type": "function",
                             "function": {"name": "write_file",
                                          "arguments": json.dumps({"path": "a", "content": " x\n"})}}]},
            finish="tool_calls")
        text = "".join(await self.reply([{"role": "user", "content": "weather"}], tools=[{"type": "function"}]))
        self.assertTrue(text.startswith("<think>\nlook it up</think><tool_call>"))
        calls = tool_chat.parse_calls(text)
        self.assertEqual([(call["function"]["name"], call["arguments"]) for call in calls],
                         [("search_web", {"query": "paris"}), ("write_file", {"path": "a", "content": " x\n"})])
        # A reset chunk resends a field whole: only what is new is passed on.
        self.chat = chat_sse({"content": "Hel"}, {"content": "Hello"}, {"content": " there"}, reset_at=(1,))
        self.assertEqual("".join(await self.reply([], reasoning_level="off")), "Hello there")
        # An error inside the stream, and a stream cut short, are reported.
        self.chat = b'data: {"error": {"message": "context full", "code": "context_full"}}\n\n'
        with self.assertRaisesRegex(RuntimeError, "context full"):
            await self.reply([])
        self.chat = b'data: {"choices": [{"index": 0, "delta": {"content": "a"}}]}\n\n'
        with self.assertRaisesRegex(RuntimeError, "partway"):
            await self.reply([])

    async def test_bmoe_without_a_model_fails_at_once(self):
        self.runtime.name = "Qwen4-35B-A3B-IQ3_XXS"
        (config.MODEL_DIR / model.BMOE_LOG_NAME).write_text("warning: not loading the model at start: clash\n")
        self.healthy_after = 10**6
        self.no_model = True
        self.runtime.load_in_background()
        await asyncio.wait_for(self.runtime._load_task, 5)
        self.assertEqual(self.runtime.phase, Phase.FAILED)
        self.assertIn("not loading the model", self.runtime.error)

    def test_other_models_stay_on_llama_server(self):
        self.assertTrue(all(spec.get("engine", "llama") == "llama"
                            for name, spec in config.MODELS.items() if name not in BMOE_MODELS))

    async def test_simpld_small_runs_on_bmoe_server_without_a_projector(self):
        self.runtime.name = config.DEFAULT_MODEL
        await self.load()
        self.assertEqual(self.engines, ["bmoe"])
        self.assertIn("--auto", self.started[0])
        self.assertNotIn("--cache-ceil-mb", self.started[0])
        self.assertNotIn("--mmproj", self.started[0])
        self.assertFalse(self.runtime.sees_images)
        await self.reply([{"role": "user", "content": "hello"}])
        body = self.sent("/v1/chat/completions")[0]
        self.assertEqual((body["temperature"], body["top_p"]), (1.0, 0.95))
        self.assertEqual(body["repeat_penalty"], 1.05)
        self.assertNotIn("reasoning_effort", body["chat_template_kwargs"])

    async def test_llama_server_gets_its_projector_and_no_special_tokens(self):
        await self.load()
        # No projector file beside the weights: text only, and the model says so.
        self.assertNotIn("--mmproj", self.started[0])
        self.assertNotIn("--special", self.started[0])
        self.assertFalse(self.runtime.sees_images)
        await self.runtime.close()
        folder = config.MODEL_DIR / LLAMA
        folder.mkdir()
        weights = folder / "Ornith-1.5-9B-Q5_K_M.gguf"
        weights.write_bytes(b"GGUF")
        (folder / "mmproj-Ornith-1.5-9B-BF16.gguf").write_bytes(b"GGUF")
        with patch("backend.model.download.download_for_runtime", new=AsyncMock(return_value=weights)):
            await self.load()
        arguments = self.started[-1]
        self.assertEqual(arguments[arguments.index("--mmproj") + 1], str((folder / "mmproj-Ornith-1.5-9B-BF16.gguf").resolve()))
        self.assertTrue(self.runtime.sees_images)

    async def test_bmoe_server_gets_its_projector(self):
        name = "Qwen4-35B-A3B-IQ3_XXS"
        self.runtime.name = name
        folder = config.MODEL_DIR / name
        folder.mkdir()
        first = folder / "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf"
        first.write_bytes(b"GGUF")
        (folder / "mmproj-Qwen4-35B-A3B-BF16.gguf").write_bytes(b"GGUF")
        with patch("backend.model.download.download_for_runtime", new=AsyncMock(return_value=first)):
            await self.load()
        arguments = self.started[0]
        self.assertTrue(arguments[arguments.index("--mmproj") + 1].endswith("mmproj-Qwen4-35B-A3B-BF16.gguf"))

    async def test_images_from_tools_follow_the_tool_turns_in_a_user_message(self):
        await self.load()
        self.runtime._projector = True
        url = "data:image/png;base64,AAAA"
        calls = [{"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}},
                 {"id": "c2", "type": "function", "function": {"name": "web_fetch", "arguments": "{}"}}]
        history = [
            {"role": "user", "content": "look"},
            {"role": "assistant", "content": "", "tool_calls": calls},
            {"role": "tool", "tool_call_id": "c1", "name": "read_file", "content": "{}", "images": [url]},
            {"role": "tool", "tool_call_id": "c2", "name": "web_fetch", "content": "{}"},
        ]
        await self.reply(history)
        sent = self.sent("/v1/chat/completions")[0]["messages"]
        # Both tool turns stay together, then one user turn carries the picture.
        self.assertEqual([message["role"] for message in sent], ["user", "assistant", "tool", "tool", "user"])
        self.assertEqual(sent[2]["content"], "{}")
        self.assertNotIn("images", sent[2])
        note, picture = sent[4]["content"]
        self.assertIn("not from the person", note["text"])
        self.assertIn("read_file", note["text"])
        self.assertEqual(picture, {"type": "image_url", "image_url": {"url": url}})
        # A model without its projector is told an image was left out instead.
        self.requests.clear()
        self.runtime._projector = False
        await self.reply(history)
        sent = self.sent("/v1/chat/completions")[0]["messages"]
        self.assertEqual(len(sent), 4)
        self.assertIn(model.NO_VISION_NOTE, sent[2]["content"])
        # Anything but a data: image URL is never passed on.
        self.assertEqual(model.with_images([{"role": "user", "content": "x", "images": ["file:///etc/passwd"]}], True),
                         [{"role": "user", "content": "x"}])

    async def test_model_without_reasoning_streams_content_unchanged(self):
        self.chat = chat_sse({"content": "just"}, {"content": " text"})
        self.assertEqual(await self.reply([], reasoning_level="off"), ["just", " text"])

    async def test_server_errors_reach_the_user(self):
        self.chat = httpx.Response(400, json={"error": {"message": "the request exceeds the available context size"}})
        with self.assertRaisesRegex(RuntimeError, "exceeds the available context"):
            await self.reply([])
        self.chat = b'data: {"choices": [{"index": 0, "delta": {"content": "partial"}}]}\n\ndata: {"error": {"message": "out of memory"}}\n\n'
        with self.assertRaisesRegex(RuntimeError, "out of memory"):
            await self.reply([])
        self.chat = b'data: {"choices": [{"index": 0, "delta": {"content": "partial"}}]}\n\n'
        with self.assertRaisesRegex(RuntimeError, "stopped partway"):
            await self.reply([])
        # The runtime stays usable after each failure.
        self.chat = chat_sse({"content": "ok"})
        self.assertEqual(await self.reply([]), ["ok"])

    async def test_closing_a_stream_early_frees_the_runtime(self):
        for _ in range(2):
            stream = self.runtime.tokens([{"role": "user", "content": "prompt"}])
            self.assertEqual(await anext(stream), "<think>\nreason")
            await stream.aclose()
            self.assertFalse(self.runtime._runtime_lock.locked())

    async def test_close_waits_for_load_and_stops_server(self):
        self.healthy_after = 1000
        self.runtime.load_in_background()
        await asyncio.sleep(0.05)
        await self.runtime.close()
        self.assertTrue(self.processes[0].terminated)
        self.assertEqual(self.runtime.phase, Phase.UNLOADED)
        self.assertIsNone(self.runtime._process)

    async def test_delete_stops_server_before_removing_weights(self):
        await self.load()

        def delete(_name):
            self.assertTrue(self.processes[0].terminated)
            return True

        with patch("backend.model.download.delete", side_effect=delete):
            self.assertTrue(await self.runtime.delete_weights(self.runtime.name))
        self.assertEqual(self.runtime.phase, Phase.UNLOADED)

    async def test_error_text_handles_server_shapes(self):
        self.assertEqual(model._error_text('{"error": {"message": "bad"}}'), "bad")
        self.assertEqual(model._error_text({"message": "worse"}), "worse")
        self.assertEqual(model._error_text("plain"), "plain")


if __name__ == "__main__":
    unittest.main()
