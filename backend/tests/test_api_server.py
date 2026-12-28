"""The public API: keys, limits, what is let through to the engine, and what comes back."""

import asyncio
import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi import FastAPI

from backend import api_server, config, mcp_auth, tailscale, tunnel
from backend.api_server import Api, ApiError, ApiServer, Gate, build_request
from backend.model import ModelManager, server_arguments
from backend.store import Store

SMALL = "Spark-X2.6-4B-uncensored-i1-Q4_K_M"
HELLO = [{"role": "user", "content": "hi"}]
TIMINGS = {"prompt_n": 5, "cache_n": 2, "predicted_n": 3, "prompt_ms": 1, "predicted_ms": 1}


def sse(*chunks):
    return "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"


class ApiCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patcher = patch.object(config, "MODEL_DIR", Path(directory.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.store = Store(Path(directory.name) / "test.db")
        self.manager = ModelManager()
        self.manager.name = SMALL
        self.sent = []
        self.hold = None       # an Event the engine waits for before it answers
        self.prompt = 100
        self.can_count = True
        self.running = self.most = 0

        async def engine(request):
            body = json.loads(request.content)
            self.sent.append((request.url.path, body))
            if request.url.path.endswith("/input_tokens"):
                return httpx.Response(200, json={"input_tokens": self.prompt}) if self.can_count else httpx.Response(404)
            self.running += 1
            self.most = max(self.most, self.running)
            try:
                if self.hold:
                    await self.hold.wait()
            finally:
                self.running -= 1
            if body.get("stream"):
                return httpx.Response(200, text=sse(
                    {"model": "C:\\Users\\sam\\m.gguf", "choices": [{"delta": {"content": "hey"}}], "timings": TIMINGS},
                    {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}, "timings": TIMINGS}))
            return httpx.Response(200, json={
                "model": "C:\\Users\\sam\\m.gguf", "choices": [{"message": {"role": "assistant", "content": "hey"}}],
                "usage": {"prompt_tokens": self.prompt, "completion_tokens": 3, "total_tokens": 10, "prompt_tokens_details": {"cached_tokens": 2}},
                "timings": TIMINGS})

        self.engine = httpx.AsyncClient(transport=httpx.MockTransport(engine), base_url="http://engine")
        self.addAsyncCleanup(self.engine.aclose)

        async def client():
            return self.engine
        self.manager.client = client
        self.settings = {**api_server.DEFAULTS}
        self.api = Api(self.manager, self.store, lambda: self.settings)
        self.key = self.make_key()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(self.api.app), base_url="http://api")
        self.addAsyncCleanup(self.http.aclose)

    def make_key(self, concurrency=1, context=0, key="sk-simpld-one"):
        self.store.add_api_key("Test", key[-4:], api_server.hash_key(key), concurrency, context)
        return {"Authorization": f"Bearer {key}"}

    async def chat(self, key=None, **body):
        return await self.http.post("/v1/chat/completions", headers=key or self.key, json={"messages": HELLO, **body})


