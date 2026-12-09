import tempfile
import unittest
from pathlib import Path

from backend import changes, tool_chat
from backend.store import Store


class ChangesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.store = Store(self.root / "conversations.db")
        self.chat = self.store.new_conversation(self.project)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, text):
        path = self.project / name
        changes.record(self.store, self.chat, path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")
        return path

    def test_diffs_net_change_from_first_snapshot(self):
        (self.project / "app.py").write_text("a\nb\nc\n", encoding="utf-8", newline="")
        self.write("app.py", "a\nB\nc\n")
        self.write("app.py", "a\nB\nc\nd\n")  # second write keeps the first snapshot
        [file] = changes.summary(self.store, self.chat, str(self.project))
        self.assertEqual((file["name"], file["status"], file["additions"], file["deletions"]), ("app.py", "modified", 2, 1))
        self.assertIn("-b\n", file["diff"])
        self.assertIn("+B\n", file["diff"])
        self.assertTrue(file["diff"].startswith("@@"))

    def test_new_file_is_added_and_reverted_file_disappears(self):
        self.write("sub/new.txt", "hello\n")
        (self.project / "keep.txt").write_text("same\n", encoding="utf-8", newline="")
        self.write("keep.txt", "changed\n")
        self.write("keep.txt", "same\n")
        files = changes.summary(self.store, self.chat, str(self.project))
        self.assertEqual([(f["name"], f["status"], f["additions"]) for f in files], [("sub/new.txt", "added", 1)])

    def test_deleted_and_binary_files(self):
        gone = self.write("gone.txt", "x\n")
        gone.unlink()  # created then removed: nothing to show
        (self.project / "old.txt").write_text("y\n", encoding="utf-8", newline="")
        self.write("old.txt", "z\n").unlink()
        (self.project / "img.bin").write_bytes(b"\xff\xfe\x00")
        self.write("img.bin", "text now\n")
        files = {f["name"]: f for f in changes.summary(self.store, self.chat, str(self.project))}
        self.assertEqual(set(files), {"old.txt", "img.bin"})
        self.assertEqual(files["old.txt"]["status"], "deleted")
        self.assertEqual(files["old.txt"]["deletions"], 1)
        self.assertTrue(files["img.bin"]["binary"])

    def test_changes_are_per_chat_and_go_with_the_chat(self):
        self.write("a.txt", "1\n")
        other = self.store.new_conversation(self.project)
        self.assertEqual(changes.summary(self.store, other, str(self.project)), [])
        self.store.delete_conversation(self.chat)
        self.assertEqual(self.store.originals(self.chat), [])


class ToolLoopRecordsTest(unittest.IsolatedAsyncioTestCase):
    async def test_write_tools_snapshot_before_executing(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            (project / "f.txt").write_text("before\n", encoding="utf-8", newline="")
            seen = []

            def before_write(path):
                seen.append((path, path.read_text(encoding="utf-8")))

            class Manager:
                rounds = 0
                async def tokens(self, history, **kwargs):
                    self.rounds += 1
                    if self.rounds == 1:
                        yield ('<tool_call><function=edit_file><parameter=path>f.txt</parameter>'
                               '<parameter=old_text>before</parameter><parameter=new_text>after</parameter></function></tool_call>')
                    else:
                        yield "Done."

            async for _ in tool_chat.events(Manager(), [], "medium", [], [], project=str(project),
                                            permission_mode="accept_edits", before_write=before_write):
                pass
            self.assertEqual(seen, [(project / "f.txt", "before\n")])
            self.assertEqual((project / "f.txt").read_text(encoding="utf-8"), "after\n")


if __name__ == "__main__":
    unittest.main()
