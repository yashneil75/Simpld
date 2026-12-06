"""Agent Skills: find installed skills, offer them to the model, and manage them.

A skill is a folder holding a SKILL.md (YAML frontmatter with `name` and
`description`, then instructions) plus any files it bundles (agentskills.io).
Discovery is plain Python. Installing, updating and removing go through the npm
`skills` CLI (vercel-labs/skills), driven non-interactively.

Where skills live (the CLI's "universal" target, `-a universal`, is the shared
`.agents/skills` folder that many agents read):
  project:  <project>/.agents/skills, then <project>/.claude/skills
  global:   ~/.agents/skills, then ~/.claude/skills ($CLAUDE_CONFIG_DIR/skills)
Project skills win over global ones with the same name.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend import processes

CLI_VERSION = "1.10.1"          # pinned `skills` CLI (package.json pins the same)
MIN_NODE = (22, 0)              # the CLI needs fs/promises glob (Node 22); it declares >= 22.20
DISABLED_SETTING = "skills_disabled"

INSTRUCTIONS_CHARS = 3000       # skills list in the system message
DESCRIPTION_CHARS = 250         # each description in that list
BODY_CHARS = 40000              # SKILL.md body returned to the model
DETAIL_BODY_CHARS = 200000      # SKILL.md body shown in the app
FILES_LIMIT = 200               # bundled file names returned
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv"}
OUTPUT_CHARS = 4000             # tail of CLI output returned to the app
SKILL_MD_BYTES = 2_000_000

INSPECT_TIMEOUT = 180
INSTALL_TIMEOUT = 600
UPDATE_TIMEOUT = 900
REMOVE_TIMEOUT = 180
PROBE_SECONDS = 30              # how long a CLI probe is trusted

NAME_RULE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")  # agentskills.io: 1-64, lowercase, digits, single hyphens
ANSI = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]")
LINE_RESET = re.compile(r"\r|\x1b\[\d*G")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
REPO = Path(__file__).resolve().parent.parent
_NO_WINDOW = 0x08000000

BUSY = "Simpld is still working on your skills. Please wait for that to finish, then try again."


# --- frontmatter ---------------------------------------------------------------

def parse_frontmatter(text: str) -> tuple[dict | None, str]:
    """Split SKILL.md into (frontmatter, body). Frontmatter is None when there is none.

    A small, tolerant reader for the YAML people write in skill headers: plain,
    quoted and multi-line (`|`, `>`) values at the top level. Nested values
    (lists, maps) come back as None; skills only need strings.
    """
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != "---":
        return None, text
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip() in ("---", "...")), None)
    if end is None:
        return None, text
    return _mapping(lines[1:end]), "\n".join(lines[end + 1:])


_KEY = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.-]*)\s*:(?:[ \t]+(.*))?$")


def _mapping(lines: list[str]) -> dict:
    data, i = {}, 0
    while i < len(lines):
        line = lines[i]
        match = _KEY.match(line) if line[:1] not in (" ", "\t", "#", "") else None
        i += 1
        if not match:
            continue
        block = []
        while i < len(lines) and (not lines[i].strip() or lines[i][:1] in (" ", "\t")):
            block.append(lines[i])
            i += 1
        while block and not block[-1].strip():
            block.pop()
        data[match.group(1)] = _scalar((match.group(2) or "").strip(), block)
    return data


def _dedent(block: list[str]) -> list[str]:
    indent = min((len(line) - len(line.lstrip()) for line in block if line.strip()), default=0)
    return [line[indent:] for line in block]


def _fold(lines: list[str]) -> str:
    """YAML folding: line breaks become spaces, blank lines become newlines."""
    out, paragraph = [], []
    for line in lines:
        if line.strip():
            paragraph.append(line.strip())
        else:
            out.append(" ".join(paragraph))
            paragraph = []
    out.append(" ".join(paragraph))
    return "\n".join(out)


def _scalar(raw: str, block: list[str]):
    if raw[:1] in ("|", ">") and re.fullmatch(r"[|>][+-]?\d?[+-]?(?:\s+#.*)?", raw):
        lines = _dedent(block)
        if raw[0] == "|":
            return "\n".join(lines)
        # Folded, but more-indented lines keep their line breaks.
        out, run = [], []
        for line in lines:
            if line[:1] in (" ", "\t"):
                if run:
                    out.append(_fold(run))
                    run = []
                out.append(line)
            else:
                run.append(line)
        if run:
            out.append(_fold(run))
        return "\n".join(out)
    if raw[:1] in ('"', "'"):
        quote = raw[0]
        joined = _fold([raw] + [line.strip() for line in block]) if block else raw
        return _quoted(joined, quote)
    if not raw:
        first = next((line.strip() for line in block if line.strip()), "")
        if not first:
            return ""
        if first.startswith("- ") or first == "-" or _KEY.match(first):
            return None  # a nested list or map
        return _fold([line.strip() for line in block])
    if raw[:1] in ("[", "{"):
        return None
    value = re.split(r"\s+#", raw, maxsplit=1)[0]
    if block:
        value = _fold([value] + [line.strip() for line in block])
    return value


_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/", "0": "\0", " ": " ",
            "a": "\a", "b": "\b", "e": "\x1b", "f": "\f", "v": "\v", "N": "\x85", "_": "\xa0"}


def _quoted(text: str, quote: str) -> str:
    out, i = [], 1
    while i < len(text):
        char = text[i]
        if quote == "'":
            if char == "'":
                if text[i + 1:i + 2] == "'":
                    out.append("'")
                    i += 2
                    continue
                break
        else:
            if char == '"':
                break
            if char == "\\" and i + 1 < len(text):
                code = text[i + 1]
                width = {"x": 2, "u": 4, "U": 8}.get(code)
                if width:
                    try:
                        out.append(chr(int(text[i + 2:i + 2 + width], 16)))
                        i += 2 + width
                        continue
                    except ValueError:
                        pass
                out.append(_ESCAPES.get(code, code))
                i += 2
                continue
        out.append(char)
        i += 1
    return "".join(out)


# --- discovery -------------------------------------------------------------------

def home() -> Path:
    return Path.home()


def roots(project: str | None) -> list[tuple[str, Path]]:
    """Skill folders in precedence order, as (scope, path)."""
    claude_home = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    found = []
    if project:
        found += [("project", Path(project) / ".agents" / "skills"), ("project", Path(project) / ".claude" / "skills")]
    found += [("global", home() / ".agents" / "skills"),
              ("global", (Path(claude_home) if claude_home else home() / ".claude") / "skills")]
    return found


def install_root(scope: str, project: str | None) -> Path:
    """Where the CLI's universal target and Simpld's own new skills go."""
    return (Path(project) if scope == "project" else home()) / ".agents" / "skills"


def _global_lock() -> Path:
    state = os.environ.get("XDG_STATE_HOME", "").strip()
    return Path(state) / "skills" / ".skill-lock.json" if state else home() / ".agents" / ".skill-lock.json"


def _lock_path(scope: str, project: str | None) -> Path | None:
    if scope == "global":
        return _global_lock()
    return Path(project) / "skills-lock.json" if project else None


def _read_lock(path: Path | None) -> dict:
    try:
        skills = json.loads(path.read_text(encoding="utf-8")).get("skills") if path else None
        return skills if isinstance(skills, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def _is_link(path: Path) -> bool:
    """A symlink, or on Windows a junction (which is_symlink misses on 3.11)."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    return bool(getattr(info, "st_file_attributes", 0) & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT


@dataclass
class Skill:
    id: str
    name: str
    description: str
    scope: str
    path: Path
    root: Path
    enabled: bool = True
    source: str | None = None
    group: str | None = None       # skills that came together (see _group)
    tracked: bool = False          # the CLI's lock file knows it
    shadowed: bool = False
    problem: str | None = None

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "description": self.description, "scope": self.scope,
                "path": str(self.path), "enabled": self.enabled, "source": self.source,
                "group": self.group, "shadowed": self.shadowed, "problem": self.problem}

    @property
    def usable(self) -> bool:
        return self.problem is None and self.enabled and not self.shadowed


_UNSAFE = re.compile(r"[\s/\\?#%\x00-\x1f\x7f]")


def safe_name(name: str) -> bool:
    """A name that works in an id, a URL path, a slash command and a tool argument."""
    return 0 < len(name) <= 64 and not name.startswith("-") and not _UNSAFE.search(name)


def _id_name(folder_name: str) -> str:
    """An addressable id part for skills that can't be used, taken from the folder name."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", folder_name).strip("-.")[:64] or "skill"


def _read_skill(folder: Path) -> tuple[str | None, str, str | None]:
    """(name, description, problem) for one skill folder."""
    try:
        with (folder / "SKILL.md").open("rb") as handle:
            text = handle.read(SKILL_MD_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return None, "", "Simpld couldn't read this skill's SKILL.md file."
    data, _ = parse_frontmatter(text)
    if data is None:
        return None, "", "SKILL.md is missing the header (between --- lines) that names and describes the skill."
    name = data.get("name") if isinstance(data.get("name"), str) else ""
    description = data.get("description") if isinstance(data.get("description"), str) else ""
    name, description = name.strip(), " ".join(description.split())
    if not name:
        return None, description, "SKILL.md doesn't give the skill a name."
    if not safe_name(name):
        return None, description, ("The skill's name is too long, or has spaces or symbols like / ? # % in it, "
                                   "so Simpld can't use it.")
    if not description:
        return name, "", "SKILL.md doesn't describe the skill, so the AI wouldn't know when to use it."
    return name, description, None


def _group(source: str | None, folder: Path, real: str) -> str | None:
    """What a skill came with, so the person can turn such skills on and off together.

    The source it was installed from (owner/repo), or, for a skill linked in from
    elsewhere, the package it lives in: the folder that holds its "skills" folder
    (a plugin's checkout, say). None when nothing says where it came from.
    """
    if source:
        return source
    real_path = Path(real)
    if os.path.normcase(str(real_path.parent)) == os.path.normcase(str(folder.parent)):
        return None  # a folder of its own, not a link
    if real_path.parent.name.lower() == "skills" and real_path.parent.parent.name:
        return real_path.parent.parent.name
    return None


def discover(project: str | None, disabled: set[str] | frozenset = frozenset()) -> list[Skill]:
    """Every skill folder Simpld can see, in precedence order. Never raises for bad folders."""
    skills, seen_real, ids = [], set(), set()
    locks = {}
    for scope, root in roots(project):
        try:
            entries = sorted(root.iterdir(), key=lambda entry: entry.name.lower())
        except OSError:
            continue  # missing or unreadable root
        if scope not in locks:
            locks[scope] = _read_lock(_lock_path(scope, project))
        canonical = root == install_root(scope, project)
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                if not entry.is_dir():
                    if _is_link(entry):  # a link to a folder that is gone
                        skills.append(_unique(Skill("", entry.name, "", scope, entry, root,
                                                    problem="This skill points to a folder that no longer exists."),
                                              ids, _id_name(entry.name)))
                    continue
                if not (entry / "SKILL.md").is_file():
                    continue
                real = os.path.realpath(entry)
            except OSError:
                continue
            if os.path.normcase(real) in seen_real:
                continue  # the same folder reached through a link
            seen_real.add(os.path.normcase(real))
            name, description, problem = _read_skill(entry)
            skill = Skill("", name or entry.name, description, scope, entry, root, problem=problem)
            lock = locks[scope]
            entry_lock = lock.get(entry.name) or (lock.get(name) if name else None)
            if canonical and isinstance(entry_lock, dict):
                skill.tracked = True
                skill.source = entry_lock.get("source") if isinstance(entry_lock.get("source"), str) else None
            skill.group = _group(skill.source, entry, real)
            # Usable skills are addressed by their name; the rest by their folder,
            # so they can still be removed even when the name is unusable.
            skills.append(_unique(skill, ids, name if problem is None else _id_name(entry.name)))
    for skill in skills:
        skill.enabled = skill.id not in disabled
    winners = {}
    for skill in skills:
        if skill.problem is None and skill.enabled:
            winners.setdefault(skill.name, skill)
    for index, skill in enumerate(skills):
        winner = winners.get(skill.name)
        if skill.problem is None and winner is not None and winner is not skill:
            skill.shadowed = skills.index(winner) < index
    return skills


def _unique(skill: Skill, ids: set[str], base: str) -> Skill:
    """Ids are "<scope>:<name>". A second folder with the same name in the same
    scope (e.g. .agents and .claude) gets "@<folder>" so routes stay unambiguous."""
    skill.id = f"{skill.scope}:{base}"
    if skill.id in ids:
        skill.id = f"{skill.scope}:{base}@{skill.root.parent.name}"
        while skill.id in ids:
            skill.id += "+"
    ids.add(skill.id)
    return skill


# The skills_disabled setting is one JSON list. Global skills are stored by id
# ("global:pdf"); project skills as [id, project folder], since "project:pdf" means
# a different skill in every project. Older bare "project:..." strings are ignored.

def _project_key(project: str | None) -> str | None:
    return os.path.normcase(os.path.abspath(project)) if project else None


def _disabled_entries(store) -> list:
    try:
        value = json.loads(store.setting(DISABLED_SETTING) or "[]")
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _entry_id(entry, project: str | None) -> str | None:
    """The id an entry disables in this project, if any."""
    if isinstance(entry, str):
        return entry if entry.startswith("global:") else None
    if isinstance(entry, list) and len(entry) == 2 and all(isinstance(part, str) for part in entry):
        skill_id, folder = entry
        if skill_id.startswith("project:") and project and os.path.normcase(folder) == _project_key(project):
            return skill_id
    return None


def disabled_ids(store, project: str | None = None) -> set[str]:
    return {skill_id for entry in _disabled_entries(store) if (skill_id := _entry_id(entry, project))}


def set_enabled(store, project: str | None, skill_id: str, enabled: bool) -> None:
    entries = [entry for entry in _disabled_entries(store) if _entry_id(entry, project) != skill_id]
    if not enabled:
        entries.append(skill_id if skill_id.startswith("global:") else [skill_id, _project_key(project)])
    store.set_setting(DISABLED_SETTING, json.dumps(entries))


def set_many_enabled(store, project: str | None, skill_ids: list[str], enabled: bool) -> None:
    """set_enabled for several skills, in one write."""
    ids = set(skill_ids)
    entries = [entry for entry in _disabled_entries(store) if _entry_id(entry, project) not in ids]
    if not enabled:
        entries += [skill_id if skill_id.startswith("global:") else [skill_id, _project_key(project)]
                    for skill_id in skill_ids]
    store.set_setting(DISABLED_SETTING, json.dumps(entries))


def _body(path: Path) -> tuple[str, str]:
    """(full text, body) of a SKILL.md."""
    with (path / "SKILL.md").open("rb") as handle:
        text = handle.read(SKILL_MD_BYTES).decode("utf-8", errors="replace")
    _, body = parse_frontmatter(text)
    return text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n"), body


def bundled_files(folder: Path, limit: int = FILES_LIMIT) -> tuple[list[str], bool]:
    """Relative paths of the files a skill bundles (not SKILL.md itself), and whether the list was cut."""
    files = []
    for current, dirs, names in os.walk(folder):  # does not follow links into other folders
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
        for name in sorted(names):
            relative = Path(current, name).relative_to(folder).as_posix()
            if relative == "SKILL.md":
                continue
            if len(files) >= limit:
                return files, True
            files.append(relative)
    return files, False


# --- the model-facing tool ---------------------------------------------------------

TOOL_DESCRIPTION = ("Load a skill: expert instructions for one kind of task. When a task matches a skill listed "
                    "in your instructions, call this first with the skill's name, then follow what it returns.")


class SkillProvider:
    """Per-turn snapshot of the enabled skills, offered through one `skill` tool."""

    def __init__(self, skills: list[Skill]):
        self.skills = {skill.name: skill for skill in skills if skill.usable}

    def tools(self) -> list[dict]:
        if not self.skills:
            return []
        name = {"type": "string", "description": "The skill's name, exactly as listed"}
        if len(self.skills) <= 100:
            name["enum"] = sorted(self.skills)
        return [{"type": "function", "function": {
            "name": "skill", "description": TOOL_DESCRIPTION,
            "parameters": {"type": "object", "properties": {"name": name},
                           "required": ["name"], "additionalProperties": False}}}]

    def instructions(self) -> str:
        if not self.skills:
            return ""
        head = ("Skills: folders of expert instructions for particular tasks. When the person's request matches "
                "a skill below, call the skill tool with its name before doing anything else, then follow the "
                "instructions it returns. To read a file the skill mentions, use read_file with the skill's "
                "directory (given in the result) joined to the file's path.\nSkills you can load:")
        lines, size, rest = [], len(head), []
        for name in sorted(self.skills):
            description = self.skills[name].description
            if len(description) > DESCRIPTION_CHARS:
                description = description[:DESCRIPTION_CHARS - 1].rstrip() + "…"
            line = f"\n- {name}: {description}"
            if rest or size + len(line) > INSTRUCTIONS_CHARS - 200:
                rest.append(name)
                continue
            lines.append(line)
            size += len(line)
        text = head + "".join(lines)
        if rest:
            more, kept = "\nMore skills (call skill with the name to see what one does): ", []
            for name in rest:
                if len(text) + len(more) + len(", ".join(kept + [name])) > INSTRUCTIONS_CHARS - 40:
                    break
                kept.append(name)
            text += more + ", ".join(kept)
            if len(kept) < len(rest):
                text += f", and {len(rest) - len(kept)} more"
            text += "."
        return text

    def _find(self, name: str) -> Skill | None:
        name = name.strip().lstrip("/")
        if name in self.skills:
            return self.skills[name]
        folded = {key.lower(): skill for key, skill in self.skills.items()}
        return folded.get(name.lower())

    def prepare(self, name: str, arguments: dict) -> dict:
        if name != "skill" or not self.skills:
            raise ValueError(f"Unknown tool: {name}")
        if not isinstance(arguments, dict) or set(arguments) - {"name"} or not isinstance(arguments.get("name"), str):
            raise ValueError("Call skill with one argument, name: the skill's name as listed.")
        skill = self._find(arguments["name"])
        if skill is None:
            listed = ", ".join(sorted(self.skills)[:30])
            raise ValueError(f"There is no skill named {arguments['name'].strip()!r}. Skills you can load: {listed}.")
        return {"name": skill.name}

    def auto(self, name: str, permission_mode: str) -> bool:
        return True  # loading a skill only reads its instructions

    async def execute(self, name: str, arguments: dict, project: str) -> dict:
        skill = self._find(arguments.get("name", "")) if name == "skill" else None
        if skill is None:
            raise ValueError(f"Unknown skill: {arguments.get('name')}")
        return await asyncio.to_thread(load, skill)

    def display(self, name: str, arguments: dict | None = None) -> dict | None:
        if name != "skill":
            return None
        value = (arguments or {}).get("name")
        skill = self._find(value) if isinstance(value, str) else None
        return {"kind": "skill", "skill": skill.name if skill else value}

    def invoked(self, text: str) -> dict | None:
        match = re.match(r"\s*/([^\s/]+)(?:\s|$)", text or "")
        skill = self._find(match.group(1)) if match else None
        return {"name": "skill", "arguments": {"name": skill.name}} if skill else None


def load(skill: Skill) -> dict:
    """The `skill` tool's result: instructions plus where to find the bundled files."""
    try:
        text, body = _body(skill.path)
    except OSError:
        raise RuntimeError(f"The {skill.name} skill can't be read any more. It may have been removed.") from None
    body = body.strip("\n")
    result = {"name": skill.name, "directory": str(skill.path), "instructions": body}
    if len(body) > BODY_CHARS:
        kept = body[:BODY_CHARS]
        if (newline := kept.rfind("\n")) > BODY_CHARS * 0.8:
            kept = kept[:newline]
        start = text.find(body)
        line = text[:max(start, 0)].count("\n") + kept.count("\n") + 2
        result["instructions"] = kept + (
            f"\n\n[Simpld cut these instructions here because they are long. To read the rest, call read_file "
            f"with path {skill.path / 'SKILL.md'} and offset {line}.]")
    files, cut = bundled_files(skill.path)
    result["files"] = files
    if cut:
        result["note"] = f"This skill has more than {FILES_LIMIT} files; only the first {FILES_LIMIT} are listed."
    return result


def provider(store, project: str | None) -> SkillProvider:
    return SkillProvider(discover(project, disabled_ids(store, project)))


# --- the skills CLI --------------------------------------------------------------

@dataclass
class Runner:
    kind: str                      # "bundled" | "node" | "npx"
    prefix: list[str]              # command that runs the CLI; its arguments follow
    env: dict = field(default_factory=dict)
    version: str | None = None
    via_cmd: bool = False          # goes through cmd.exe (npx.cmd): arguments must be plain


@dataclass
class CliResult:
    code: int | None
    stdout: str
    stderr: str
    timed_out: bool = False


_probe_lock = threading.Lock()
_probe_cache: tuple[float, dict, Runner | None] | None = None


def _quiet_flags() -> dict:
    return {"creationflags": _NO_WINDOW} if os.name == "nt" else {"start_new_session": True}


def _node_version(binary: str, electron: bool = False) -> tuple[int, ...] | None:
    env = {**_base_env(), **({"ELECTRON_RUN_AS_NODE": "1"} if electron else {})}
    try:
        done = subprocess.run([binary, "-p", "process.versions.node"], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=20, env=env, **_quiet_flags())
        return tuple(int(part) for part in done.stdout.strip().split(".")[:3])
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _package_version(entry: Path) -> str | None:
    try:
        return json.loads((entry.parent.parent / "package.json").read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return None


PRIVATE_ENV = {"SIMPLD_BACKEND_TOKEN"}   # never handed to the CLI or what it starts


def _base_env() -> dict:
    return {key: value for key, value in os.environ.items() if key.upper() not in PRIVATE_ENV}


def _env(extra: dict | None = None) -> dict:
    # Telemetry off: Simpld doesn't report what people install. This also switches
    # off the CLI's skills.sh security audit, which only runs while telemetry is on.
    return {**_base_env(), "DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1",
            "NO_COLOR": "1", "FORCE_COLOR": "0", "npm_config_yes": "true",
            "npm_config_update_notifier": "false", "npm_config_fund": "false", "npm_config_audit": "false",
            **(extra or {})}


def _find_runner() -> tuple[Runner | None, str | None]:
    """The best way to run the CLI here, or (None, why not)."""
    bundled_cli = os.environ.get("SIMPLD_SKILLS_CLI", "").strip()
    bundled_cli = Path(bundled_cli) if bundled_cli and Path(bundled_cli).is_file() else None
    bundled_node = os.environ.get("SIMPLD_NODE", "").strip()
    old = None
    if bundled_cli and bundled_node and Path(bundled_node).is_file():
        version = _node_version(bundled_node, electron=True)
        if version and version >= MIN_NODE:
            return Runner("bundled", [bundled_node, str(bundled_cli)], {"ELECTRON_RUN_AS_NODE": "1"},
                          _package_version(bundled_cli)), None
    node = shutil.which("node")
    version = _node_version(node) if node else None
    if node and not version:
        node = None
    if node and version < MIN_NODE:
        old, node = ".".join(map(str, version)), None
    if node:
        entry = bundled_cli or (REPO / "node_modules" / "skills" / "bin" / "cli.mjs")
        if entry.is_file():
            return Runner("node", [node, str(entry)], {}, _package_version(entry)), None
        npx = shutil.which("npx")
        if npx:
            package = f"skills@{CLI_VERSION}"
            if os.name == "nt":
                # npx is npx.cmd on Windows; run npm's own script with node so nothing passes through cmd.exe.
                script = Path(node).parent / "node_modules" / "npm" / "bin" / "npx-cli.js"
                if script.is_file():
                    return Runner("npx", [node, str(script), "-y", package], {}, CLI_VERSION), None
                return Runner("npx", [npx, "-y", package], {}, CLI_VERSION, via_cmd=True), None
            return Runner("npx", [npx, "-y", package], {}, CLI_VERSION), None
    if old:
        return None, (f"Adding skills needs Node.js 22 or newer, and this computer has Node.js {old}. "
                      "Update it from nodejs.org, then restart Simpld.")
    return None, "Adding skills needs Node.js 22 or newer. Install it from nodejs.org, then restart Simpld."


def probe(force: bool = False) -> tuple[dict, Runner | None]:
    """Cli status for the app, plus the runner. Cached briefly; runs a process or two."""
    global _probe_cache
    with _probe_lock:
        if not force and _probe_cache and time.monotonic() - _probe_cache[0] < PROBE_SECONDS:
            return _probe_cache[1], _probe_cache[2]
        runner, problem = _find_runner()
        if runner and not shutil.which("git"):
            problem = ("Git isn't installed, so skills from most GitHub repositories can't be added. "
                       "Install Git from git-scm.com, then restart Simpld.")
        cli = {"available": runner is not None, "runner": runner.kind if runner else None,
               "version": runner.version if runner else None, "problem": problem}
        _probe_cache = (time.monotonic(), cli, runner)
        return cli, runner


_PLAIN_ARG = re.compile(r"^[A-Za-z0-9._~:/@#+=*,-]+$")


def run_cli(runner: Runner, args: list[str], cwd: str | Path, timeout: float) -> CliResult:
    """Run the CLI with no prompt possible: stdin is closed, the whole tree is killed on timeout."""
    if runner.via_cmd and not all(_PLAIN_ARG.match(arg) for arg in args):
        raise HTTPException(status_code=400, detail="That source has characters Simpld can't pass along safely here. "
                                                    "Try the GitHub owner/repo form, like vercel-labs/agent-skills.")
    process = subprocess.Popen([*runner.prefix, *args], cwd=str(cwd), stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(runner.env), **_quiet_flags())
    try:
        stdout, stderr = process.communicate(timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        processes.kill_tree(process.pid)
        stdout, stderr = process.communicate()
        timed_out = True
    decode = lambda data: (data or b"").decode("utf-8", errors="replace")
    return CliResult(None if timed_out else process.returncode, decode(stdout), decode(stderr), timed_out)


def clean(text: str) -> str:
    """CLI output as plain text: no colours, spinner frames or empty box lines."""
    lines = []
    for line in text.replace("\r\n", "\n").split("\n"):
        parts = [ANSI.sub("", part) for part in LINE_RESET.split(line)]
        line = next((part for part in reversed(parts) if part.strip()), "").rstrip()
        if line.strip() in ("│", "|"):
            line = ""
        if line or (lines and lines[-1]):
            lines.append(line)
    return "\n".join(lines).strip("\n")


def tail(text: str, limit: int = OUTPUT_CHARS) -> str:
    return text if len(text) <= limit else "…" + text[-limit:]


def parse_list(text: str) -> list[dict]:
    """Skills printed by `skills add <source> --list` ("│    name" then "│      description")."""
    found, current, started = [], None, False
    for line in clean(text).split("\n"):
        if "Available Skills" in line:
            started = True
            continue
        if not started:
            continue
        if re.match(r"^[│|└—]\s+(Use --skill|Run without --list)", line):
            break
        if match := re.match(r"^[│|] {4}(\S.*)$", line):
            current = {"name": match.group(1).strip(), "description": ""}
            found.append(current)
        elif (match := re.match(r"^[│|] {6}(\S.*)$", line)) and current is not None:
            if not match.group(1).startswith("Files:"):
                current["description"] = (current["description"] + " " + match.group(1).strip()).strip()
    return found


def parse_json(text: str):
    text = text.strip()
    for start in [0] + [match.start() + 1 for match in re.finditer(r"\n[\[{]", text)]:
        try:
            return json.loads(text[start:])
        except ValueError:
            continue
    return None


def friendly(output: str, timed_out: bool = False) -> str:
    """Turn a CLI failure into a sentence for a non-technical person, plus the useful detail."""
    lowered = output.lower()
    if timed_out:
        message = "This took too long, so Simpld stopped it. Check your internet connection and try again."
    elif "spawn git enoent" in lowered or "git: not found" in lowered or "'git' is not recognized" in lowered:
        message = "This source needs Git, which isn't installed. Install Git from git-scm.com, restart Simpld, and try again."
    elif "rate limit" in lowered:
        message = "GitHub is limiting requests right now. Wait a few minutes and try again."
    elif "authentication failed" in lowered or "repository not found" in lowered or "not found" in lowered and "clone" in lowered:
        message = "Simpld couldn't find that source. Check the name (it looks like owner/repo) and that it's public."
    elif "no matching skill" in lowered or "no skills found" in lowered:
        message = "That source doesn't have a skill with that name."
    elif "enotfound" in lowered or "getaddrinfo" in lowered or "network" in lowered or "fetch failed" in lowered:
        message = "Simpld couldn't reach the internet to get that skill. Check your connection and try again."
    else:
        message = "The skills tool couldn't finish that."
    detail = [line.strip(" │|—└◇●◆■▲") for line in output.split("\n")]
    detail = [line for line in detail if line and not line.startswith(("at ", "Tip:"))][-6:]
    return message + (f"\n\nDetails: {tail(' '.join(detail), 600)}" if detail else "")


# --- operations ------------------------------------------------------------------

_busy = threading.Lock()


@contextmanager
def one_at_a_time():
    if not _busy.acquire(blocking=False):
        raise HTTPException(status_code=409, detail=BUSY)
    try:
        yield
    finally:
        _busy.release()


def check_source(source) -> str:
    """A source from the app: owner/repo, a URL or a local path. Never an option."""
    if not isinstance(source, str) or not source.strip():
        raise HTTPException(status_code=400, detail="Enter where to get skills from, like vercel-labs/agent-skills.")
    source = source.strip()
    if source.startswith("-") or CONTROL.search(source) or len(source) > 500:
        raise HTTPException(status_code=400, detail="That doesn't look like a skills source. "
                                                    "Use something like vercel-labs/agent-skills or a GitHub link.")
    return source


def check_skill_names(names) -> list[str] | None:
    if names is None:
        return None
    if not isinstance(names, list) or not names:
        raise HTTPException(status_code=400, detail="Choose at least one skill to add.")
    for name in names:
        if not isinstance(name, str) or not name.strip() or name.strip().startswith("-") \
                or CONTROL.search(name) or len(name) > 128:
            raise HTTPException(status_code=400, detail="One of the chosen skill names isn't valid.")
    return [name.strip() for name in names]


def check_new_name(name) -> str:
    name = name.strip() if isinstance(name, str) else ""
    if not name or len(name) > 64 or not NAME_RULE.match(name):
        raise HTTPException(status_code=400, detail="A skill name can use lowercase letters, numbers and single hyphens "
                                                    "(like pdf-tools), up to 64 characters, and can't start or end with a hyphen.")
    return name


def _need_runner() -> Runner:
    cli, runner = probe()
    if runner is None:
        raise HTTPException(status_code=503, detail=cli["problem"] or "The skills tool isn't available.")
    return runner


def _project_dir(project: str | None) -> Path:
    if not project or not Path(project).is_dir():
        raise HTTPException(status_code=400, detail="Open a project folder first to add skills to it.")
    return Path(project)


def inspect(source: str) -> dict:
    runner = _need_runner()
    with tempfile.TemporaryDirectory(prefix="simpld-skills-") as scratch:
        result = run_cli(runner, ["add", "--list", "--", source], scratch, INSPECT_TIMEOUT)
    output = clean(result.stdout + "\n" + result.stderr)
    if result.timed_out or result.code != 0:
        raise HTTPException(status_code=502, detail=friendly(output, result.timed_out))
    return {"source": source, "skills": parse_list(result.stdout + "\n" + result.stderr)}


def install(source: str, names: list[str] | None, scope: str, project: str | None) -> dict:
    runner = _need_runner()
    cwd = _project_dir(project) if scope == "project" else home()
    args = ["add", "-a", "universal", "-y", "--copy", "--json"]
    args += ["-g"] if scope == "global" else []
    args += [f"--skill={name}" for name in (names or ["*"])]
    args += ["--", source]  # the source is never read as an option
    result = run_cli(runner, args, cwd, INSTALL_TIMEOUT)
    results = parse_json(result.stdout)
    results = results if isinstance(results, list) else []
    installed = [item["name"] for item in results if isinstance(item, dict) and item.get("status") == "installed"
                 and isinstance(item.get("name"), str)]
    errors = [str(item.get("error") or item.get("reason") or "") for item in results
              if isinstance(item, dict) and item.get("status") in ("failed", "skipped")]
    output = clean(result.stderr + "\n" + (result.stdout if not results else ""))
    if not installed:
        raise HTTPException(status_code=502, detail=friendly("\n".join([output] + errors), result.timed_out))
    if errors:
        output += "\n" + "\n".join(errors)
    return {"installed": installed, "output": tail(output)}


def update(project: str | None) -> dict:
    runner = _need_runner()
    parts = []
    result = run_cli(runner, ["update", "-g", "-y"], home(), UPDATE_TIMEOUT)
    parts.append(clean(result.stdout + "\n" + result.stderr))
    failed = result.timed_out or result.code != 0
    if not failed and project and (Path(project) / "skills-lock.json").is_file():
        result = run_cli(runner, ["update", "-p", "-y"], project, UPDATE_TIMEOUT)
        parts.append(clean(result.stdout + "\n" + result.stderr))
        failed = result.timed_out or result.code != 0
    output = "\n\n".join(part for part in parts if part)
    if failed:
        raise HTTPException(status_code=502, detail=friendly(output, result.timed_out))
    return {"output": tail(output)}


def _inside_root(skill: Skill, project: str | None) -> bool:
    """The folder sits directly in a known skill root (checked on real paths)."""
    known = {os.path.normcase(os.path.realpath(root)) for _, root in roots(project)}
    parent = os.path.normcase(os.path.realpath(skill.path.parent))
    if parent not in known or skill.path.name in ("", ".", ".."):
        return False
    if _is_link(skill.path):
        return True  # only the link itself will go
    return os.path.normcase(os.path.dirname(os.path.realpath(skill.path))) == parent


def delete_folder(skill: Skill, project: str | None) -> None:
    """Delete a skill folder Simpld found, never anything outside the skill roots."""
    if not _inside_root(skill, project):
        raise HTTPException(status_code=400, detail="Simpld only removes skills from its skill folders, "
                                                    "and this one is somewhere else.")
    if _is_link(skill.path):
        # A symlink or junction: remove the link, leave whatever it points to.
        try:
            os.unlink(skill.path)
        except (IsADirectoryError, PermissionError, OSError):
            os.rmdir(skill.path)
        return

    def writable(function, path, _):
        os.chmod(path, stat.S_IWRITE)  # read-only files (git objects) on Windows
        function(path)
    shutil.rmtree(skill.path, onerror=writable)  # removes links inside without following them


def _drop_lock_entry(skill: Skill, project: str | None) -> None:
    path = _lock_path(skill.scope, project)
    try:
        lock = json.loads(path.read_text(encoding="utf-8"))
        entries = lock.get("skills", {})
        for key in {skill.path.name, skill.name}:
            entries.pop(key, None)
        path.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, AttributeError):
        pass


def _cli_can_remove(skill: Skill, project: str | None) -> bool:
    """Only plain names go to `skills remove`. A folder name comes from disk (a cloned
    project can ship any name plus a lock entry), and the CLI would read "-gs*" as
    options, expand globs, match names after its own cleanup, and also match lock
    sources. Anything else is deleted by Simpld itself."""
    name = skill.path.name
    cleaned = re.sub(r"[^a-z0-9._]+", "-", name.lower()).strip(".-")
    if name != cleaned or len(name) > 128:
        return False
    lock = _read_lock(_lock_path(skill.scope, project))
    return name in lock and not any(isinstance(entry, dict) and entry.get("source") == name for entry in lock.values())


def remove(skill: Skill, project: str | None) -> str:
    """Remove a skill: through the CLI when it installed it, otherwise by deleting the folder."""
    output = ""
    if skill.tracked and _cli_can_remove(skill, project):
        _, runner = probe()
        if runner is not None:
            # `--` ends the options (the CLI uses node's parseArgs, which honours it).
            args = ["remove", "-a", "universal", "-y"] + (["-g"] if skill.scope == "global" else []) + ["--", skill.path.name]
            cwd = _project_dir(project) if skill.scope == "project" else home()
            result = run_cli(runner, args, cwd, REMOVE_TIMEOUT)
            output = clean(result.stdout + "\n" + result.stderr)
    if os.path.lexists(skill.path):
        # Not tracked, no CLI, or the CLI kept it because another agent's folder uses the same name.
        delete_folder(skill, project)
        if skill.tracked:
            _drop_lock_entry(skill, project)
    return output


def create(name: str, description: str, instructions: str, scope: str, project: str | None) -> Path:
    if scope == "project":
        _project_dir(project)
    description = " ".join(description.split()) if isinstance(description, str) else ""
    if not description:
        raise HTTPException(status_code=400, detail="Describe what the skill does and when to use it.")
    if len(description) > 1024:
        raise HTTPException(status_code=400, detail="Keep the description under 1,024 characters.")
    folder = install_root(scope, project) / name
    if os.path.lexists(folder):
        raise HTTPException(status_code=409, detail=f"There's already a skill folder named {name}. Pick another name.")
    folder.mkdir(parents=True)
    body = (instructions or "").replace("\r\n", "\n").strip("\n")
    text = f"---\nname: {name}\ndescription: {json.dumps(description, ensure_ascii=False)}\n---\n\n{body}\n"
    (folder / "SKILL.md").write_text(text, encoding="utf-8", newline="\n")
    return folder


def search(query: str) -> dict:
    query = (query or "").strip()
    if not query:
        return {"results": []}
    base = os.environ.get("SKILLS_API_URL", "").strip() or "https://skills.sh"
    try:
        response = requests.get(f"{base.rstrip('/')}/api/search", params={"q": query[:200]}, timeout=15,
                                headers={"User-Agent": "Simpld"})
        response.raise_for_status()
        found = response.json().get("skills", [])
    except (requests.RequestException, ValueError, AttributeError):
        raise HTTPException(status_code=502, detail="Simpld couldn't reach the skills directory. "
                                                    "Check your internet connection and try again.") from None
    results = []
    for item in found if isinstance(found, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not isinstance(item.get("source"), str):
            continue
        installs = item.get("installs")
        slug = item.get("id")
        results.append({"name": item["name"], "source": item["source"],
                        "installs": installs if isinstance(installs, int) else None,
                        "url": f"https://skills.sh/{slug}" if isinstance(slug, str) and slug else None})
    return {"results": results[:50]}


# --- HTTP routes -----------------------------------------------------------------

class SourceBody(BaseModel):
    source: str


class InstallBody(BaseModel):
    source: str
    skills: list[str] | None = None
    scope: str = "global"


class EnabledBody(BaseModel):
    value: bool


class ManyEnabledBody(BaseModel):
    ids: list[str]
    value: bool


class CreateBody(BaseModel):
    name: str
    description: str
    instructions: str = ""
    scope: str = "global"


def _scope(value: str) -> str:
    if value not in ("global", "project"):
        raise HTTPException(status_code=400, detail="Choose where the skill goes: everywhere or this project.")
    return value


def router(store, get_project) -> APIRouter:
    api = APIRouter(prefix="/api/skills")

    def find(skill_id: str, project) -> Skill:
        skill = next((item for item in discover(project, disabled_ids(store, project)) if item.id == skill_id), None)
        if skill is None:
            raise HTTPException(status_code=404, detail="Simpld couldn't find that skill. It may have been removed.")
        return skill

    @api.get("")
    async def list_skills() -> dict:
        project = get_project()
        skills = await asyncio.to_thread(discover, project, disabled_ids(store, project))
        cli, _ = await asyncio.to_thread(probe)
        return {"skills": [skill.public() for skill in skills], "cli": cli, "project": project}

    # Declared before /{skill_id} so "search" isn't taken for an id.
    @api.get("/search")
    async def search_skills(q: str = "") -> dict:
        return await asyncio.to_thread(search, q)

    @api.get("/{skill_id}")
    async def skill_detail(skill_id: str) -> dict:
        skill = await asyncio.to_thread(find, skill_id, get_project())

        def read():
            try:
                _, body = _body(skill.path)
            except OSError:
                body = ""
            files, _ = bundled_files(skill.path)
            return {**skill.public(), "body": body.strip("\n")[:DETAIL_BODY_CHARS], "files": files}
        return await asyncio.to_thread(read)

    # A whole group at once. Declared before /{skill_id} routes.
    @api.put("/enabled")
    async def enable_skills(body: ManyEnabledBody) -> dict:
        project = get_project()
        known = {skill.id for skill in await asyncio.to_thread(discover, project, disabled_ids(store, project))}
        missing = [skill_id for skill_id in body.ids if skill_id not in known]
        if missing or not body.ids or len(body.ids) > 500:
            raise HTTPException(status_code=404, detail="Simpld couldn't find one of those skills. It may have been removed.")
        set_many_enabled(store, project, body.ids, body.value)
        skills = await asyncio.to_thread(discover, project, disabled_ids(store, project))
        return {"skills": [skill.public() for skill in skills if skill.id in set(body.ids)]}

    @api.put("/{skill_id}/enabled")
    async def enable_skill(skill_id: str, body: EnabledBody) -> dict:
        project = get_project()
        await asyncio.to_thread(find, skill_id, project)
        set_enabled(store, project, skill_id, body.value)
        return (await asyncio.to_thread(find, skill_id, project)).public()

    @api.delete("/{skill_id}")
    async def remove_skill(skill_id: str) -> dict:
        project = get_project()
        with one_at_a_time():
            skill = await asyncio.to_thread(find, skill_id, project)
            await asyncio.to_thread(remove, skill, project)
            if os.path.lexists(skill.path):
                raise HTTPException(status_code=500, detail="Simpld couldn't remove that skill's folder. "
                                                            "It may be open in another program.")
        if skill_id in disabled_ids(store, project):
            set_enabled(store, project, skill_id, True)
        return {"removed": skill_id}

    @api.post("/inspect")
    async def inspect_source(body: SourceBody) -> dict:
        source = check_source(body.source)
        with one_at_a_time():
            return await asyncio.to_thread(inspect, source)

    @api.post("/install")
    async def install_skills(body: InstallBody) -> dict:
        source, names, scope = check_source(body.source), check_skill_names(body.skills), _scope(body.scope)
        with one_at_a_time():
            return await asyncio.to_thread(install, source, names, scope, get_project())

    @api.post("/update")
    async def update_skills() -> dict:
        with one_at_a_time():
            return await asyncio.to_thread(update, get_project())

    @api.post("/create")
    async def create_skill(body: CreateBody) -> dict:
        name, scope, project = check_new_name(body.name), _scope(body.scope), get_project()
        with one_at_a_time():
            await asyncio.to_thread(create, name, body.description, body.instructions, scope, project)
        return (await asyncio.to_thread(find, f"{scope}:{name}", project)).public()

    return api
