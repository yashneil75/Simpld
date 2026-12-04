import json
import unittest
from unittest.mock import patch

from backend import tool_chat, web_tools


class WebToolsTest(unittest.TestCase):
    def test_parses_qwen_coder_xml_calls(self):
        for text in [
            '<tool_call><function=search_web><parameter=query>hello</parameter></function></tool_call>',
            '<tool_call>\n<function=search_web>\n<parameter=query>hello</parameter>\n</function>\n</tool_call>',
        ]:
            call = tool_chat.parse_calls(text)[0]
            self.assertEqual(call["function"]["name"], "search_web")
            self.assertEqual(call["arguments"], {"query": "hello"})

    def test_multiple_calls_and_literal_url_query(self):
        text = '<tool_call><function=web_fetch><parameter=url>https://example.com/?a=1&b=2</parameter></function></tool_call>'
        calls = tool_chat.parse_calls(text + text)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]['arguments']['url'], 'https://example.com/?a=1&b=2')
        self.assertNotEqual(calls[0]['id'], calls[1]['id'])

    def test_rejects_json_incomplete_and_malformed_calls(self):
        for text in [
            '<tool_call>{"name":"search_web","arguments":{"query":"hello"}}</tool_call>',
            '<tool_call><function=search_web>',
            '<tool_call><function=search_web><parameter=query>hello</function></tool_call>',
            '<tool_call><function=search_web><parameter=query>a</parameter><parameter=query>b</parameter></function></tool_call>',
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                tool_chat.parse_calls(text)

    def test_parses_minicpm_calls(self):
        text = ('Sure.\n<function name="write_file"><param name="path">a.txt</param>\n'
                '<param name="content"><![CDATA[x < 1 & </param>\n]]></param></function>'
                '<function name="search_web"><param name="query"> cats </param></function>')
        calls = tool_chat.parse_calls(text, 'minicpm5')
        self.assertEqual([call['function']['name'] for call in calls], ['write_file', 'search_web'])
        self.assertEqual(calls[0]['arguments'], {'path': 'a.txt', 'content': 'x < 1 & </param>\n'})
        self.assertEqual(calls[1]['arguments'], {'query': 'cats'})
        self.assertEqual(tool_chat.strip_calls(text, 'minicpm5'), 'Sure.\n')
        self.assertEqual(tool_chat.parse_calls('<think><function name="x"></function></think>Hi', 'minicpm5'), [])
        for bad in ['<function name="x"><param name="a">1', '<function name="x">junk</function>']:
            with self.assertRaises(ValueError):
                tool_chat.parse_calls(bad, 'minicpm5')
        # Qwen models never treat MiniCPM-style text as a call.
        self.assertEqual(tool_chat.parse_calls(text), [])

    def test_reasoning_is_not_executed(self):
        self.assertEqual(tool_chat.parse_calls('<think><tool_call>example</tool_call></think>Answer'), [])
        self.assertEqual(tool_chat.parse_calls('<think><tool_call>example'), [])

    def test_rejects_private_urls_and_unknown_tools(self):
        with patch.object(web_tools.socket, "getaddrinfo", return_value=[(0, 0, 0, '', ('127.0.0.1', 80))]):
            with self.assertRaises(ValueError):
                web_tools.public_url('http://localhost/')
        for url in ['file:///etc/passwd', 'https://user:pass@example.com', 'http://example.com:8000']:
            with self.assertRaises(ValueError):
                web_tools.public_url(url)
        with self.assertRaises(ValueError):
            web_tools.execute('shell', {'command': 'echo hello'})

    def test_extracts_visible_html(self):
        parser = web_tools.PageText()
        parser.feed('<h1>Title</h1><script>hidden</script><p>Hello &amp; world</p>')
        text = ''.join(parser.parts)
        self.assertIn('Hello & world', text)
        self.assertNotIn('hidden', text)


class ToolChatTest(unittest.IsolatedAsyncioTestCase):
    async def test_tool_example_in_reasoning_does_not_execute(self):
        class Manager:
            async def tokens(self, history, **kwargs):
                yield '<think>Example: <tool_'
                yield 'call>not a real call</tool_call></think>Answer'
        with patch.object(web_tools, 'execute') as execute:
            events = [event async for event in tool_chat.events(Manager(), [], 'medium', [], [])]
        execute.assert_not_called()
        self.assertIn('Answer', ''.join(event.get('token', '') for event in events))

    async def test_split_call_is_hidden_and_result_used_for_answer(self):
        class Manager:
            calls = 0
            async def tokens(self, history, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    for token in ['<think>search</think>', '<tool_', 'call><function=search_web><parameter=query>test</parameter></function></tool_call>']:
                        yield token
                else:
                    self.history = history
                    yield '<think>done</think>Answer'
        manager = Manager()
        activity, history = [], []
        with patch.object(web_tools, 'execute', return_value={'results': []}):
            events = [event async for event in tool_chat.events(manager, [{'role':'user','content':'test'}], 'medium', activity, history)]
        self.assertEqual(activity[0]['status'], 'done')
        self.assertEqual(history[-1]['role'], 'tool')
        self.assertTrue(any(event.get('reset') for event in events))
        self.assertEqual(activity[0]['type'], 'message')
        self.assertEqual(activity[0]['content'], '<think>search</think>')
        self.assertEqual(activity[1]['name'], 'search_web')
        self.assertFalse(any('<tool_' in event.get('token', '') for event in events))
        self.assertEqual(events[-1]['token'], '<think>done</think>Answer')

    async def test_minicpm_call_is_hidden_and_executed(self):
        name = 'MiniCPM5-15B-A2.5B'

        class Manager:
            calls = 0
            def __init__(self):
                self.name = name
            async def tokens(self, history, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    for token in ['<think>look</think>Checking.\n<func', 'tion name="search_web"><param name="query">',
                                  'test</param></function>']:
                        yield token
                else:
                    yield 'Answer'
        activity, history = [], []
        with patch.object(web_tools, 'execute', return_value={'results': []}) as execute:
            events = [event async for event in tool_chat.events(Manager(), [], 'medium', activity, history)]
        execute.assert_called_once()
        self.assertEqual(history[0]['content'], '<think>look</think>Checking.\n')
        self.assertFalse(any('<func' in event.get('token', '') for event in events))
        self.assertEqual(events[-1]['token'], 'Answer')

    async def test_tool_rounds_are_not_limited(self):
        class Manager:
            calls = 0
            async def tokens(self, history, **kwargs):
                self.calls += 1
                if self.calls <= 20:
                    yield '<tool_call><function=search_web><parameter=query>more</parameter></function></tool_call>'
                else:
                    yield 'Done.'
        manager, activity, history = Manager(), [], []
        with patch.object(web_tools, 'execute', return_value={'results': []}):
            events = [event async for event in tool_chat.events(manager, [], 'medium', activity, history)]
        self.assertEqual(manager.calls, 21)
        self.assertEqual(sum(1 for entry in activity if entry.get('name') == 'search_web'), 20)
        self.assertEqual(events[-1]['token'], 'Done.')

    async def test_repeated_identical_call_gets_a_gentle_note(self):
        class Manager:
            calls = 0
            async def tokens(self, history, **kwargs):
                self.calls += 1
                if self.calls <= 3:
                    yield '<tool_call><function=search_web><parameter=query>same</parameter></function></tool_call>'
                else:
                    yield 'Done.'
        activity, history = [], []
        with patch.object(web_tools, 'execute', return_value={'results': []}):
            _ = [event async for event in tool_chat.events(Manager(), [], 'medium', activity, history)]
        results = [json.loads(item['content']) for item in history if item['role'] == 'tool']
        self.assertNotIn('note', results[0])
        self.assertNotIn('note', results[1])
        self.assertIn('3 times', results[2]['note'])
        # The person still sees the plain result.
        self.assertNotIn('note', [entry for entry in activity if entry.get('name')][2]['result'])

    async def test_repeating_text_is_paused_and_nudged(self):
        loop = 'I should double check the answer once more. ' * 12

        class Manager:
            calls = 0
            async def tokens(self, history, **kwargs):
                self.calls += 1
                self.history = [dict(message) for message in history]
                if self.calls == 1:
                    for index in range(0, len(loop), 10):
                        yield loop[index:index + 10]
                    self.finished_loop = True
                else:
                    yield 'The answer is 4.'
        manager, activity = Manager(), []
        events = [event async for event in tool_chat.events(manager, [{'role': 'user', 'content': '2+2?'}], 'medium', activity, [])]
        self.assertFalse(getattr(manager, 'finished_loop', False))  # generation was stopped early
        self.assertEqual(manager.history[-1], {'role': 'user', 'content': tool_chat.REPEATED_TEXT_NOTE})
        self.assertEqual(manager.history[-2]['content'].count('double check'), 1)
        self.assertEqual(activity[0]['content'].count('double check'), 1)
        self.assertEqual(events[-1]['token'], 'The answer is 4.')

    async def test_model_that_keeps_looping_is_stopped_kindly(self):
        class Manager:
            async def tokens(self, history, **kwargs):
                yield 'Thinking about the same thing again. ' * 12
        with self.assertRaisesRegex(RuntimeError, 'kept repeating itself'):
            _ = [event async for event in tool_chat.events(Manager(), [], 'medium', [], [])]

    def test_repetition_ignores_normal_structure(self):
        self.assertIsNone(tool_chat.repetition('Title\n' + '=' * 300 + '\nBody text.'))
        self.assertIsNone(tool_chat.repetition(''.join(f'| row {i} | value {i * 7} |\n' for i in range(50))))
        self.assertIsNotNone(tool_chat.repetition('Wait, let me reconsider the approach.\nok\n' * 6))

    async def test_tool_failure_returns_to_model(self):
        class Manager:
            calls = 0
            async def tokens(self, history, **kwargs):
                self.calls += 1
                yield '<tool_call><function=web_fetch><parameter=url>https://example.com</parameter></function></tool_call>' if self.calls == 1 else 'Could not fetch.'
        activity, history = [], []
        with patch.object(web_tools, 'execute', side_effect=ValueError('blocked')):
            _ = [event async for event in tool_chat.events(Manager(), [], 'medium', activity, history)]
        self.assertEqual(activity[0]['status'], 'error')
        self.assertIn('blocked', history[-1]['content'])
