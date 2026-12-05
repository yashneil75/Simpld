"""File changes over a chat: what Simpld's file tools wrote, as diffs.

Before write_file or edit_file touches a file for the first time in a chat,
its starting content is saved (store.file_changes). The chat's changes are
then that starting point diffed against what is on disk now, so edits that
cancel out vanish and a file changed five times shows as one diff. Changes
made by shell commands are not tracked.
"""
import difflib
from pathlib import Path

WRITE_TOOLS = {"write_file", "edit_file"}
MAX_TEXT = 1_000_000      # the file tools' own limit
MAX_DIFF = 200_000        # characters of diff sent per file


def read_text(path: Path) -> tuple[bool, str | None]:
    """(exists, content). Content is None when the file is missing, binary or too big."""
    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            content = handle.read(MAX_TEXT + 1)
    except FileNotFoundError:
        return False, None
    except (OSError, UnicodeDecodeError):
        return path.exists(), None
    return True, content if len(content) <= MAX_TEXT else None


def record(store, conversation: int, path: Path) -> None:
    """Save a file's content before a chat's tools first change it."""
    existed, content = read_text(path)
    store.record_original(conversation, str(path), existed, content)


def _display(path: str, project: str | None) -> str:
    if project:
        try:
            return Path(path).relative_to(Path(project).resolve()).as_posix()
        except ValueError:
            pass
    return path


def summary(store, conversation: int, project: str | None) -> list[dict]:
    """The files a chat changed, each with its unified diff, skipping any now back to how they were."""
    files = []
    for entry in store.originals(conversation):
        path = Path(entry["path"])
        exists, current = read_text(path)
        existed, original = entry["existed"], entry["original"]
        if not existed and not exists:
            continue
        status = "added" if not existed else "deleted" if not exists else "modified"
        name = _display(entry["path"], project)
        item = {"path": entry["path"], "name": name, "status": status, "additions": 0, "deletions": 0, "diff": "", "binary": False, "truncated": False}
        if (existed and original is None) or (exists and current is None):
            item["binary"] = True  # binary, unreadable or over the size limit: no text diff
            files.append(item)
            continue
        if original == current:
            continue
        before = (original or "").splitlines(keepends=True)
        after = (current or "").splitlines(keepends=True)
        lines = []
        for line in difflib.unified_diff(before, after, fromfile=f"a/{name}", tofile=f"b/{name}", n=3):
            if line.startswith(("---", "+++")):
                continue
            if line.startswith("+"):
                item["additions"] += 1
            elif line.startswith("-"):
                item["deletions"] += 1
            lines.append(line if line.endswith("\n") else line + "\n")
        diff = "".join(lines)
        if len(diff) > MAX_DIFF:
            diff, item["truncated"] = diff[:MAX_DIFF], True
        item["diff"] = diff
        files.append(item)
    return files
