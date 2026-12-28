import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from backend import config

DB_PATH = config.MODEL_DIR / "conversations.db"

# llama.cpp chat completion roles.
ROLES = ("system", "user", "assistant", "tool")

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY,
    project_id INTEGER REFERENCES projects (id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    payload TEXT NOT NULL
);

-- What a file held before the chat's tools first wrote to it, so the
-- session's changes can be shown as one diff against what is on disk now.
CREATE TABLE IF NOT EXISTS file_changes (
    conversation_id INTEGER NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    existed INTEGER NOT NULL,
    original TEXT,
    PRIMARY KEY (conversation_id, path)
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- The memory notes a chat's prompt started with, and the ones the model has been
-- told about since (see memory.py), so the start of its prompt never changes.
CREATE TABLE IF NOT EXISTS conversation_memory (
    conversation_id INTEGER PRIMARY KEY REFERENCES conversations (id) ON DELETE CASCADE,
    start TEXT NOT NULL,
    known TEXT NOT NULL
);

-- Things the AI remembers about the person across chats (see memory.py).
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Tokens the model worked through each day (this computer's date), over every
-- chat. Tied to no chat, so deleting one leaves the count alone.
CREATE TABLE IF NOT EXISTS daily_usage (
    day TEXT PRIMARY KEY,
    prompt INTEGER NOT NULL,
    output INTEGER NOT NULL
);

-- How fast each model has run here, from the app's own chats.
CREATE TABLE IF NOT EXISTS model_speed (
    model TEXT PRIMARY KEY,
    prompt_tokens REAL NOT NULL,
    prompt_ms REAL NOT NULL,
    output_tokens REAL NOT NULL,
    output_ms REAL NOT NULL
);

-- Keys for the API server (see api_server.py). Only a hash of each is kept.
CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    hint TEXT NOT NULL,
    hash TEXT NOT NULL UNIQUE,
    concurrency INTEGER NOT NULL,
    context INTEGER NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    tokens INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_used_at TEXT
);
"""

# Created after migrations, since these may index migrated columns.
INDEXES = """
CREATE INDEX IF NOT EXISTS messages_by_conversation ON messages (conversation_id, id);
CREATE INDEX IF NOT EXISTS conversations_by_project ON conversations (project_id, id);
"""


# Files the person attaches go into their message as these blocks (see the
# app's attachments.js), so the model reads them; a chat's title skips them.
ATTACHED_FILE = re.compile(r'<attached_file name="([^"]*)">\n.*?\n</attached_file>', re.S)


def title_of(message: dict) -> str:
    """A chat's title from its first message: its words, else what it attached."""
    content = message.get("content") or ""
    text = ATTACHED_FILE.sub("", content).strip()
    if text:
        return text
    names = ATTACHED_FILE.findall(content)
    if names:
        return names[0]
    return "Picture" if message.get("images") else ""


class Store:
    """Conversations, grouped into project folders, in SQLite.

    Each message row holds the whole llama.cpp message dict as JSON -- role,
    content, and any tool_calls or tool_call_id -- so a conversation reloads
    straight into create_chat_completion(messages=...). Tool calls therefore
    need no columns of their own; they ride along inside the payload.
    """

    def __init__(self, path: Path = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn, conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)
            conn.executescript(INDEXES)

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """Bring a database written before projects existed up to date."""
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(conversations)")}
        if "project_id" in columns:
            return

        conn.execute(
            "ALTER TABLE conversations ADD COLUMN project_id INTEGER "
            "REFERENCES projects (id) ON DELETE CASCADE"
        )
        # Chats that predate projects belong to the default workspace.
        conn.execute(
            "INSERT OR IGNORE INTO projects (path) VALUES (?)", (str(config.WORKSPACE),)
        )
        conn.execute(
            "UPDATE conversations SET project_id = (SELECT id FROM projects WHERE path = ?)",
            (str(config.WORKSPACE),),
        )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def ensure_project(self, path: str | Path) -> int:
        """Register a project folder if it is new; return its id either way."""
        path = str(path)
        with closing(self._connect()) as conn, conn:
            conn.execute("INSERT OR IGNORE INTO projects (path) VALUES (?)", (path,))
            row = conn.execute("SELECT id FROM projects WHERE path = ?", (path,)).fetchone()
            return row["id"]

    def projects(self) -> list[str]:
        """Registered project folders, in the order they were added."""
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT path FROM projects ORDER BY id").fetchall()
        return [row["path"] for row in rows]

    def new_conversation(self, project: str | Path) -> int:
        project_id = self.ensure_project(project)
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                "INSERT INTO conversations (project_id) VALUES (?)", (project_id,)
            )
            return cursor.lastrowid

    def newest(self, project: str | Path) -> int | None:
        """The most recent chat in a project folder."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT c.id
                FROM conversations AS c
                JOIN projects AS p ON p.id = c.project_id
                WHERE p.path = ?
                ORDER BY c.id DESC
                LIMIT 1
                """,
                (str(project),),
            ).fetchone()
            return row["id"] if row else None

    def project_of(self, conversation_id: int) -> str | None:
        """The folder a chat lives in."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT p.path
                FROM conversations AS c
                JOIN projects AS p ON p.id = c.project_id
                WHERE c.id = ?
                """,
                (conversation_id,),
            ).fetchone()
            return row["path"] if row else None

    def summaries(self) -> list[dict]:
        """Every chat with a prompt in it, newest first, with its project folder."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT c.id, c.created_at, p.path AS project,
                       (
                           SELECT m.payload
                           FROM messages AS m
                           WHERE m.conversation_id = c.id
                             AND json_extract(m.payload, '$.role') = 'user'
                           ORDER BY m.id
                           LIMIT 1
                       ) AS title
                FROM conversations AS c
                JOIN projects AS p ON p.id = c.project_id
                ORDER BY c.id DESC
                """
            ).fetchall()
        chats = []
        for row in rows:
            chat = dict(row)
            chat["title"] = title_of(json.loads(row["title"])) if row["title"] else ""
            if chat["title"]:
                chats.append(chat)
        return chats

    def delete_conversation(self, conversation_id: int) -> None:
        """Drop a chat; its messages go with it through the foreign key."""
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    def delete_project(self, path: str | Path) -> None:
        """Forget a project, its chats and their messages. The folder stays put."""
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM projects WHERE path = ?", (str(path),))

    def append(self, conversation_id: int, message: dict) -> None:
        if message.get("role") not in ROLES:
            raise ValueError(
                f"Unknown role {message.get('role')!r}, expected one of {ROLES}"
            )
        content = message.get("content")
        if content is not None and not isinstance(content, str):
            raise ValueError("Message content must be a string or null")
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO messages (conversation_id, payload) VALUES (?, ?)",
                (conversation_id, json.dumps(message)),
            )

    def load(self, conversation_id: int) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT payload FROM messages WHERE conversation_id = ? ORDER BY id",
                (conversation_id,),
            ).fetchall()
            return [json.loads(row["payload"]) for row in rows]

    def record_original(self, conversation_id: int, path: str, existed: bool, original: str | None) -> None:
        """Remember a file's starting point in a chat. Later writes keep the first one."""
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT OR IGNORE INTO file_changes (conversation_id, path, existed, original) VALUES (?, ?, ?, ?)",
                (conversation_id, path, int(existed), original),
            )

    def originals(self, conversation_id: int) -> list[dict]:
        """Files a chat's tools wrote to, in the order they were first touched."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT path, existed, original FROM file_changes WHERE conversation_id = ? ORDER BY rowid",
                (conversation_id,),
            ).fetchall()
        return [{"path": row["path"], "existed": bool(row["existed"]), "original": row["original"]} for row in rows]

    # Preferences, kept in the same file so they outlive a session.
    def setting(self, key: str) -> str | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else None

    def set_setting(self, key: str, value: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value)
            )

    def add_usage(self, prompt: int, output: int) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO daily_usage (day, prompt, output) VALUES (date('now', 'localtime'), ?, ?) "
                "ON CONFLICT (day) DO UPDATE SET prompt = prompt + excluded.prompt, output = output + excluded.output",
                (prompt, output),
            )

    def usage(self) -> list[dict]:
        """Token counts per day, oldest first; days without any are absent."""
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT day, prompt, output FROM daily_usage ORDER BY day").fetchall()
        return [dict(row) for row in rows]

    def add_speed(self, model: str, prompt_tokens: int, prompt_ms: float, output_tokens: int, output_ms: float) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO model_speed VALUES (?, ?, ?, ?, ?) ON CONFLICT (model) DO UPDATE SET "
                "prompt_tokens = prompt_tokens + excluded.prompt_tokens, prompt_ms = prompt_ms + excluded.prompt_ms, "
                "output_tokens = output_tokens + excluded.output_tokens, output_ms = output_ms + excluded.output_ms",
                (model, prompt_tokens, prompt_ms, output_tokens, output_ms))
            # Halved now and then, so the newest replies (and settings) count the most.
            conn.execute("UPDATE model_speed SET prompt_tokens = prompt_tokens / 2, prompt_ms = prompt_ms / 2, "
                         "output_tokens = output_tokens / 2, output_ms = output_ms / 2 "
                         "WHERE model = ? AND output_tokens > 20000", (model,))

    def clear_speed(self, model: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM model_speed WHERE model = ?", (model,))

    def speeds(self) -> dict[str, dict]:
        """Tokens per second by model: writing ("output") and reading ("prompt"); None when unknown."""
        rate = lambda tokens, ms: round(1000 * tokens / ms, 1) if ms > 0 and tokens > 0 else None
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT * FROM model_speed").fetchall()
        return {row["model"]: {"output": rate(row["output_tokens"], row["output_ms"]),
                               "prompt": rate(row["prompt_tokens"], row["prompt_ms"])} for row in rows}

    # Keys for the API server.
    _KEY_FIELDS = "id, name, hint, concurrency, context, requests, tokens, created_at, last_used_at"

    def api_keys(self) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(f"SELECT {self._KEY_FIELDS} FROM api_keys ORDER BY id").fetchall()
        return [dict(row) for row in rows]

    def api_key(self, *, hash: str | None = None, key_id: int | None = None) -> dict | None:
        with closing(self._connect()) as conn:
            row = conn.execute(f"SELECT {self._KEY_FIELDS} FROM api_keys WHERE hash = ? OR id = ?", (hash, key_id)).fetchone()
        return dict(row) if row else None

    def add_api_key(self, name: str, hint: str, hash: str, concurrency: int, context: int) -> dict:
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute("INSERT INTO api_keys (name, hint, hash, concurrency, context) VALUES (?, ?, ?, ?, ?)",
                                  (name, hint, hash, concurrency, context))
        return self.api_key(key_id=cursor.lastrowid)

    def update_api_key(self, key_id: int, name: str, concurrency: int, context: int) -> dict | None:
        with closing(self._connect()) as conn, conn:
            conn.execute("UPDATE api_keys SET name = ?, concurrency = ?, context = ? WHERE id = ?",
                         (name, concurrency, context, key_id))
        return self.api_key(key_id=key_id)

    def delete_api_key(self, key_id: int) -> bool:
        with closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM api_keys WHERE id = ?", (key_id,)).rowcount > 0

    def count_api_use(self, key_id: int, tokens: int) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("UPDATE api_keys SET requests = requests + 1, tokens = tokens + ?, "
                         "last_used_at = datetime('now') WHERE id = ?", (tokens, key_id))

    # Long-term memory: short notes, oldest first, shared by every chat.
    def memories(self) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT id, text, created_at, updated_at FROM memories ORDER BY id").fetchall()
        return [dict(row) for row in rows]

    def add_memory(self, text: str) -> dict:
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute("INSERT INTO memories (text) VALUES (?)", (text,))
            row = conn.execute("SELECT id, text, created_at, updated_at FROM memories WHERE id = ?",
                               (cursor.lastrowid,)).fetchone()
        return dict(row)

    def update_memory(self, memory_id: int, text: str) -> dict | None:
        with closing(self._connect()) as conn, conn:
            conn.execute("UPDATE memories SET text = ?, updated_at = datetime('now') WHERE id = ?", (text, memory_id))
            row = conn.execute("SELECT id, text, created_at, updated_at FROM memories WHERE id = ?",
                               (memory_id,)).fetchone()
        return dict(row) if row else None

    def delete_memory(self, memory_id: int) -> bool:
        with closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,)).rowcount > 0

    def clear_memories(self) -> int:
        with closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM memories").rowcount

    def memory_state(self, conversation_id: int) -> dict | None:
        """The notes a chat started with and the notes its model knows now, or None."""
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT start, known FROM conversation_memory WHERE conversation_id = ?",
                               (conversation_id,)).fetchone()
        return {"start": json.loads(row["start"]), "known": json.loads(row["known"])} if row else None

    def set_memory_state(self, conversation_id: int, start: list[dict], known: list[dict]) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO conversation_memory (conversation_id, start, known) VALUES (?, ?, ?)",
                         (conversation_id, json.dumps(start), json.dumps(known)))

    def set_memory_known(self, conversation_id: int, known: list[dict]) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("UPDATE conversation_memory SET known = ? WHERE conversation_id = ?",
                         (json.dumps(known), conversation_id))