class RouteTest(ApiCase):
    async def test_every_address_needs_a_key(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "}, {"Authorization": "Basic sk-simpld-one"}):
            for path in ("/v1/models", f"/v1/models/{SMALL}"):
                self.assertEqual((await self.http.get(path, headers=headers)).status_code, 401)
            answer = await self.http.post("/v1/chat/completions", headers=headers, content=b"x" * 100)
            self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (401, "invalid_api_key"))
        self.assertEqual(self.sent, [])

    async def test_nothing_of_the_app_is_served(self):
        for path in ("/api/health", "/api/history", "/api/settings", "/api/server", "/docs", "/openapi.json", "/metrics", "/props", "/slots"):
            self.assertEqual((await self.http.get(path, headers=self.key)).status_code, 404, path)

    async def test_a_deleted_key_stops_working(self):
        self.assertEqual((await self.http.get("/v1/models", headers=self.key)).json()["data"][0]["id"], SMALL)
        self.store.delete_api_key(1)
        self.assertEqual((await self.http.get("/v1/models", headers=self.key)).status_code, 401)

    async def test_a_whole_answer_hides_the_engine(self):
        answer = await self.chat(model="simpld")
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual(answer.json()["choices"][0]["message"]["content"], "hey")
        self.assertEqual(answer.json()["model"], SMALL)
        for secret in ("sam", "timings", "cached"):
            self.assertNotIn(secret, answer.text)
        key = self.store.api_keys()[0]
        self.assertEqual((key["requests"], key["tokens"]), (1, 10))

    async def test_a_stream(self):
        answer = await self.chat(stream=True)
        self.assertTrue(answer.headers["content-type"].startswith("text/event-stream"))
        lines = [line[6:] for line in answer.text.splitlines() if line]
        self.assertEqual(lines[-1], "[DONE]")
        self.assertEqual(json.loads(lines[0])["choices"][0]["delta"]["content"], "hey")
        self.assertEqual(len(lines), 2)  # the usage wasn't asked for
        self.assertNotIn("sam", answer.text)
        self.assertIn('"usage"', (await self.chat(stream=True, stream_options={"include_usage": True})).text)
        self.assertEqual(self.api.gate.running, 0)

    async def test_refusals_before_a_stream_are_http_errors(self):
        self.settings["context"] = 100
        for stream in (False, True):
            answer = await self.chat(stream=stream)
            self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (400, "context_length_exceeded"))
        self.assertEqual((self.api.gate.running, self.api.gate.by_key), (0, {}))

    async def test_a_failing_engine_does_not_leak_details(self):
        async def broken(_request):
            return httpx.Response(500, json={"error": {"message": "bad file C:\\Users\\sam", "type": "server_error"}})
        self.engine._transport = httpx.MockTransport(broken)
        for stream in (False, True):
            answer = await self.chat(stream=stream)
            self.assertEqual(answer.status_code, 500)
            self.assertNotIn("sam", answer.text)


