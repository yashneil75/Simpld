"""Code map: definitions, call links, size-aware rendering, and the agent tool."""

import asyncio
import tempfile
import textwrap
import unittest
from pathlib import Path

from backend import code_map, local_tools, tool_chat

FILES = {
    "pkg/store.py": """
        class Store:
            def load(self, key):
                return self._read(key)

            def _read(self, key):
                return key
    """,
    "pkg/service.py": """
        from pkg.helpers import tidy

        def handle(store, key):
            items = []
            items.append(key)          # list.append: must not link anywhere
            return tidy(store.load(key))

        def orphan():
            return unrelated()         # never imported: must not link
    """,
    "pkg/helpers.py": """
        def tidy(value):
            return value

        def unrelated():
            return 1

        def append(value):
            return value
    """,
    "web/App.jsx": """
        import { Button } from './Button';
        export default function App() {
          const onClick = () => api.save();
          return <main><Button onClick={onClick} /><label>Hi</label></main>;
        }
    """,
    "web/Button.jsx": """
        export function Button({ onClick }) { return <button onClick={onClick} />; }
    """,
    "web/api.js": """
        export const api = {
          save: () => fetch('/save'),
        };
        function save() { return 1; }
    """,
    "node_modules/dep/index.js": "export function hidden() {}",
}


def labels(items):
    return sorted(items)


class CodeMapTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for name, body in FILES.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")
        self.map = code_map.build(self.root)
        self.symbols = {f"{s.file}:{s.label}": s for s in self.map.symbols}

    def callers(self, key):
        return labels(self.map.callers.get(self.symbols[key].key, []))

    def test_folders_files_and_definitions(self):
        self.assertIn("pkg/store.py:Store.load", self.symbols)
        self.assertEqual(self.symbols["pkg/store.py:Store.load"].kind, "method")
        self.assertEqual(self.symbols["pkg/store.py:Store.load"].line, 2)
        self.assertIn("web/App.jsx:onClick", self.symbols)     # arrow function bound to a name
        self.assertFalse(any(path.startswith("node_modules") for path in {f.path for f in self.map.files}))

    def test_calls_link_through_receivers_and_imports(self):
        self.assertEqual(self.callers("pkg/store.py:Store.load"), ["service.handle"])  # store.load → Store
        self.assertEqual(self.callers("pkg/store.py:Store._read"), ["store.Store.load"])  # self._read
        self.assertEqual(self.callers("pkg/helpers.py:tidy"), ["service.handle"])  # imported bare call
        self.assertEqual(self.callers("pkg/helpers.py:unrelated"), [])  # not imported
        self.assertEqual(self.callers("pkg/helpers.py:append"), [])  # items.append is a list method

    def test_jsx_components_link_and_html_tags_do_not(self):
        self.assertEqual(self.callers("web/Button.jsx:Button"), ["App.App"])
        self.assertEqual(self.callers("web/api.js:save"), ["App.onClick"])  # api.save → api.js
        self.assertNotIn("label", {s.name for s in self.map.symbols})

    def test_render_fits_budget_and_keeps_most_used_code(self):
        full = code_map.render(self.map, budget=10**9)
        self.assertIn("Store.load(self, key) :2  <- service.handle  -> Store._read", full)
        small = code_map.render(self.map, budget=len(full) // 2)
        self.assertLessEqual(len(small), len(full) // 2)
        self.assertIn("Store.load", small)          # called, so it survives
        tiny = code_map.render(self.map, budget=400)
        self.assertLessEqual(len(tiny), 400)

    def test_strict_query_keeps_matches_and_their_neighbours(self):
        text = code_map.render(self.map, budget=10**9, focus="tidy", strict=True)
        self.assertIn("tidy(value)", text)
        self.assertIn("handle(store, key)", text)   # caller of tidy
        self.assertNotIn("Button", text)
        self.assertNotIn("unrelated", text)

    def test_system_snapshot_is_stable_and_skips_missing_projects(self):
        first = code_map.system_map(self.root, "store")
        (self.root / "pkg/extra.py").write_text("def added():\n    pass\n", encoding="utf-8")
        self.assertEqual(code_map.system_map(self.root, "store"), first)  # same chat, same text
        self.assertIn("added", code_map.system_map(self.root, "another chat"))
        self.assertEqual(code_map.system_map(self.root / "missing"), "")

    def test_path_must_stay_inside_project(self):
        with self.assertRaises(ValueError):
            code_map.build(self.root, "..")
        only = code_map.build(self.root, "web")
        self.assertTrue(all(f.path.startswith("web/") for f in only.files))

    def test_map_reaches_the_system_prompt(self):
        seen = []

        class Manager:
            async def tokens(self, history, **kwargs):
                seen.append(history[0])
                yield "Done."

        async def run():
            messages = [{"role": "user", "content": "where is the store loaded?"}]
            return [event async for event in tool_chat.events(Manager(), messages, "medium", [], [], project=str(self.root))]

        asyncio.run(run())
        self.assertEqual(seen[0]["role"], "system")
        self.assertIn("Project code map", seen[0]["content"])
        self.assertIn("Store.load", seen[0]["content"])
        self.assertIn("new_code_map", seen[0]["content"])

    def test_tool_is_read_only_and_returns_a_fresh_map(self):
        for mode in local_tools.AUTO:
            self.assertIn("new_code_map", local_tools.AUTO[mode])
        local_tools.validate("new_code_map", {})
        result = asyncio.run(local_tools.execute("new_code_map", {"query": "Button"}, str(self.root)))
        self.assertEqual(result["files"], 6)
        self.assertIn("Button(", result["map"])
        self.assertIn("App()", result["map"])        # calls Button
        self.assertNotIn("Store", result["map"])


if __name__ == "__main__":
    unittest.main()
