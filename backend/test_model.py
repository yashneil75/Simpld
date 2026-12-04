"""Managed llama-server lifecycle, request shape, streaming, and cancellation."""

import asyncio
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from backend import config, model
from backend.model import ModelManager, Phase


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


def sse(*chunks):
    return "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks).encode()


class ModelTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.runtime = ModelManager()
        self.processes = []
        self.started = []
        self.requests = []
        self.healthy_after = 0
        self.prompt = "<prompt>"
        self.completion = sse({"content": "reason</think>", "stop": False},
                              {"content": "reply", "stop": False}, {"content": "", "stop": True})

        def start(arguments, log_path):
            self.started.append(arguments)
            process = FakeProcess()
            self.processes.append(process)
            return process

        def handler(request):
            self.requests.append(request)
            if request.url.path == "/health":
                if self.healthy_after > 0:
                    self.healthy_after -= 1
                    return httpx.Response(503, json={"error": {"message": "Loading model"}})
                return httpx.Response(200, json={"status": "ok"})
            if request.url.path == "/apply-template":
                return httpx.Response(200, json={"prompt": self.prompt})
            if request.url.path == "/completion":
                if isinstance(self.completion, httpx.Response):
                    return self.completion
                return httpx.Response(200, content=self.completion,
                                      headers={"Content-Type": "text/event-stream"})
            return httpx.Response(404)

        real_client = httpx.AsyncClient
        patches = [
            patch.object(config, "MODEL_DIR", Path(directory.name)),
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

    async def test_failed_start_reports_log_and_can_retry(self):
        def exits(arguments, log_path):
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
        status = await self.runtime.select("Ornith-1.5-9B")
        self.assertTrue(self.processes[0].terminated)
        self.assertEqual((status["current"], status["phase"]), ("Ornith-1.5-9B", Phase.UNLOADED))
        await self.load()
        self.assertEqual(len(self.started), 2)

    async def test_switch_rejects_unknown_models_and_busy_runtime(self):
        with self.assertRaises(ValueError):
            await self.runtime.select("unknown")
        self.runtime.phase = Phase.LOADING
        with self.assertRaises(RuntimeError):
            await self.runtime.select("Ornith-1.5-9B")
        self.assertEqual(self.runtime.name, config.DEFAULT_MODEL)

    async def test_crashed_server_is_reported_and_restarted(self):
        await self.load()
        self.processes[0].returncode = -1
        self.assertEqual(self.runtime.status()["phase"], Phase.FAILED)
        self.assertEqual(await self.reply([{"role": "user", "content": "hi"}]), ["<think>\nreason</think>", "reply"])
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
        self.assertEqual(reply, ["<think>\nreason</think>", "reply"])
        self.assertEqual(history, original)
        template = self.sent("/apply-template")[0]
        self.assertEqual(template["chat_template_kwargs"],
                         {"enable_thinking": True, "preserve_thinking": True, "reasoning_effort": "xhigh"})
        self.assertEqual(template["tools"], tools)
        self.assertEqual(template["messages"], [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "prompt"},
            {"role": "assistant", "content": "Checking.", "reasoning_content": "planning",
             "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a.txt"}'}}]},
            {"role": "tool", "tool_call_id": "c1", "name": "read_file", "content": '{"text": "x"}'},
        ])
        completion = self.sent("/completion")[0]
        self.assertEqual(completion["prompt"], "<prompt>")
        self.assertTrue(completion["stream"] and completion["cache_prompt"])
        self.assertEqual(completion["n_predict"], -1)  # no output token limit
        self.assertEqual(completion["temperature"], config.MODELS["Kintsugi-27b"]["sampling"]["temperature"])

    async def test_model_without_effort_levels_gets_no_effort_option(self):
        await self.runtime.select("Ornith-1.5-9B")
        await self.reply([{"role": "user", "content": "hello"}])
        self.assertNotIn("reasoning_effort", self.sent("/apply-template")[0]["chat_template_kwargs"])
        self.assertEqual(self.sent("/completion")[0]["temperature"], 0.6)

    async def test_qwen4_native_effort_levels(self):
        self.runtime.name = "Qwen4-35B-A3B-Q4"
        self.assertEqual(self.runtime.status()["tiers"][-2]["reasoning_levels"], ["off", "low", "high", "xhigh"])
        for level in ("low", "high", "xhigh"):
            self.requests.clear()
            await self.reply([{"role": "user", "content": "hi"}], reasoning_level=level)
            self.assertEqual(self.sent("/apply-template")[0]["chat_template_kwargs"],
                             {"enable_thinking": True, "preserve_thinking": True, "reasoning_effort": level})
            self.assertEqual(self.sent("/completion")[0]["temperature"], 1.0)
        # A level Qwen4 lacks falls back to its default, high.
        self.requests.clear()
        await self.reply([], reasoning_level="medium")
        self.assertEqual(self.sent("/apply-template")[0]["chat_template_kwargs"]["reasoning_effort"], "high")

    async def test_off_disables_thinking_and_uses_non_thinking_sampling(self):
        self.runtime.name = "Qwen4-35B-A3B-Q2"
        reply = await self.reply([{"role": "user", "content": "hi"}], reasoning_level="off")
        self.assertFalse(reply[0].startswith("<think>"))
        # Never reasoning_effort="off": Qwen4's template rejects it in chat_template_kwargs.
        self.assertEqual(self.sent("/apply-template")[0]["chat_template_kwargs"],
                         {"enable_thinking": False, "preserve_thinking": True})
        completion = self.sent("/completion")[0]
        self.assertEqual((completion["temperature"], completion["top_p"], completion["presence_penalty"]), (0.7, 0.8, 1.5))

    async def test_other_models_map_unsupported_levels_to_medium(self):
        self.runtime.name = "Kintsugi-27b"
        await self.reply([], reasoning_level="high")
        self.assertEqual(self.sent("/apply-template")[0]["chat_template_kwargs"]["reasoning_effort"], "medium")
        with self.assertRaises(ValueError):
            await self.reply([], reasoning_level="max")

    def test_engram_stays_on_disk_and_out_of_gpu_budget(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        first = Path(directory.name) / "Qwen4-35B-A3B-UD-Q2_K_XL-00001-of-00002.gguf"
        first.write_bytes(b"x" * 5)
        (first.with_name("Qwen4-35B-A3B-UD-Q2_K_XL-00002-of-00002.gguf")).write_bytes(b"x" * 50)
        spec = config.MODELS["Qwen4-35B-A3B-Q2"]
        arguments = model.server_arguments(first, spec["ctx"], 1234, "key", spec)
        flags = {flag: arguments[index + 1] for index, flag in enumerate(arguments[:-1])
                 if flag in {"--override-tensor", "--load-mode", "--lazy-mode"}}
        self.assertEqual(flags["--override-tensor"], "per_layer_token_embd=CPU")
        self.assertEqual((flags["--load-mode"], flags["--lazy-mode"]), ("mmap", "on"))
        self.assertEqual(model.hardware.settings.call_args.args, (first, spec["ctx"], True))
        # Other models size every shard as before.
        plain = model.server_arguments(first, 4096, 1234, "key", config.MODELS["Kintsugi-27b"])
        self.assertNotIn("--override-tensor", plain)
        self.assertEqual(model.hardware.settings.call_args.args, (first, 4096, False))

    async def test_special_tags_stay_and_end_of_turn_token_is_dropped(self):
        self.assertIn("--special", (await self.load()) or self.started[0])
        self.completion = sse(
            {"content": "</think>", "tokens": [5], "stop": False},
            {"content": '<function name="read_file">', "tokens": [9], "stop": False},
            {"content": "<|im_end|>", "tokens": [2], "stop": False},
            {"content": "", "tokens": [], "stop": True, "stop_type": "eos"})
        self.assertEqual("".join(await self.reply([])), '<think>\n</think><function name="read_file">')
        # Several tokens in one chunk, the last being the end token.
        self.completion = sse({"content": "ok<|im_end|>", "tokens": [7, 2], "stop": False},
                              {"content": "", "stop": True, "stop_type": "eos"})
        self.assertEqual(await self.reply([]), ["<think>\nok"])
        # Hitting the length limit keeps every token.
        self.completion = sse({"content": "a", "tokens": [7], "stop": False},
                              {"content": "", "stop": True, "stop_type": "limit"})
        self.assertEqual(await self.reply([]), ["<think>\na"])

    async def test_model_without_reasoning_streams_content_unchanged(self):
        with patch.dict(config.MODELS[self.runtime.name], reasoning=False):
            self.assertEqual(await self.reply([]), ["reason</think>", "reply"])

    async def test_server_errors_reach_the_user(self):
        self.completion = httpx.Response(400, json={"error": {"message": "the request exceeds the available context size"}})
        with self.assertRaisesRegex(RuntimeError, "exceeds the available context"):
            await self.reply([])
        self.completion = sse({"content": "partial", "stop": False}, {"error": {"message": "out of memory"}})
        with self.assertRaisesRegex(RuntimeError, "out of memory"):
            await self.reply([])
        self.completion = sse({"content": "partial", "stop": False})
        with self.assertRaisesRegex(RuntimeError, "stopped partway"):
            await self.reply([])
        # The runtime stays usable after each failure.
        self.completion = sse({"content": "ok", "stop": True})
        self.assertEqual(await self.reply([]), ["<think>\nok"])

    async def test_closing_a_stream_early_frees_the_runtime(self):
        for _ in range(2):
            stream = self.runtime.tokens([{"role": "user", "content": "prompt"}])
            self.assertEqual(await anext(stream), "<think>\nreason</think>")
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