class RequestTest(ApiCase):
    async def test_only_known_fields_reach_the_engine(self):
        await self.chat(temperature=0.2, id_slot=1, cache_prompt=False, lora=[], grammar="x", timings_per_token=True,
                        chat_template_kwargs={"a": 1}, chat_template="x", max_tokens=50, stop="END")
        body = self.sent[-1][1]
        self.assertEqual((body["temperature"], body["max_tokens"], body["stop"]), (0.2, 50, ["END"]))
        self.assertEqual(body["top_p"], 0.95)  # the model's own setting
        for name in ("id_slot", "cache_prompt", "lora", "grammar", "chat_template"):
            self.assertNotIn(name, body)
        self.assertNotIn("a", body["chat_template_kwargs"])

    async def test_the_engine_is_never_sent_an_address_to_fetch(self):
        self.manager._projector = True
        with patch.object(ModelManager, "sees_images", True):
            for url in ("http://192.168.0.1/admin", "https://example.com/a.png", "file:///etc/passwd", "data:text/html,x", 5):
                answer = await self.chat(messages=[{"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}}]}])
                self.assertEqual(answer.json()["error"]["code"], "unsupported_image_url", url)
            for part in ({"type": "input_audio"}, {"type": "video_url", "video_url": {"url": "http://a"}}, "text"):
                self.assertEqual((await self.chat(messages=[{"role": "user", "content": [part]}])).status_code, 400)
            good = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA", "detail": "x"}}
            self.assertEqual((await self.chat(messages=[{"role": "user", "content": [good]}])).status_code, 200)
        self.assertEqual(len(self.sent), 1)

    async def test_bad_requests(self):
        for body in ({"messages": []}, {"messages": "hi"}, {"messages": [{"role": "root", "content": "x"}]}, {"n": 2},
                     {"temperature": "hot"}, {"temperature": 99}, {"max_tokens": 0}, {"max_tokens": True}, {"stop": [1]},
                     {"tools": "x"}, {"reasoning_effort": "huge"}, {"reasoning_effort": []}, {"messages": [{"role": "user", "content": 5}]}):
            with self.subTest(body=body):
                answer = await self.chat(**body)
                self.assertEqual(answer.status_code, 400)
                self.assertIn("message", answer.json()["error"])
        self.assertEqual((await self.chat(model="gpt-4o")).json()["error"]["code"], "model_not_found")
        for raw in (b"{", b"[1]", b"\xff"):
            self.assertEqual((await self.http.post("/v1/chat/completions", headers=self.key, content=raw)).status_code, 400)
        with patch.object(api_server, "MAX_BODY", 10):
            self.assertEqual((await self.chat()).status_code, 413)
        self.assertEqual(self.sent, [])

    def test_effort_levels(self):
        effort = lambda name, level: (setattr(self.manager, "name", name), build_request(
            {"messages": HELLO, "reasoning_effort": level}, self.manager))[1][0]["chat_template_kwargs"]
        self.assertEqual(effort(SMALL, "none"), {"enable_thinking": False, "preserve_thinking": True})
        self.assertEqual(effort(SMALL, None)["reasoning_effort"], "high")
        # NemoChonk always thinks.
        self.assertEqual(effort("NemoChonk-Nano-95B-A7B-GSQ-RCO-IQ3_XXS", "none")["reasoning_effort"], "low")


class LimitTest(ApiCase):
    async def test_the_smallest_context_limit_holds(self):
        self.settings["context"] = 5000
        small = self.make_key(context=1000, key="sk-simpld-two")
        await self.chat(key=small)
        self.assertEqual(self.sent[-1][1]["max_tokens"], 900)
        await self.chat(key=small, max_tokens=20)
        self.assertEqual(self.sent[-1][1]["max_tokens"], 20)
        await self.chat()
        self.assertEqual(self.sent[-1][1]["max_tokens"], 4900)
        models = (await self.http.get("/v1/models", headers=small)).json()
        self.assertEqual(models["data"][0]["context_length"], 1000)

    async def test_an_engine_that_cannot_count_reads_the_prompt_first(self):
        self.can_count, self.settings["context"] = False, 1000
        await self.chat()
        self.assertEqual([body.get("max_tokens") for path, body in self.sent if path.endswith("completions")], [1, 900])
        self.sent.clear()
        answer = await self.chat(messages=[{"role": "user", "content": "x" * 50_000}])
        self.assertEqual(answer.status_code, 400)
        self.assertEqual(len(self.sent), 1)  # not read

    async def test_a_key_past_its_limit_is_refused_and_others_wait(self):
        self.hold = asyncio.Event()
        self.settings["concurrency"] = 1
        other = self.make_key(concurrency=2, key="sk-simpld-two")
        first = asyncio.create_task(self.chat())
        while not self.running:
            await asyncio.sleep(0.01)
        refused = await self.chat()
        self.assertEqual((refused.status_code, refused.headers["retry-after"]), (429, "2"))
        waiting = [asyncio.create_task(self.chat(key=other)) for _ in range(2)]
        await asyncio.sleep(0.05)
        self.assertEqual((len(self.api.gate.waiting), self.running), (2, 1))
        self.hold.set()
        self.assertEqual([(await task).status_code for task in (first, *waiting)], [200, 200, 200])
        self.assertEqual((self.most, self.api.gate.running, self.api.gate.by_key), (1, 0, {}))

    async def test_the_simpld_runtime_takes_one_at_a_time(self):
        self.settings["concurrency"] = 8
        self.assertEqual(self.api.concurrency(), 8)
        self.manager.name = config.DEFAULT_MODEL
        self.assertEqual(self.api.concurrency(), 1)
        self.manager.engines[config.DEFAULT_MODEL] = "llama"
        self.assertEqual(self.api.concurrency(), 8)

    async def test_giving_up_frees_the_turn(self):
        gate = Gate(lambda: 1)
        key = {"id": 1, "concurrency": 5}

        async def hold(event):
            async with gate.turn(key):
                await event.wait()
        event = asyncio.Event()
        tasks = [asyncio.create_task(hold(event)) for _ in range(3)]
        await asyncio.sleep(0)
        tasks[1].cancel()
        await asyncio.sleep(0)
        self.assertEqual((gate.running, len(gate.waiting)), (1, 1))
        event.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.assertEqual((gate.running, len(gate.waiting), gate.by_key), (0, 0, {}))
        with patch.object(api_server, "MAX_WAITING", 0), self.assertRaises(ApiError):
            await hold(event)


class ServerTest(ApiCase):
    async def test_it_runs_on_its_own_port_and_closes(self):
        server = ApiServer(self.manager, self.store)
        self.addAsyncCleanup(server.close)
        with api_server._listen("127.0.0.1", 0) as free:
            port = free.getsockname()[1]
        await server.change({"enabled": True, "port": port, "concurrency": 3})
        self.assertEqual((server.error, self.manager.slots), (None, 4))
        self.assertEqual(server.status()["url"], f"http://127.0.0.1:{port}/v1")
        async with httpx.AsyncClient(trust_env=False) as http:
            self.assertEqual((await http.get(f"http://127.0.0.1:{port}/v1/models", headers=self.key)).status_code, 200)
            # Hanging up on a waiting request frees its turn.
            self.hold = asyncio.Event()
            for stream in (False, True):
                with self.assertRaises(httpx.TimeoutException):
                    await http.post(f"http://127.0.0.1:{port}/v1/chat/completions", headers=self.key,
                                    json={"messages": HELLO, "stream": stream}, timeout=0.4)
                await asyncio.sleep(0.2)
                self.assertEqual((server.api.gate.running, self.running), (0, 0))
            self.hold = None
        self.assertTrue(ApiServer(self.manager, self.store).settings["enabled"])  # remembered
        second = ApiServer(self.manager, Store(config.MODEL_DIR / "other.db"))
        await second.change({"enabled": True, "port": port, "concurrency": 3})
        self.assertIn("in use", second.error)
        await server.change({"enabled": False})
        self.assertEqual((server.status()["running"], self.manager.slots), (False, 1))

    async def test_the_apps_routes(self):
        server = ApiServer(self.manager, self.store)
        self.addAsyncCleanup(server.close)
        app = FastAPI()
        app.include_router(api_server.router(server))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://app") as http:
            made = (await http.post("/api/server/keys", json={"name": " My  app ", "concurrency": 2, "context": 4096})).json()
            self.assertTrue(made["key"].startswith("sk-simpld-"))
            status = await http.get("/api/server")
            self.assertNotIn(made["key"], status.text)
            self.assertNotIn(made["key"].encode(), (config.MODEL_DIR / "test.db").read_bytes())
            self.assertEqual(status.json()["keys"][-1]["name"], "My app")
            changed = (await http.put(f"/api/server/keys/{made['id']}", json={"name": "B", "concurrency": 3, "context": 0})).json()
            self.assertEqual((changed["concurrency"], changed["context"]), (3, 0))
            self.assertEqual((await http.delete(f"/api/server/keys/{made['id']}")).status_code, 200)
            for body in ({"port": 80}, {"concurrency": 99}, {"access": "everywhere"}):
                self.assertEqual((await http.put("/api/server", json=body)).status_code, 422)
            self.assertEqual((await http.put("/api/server", json={"context": 5})).status_code, 400)
            for body in ({"hostname": "x"}, {"hostname": "a b.com", "token": "eyJ" + "a" * 60}, {"hostname": "ai.example.com"},
                         {"hostname": "ai.example.com", "token": "nope"}):
                self.assertEqual((await http.put("/api/server/tunnel", json=body)).status_code, 400, body)
            token = "eyJ" + "a" * 60
            saved = await http.put("/api/server/tunnel", json={"hostname": "https://AI.example.com/", "token": f"cloudflared service install {token}"})
            self.assertEqual((saved.json()["hostname"], saved.json()["has_token"]), ("ai.example.com", True))
            self.assertNotIn(token, saved.text)
            self.assertEqual(tunnel.saved_token(), token)
            self.assertTrue(mcp_auth.is_private(config.MODEL_DIR / "tunnel-token.json"))
            self.assertFalse((await http.put("/api/server/tunnel", json={})).json()["has_token"])


class TunnelTest(ApiCase):
    class Process:
        def __init__(self):
            self.code = None

        def poll(self):
            return self.code

        def terminate(self):
            self.code = 0

        def wait(self, _timeout=None):
            return self.code

    async def run_tunnel(self, output, hostname=None, code=None):
        started = []

        def spawn(program, arguments, log_path, env):
            log_path.write_text(output)
            started.append((arguments, env, self.Process()))
            started[0][2].code = code
            return started[0][2]
        (config.MODEL_DIR / "cloudflared").mkdir(exist_ok=True)
        link = tunnel.Tunnel()
        self.addAsyncCleanup(link.stop)
        with patch.object(tunnel, "_install", return_value=Path("cloudflared")), patch("backend.runtime._spawn", side_effect=spawn), \
                patch.dict("os.environ", {"SIMPLD_BACKEND_TOKEN": "secret"}):
            await link.start(8420, hostname)
            for _ in range(100):
                if link.state in ("ready", "failed"):
                    break
                await asyncio.sleep(0.02)
        return link, started

    async def test_a_quick_link(self):
        link, started = await self.run_tunnel("see https://api.trycloudflare.com\nhttps://blue-cat.trycloudflare.com\nRegistered tunnel connection")
        self.assertEqual(link.status(), {"state": "ready", "url": "https://blue-cat.trycloudflare.com", "error": None})
        arguments, env, process = started[0]
        self.assertEqual(arguments[-2:], ["--url", "http://127.0.0.1:8420"])
        self.assertNotIn("SIMPLD_BACKEND_TOKEN", env)
        await link.stop()
        self.assertEqual((process.code, link.state, link.url), (0, "off", None))

    async def test_a_persons_own_address_keeps_its_token_off_the_command_line(self):
        token = "eyJ" + "b" * 60
        tunnel.save_token(token)
        link, started = await self.run_tunnel("Registered tunnel connection", "ai.example.com")
        self.assertEqual(link.url, "https://ai.example.com")
        self.assertNotIn(token, " ".join(started[0][0]))
        self.assertEqual(started[0][1]["TUNNEL_TOKEN"], token)

    async def test_a_tunnel_that_stops_says_so(self):
        link, _ = await self.run_tunnel("failed", code=1)
        self.assertEqual(link.state, "failed")
        self.assertIn("stopped", link.error)

    def test_a_download_that_does_not_match_is_not_kept(self):
        class Download:
            def raise_for_status(self): pass
            def iter_content(self, _size): return [b"not cloudflared"]
            def __enter__(self): return self
            def __exit__(self, *_): pass
        with patch.object(tunnel, "_build", return_value=("cloudflared-linux-amd64", "0" * 64)), \
                patch("backend.tunnel.requests.get", return_value=Download()), self.assertRaisesRegex(RuntimeError, "correctly"):
            tunnel._install()
        self.assertFalse((config.MODEL_DIR / "cloudflared").exists())


class TailscaleTest(ApiCase):
    async def link(self, output, *, public=False, state="Running", ports=(), code=None, until=("ready", "failed", "approve")):
        started = []

        def spawn(program, arguments, log_path, env):
            log_path.write_text(output)
            process = TunnelTest.Process()
            process.code = code
            started.append((arguments, env, process, log_path))
            return process

        def ask(_path, command, *_arguments):
            return {"BackendState": state} if command == "status" else {"TCP": {str(ports[0]): {}}, "Foreground": {
                "other": {"TCP": {str(port): {} for port in ports[1:]}}}} if ports else {}
        found = tailscale.Tailscale(public)
        for patcher in (patch.object(tailscale, "program", return_value=Path("tailscale")), patch.object(tailscale, "_ask", ask),
                        patch("backend.runtime._spawn", side_effect=spawn), patch.dict("os.environ", {"SIMPLD_BACKEND_TOKEN": "secret"})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addAsyncCleanup(found.stop)
        await found.start(8420, None)
        await self.reach(found, until)
        return found, started

    async def reach(self, found, states):
        for _ in range(150):
            if found.state in states:
                return
            await asyncio.sleep(0.02)
        self.fail(found.state)

    async def test_a_private_link_never_uses_funnel(self):
        found, started = await self.link("Available within your tailnet:\n\nhttps://pc.blue-cat.ts.net/\n|-- proxy http://127.0.0.1:8420")
        self.assertEqual((found.state, found.url), ("ready", "https://pc.blue-cat.ts.net"))
        arguments, env, process, _ = started[0]
        self.assertEqual(arguments, ["serve", "--https=443", "http://127.0.0.1:8420"])  # no --bg: it ends with Simpld
        self.assertNotIn("SIMPLD_BACKEND_TOKEN", env)
        await found.stop()
        self.assertEqual((process.code, found.state, found.url), (0, "off", None))

    async def test_a_public_link_leaves_the_persons_own_ports_alone(self):
        found, started = await self.link("Available on the internet:\n\nhttps://pc.blue-cat.ts.net:10000/\n", public=True, ports=(443, 8443))
        self.assertEqual(started[0][0][:2], ["funnel", "--https=10000"])
        self.assertEqual(found.url, "https://pc.blue-cat.ts.net:10000")
        full, started = await self.link("", ports=tailscale.PORTS)
        self.assertEqual((full.state, started), ("failed", []))

    async def test_waits_for_the_persons_approval(self):
        page = "https://login.tailscale.com/f/funnel?node=abc"
        found, started = await self.link(f"Funnel is not enabled.\n\n         {page}\n\n", public=True)
        self.assertEqual((found.state, found.approve_url, found.url), ("approve", page, None))
        started[0][3].write_text(f"{page}\nSuccess.\nAvailable on the internet:\n\nhttps://pc.blue-cat.ts.net/\n")
        await self.reach(found, ("ready",))
        self.assertIsNone(found.approve_url)

    async def test_problems_say_what_to_do(self):
        for state, words in (("NeedsLogin", "sign in"), ("Stopped", "turned off"), (None, "isn't running")):
            found, started = await self.link("", state=state)
            self.assertEqual((found.state, started), ("failed", []))
            self.assertIn(words, found.error)
        found, _ = await self.link("error: Access denied: serve config denied", code=1)
        self.assertIn("--operator", found.error)

    async def test_the_settings_choose_who_carries_the_link(self):
        server = api_server.ApiServer(MagicMock(set_slots=AsyncMock()), MagicMock(setting=lambda _name: None))
        self.addAsyncCleanup(server.close)
        for settings, kind, public in (({"access": "tailnet"}, tailscale.Tailscale, False), ({"access": "public"}, tailscale.Tailscale, True),
                                       ({"provider": "cloudflare"}, tunnel.Tunnel, None)):
            with patch.object(tunnel.Tunnel, "start", AsyncMock()), patch.object(api_server, "_listen") as listen:
                listen.side_effect = lambda host, _port: self.assertEqual(host, "127.0.0.1") or socket.create_server((host, 0))
                await server.change({"enabled": True, **settings})
                self.assertIs(type(server.tunnel), kind)
                self.assertEqual(getattr(server.tunnel, "public", None), public)


class SlotTest(unittest.TestCase):
    def test_llama_cpp_shares_one_context_pool(self):
        with patch("backend.model.hardware.settings", return_value={"n_batch": 1, "n_ubatch": 1, "n_threads": 1, "n_threads_batch": 1}):
            one = server_arguments(Path("m"), 4096, 1, "k", {})
            three = server_arguments(Path("m"), 4096, 1, "k", {}, slots=3)
        self.assertNotIn("--kv-unified", one)
        self.assertIn("--kv-unified", three)
        self.assertEqual((three[three.index("--parallel") + 1], three[three.index("--ctx-size") + 1]), ("3", "4096"))


if __name__ == "__main__":
    unittest.main()
