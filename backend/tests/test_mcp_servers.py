import asyncio
import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import httpx
import mcp_types
import psutil
from fastapi import FastAPI

from backend import config, mcp_servers

ECHO = str(Path(__file__).resolve().parent / "testdata" / "mcp_echo_server.py")
REMOTE = str(Path(__file__).resolve().parent / "testdata" / "mcp_http_server.py")


def echo_entry(*args, **extra):
    return {"command": sys.executable, "args": [ECHO, *args], **extra}


class TempHome:
    """Point config.MODEL_DIR at a fresh temp dir for one test."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.home = Path(self._dir.name)
        patcher = mock.patch.object(config, "MODEL_DIR", self.home)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._dir.cleanup)

    def write_config(self, servers, **extra):
        (self.home / "mcp.json").write_text(json.dumps({**extra, "mcpServers": servers}), encoding="utf-8")

    def read_config(self):
        return json.loads((self.home / "mcp.json").read_text(encoding="utf-8"))


async def wait_for(predicate, timeout=45.0, message="condition"):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"Timed out waiting for {message}")
        await asyncio.sleep(0.05)


def state(manager, name):
    return manager.servers[name].state


class ConfigTest(TempHome, unittest.TestCase):
    def test_missing_and_empty_files_start_empty(self):
        self.assertEqual(mcp_servers.load_config(), ({}, {}, None))
        (self.home / "mcp.json").write_text("  \n", encoding="utf-8")
        self.assertEqual(mcp_servers.load_config(), ({}, {}, None))

    def test_corrupt_file_is_kept_aside(self):
        (self.home / "mcp.json").write_text("{not json", encoding="utf-8")
        servers, _extra, error = mcp_servers.load_config()
        self.assertEqual(servers, {})
        self.assertIn("mcp.json.bad", error)
        self.assertEqual((self.home / "mcp.json.bad").read_text(encoding="utf-8"), "{not json")
        self.assertFalse((self.home / "mcp.json").exists())

    def test_save_round_trips_unknown_keys(self):
        self.write_config({"a": {"command": "npx", "args": ["x"], "myNote": {"keep": 1}}}, other=True)
        servers, extra, error = mcp_servers.load_config()
        self.assertIsNone(error)
        mcp_servers.save_config(servers, extra)
        self.assertEqual(self.read_config(), {"other": True, "mcpServers": {"a": {"command": "npx", "args": ["x"], "myNote": {"keep": 1}}}})
        self.assertEqual([p.name for p in self.home.iterdir()], ["mcp.json"])  # no temp file left

    def test_validation(self):
        valid = mcp_servers.validate_entry("a", {"url": "https://x.test/mcp", "type": "streamable-http", "headers": {"A": "b"}})
        self.assertEqual(valid["type"], "http")
        self.assertEqual(mcp_servers.transport_of({"url": "https://x.test/sse", "type": "sse"}), "sse")
        self.assertEqual(mcp_servers.transport_of({"command": "npx"}), "stdio")
        bad = [
            {"command": "npx", "url": "https://x.test"},
            {},
            {"command": ""},
            {"command": "npx", "args": "x"},
            {"command": "npx", "env": {"A": 1}},
            {"url": "ftp://x.test"},
            {"url": "https://"},
            {"url": "https://x.test", "headers": ["A"]},
            {"url": "https://x.test", "type": "websocket"},
            {"command": "npx", "enabled": "yes"},
            {"command": "npx", "autoApprove": "all"},
            {"command": "npx", "disabledTools": "x"},
            {"command": "npx", "timeout": 0},
            {"command": "npx", "timeout": True},
            "npx",
        ]
        for entry in bad:
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                mcp_servers.validate_entry("a", entry)
        for name in ("", "a b", "x" * 33, "dots.no", 5):
            with self.subTest(name=name), self.assertRaises(ValueError):
                mcp_servers.validate_name(name)
        self.assertFalse(mcp_servers.validate_entry("a", {"command": "npx", "disabled": True})["enabled"])

    def test_parse_import_shapes(self):
        wrapped = mcp_servers.parse_import(json.dumps({"mcpServers": {"git hub": {"command": "npx"}}}))
        bare = mcp_servers.parse_import(json.dumps({"fs": {"command": "npx", "args": ["-y", "x"]}}))
        self.assertEqual(list(wrapped), ["git-hub"])
        self.assertEqual(bare["fs"]["args"], ["-y", "x"])
        for text, name in (('{"servers": {"notes": {"url": "https://x.test"}}}', "notes"),      # VS Code's word for it
                           ('"notes": {"command": "npx"},', "notes"),                          # without the outer braces
                           ('{"command": "npx", "args": ["-y", "@a/notes@1.2"]}', "notes"),    # without a name
                           ('{"url": "https://mcp.notes.test/mcp"}', "notes")):
            with self.subTest(text=text):
                self.assertEqual(list(mcp_servers.parse_import(text)), [name])
        for text in ("nope", "[]", "{}", json.dumps({"a": {"command": 1}})):
            with self.subTest(text=text), self.assertRaises(ValueError):
                mcp_servers.parse_import(text)

    def test_missing_command_is_named(self):
        with self.assertRaisesRegex(FileNotFoundError, r"couldn't find `npx-not-here`"):
            mcp_servers.resolve_command("npx-not-here", {"PATH": str(self.home)})
        with mock.patch.object(mcp_servers.shutil, "which", return_value=None):
            with self.assertRaisesRegex(FileNotFoundError, "Install Node.js"):
                mcp_servers.resolve_command("npx", {"PATH": ""})
        self.assertEqual(Path(mcp_servers.resolve_command(sys.executable, {"PATH": ""})).resolve(), Path(sys.executable).resolve())


class NamesAndSchemasTest(unittest.TestCase):
    def test_model_names(self):
        names = mcp_servers.model_names([("my-srv", "get.issue"), ("my_srv", "get issue"), ("s", "x" * 90), ("s", "ok")])
        self.assertEqual(names[("my-srv", "get.issue")], "mcp__my_srv__get_issue")
        clash = names[("my_srv", "get issue")]
        self.assertNotEqual(clash, "mcp__my_srv__get_issue")
        self.assertTrue(clash.startswith("mcp__my_srv__get_issue_"))
        self.assertEqual(names[("s", "ok")], "mcp__s__ok")
        for name in names.values():
            self.assertRegex(name, r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
        self.assertEqual(len(set(names.values())), 4)
        self.assertEqual(names, mcp_servers.model_names(list(names)))  # deterministic

    def test_clean_schema(self):
        schema = {"$schema": "x", "title": "Args", "type": "object", "properties": {
            "title": {"title": "Title", "type": "string", "description": "bell\x07"}}}
        self.assertEqual(mcp_servers.clean_schema(schema),
                         {"type": "object", "properties": {"title": {"type": "string", "description": "bell"}}})
        self.assertEqual(mcp_servers.clean_schema(None), {"type": "object", "properties": {}})
        wordy = {"type": "object", "properties": {f"p{i}": {"type": "string", "description": "d" * 400} for i in range(40)}}
        cleaned = mcp_servers.clean_schema(wordy)
        self.assertLessEqual(len(json.dumps(cleaned)), mcp_servers.SCHEMA_CHARS)
        self.assertEqual(cleaned["properties"]["p0"], {"type": "string"})
        huge = {"type": "object", "properties": {f"property_{i}": {"type": "string"} for i in range(2000)}}
        self.assertIsNone(mcp_servers.clean_schema(huge))

    def test_coerce_arguments(self):
        schema = {"type": "object", "$defs": {"Mode": {"enum": [1, 2]}}, "properties": {
            "text": {"type": "string"}, "count": {"type": "integer"}, "flag": {"type": "boolean"},
            "items": {"type": "array"}, "maybe": {"anyOf": [{"type": "number"}, {"type": "null"}]},
            "mode": {"$ref": "#/$defs/Mode"}, "either": {"type": ["string", "integer"]}, "loose": {}}}
        out = mcp_servers.coerce_arguments(schema, {
            "text": "[1]", "count": "5", "flag": "True", "items": "[1, 2]", "maybe": "null", "mode": "2",
            "either": "word", "loose": '{"a": 1}', "unknown": "7", "already": 3})
        self.assertEqual(out, {"text": "[1]", "count": 5, "flag": True, "items": [1, 2], "maybe": None, "mode": 2,
                               "either": "word", "loose": {"a": 1}, "unknown": "7", "already": 3})
        self.assertEqual(mcp_servers.coerce_arguments(schema, {"loose": "12"}), {"loose": "12"})
        with self.assertRaisesRegex(ValueError, "`count`"):
            mcp_servers.coerce_arguments(schema, {"count": "five"})

    def test_validate_arguments(self):
        schema = {"type": "object", "properties": {"n": {"type": "integer", "minimum": 1}}, "required": ["n"],
                  "additionalProperties": False}
        mcp_servers.validate_arguments(schema, {"n": 2})
        with self.assertRaisesRegex(ValueError, "`n`"):
            mcp_servers.validate_arguments(schema, {"n": 0})
        with self.assertRaisesRegex(ValueError, "Invalid arguments: 'n' is a required property"):
            mcp_servers.validate_arguments(schema, {})
        mcp_servers.validate_arguments({"type": "nonsense-type"}, {"x": 1})  # broken schema: server decides

    def test_server_regexes_are_never_run(self):
        evil = {"type": "object", "properties": {
            "name": {"type": "string", "pattern": "^(a+)+$", "format": "email"},
            "pattern": {"type": "integer"}},  # a property that happens to be called pattern still counts
            "patternProperties": {"^(b+)+$": {"type": "string"}}, "additionalProperties": False}
        mcp_servers.validate_arguments({"type": "object"}, {})  # import jsonschema outside the timing
        started = time.monotonic()
        mcp_servers.validate_arguments(evil, {"name": "a" * 40 + "!", "bbb": "x"})
        self.assertLess(time.monotonic() - started, 1)
        with self.assertRaisesRegex(ValueError, "`pattern`"):
            mcp_servers.validate_arguments(evil, {"pattern": "x"})
        with self.assertRaisesRegex(ValueError, "`name`"):
            mcp_servers.validate_arguments(evil, {"name": 5})
        self.assertEqual(mcp_servers.clean_schema(evil)["properties"]["name"]["pattern"], "^(a+)+$")  # model still sees it

    def test_servers_do_not_get_the_backend_token(self):
        with mock.patch.dict(mcp_servers.os.environ, {"SIMPLD_BACKEND_TOKEN": "t0ken", "KEEP_ME": "1"}):
            env = mcp_servers.stdio_environment({"simpld_backend_token": "x", "MINE": "2"})
        self.assertFalse([key for key in env if key.upper() == "SIMPLD_BACKEND_TOKEN"])
        self.assertEqual((env["KEEP_ME"], env["MINE"]), ("1", "2"))
        self.assertTrue(any(key.upper() == "PATH" for key in env))

    def test_convert_result(self):
        result = mcp_types.CallToolResult(content=[
            mcp_types.TextContent(type="text", text="hi\x1b[0m"),
            mcp_types.AudioContent(type="audio", data="AAAA", mime_type="audio/wav"),
            mcp_types.EmbeddedResource(type="resource", resource=mcp_types.TextResourceContents(uri="file:///a", text="body")),
        ])
        self.assertEqual(mcp_servers.convert_result(result)["content"],
                         "hi[0m\n[audio omitted: audio/wav, about 1 KB]\n[resource file:///a]\nbody")
        big = mcp_servers.convert_result(mcp_types.CallToolResult(content=[], structured_content={"x": "y" * 70000}))
        self.assertTrue(big["truncated"])
        self.assertEqual(len(big["content"]), mcp_servers.RESULT_CHARS)
        with self.assertRaisesRegex(RuntimeError, "nope"):
            mcp_servers.convert_result(mcp_types.CallToolResult(content=[mcp_types.TextContent(type="text", text="nope")], is_error=True))


class ManagerTest(TempHome, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.manager = mcp_servers.McpManager()

    async def asyncTearDown(self):
        await self.manager.close()

    async def start(self, servers, wait=()):
        self.write_config(servers)
        started = time.monotonic()
        await self.manager.start()
        self.assertLess(time.monotonic() - started, 0.5)  # never waits for servers
        for name in wait:
            await wait_for(lambda: state(self.manager, name) not in ("connecting",), message=f"{name} to settle")

    async def test_echo_server_end_to_end(self):
        await self.start({"echo": echo_entry(timeout=3)}, wait=["echo"])
        manager = self.manager
        self.assertEqual(state(manager, "echo"), "connected", manager.servers["echo"].error)
        status = manager.status()["servers"][0]
        self.assertEqual(status["server_info"]["name"], "echo")
        tools = {tool["name"]: tool for tool in status["tools"]}
        self.assertEqual(tools["echo"]["title"], "Echo text")
        self.assertIn("weird.name with spaces", tools)

        provider = manager.provider(200_000)
        names = [tool["function"]["name"] for tool in provider.tools()]
        self.assertIn("mcp__echo__weird_name_with_spaces", names)
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(len(name) <= 64 for name in names))
        describe = next(t for t in provider.tools() if t["function"]["name"] == "mcp__echo__describe")
        self.assertNotIn("title", describe["function"]["parameters"])
        self.assertEqual(provider.display("mcp__echo__echo"), {"kind": "mcp", "server": "echo", "tool": "echo", "title": "Echo text"})
        self.assertIsNone(provider.display("read_file"))
        notes = provider.instructions()
        self.assertIn("- echo:", notes)
        self.assertIn("Echo server used by Simpld's tests. Be nice.", notes)  # control char stripped

        # Arguments arrive as strings; they are converted and validated against the schema.
        arguments = provider.prepare("mcp__echo__describe", {"flag": "true", "items": "[1, 2]", "options": '{"a": 1}'})
        self.assertEqual(await provider.execute("mcp__echo__describe", arguments, "."), {"content": "True [1, 2] {'a': 1} None"})
        with self.assertRaisesRegex(ValueError, "`a`"):
            provider.prepare("mcp__echo__add", {"a": "1.5", "b": "2"})
        with self.assertRaisesRegex(ValueError, "required"):
            provider.prepare("mcp__echo__add", {"a": "1"})
        with self.assertRaisesRegex(ValueError, "Unknown tool"):
            provider.prepare("mcp__echo__missing", {})
        self.assertEqual(await provider.execute("mcp__echo__weird_name_with_spaces", {}, "."), {"content": "weird"})

        with self.assertRaisesRegex(RuntimeError, "Error executing tool fail"):
            await provider.execute("mcp__echo__fail", {"message": "boom"}, ".")
        picture = await provider.execute("mcp__echo__picture", {}, ".")
        self.assertEqual(picture["content"], "Here is a picture.\n[image omitted: image/png, about 1 KB]\n[resource link: file:///tmp/picture.png]")
        self.assertEqual(await provider.execute("mcp__echo__structured", {}, "."), {"content": "", "structured": {"answer": 42}})
        big = await provider.execute("mcp__echo__big", {"size": 70000}, ".")
        self.assertTrue(big["truncated"])
        self.assertEqual(len(big["content"]), mcp_servers.RESULT_CHARS)

        # A call that outlives the server's timeout is abandoned; the session keeps working.
        with self.assertRaisesRegex(RuntimeError, "didn't finish within 3 seconds"):
            await provider.execute("mcp__echo__slow", {"seconds": 6}, ".")
        self.assertEqual(await provider.execute("mcp__echo__add", {"a": 2, "b": 3}, "."), {"content": "5"})
        # So is a cancelled one (the person pressed stop).
        call = asyncio.ensure_future(provider.execute("mcp__echo__slow", {"seconds": 2}, "."))
        await asyncio.sleep(0.2)
        call.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await call
        self.assertEqual(await provider.execute("mcp__echo__add", {"a": 1, "b": 1}, "."), {"content": "2"})

        # Approval comes only from the person's settings.
        self.assertFalse(provider.auto("mcp__echo__echo", "read_only"))
        self.assertTrue(provider.auto("mcp__echo__echo", "allow_all"))
        self.assertFalse(provider.auto("not_a_tool", "allow_all"))
        self.assertTrue(provider.remember("mcp__echo__echo"))
        self.assertTrue(provider.auto("mcp__echo__echo", "read_only"))
        self.assertFalse(provider.auto("mcp__echo__add", "accept_edits"))
        self.assertEqual(self.read_config()["mcpServers"]["echo"]["autoApprove"], ["echo"])

        # Disabled tools are hidden; a small budget leaves later tools out and says so in status.
        await manager.set_tool("echo", "add", enabled=False)
        self.assertNotIn("mcp__echo__add", [t["function"]["name"] for t in manager.provider(200_000).tools()])
        # Switching a tool off mid-turn applies to the turn's snapshot at once.
        self.assertFalse(provider.auto("mcp__echo__add", "allow_all"))
        with self.assertRaisesRegex(RuntimeError, "turned off add"):
            await provider.execute("mcp__echo__add", {"a": 1, "b": 1}, ".")
        small = manager.provider(700)
        kept = [t["function"]["name"] for t in small.tools()]
        self.assertGreaterEqual(len(kept), 1)
        self.assertLessEqual(sum(len(json.dumps(t)) for t in small.tools()), 700)
        omitted = [t["name"] for t in manager.status()["servers"][0]["tools"] if t["omitted"]]
        self.assertIn("crash", omitted)
        self.assertNotIn("echo", omitted)
        with self.assertRaisesRegex(ValueError, "Unknown tool"):
            small.prepare("mcp__echo__crash", {})

        # tools/list_changed (delivered over subscriptions/listen on the 2026 protocol) re-lists.
        await provider.execute("mcp__echo__grow", {}, ".")
        await wait_for(lambda: any(t["name"] == "extra" for t in manager.servers["echo"].tools), 10, "the new tool")
        self.assertIn("mcp__echo__extra", [t["function"]["name"] for t in manager.provider(200_000).tools()])

        # The server dies mid-session: failed with its stderr, and no restart loop.
        with self.assertRaisesRegex(RuntimeError, "disconnected"):
            await provider.execute("mcp__echo__crash", {}, ".")
        await wait_for(lambda: state(manager, "echo") == "failed", 10, "failed state")
        error = manager.servers["echo"].error
        self.assertIn("stopped unexpectedly", error)
        self.assertIn("crashing on purpose", error)
        with self.assertRaisesRegex(RuntimeError, "isn't available right now"):
            await provider.execute("mcp__echo__echo", {"text": "hi"}, ".")
        await asyncio.sleep(1.5)
        self.assertEqual(state(manager, "echo"), "failed")

    async def test_toggling_during_connect_ends_connected(self):
        await self.start({"echo": echo_entry()})
        manager = self.manager
        # Off and straight back on while the first connection is still starting.
        await asyncio.sleep(0.3)
        await manager.set_enabled("echo", False)
        self.assertEqual(state(manager, "echo"), "disabled")
        await manager.set_enabled("echo", True)
        await wait_for(lambda: state(manager, "echo") != "connecting", message="echo to settle")
        self.assertEqual(state(manager, "echo"), "connected", manager.servers["echo"].error)
        provider = manager.provider(200_000)
        self.assertEqual(await provider.execute("mcp__echo__add", {"a": 2, "b": 2}, "."), {"content": "4"})

        # Off during a reconnect, left off long enough for the old handshake to finish: stays off.
        await manager.reconnect("echo")
        await asyncio.sleep(0.3)
        await manager.set_enabled("echo", False)
        await asyncio.sleep(2.5)
        self.assertEqual(state(manager, "echo"), "disabled")
        self.assertIsNone(manager.servers["echo"].client)
        # A turn that started before the switch can no longer use (or auto-run) the server.
        self.assertFalse(provider.auto("mcp__echo__add", "allow_all"))
        with self.assertRaisesRegex(RuntimeError, "turned off"):
            await provider.execute("mcp__echo__add", {"a": 2, "b": 2}, ".")
        await manager.set_enabled("echo", True)
        await wait_for(lambda: state(manager, "echo") == "connected", message="echo to come back")
        self.assertEqual(await manager.provider(200_000).execute("mcp__echo__add", {"a": 1, "b": 2}, "."), {"content": "3"})

    async def test_import_never_brings_approvals(self):
        await self.start({"kept": {"command": "npx-nope-1", "autoApprove": ["a"], "disabledTools": ["b"], "enabled": False}})
        pasted = {"mcpServers": {
            "kept": {"command": "npx-nope-2", "autoApprove": True, "disabledTools": [], "enabled": True},
            "fresh": {"command": "npx-nope-3", "autoApprove": True}}}
        result = await self.manager.import_json(json.dumps(pasted), overwrite=True)
        self.assertEqual(sorted(result["added"]), ["fresh", "kept"])
        stored = self.read_config()["mcpServers"]
        self.assertNotIn("autoApprove", stored["fresh"])
        self.assertEqual(stored["kept"], {"command": "npx-nope-2", "autoApprove": ["a"], "disabledTools": ["b"], "enabled": False})
        self.assertFalse(self.manager.servers["fresh"].auto("anything"))

        before = (self.home / "mcp.json").read_text(encoding="utf-8")
        clash = {"my server": {"command": "npx"}, "my-server": {"command": "npx"}}
        with self.assertRaisesRegex(ValueError, "my server.*my-server"):
            await self.manager.import_json(json.dumps(clash))
        self.assertEqual((self.home / "mcp.json").read_text(encoding="utf-8"), before)
        self.assertNotIn("my-server", self.manager.servers)

    async def test_secret_urls_stay_out_of_errors_and_logs(self):
        port = free_port()  # nothing listens here
        url = f"http://127.0.0.1:{port}/k/SECRETKEY/mcp?api_key=SECRETKEY"
        with self.assertLogs("simpld.mcp", level="INFO") as logs:
            await self.start({"web": {"url": url}}, wait=["web"])
            await asyncio.sleep(0.2)
        error = self.manager.servers["web"].error
        self.assertEqual(state(self.manager, "web"), "failed")
        self.assertIn("127.0.0.1", error)
        self.assertNotIn("SECRETKEY", error)
        self.assertNotIn("SECRETKEY", "\n".join(logs.output))
        self.assertEqual(mcp_servers.redact_urls("failed for https://u:p@api.x.test/v1/KEY?token=T now"),
                         "failed for https://api.x.test now")
        # Remote read timeouts outlast the per-call timeout, so slow tools time out cleanly.
        srv = mcp_servers._Server("slow", {"url": "https://x.test/mcp", "timeout": 600})
        transport = self.manager._open_remote(srv)
        self.assertGreaterEqual(transport.http_client.timeout.read, 600 + mcp_servers.READ_TIMEOUT_MARGIN)
        await transport.http_client.aclose()

    async def test_status_of_broken_entries_has_contract_types(self):
        await self.start({"strargs": {"command": "npx", "args": "-y x"}, "text": "npx", "both": {"command": "a", "url": 5},
                          "weird": {"url": 5, "type": ["x"], "autoApprove": "all", "disabledTools": "x"}})
        for server in self.manager.status()["servers"]:
            with self.subTest(server=server["name"]):
                self.assertIn(server["transport"], ("stdio", "http", "sse"))
                self.assertIsInstance(server["config"], dict)
                self.assertIs(server["enabled"], False)
                self.assertEqual(server["state"], "failed")
                self.assertIsInstance(server["error"], str)
                self.assertIs(server["auto_approve"], False)
                self.assertIsNone(server["server_info"])
                self.assertEqual(server["tools"], [])
        self.assertEqual(self.manager.status_of(self.manager.servers["strargs"])["config"]["args"], "-y x")  # raw
        with self.assertRaisesRegex(ValueError, "Fix the settings"):
            await self.manager.set_auto_approve("text", True)
        self.assertEqual(self.read_config()["mcpServers"]["text"], "npx")
        self.assertEqual(self.manager.provider(10_000).tools(), [])

    async def test_legacy_protocol_tools_list_changed(self):
        with mock.patch.object(mcp_servers, "CONNECT_MODE", "legacy"):
            await self.start({"echo": echo_entry()}, wait=["echo"])
            self.assertEqual(state(self.manager, "echo"), "connected", self.manager.servers["echo"].error)
            provider = self.manager.provider(200_000)
            self.assertEqual(await provider.execute("mcp__echo__grow", {}, "."), {"content": "grown"})
            await wait_for(lambda: any(t["name"] == "extra" for t in self.manager.servers["echo"].tools), 10, "the new tool")

    async def test_broken_servers_fail_with_reasons(self):
        await self.start({
            "missing": {"command": "npx-does-not-exist-anywhere"},
            "dies": echo_entry("--exit-now"),
            "bad": {"command": 5},
            "off": {**echo_entry(), "enabled": False},
        }, wait=["missing", "dies"])
        servers = self.manager.servers
        self.assertEqual(servers["missing"].state, "failed")
        self.assertIn("couldn't find `npx-does-not-exist-anywhere`", servers["missing"].error)
        self.assertEqual(servers["dies"].state, "failed")
        self.assertIn("refusing to start", servers["dies"].error)
        self.assertEqual(servers["bad"].state, "failed")
        self.assertIn("mcp.json", servers["bad"].error)
        self.assertEqual(servers["off"].state, "disabled")
        self.assertEqual(self.manager.provider(100_000).tools(), [])
        self.assertEqual(self.manager.provider(100_000).instructions(), "")
        await asyncio.sleep(1.5)  # a server that dies at start is not restarted
        self.assertEqual(servers["dies"].state, "failed")
        # The broken entry survives a save untouched.
        await self.manager.set_auto_approve("dies", True)
        self.assertEqual(self.read_config()["mcpServers"]["bad"], {"command": 5})

    async def test_close_leaves_no_processes(self):
        pid_file = self.home / "grandchild.pid"
        await self.start({"echo": echo_entry("--spawn-child", str(pid_file))}, wait=["echo"])
        self.assertEqual(state(self.manager, "echo"), "connected", self.manager.servers["echo"].error)
        grandchild = int(pid_file.read_text())
        family = [p for p in psutil.Process().children(recursive=True)]
        self.assertIn(grandchild, [p.pid for p in family])
        await self.manager.close()
        await wait_for(lambda: not any(p.is_running() and p.status() != psutil.STATUS_ZOMBIE for p in family), 10,
                       "child processes to exit")

    async def test_corrupt_config_does_not_stop_startup(self):
        (self.home / "mcp.json").write_text("{oops", encoding="utf-8")
        await self.manager.start()
        status = self.manager.status()
        self.assertEqual(status["servers"], [])
        self.assertIn("mcp.json.bad", status["error"])


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class RemoteTest(TempHome, unittest.IsolatedAsyncioTestCase):
    """Streamable HTTP and SSE against a real server on 127.0.0.1 (no internet)."""

    async def asyncSetUp(self):
        self.http_port, self.sse_port = free_port(), free_port()
        self.process = subprocess.Popen([sys.executable, REMOTE, str(self.http_port), str(self.sse_port), "secret"],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.addCleanup(self.stop_server)
        for port in (self.http_port, self.sse_port):
            await wait_for(lambda: self.listening(port), 20, f"port {port}")
        self.manager = mcp_servers.McpManager()
        await self.manager.start()

    def listening(self, port):
        with socket.socket() as sock:
            sock.settimeout(0.2)
            return sock.connect_ex(("127.0.0.1", port)) == 0

    def stop_server(self):
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait(10)

    async def asyncTearDown(self):
        await self.manager.close()

    async def test_remote_servers(self):
        manager = self.manager
        url = f"http://127.0.0.1:{self.http_port}/mcp"
        await manager.add("web", {"url": url})
        await wait_for(lambda: state(manager, "web") != "connecting", message="web to settle")
        self.assertEqual(state(manager, "web"), "needs_auth")
        self.assertIn("needs a key", manager.servers["web"].error)
        self.assertFalse(manager.status()["servers"][0]["auth"]["can_sign_in"])  # it offers no sign-in

        await manager.replace("web", {"type": "http", "url": url, "headers": {"Authorization": "Bearer secret"}})
        await manager.add("events", {"type": "sse", "url": f"http://127.0.0.1:{self.sse_port}/sse",
                                     "headers": {"Authorization": "Bearer secret"}})
        await wait_for(lambda: state(manager, "web") != "connecting" and state(manager, "events") != "connecting",
                       message="remote servers to connect")
        self.assertEqual(state(manager, "web"), "connected", manager.servers["web"].error)
        self.assertEqual(state(manager, "events"), "connected", manager.servers["events"].error)
        provider = manager.provider(100_000)
        self.assertEqual(await provider.execute("mcp__web__shout", {"text": "hi"}, "."), {"content": "HI"})
        self.assertEqual(await provider.execute("mcp__events__shout", {"text": "yo"}, "."), {"content": "YO"})

        # A slow remote tool is a timeout, not a lost connection, and the session keeps working.
        await manager.add("quick", {"url": url, "headers": {"Authorization": "Bearer secret"}, "timeout": 1})
        await wait_for(lambda: state(manager, "quick") == "connected", message="quick to connect")
        provider = manager.provider(100_000)
        with self.assertRaisesRegex(RuntimeError, "didn't finish within 1 second,"):
            await provider.execute("mcp__quick__nap", {"seconds": 3}, ".")
        self.assertEqual(state(manager, "quick"), "connected")
        self.assertEqual(await provider.execute("mcp__quick__shout", {"text": "ok"}, "."), {"content": "OK"})

        # The server goes away: the next call notices, and Simpld keeps retrying with a backoff.
        self.stop_server()
        with self.assertRaises(RuntimeError):
            await provider.execute("mcp__web__shout", {"text": "hi"}, ".")
        await wait_for(lambda: state(manager, "web") == "failed", 15, "web to fail")
        self.assertIn("try again", manager.servers["web"].error)


class RouterTest(TempHome, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.manager = mcp_servers.McpManager()
        await self.manager.start()
        app = FastAPI()
        app.include_router(mcp_servers.router(self.manager))
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    async def asyncTearDown(self):
        await self.http.aclose()
        await self.manager.close()

    async def test_routes(self):
        http = self.http
        listing = (await http.get("/api/mcp")).json()
        self.assertEqual(listing["servers"], [])
        self.assertTrue(listing["config_path"].endswith("mcp.json"))

        response = await http.post("/api/mcp/servers", json={"name": "echo", "config": echo_entry()})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["state"], "connecting")
        self.assertEqual(response.json()["transport"], "stdio")
        self.assertEqual((await http.post("/api/mcp/servers", json={"name": "echo", "config": echo_entry()})).status_code, 409)
        bad = await http.post("/api/mcp/servers", json={"name": "web", "config": {"url": "ftp://x"}})
        self.assertEqual(bad.status_code, 400)
        self.assertIn("https://", bad.json()["detail"])
        self.assertEqual((await http.post("/api/mcp/servers", json={"name": "a b", "config": echo_entry()})).status_code, 400)
        await wait_for(lambda: state(self.manager, "echo") == "connected", message="echo to connect")

        tool = (await http.put("/api/mcp/servers/echo/tools/weird.name with spaces", json={"auto": True, "enabled": False})).json()
        weird = next(t for t in tool["tools"] if t["name"] == "weird.name with spaces")
        self.assertEqual((weird["auto"], weird["enabled"]), (True, False))
        self.assertTrue((await http.put("/api/mcp/servers/echo/auto_approve", json={"value": True})).json()["auto_approve"])
        # Turning one tool's auto off while the whole server is auto-approved keeps the others.
        server = (await http.put("/api/mcp/servers/echo/tools/echo", json={"auto": False})).json()
        autos = {t["name"]: t["auto"] for t in server["tools"]}
        self.assertFalse(autos["echo"])
        self.assertTrue(autos["add"])
        self.assertFalse(server["auto_approve"])

        replaced = await http.put("/api/mcp/servers/echo", json={"config": {**echo_entry(), "timeout": 5, "autoApprove": True}})
        self.assertEqual(replaced.status_code, 200, replaced.text)
        stored = self.read_config()["mcpServers"]["echo"]
        self.assertEqual(stored["timeout"], 5)
        self.assertIn("weird.name with spaces", stored["autoApprove"])  # kept, not replaced by the body
        self.assertEqual(stored["disabledTools"], ["weird.name with spaces"])
        self.assertEqual(replaced.json()["state"], "connecting")
        await wait_for(lambda: state(self.manager, "echo") == "connected", message="echo to reconnect")

        self.assertEqual((await http.put("/api/mcp/servers/echo/enabled", json={"value": False})).json()["state"], "disabled")
        self.assertFalse(self.read_config()["mcpServers"]["echo"]["enabled"])
        self.assertEqual((await http.put("/api/mcp/servers/echo/enabled", json={"value": True})).json()["state"], "connecting")
        self.assertEqual((await http.post("/api/mcp/servers/echo/reconnect")).json()["state"], "connecting")
        await wait_for(lambda: state(self.manager, "echo") == "connected", message="echo after reconnect")

        pasted = json.dumps({"mcpServers": {"echo": {"command": "npx-nope"}, "remote": {"url": "https://x.test/mcp"}}})
        imported = (await http.post("/api/mcp/import", json={"json": pasted})).json()
        self.assertEqual(imported, {"added": ["remote"], "skipped": ["echo"]})
        self.assertEqual(self.read_config()["mcpServers"]["echo"]["args"], [ECHO])
        self.assertEqual(state(self.manager, "remote"), "connecting")
        await http.put("/api/mcp/servers/remote/enabled", json={"value": False})  # no network in tests
        imported = (await http.post("/api/mcp/import", json={"json": json.dumps({"echo": {"command": "npx-nope", "enabled": False}}),
                                                              "overwrite": True})).json()
        self.assertEqual(imported, {"added": ["echo"], "skipped": []})
        self.assertEqual(self.read_config()["mcpServers"]["echo"]["command"], "npx-nope")
        self.assertEqual((await http.post("/api/mcp/import", json={"json": "{"})).status_code, 400)

        self.assertEqual((await http.delete("/api/mcp/servers/echo")).json(), {"removed": "echo"})
        self.assertNotIn("echo", self.read_config()["mcpServers"])
        missing = await http.delete("/api/mcp/servers/echo")
        self.assertEqual(missing.status_code, 404)
        self.assertIn("echo", missing.json()["detail"])
        self.assertEqual((await http.post("/api/mcp/servers/nope/reconnect")).status_code, 404)
        self.assertEqual([s["name"] for s in (await http.get("/api/mcp")).json()["servers"]], ["remote"])


if __name__ == "__main__":
    unittest.main()
