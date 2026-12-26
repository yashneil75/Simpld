"""Signing in to connectors, end to end against testdata/mcp_oauth_server.py (127.0.0.1, made-up accounts)."""
import asyncio
import json
import logging
import os
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI

from backend import config, local_tools, mcp_auth, mcp_servers
from backend.tests.test_mcp_servers import TempHome, free_port, wait_for

SERVER = str(Path(__file__).resolve().parent / "testdata" / "mcp_oauth_server.py")


class SignInCase(TempHome, unittest.IsolatedAsyncioTestCase):
    arguments: list[str] = []
    path = "/mcp"

    @classmethod
    def setUpClass(cls):
        cls.port = free_port()
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.url = cls.base + cls.path
        cls.process = subprocess.Popen([sys.executable, SERVER, str(cls.port), *cls.arguments], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            with socket.socket() as sock:
                sock.settimeout(0.2)
                if sock.connect_ex(("127.0.0.1", cls.port)) == 0:
                    return
        raise AssertionError("The test server didn't start.")

    @classmethod
    def tearDownClass(cls):
        cls.process.kill()
        cls.process.wait(10)

    async def asyncSetUp(self):
        self.browser = httpx.AsyncClient()
        await self.control(reset=True)
        self.manager = mcp_servers.McpManager()
        await self.manager.start()

    async def asyncTearDown(self):
        await self.manager.close()
        await self.browser.aclose()

    async def control(self, **change):
        return (await self.browser.post(f"{self.base}/control", json=change)).json()

    async def settle(self, *wanted, manager=None):
        srv = (manager or self.manager).servers["web"]
        await wait_for(lambda: srv.state in (wanted or ("connected", "needs_auth", "failed")), 20, f"web to be {wanted}")
        return srv

    async def add(self, **entry):
        await self.manager.add("web", {"url": self.url, **entry})
        return await self.settle()

    async def press(self, page, allow=True):
        """What the person does in the browser. Returns the last page they see."""
        login = await self.browser.get(page, follow_redirects=True)
        self.assertEqual(login.status_code, 200, login.text)
        ticket = parse_qs(urlsplit(str(login.url)).query)["ticket"][0]
        return await self.browser.get(f"{self.base}/answer", params={"ticket": ticket, "allow": int(allow)}, follow_redirects=True)

    async def sign_in(self):
        status = await self.manager.begin_sign_in("web")
        self.assertEqual(status["auth"]["state"], "signing_in", status["auth"])
        done = await self.press(status["auth"]["url"])
        self.assertIn("close this tab", done.text)
        await wait_for(lambda: self.manager.servers["web"].sign_in is None, 20, "the sign-in to finish")
        srv = await self.settle()
        self.assertEqual(srv.state, "connected", srv.error)
        return srv

    def auth(self):
        return self.manager.status()["servers"][0]["auth"]

    async def shout(self):
        return await self.manager.provider(100_000).execute("mcp__web__shout", {"text": "hi"}, ".")


class SseSignInTest(SignInCase):
    arguments = ["sse"]
    path = "/sse"

    async def test_sign_in_and_renew_over_sse(self):
        await self.control(lifetime=2)
        self.assertEqual((await self.add(type="sse")).state, "needs_auth")
        await self.sign_in()
        await asyncio.sleep(2)
        self.assertEqual(await self.shout(), {"content": "HI"})
        seen = await self.control()
        self.assertEqual((seen["refreshed"], seen["auth_methods"]), (1, ["client_secret_post"]))   # as the service lists


class SignInTest(SignInCase):
    async def test_sign_in_restart_and_sign_out(self):
        logs = []
        handler = logging.Handler()
        handler.emit = lambda record: logs.append(logging.Formatter("%(name)s %(message)s").format(record))
        root, level = logging.getLogger(), logging.getLogger().level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.setLevel, level)
        self.addCleanup(root.removeHandler, handler)

        await self.control(public=True)
        srv = await self.add()
        self.assertEqual(srv.state, "needs_auth")
        self.assertIn("Sign in to 127.0.0.1", srv.error)
        self.assertEqual((self.auth()["state"], self.auth()["can_sign_in"]), ("signed_out", True))
        self.assertEqual((await self.control())["registered"], 0)  # connecting never registers or opens anything

        await self.sign_in()
        self.assertEqual(await self.shout(), {"content": "HI"})
        self.assertEqual(self.auth()["state"], "signed_in")
        seen = await self.control()
        self.assertEqual((seen["registered"], seen["auth_methods"]), (1, ["none"]))

        # Tokens are in their own file only: not in mcp.json, the API's answers, the logs, or reach of the AI.
        everything = json.dumps(self.manager.status()) + (self.home / "mcp.json").read_text(encoding="utf-8") + "\n".join(logs)
        provider = self.manager.provider(100_000)
        everything += json.dumps(provider.tools()) + provider.instructions()
        for token in seen["tokens"]:
            self.assertNotIn(token, everything)
        saved = (self.home / "mcp-auth.json").read_text(encoding="utf-8")
        if sys.platform == "win32":
            self.assertNotIn(seen["tokens"][0], saved)
        else:
            self.assertEqual(os.stat(self.home / "mcp-auth.json").st_mode & 0o777, 0o600)
        for name, arguments in (("read_file", {}), ("write_file", {"content": "x"}), ("edit_file", {"old_text": "a", "new_text": "b"})):
            with self.subTest(tool=name), self.assertRaisesRegex(ValueError, "off limits"):
                local_tools.execute_file(name, {"path": str(self.home / "x" / ".." / "MCP-auth.json"), **arguments}, str(self.home))

        # A restart uses the saved sign-in.
        await self.manager.close()
        self.manager = mcp_servers.McpManager()
        await self.manager.start()
        self.assertEqual((await self.settle()).state, "connected")
        self.assertEqual(await self.shout(), {"content": "HI"})

        # Signing out deletes it here and tells the service.
        await self.manager.sign_out("web")
        self.assertEqual((await self.settle()).state, "needs_auth")
        self.assertFalse((self.home / "mcp-auth.json").exists())
        self.assertEqual(self.auth()["state"], "signed_out")
        revoked = []
        deadline = time.monotonic() + 10
        while len(revoked) < 1 and time.monotonic() < deadline:
            revoked = (await self.control())["revoked"]
            await asyncio.sleep(0.05)
        self.assertTrue(set(revoked) & set(seen["tokens"]))
        await self.sign_in()   # and back in again

    async def test_cancelling(self):
        await self.add()
        # In the browser.
        status = await self.manager.begin_sign_in("web")
        done = await self.press(status["auth"]["url"], allow=False)
        self.assertIn("didn’t finish", done.text)
        await wait_for(lambda: self.auth()["error"], 10, "the refusal")
        self.assertEqual((self.auth()["state"], self.auth()["error_kind"]), ("signed_out", "cancelled"))
        self.assertIn("cancelled in the browser", self.auth()["error"])
        # In the app: the browser's late answer has nowhere to go.
        status = await self.manager.begin_sign_in("web")
        self.assertIsNone(status["auth"]["error"])
        self.assertEqual((await self.manager.cancel_sign_in("web"))["auth"]["state"], "signed_out")
        await asyncio.sleep(0.1)
        with self.assertRaises(httpx.TransportError):
            await self.press(status["auth"]["url"])
        self.assertEqual(self.auth()["state"], "signed_out")
        # Pressing Sign in twice replaces the first attempt; turning it off or removing it ends one.
        first = await self.manager.begin_sign_in("web")
        second = await self.manager.begin_sign_in("web")
        self.assertNotEqual(first["auth"]["url"], second["auth"]["url"])
        self.assertEqual((await self.manager.set_enabled("web", False))["auth"]["state"], "signed_out")
        with self.assertRaisesRegex(ValueError, "Turn “web” on"):
            await self.manager.begin_sign_in("web")
        await self.manager.set_enabled("web", True)
        await self.settle()
        await self.sign_in()
        await self.manager.remove("web")
        self.assertFalse((self.home / "mcp-auth.json").exists())

    async def test_only_the_real_answer_counts(self):
        await self.add()
        page = (await self.manager.begin_sign_in("web"))["auth"]["url"]
        back = parse_qs(urlsplit(page).query)["redirect_uri"][0]
        self.assertTrue(back.startswith("http://127.0.0.1:"))
        for query in ({"code": "x", "state": "wrong"}, {"error": "access_denied"}, {"code": "x"}):
            self.assertEqual((await self.browser.get(back, params=query)).status_code, 400)
        self.assertEqual((await self.browser.get(back.replace("/callback", "/"))).status_code, 404)
        self.assertEqual((await self.browser.get(back, headers={"Host": "evil.test"})).status_code, 404)
        self.assertEqual(self.auth()["state"], "signing_in")   # none of them ended it
        await self.press(page)
        self.assertEqual((await self.settle("connected")).state, "connected")

    async def test_failures_say_what_to_do(self):
        await self.add()
        await self.control(register="closed")
        status = await self.manager.begin_sign_in("web")
        self.assertEqual((status["auth"]["state"], status["auth"]["error_kind"]), ("signed_out", "client"))
        self.assertIn("client ID", status["auth"]["error"])
        # A service that only takes apps with a secret.
        await self.control(register="secret", token="broken", public=True)
        status = await self.manager.begin_sign_in("web")
        await self.press(status["auth"]["url"])
        await wait_for(lambda: self.auth()["error"], 10, "the failure")
        self.assertIn("didn't complete the sign-in", self.auth()["error"])
        self.assertNotIn("made-up failure", self.auth()["error"])
        await self.control(token="ok", banned=True)
        status = await self.manager.begin_sign_in("web")
        await self.press(status["auth"]["url"])
        await wait_for(lambda: self.auth()["error"], 10, "the failure")
        self.assertIn("didn't let that account in", self.auth()["error"])
        self.assertEqual(self.auth()["state"], "signed_out")
        await self.control(banned=False)
        await self.sign_in()
        self.assertIsNone(self.auth()["error"])
        # Nobody answers in the browser.
        with mock.patch.object(mcp_auth, "PERSON_TIMEOUT", 0.3):
            status = await self.manager.begin_sign_in("web")
            await wait_for(lambda: self.auth()["error"], 10, "the timeout")
        self.assertIn("wasn't finished in the browser", self.auth()["error"])
        self.assertEqual(self.auth()["state"], "signed_in")   # the sign-in that already worked still does
        self.assertEqual(await self.shout(), {"content": "HI"})

    async def test_expired_tokens_renew_by_themselves(self):
        await self.control(lifetime=2)
        await self.add()
        await self.sign_in()
        await asyncio.sleep(2)
        results = await asyncio.gather(*(self.shout() for _ in range(4)))   # one renewal, shared
        self.assertEqual(results, [{"content": "HI"}] * 4)
        self.assertEqual((await self.control(lifetime=3600))["refreshed"], 1)
        # Also when it ran out while Simpld was closed, and when the service drops a token early.
        await self.manager.close()
        await asyncio.sleep(2)
        self.manager = mcp_servers.McpManager()
        await self.manager.start()
        self.assertEqual((await self.settle()).state, "connected")
        self.assertEqual((await self.control(drop_access=True))["refreshed"], 2)
        self.assertEqual(await self.shout(), {"content": "HI"})
        self.assertEqual((await self.control())["refreshed"], 3)
        self.assertEqual(self.manager.servers["web"].state, "connected")

    async def test_ended_sign_in_asks_again(self):
        await self.add()
        await self.sign_in()
        await self.control(refresh="refused", drop_access=True)
        with self.assertRaisesRegex(RuntimeError, "sign in again"):
            await self.shout()
        srv = await self.settle("needs_auth")
        self.assertIn("has ended", srv.error)
        self.assertEqual((self.auth()["state"], self.auth()["can_sign_in"]), ("expired", True))
        # It still says so after a restart, and doesn't keep knocking.
        await self.manager.close()
        self.manager = mcp_servers.McpManager()
        await self.manager.start()
        self.assertIn("has ended", (await self.settle()).error)
        self.assertEqual(self.auth()["state"], "expired")
        await self.sign_in()
        self.assertEqual((await self.control())["registered"], 1)   # the same registration, used again
        self.assertEqual(await self.shout(), {"content": "HI"})

    async def test_an_outage_does_not_sign_out(self):
        await self.add()
        await self.sign_in()
        await self.control(service="down", drop_access=True)
        with mock.patch.object(mcp_servers, "RETRY_DELAYS", (0.2,)):
            await self.manager.reconnect("web")
            srv = await self.settle("failed")
            self.assertIn("isn't answering", srv.error)
            self.assertTrue(self.manager.status_of(srv)["retrying"])
            self.assertEqual(self.auth()["state"], "signed_in")
            await self.control(service="ok")
            await self.settle("connected")
        self.assertEqual(await self.shout(), {"content": "HI"})

    async def test_a_tool_that_needs_more_access(self):
        await self.control(refuse_tool=True)
        await self.add(oauth={"scopes": "tools"})
        await self.sign_in()
        with self.assertRaisesRegex(RuntimeError, "more access"):
            await self.shout()
        self.assertEqual((self.manager.servers["web"].state, self.auth()["needs_more"]), ("connected", True))
        await self.sign_in()
        self.assertFalse(self.auth()["needs_more"])
        self.assertEqual(await self.shout(), {"content": "HI"})

    async def test_own_client_id(self):
        await self.control(register="closed")
        own = {"clientId": "made-up-id", "clientSecret": "made-up-secret", "callbackPort": 47999, "scopes": "tools"}
        await self.add(oauth=own)
        await self.sign_in()
        self.assertEqual(await self.shout(), {"content": "HI"})
        with self.assertRaisesRegex(ValueError, "callbackPort"):
            mcp_servers.validate_entry("web", {"url": self.url, "oauth": {"callbackPort": 80}})

    async def test_a_sign_in_belongs_to_one_address(self):
        await self.add()
        await self.sign_in()
        # An edit that keeps the address keeps the sign-in, and hand-written settings.
        self.manager.servers["web"].entry["myNote"] = "keep"
        await self.manager.replace("web", {"type": "http", "url": self.url, "timeout": 9})
        self.assertEqual((await self.settle()).state, "connected")
        self.assertEqual(self.read_config()["mcpServers"]["web"]["myNote"], "keep")
        # Another address never gets the old token.
        got = []

        async def record(reader, writer):
            got.append(await reader.read(4096))
            writer.write(b"HTTP/1.1 401 No\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
            writer.close()
        other = await asyncio.start_server(record, "127.0.0.1", 0)
        self.addCleanup(other.close)
        await self.manager.replace("web", {"type": "http", "url": f"http://127.0.0.1:{other.sockets[0].getsockname()[1]}/mcp"})
        srv = await self.settle("needs_auth")
        self.assertIn("needs a key", srv.error)
        self.assertFalse(self.auth()["can_sign_in"])
        self.assertTrue(got)
        self.assertNotIn(b"access-", b"".join(got))
        self.assertFalse((self.home / "mcp-auth.json").exists())

    async def test_a_key_is_used_instead(self):
        srv = await self.add(headers={"Authorization": "Bearer nope"})
        self.assertEqual(srv.state, "needs_auth")
        self.assertIn("didn't accept the key", srv.error)
        self.assertEqual((self.auth()["state"], self.auth()["can_sign_in"]), ("key", False))
        with self.assertRaisesRegex(ValueError, "Remove the key"):
            await self.manager.begin_sign_in("web")
        await self.manager.replace("web", {"url": self.url})
        await self.settle()
        await self.sign_in()
        await self.manager.replace("web", {"url": self.url, "headers": {"Authorization": "Bearer nope"}})
        self.assertFalse((self.home / "mcp-auth.json").exists())   # a key replaces the sign-in

    async def test_routes(self):
        app = FastAPI()
        app.include_router(mcp_servers.router(self.manager))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
            await self.add()
            started = await http.post("/api/mcp/servers/web/sign_in")
            self.assertEqual(started.json()["auth"]["state"], "signing_in", started.text)
            self.assertEqual((await http.delete("/api/mcp/servers/web/sign_in")).json()["auth"]["state"], "signed_out")
            self.assertEqual((await http.post("/api/mcp/servers/web/sign_out")).status_code, 200)
            self.assertEqual((await http.post("/api/mcp/servers/nope/sign_in")).status_code, 404)
            await http.post("/api/mcp/servers", json={"name": "local", "config": {"command": "npx-nope"}})
            self.assertEqual((await http.post("/api/mcp/servers/local/sign_in")).status_code, 400)


class SavedSignInTest(TempHome, unittest.TestCase):
    def store(self):
        store = mcp_auth.SignInStore()
        store.load({"a": "https://a.test/mcp"}, prune=True)
        return store

    def test_round_trip_prune_and_damage(self):
        store = self.store()
        long = "x" * 9000   # longer than Windows' own credential store takes
        first = store.put("a", "https://a.test/mcp", {"tokens": {"access_token": long}})
        store.put("b", "https://b.test/mcp", {"tokens": {"access_token": "other"}})
        again = self.store()
        self.assertEqual(again.get("a", "https://a.test/mcp").tokens.access_token, long)
        self.assertIsNone(again.get("a", "https://elsewhere.test/mcp"))
        self.assertIsNone(again.current("b"))   # its connector is gone
        # A connection that was replaced can't bring its old token back.
        store.forget("a")
        first.expire()
        self.assertIsNone(store.current("a"))
        mcp_auth.auth_path().write_text("{damaged", encoding="utf-8")
        with self.assertLogs("simpld.mcp.auth", "WARNING"):
            self.assertIsNone(self.store().current("a"))

    def test_sign_in_pages_must_be_secure(self):
        for address, server in (("https://x.test/a", "https://y.test"), ("http://127.0.0.1:9/a", "https://y.test"),
                                ("http://box.lan/a", "http://box.lan:8000/mcp")):
            mcp_auth.check_address(address, server)
        for address, server in (("http://x.test/a", "https://x.test"), ("http://x.test/a", "http://y.test"), ("file:///etc/x", "https://y.test")):
            with self.subTest(address=address), self.assertRaises(mcp_auth.SignInError):
                mcp_auth.check_address(address, server)


if __name__ == "__main__":
    unittest.main()
