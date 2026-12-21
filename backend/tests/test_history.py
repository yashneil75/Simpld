"""Conversation isolation and stream cleanup through the API."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from backend import app as backend
from backend import config
from backend.model import ModelManager, Phase
from backend.store import Store


class HistoryTest(unittest.IsolatedAsyncioTestCase):
    async def test_permission_endpoint_only_resolves_active_requests_once(self):
        decision = asyncio.get_running_loop().create_future()
        run = backend.ChatRun(None, [], approvals={'test-request': decision})
        with patch.object(backend, '_active_chat', run):
            missing = await self.client.post('/api/permissions/stale', json={'allow': True})
            self.assertEqual(missing.status_code, 409)
            response = await self.client.post('/api/permissions/test-request', json={'allow': False})
            self.assertEqual(response.status_code, 200)
            self.assertFalse(decision.result())
            replay = await self.client.post('/api/permissions/test-request', json={'allow': True})
            self.assertEqual(replay.status_code, 409)

    async def test_permission_mode_is_validated_and_saved(self):
        invalid = await self.client.put('/api/settings/permission_mode', json={'value': 'invalid'})
        self.assertEqual(invalid.status_code, 400)
        await self.client.put('/api/settings/permission_mode', json={'value': 'accept_edits'})
        settings = (await self.client.get('/api/settings')).json()
        self.assertEqual(settings['permission_mode'], 'accept_edits')
        self.assertNotIn('speculative_mode', settings)

    async def test_eco_mode_is_validated_saved_and_reported(self):
        invalid = await self.client.put('/api/settings/eco_mode', json={'value': 'yes'})
        self.assertEqual(invalid.status_code, 400)
        enabled = await self.client.put('/api/settings/eco_mode', json={'value': True})
        self.assertEqual(enabled.status_code, 200)
        self.assertTrue((await self.client.get('/api/settings')).json()['eco_mode'])
        self.assertTrue(backend.manager.eco_mode)
        # A busy switch reports 409 and leaves the saved setting alone.
        with patch.object(backend.manager, "set_eco_mode", AsyncMock(side_effect=RuntimeError("busy"))):
            busy = await self.client.put('/api/settings/eco_mode', json={'value': False})
        self.assertEqual(busy.status_code, 409)
        self.assertTrue((await self.client.get('/api/settings')).json()['eco_mode'])
        disabled = await self.client.put('/api/settings/eco_mode', json={'value': False})
        self.assertEqual(disabled.status_code, 200)
        self.assertFalse((await self.client.get('/api/settings')).json()['eco_mode'])
        self.assertFalse(backend.manager.eco_mode)

    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(Path(temp.name) / "test.db")
        store.ensure_project("first")
        values = patch.multiple(
            backend, store=store, _project="first", _conversation=None,
            _active_chat=None, _session_revision=0,
        )
        values.start()
        self.addCleanup(values.stop)
        # The app starts on the last model saved in the real data folder; these
        # tests speak Qwen's tool-call format, so pin a Qwen model.
        model = patch.object(backend.manager, "name", config.DEFAULT_MODEL)
        model.start()
        self.addCleanup(model.stop)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=backend.app),
            base_url="http://127.0.0.1",
        )
        self.addAsyncCleanup(self.client.aclose)

    async def test_context_follows_the_persisted_conversation(self):
        seen = []

        async def tokens(history, **_options):
            seen.append([message["content"] for message in history if message['role'] != 'system'])
            yield "reply"

        with patch.object(backend.manager, "tokens", tokens):
            first = await self.client.post("/api/chat", json={"content": "first prompt"})
            await self.client.post("/api/projects/open", json={"path": "second"})
            await self.client.post("/api/chat", json={"content": "second prompt"})
            first_id = first.json()["conversation"]
            await self.client.post(f"/api/conversations/{first_id}/open")
            streamed = await self.client.post("/api/chat/stream", json={"content": "continuation"})

        self.assertEqual(seen, [["first prompt"], ["second prompt"], ["first prompt", "reply", "continuation"]])
        self.assertIn("data: [DONE]", streamed.text)
        snapshot = (await self.client.get("/api/session")).json()
        self.assertEqual(snapshot["currentChat"], first_id)
        self.assertEqual(snapshot["messages"][-1]["content"], "reply")

    async def test_missing_chat_and_stale_prompt_preserve_current_project(self):
        missing = await self.client.post("/api/conversations/999/open")
        self.assertEqual(missing.status_code, 404)
        await self.client.post("/api/projects/open", json={"path": "second"})
        stale = await self.client.post("/api/chat", json={"content": "old prompt", "revision": 0})
        self.assertEqual(stale.status_code, 409)
        snapshot = (await self.client.get("/api/session")).json()
        self.assertEqual(snapshot["currentProject"], "second")
        self.assertEqual(snapshot["messages"], [])

    async def test_draft_folder_can_change_until_the_first_message(self):
        previous = backend.store.new_conversation("second")
        backend.store.append(previous, {"role": "user", "content": "Earlier chat"})
        chosen = await self.client.post("/api/projects/open", json={"path": "second", "draft_revision": 0})
        self.assertEqual(chosen.status_code, 200)
        self.assertEqual(chosen.json(), {"current": "second", "conversation": None})
        snapshot = (await self.client.get("/api/session")).json()
        self.assertEqual(snapshot["messages"], [])

        async def tokens(_history, **_options):
            yield "reply"

        with patch.object(backend.manager, "tokens", tokens):
            sent = await self.client.post("/api/chat", json={"content": "First message", "revision": snapshot["revision"]})
        self.assertEqual(sent.status_code, 200)
        rejected = await self.client.post("/api/projects/open", json={"path": "third", "draft_revision": snapshot["revision"]})
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(backend.store.project_of(sent.json()["conversation"]), "second")

        await self.client.post("/api/conversations/new")
        stale = await self.client.post("/api/projects/open", json={"path": "third", "draft_revision": snapshot["revision"]})
        self.assertEqual(stale.status_code, 409)
        draft = (await self.client.get("/api/session")).json()
        chosen = await self.client.post("/api/projects/open", json={"path": "third", "draft_revision": draft["revision"]})
        self.assertEqual(chosen.status_code, 200)

    async def test_stream_close_saves_partial_and_releases_generation(self):
        async def tokens(_history, **_options):
            yield "partial"
            await asyncio.Event().wait()

        with patch.object(backend.manager, "tokens", tokens):
            response = await backend.chat_stream(backend.ChatBody(content="prompt"))
            sent = []

            async def disconnect_send(event):
                sent.append(event)
                if event["type"] == "http.response.body" and b'partial' in event.get('body', b''):
                    raise OSError("client disconnected")

            with self.assertRaises(OSError):
                await response.stream_response(disconnect_send)
        self.assertIn(b"partial", sent[-1]["body"])
        self.assertIsNone(backend._active_chat)
        snapshot = (await self.client.get("/api/session?settled=true")).json()
        self.assertEqual([msg["content"] for msg in snapshot["messages"]], ["prompt", "partial"])

    async def test_navigation_during_stream_keeps_response_in_original_chat(self):
        async def tokens(_history, **_options):
            yield 'First part. '
            yield 'Last part.'

        with patch.object(backend.manager, 'tokens', tokens), patch.object(backend.manager, 'phase', Phase.READY):
            response = await backend.chat_stream(backend.ChatBody(content='Keep working'))
            events = response.body_iterator
            metadata = json.loads((await anext(events))[6:])
            original = metadata['conversation']
            self.assertEqual(metadata['project'], 'first')
            self.assertIn(original, [chat['id'] for chat in metadata['chats']])
            self.assertIn('First part.', await anext(events))
            await self.client.post('/api/projects/open', json={'path': 'second'})
            snapshot = (await self.client.get('/api/session')).json()
            self.assertEqual(snapshot['messages'], [])
            self.assertEqual(backend._active_chat.conversation, original)
            await self.client.post(f'/api/conversations/{original}/open')
            self.assertIn('Last part.', await anext(events))
            # Finish while viewing another project. The answer still belongs
            # to its original chat and must be present when that chat reopens.
            await self.client.post('/api/projects/open', json={'path': 'second'})
            remaining = [event async for event in events]
            self.assertIn('data: [DONE]\n\n', remaining)
            self.assertEqual((await self.client.get('/api/session')).json()['messages'], [])
            await self.client.post(f'/api/conversations/{original}/open')
            snapshot = (await self.client.get('/api/session')).json()
            self.assertEqual(snapshot['messages'][-1]['content'], 'First part. Last part.')
            self.assertIsNone(backend._active_chat)

    async def test_load_or_generation_errors_surface_over_sse(self):
        async def tokens(_history, **_options):
            raise RuntimeError("load failed")
            yield

        with patch.object(backend.manager, "tokens", tokens):
            with self.assertLogs("simpld.backend", level="ERROR"):
                response = await self.client.post("/api/chat/stream", json={"content": "prompt"})
        self.assertIn('data: {"error": "load failed"}', response.text)
        self.assertIsNone(backend._active_chat)

    async def test_reasoning_streams_and_is_saved_for_the_thinking_dropdown(self):
        runtime = ModelManager()
        self.addAsyncCleanup(runtime.close)

        def server(request):
            deltas = [{"reasoning_content": "Working through it"}, {"content": "The answer"}]
            chunks = [{"choices": [{"index": 0, "delta": delta}]} for delta in deltas]
            chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
            return httpx.Response(200, content="".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
                                  + "data: [DONE]\n\n")

        # A llama-server that is already running.
        runtime._process = SimpleNamespace(poll=lambda: None, terminate=lambda: None, wait=lambda *_: 0)
        runtime._client = httpx.AsyncClient(base_url="http://llama", transport=httpx.MockTransport(server))
        runtime.phase = Phase.READY
        with patch.object(backend, "manager", runtime):
            response = await self.client.post("/api/chat/stream", json={"content": "prompt"})
        tokens = [
            json.loads(line[5:])["token"]
            for line in response.text.splitlines()
            if line.startswith("data:") and line != "data: [DONE]"
            and '"token"' in line
        ]
        self.assertEqual(tokens, ["<think>\nWorking through it", "</think>The answer"])
        snapshot = (await self.client.get("/api/session")).json()
        self.assertEqual(snapshot["messages"][-1]["content"], "".join(tokens))

    async def test_reasoning_level_reaches_generation_and_rejects_invalid_values(self):
        seen = []

        async def tokens(_history, reasoning_level, **_options):
            seen.append(reasoning_level)
            yield "reply"

        with patch.object(backend.manager, "tokens", tokens):
            response = await self.client.post("/api/chat/stream", json={"content": "prompt", "reasoning_level": "xhigh"})
            self.assertEqual(response.status_code, 200)
            response = await self.client.post("/api/chat", json={"content": "prompt", "reasoning_level": "low"})
            self.assertEqual(response.status_code, 200)
            response = await self.client.post("/api/chat", json={"content": "prompt", "reasoning_level": "invalid"})
            self.assertEqual(response.status_code, 422)
        self.assertEqual(seen, ["xhigh", "low"])

    async def test_web_tools_stream_persist_and_replay_results(self):
        from backend import web_tools
        seen = []

        async def tokens(history, **options):
            seen.append([dict(message) for message in history])
            self.assertEqual(options["tools"][0]["function"]["name"], "search_web")
            if len(seen) == 1:
                yield '<tool_call><function=search_web><parameter=query>test query</parameter></function></tool_call>'
            else:
                yield 'Answer with [source](https://example.com).'

        with patch.object(backend.manager, "tokens", tokens), patch.object(web_tools, "execute", return_value={"results": []}):
            response = await self.client.post('/api/chat/stream', json={"content": "Search the web"})
            self.assertIn('"status": "running"', response.text)
            self.assertIn('"status": "done"', response.text)
            snapshot = (await self.client.get('/api/session')).json()
            message = snapshot['messages'][-1]
            self.assertEqual(message['tool_runs'][0]['status'], 'done')
            self.assertEqual(message['tool_history'][-1]['role'], 'tool')
            await self.client.post('/api/chat', json={"content": "Follow up"})
        self.assertTrue(any(message['role'] == 'tool' for message in seen[-1]))
        self.assertNotIn('<tool_call>', snapshot['messages'][-1]['content'])

    async def test_date_context_and_work_duration_are_saved(self):
        seen = []
        async def tokens(history, **options):
            seen.extend(history)
            yield 'Final answer'
        with patch.object(backend.manager, 'tokens', tokens):
            response = await self.client.post('/api/chat/stream', json={'content': 'Date?', 'current_date': '2026-11-22'})
        self.assertEqual(seen[0]['role'], 'system')
        # The system prompt leads, then memory (so the cached prefix lasts), then the date.
        self.assertTrue(seen[0]['content'].startswith('You are Simpld'))
        self.assertLess(seen[0]['content'].index('# Memory'), seen[0]['content'].index('Current date'))
        self.assertIn('Current date: 2026-11-22.', seen[0]['content'])
        self.assertIn('Current project directory: first.', seen[0]['content'])
        self.assertIn('"work_seconds":', response.text)
        snapshot = (await self.client.get('/api/session')).json()
        self.assertGreaterEqual(snapshot['messages'][-1]['work_seconds'], 0)
