"""Project code map for the agent: folders → files → functions, and who calls them.

Files are parsed with tree-sitter (Python, JavaScript/JSX, TypeScript/TSX, Go,
Rust, Java, C, C++). Calls are linked to project definitions by name, which
favours a definition in the same file, so the map shows where each function
is used without running or importing any project code.

`render` fits the map into a character budget. It steps down through detail
levels (signatures and callers → caller counts → the most-used functions per
file → folder summaries) and ranks what to keep by how often a function is
called and by how well it matches the focus text.
"""

from __future__ import annotations

import math
import os
import re
import subprocess
import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

try:  # Explicit imports so PyInstaller bundles every grammar.
    import tree_sitter
except ImportError:  # pragma: no cover - the map is optional
    tree_sitter = None
try:
    import tree_sitter_python
except ImportError:
    tree_sitter_python = None
try:
    import tree_sitter_javascript
except ImportError:
    tree_sitter_javascript = None
try:
    import tree_sitter_typescript
except ImportError:
    tree_sitter_typescript = None
try:
    import tree_sitter_go
except ImportError:
    tree_sitter_go = None
try:
    import tree_sitter_rust
except ImportError:
    tree_sitter_rust = None
try:
    import tree_sitter_java
except ImportError:
    tree_sitter_java = None
try:
    import tree_sitter_c
except ImportError:
    tree_sitter_c = None
try:
    import tree_sitter_cpp
except ImportError:
    tree_sitter_cpp = None

EXTENSIONS = {
    ".py": "python", ".pyw": "python",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".mts": "typescript", ".cts": "typescript", ".tsx": "tsx",
    ".go": "go", ".rs": "rust", ".java": "java",
    ".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp",
}
SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env", ".env",
    "dist", "build", "out", "target", "release", "coverage", ".next", ".nuxt", ".cache",
    ".idea", ".vscode", ".mypy_cache", ".pytest_cache", ".tox", "site-packages", "vendor",
}
MAX_FILES = 4000
MAX_FILE_BYTES = 400_000
PARSE_SECONDS = 20

_JS = {
    "defs": {"function_declaration": "function", "generator_function_declaration": "function",
             "method_definition": "method", "class_declaration": "class",
             "abstract_class_declaration": "class"},
    "calls": {"call_expression": "function", "new_expression": "constructor",
              "jsx_self_closing_element": "name", "jsx_opening_element": "name"},
}
SPECS = {
    "python": {"defs": {"function_definition": "function", "class_definition": "class"},
               "calls": {"call": "function"}},
    "javascript": _JS,
    "typescript": _JS,
    "tsx": _JS,
    "go": {"defs": {"function_declaration": "function", "method_declaration": "method"},
           "calls": {"call_expression": "function"}},
    "rust": {"defs": {"function_item": "function", "impl_item": "class", "trait_item": "class"},
             "calls": {"call_expression": "function"}},
    "java": {"defs": {"method_declaration": "method", "constructor_declaration": "method",
                      "class_declaration": "class", "interface_declaration": "class",
                      "enum_declaration": "class", "record_declaration": "class"},
             "calls": {"method_invocation": "name", "object_creation_expression": "type"}},
    "c": {"defs": {"function_definition": "function"}, "calls": {"call_expression": "function"}},
    "cpp": {"defs": {"function_definition": "function", "class_specifier": "class",
                     "struct_specifier": "class"},
            "calls": {"call_expression": "function"}},
}
IDENT = re.compile(r"[A-Za-z_$][\w$]*")
WORD = re.compile(r"[A-Za-z_][\w]{2,}")
FAMILY = {"typescript": "javascript", "tsx": "javascript", "c": "cpp"}  # languages that call each other
IMPORTING = {"python", "javascript"}  # families where cross-file names must be imported
IMPORT_NODES = {"import_statement", "import_from_statement", "future_import_statement"}
SELF = {"self", "this", "cls", "super", "Self"}
# Method names so common on built-in types that `x.append()` almost never
# means the project's own `append`; only linked when the receiver says so.
COMMON = {
    "append", "add", "get", "set", "pop", "push", "put", "items", "keys", "values", "update", "remove",
    "delete", "clear", "copy", "extend", "insert", "index", "count", "sort", "join", "split", "strip",
    "replace", "format", "encode", "decode", "read", "write", "open", "close", "load", "dump", "run",
    "start", "stop", "send", "find", "match", "test", "map", "filter", "reduce", "forEach", "then",
    "catch", "finally", "includes", "slice", "splice", "concat", "toString", "trim", "has", "next",
    "emit", "on", "off", "call", "apply", "bind", "parse", "stringify", "resolve", "reject", "all",
    "lower", "upper", "exists", "mkdir", "unwrap", "clone", "iter", "len", "size", "new", "init",
    "startswith", "endswith", "lstrip", "rstrip", "splitlines", "setdefault", "reverse", "sorted",
    "isdigit", "isalpha", "isspace", "title", "capitalize", "partition", "rpartition", "fileno",
    "flush", "seek", "tell", "readline", "readlines", "writelines", "search", "fullmatch", "group",
    "sub", "connect", "execute", "fetchone", "fetchall", "commit", "rollback", "info", "debug",
    "warning", "error", "exception", "log", "wait", "cancel", "result", "done", "acquire", "release",
    "lock", "notify", "is_file", "is_dir", "resolve", "relative_to", "with_suffix", "glob", "rglob",
    "indexOf", "trimStart", "trimEnd", "startsWith", "endsWith", "toLowerCase", "toUpperCase", "padStart",
    "keys", "entries", "some", "every", "flat", "flatMap", "fill", "assign", "freeze", "preventDefault",
    "stopPropagation", "addEventListener", "removeEventListener", "querySelector", "querySelectorAll",
    "getAttribute", "setAttribute", "focus", "blur", "click", "json", "text", "abort", "now", "max", "min",
}


def family(language: str) -> str:
    return FAMILY.get(language, language)


@dataclass
class Symbol:
    name: str
    kind: str          # function, method, class
    file: str          # project-relative POSIX path
    line: int
    params: str = ""
    parent: str = ""   # enclosing class, if any
    # (callee name, receiver) in source order, unique; receiver is the
    # identifier before the name in `receiver.name()`, or "" for a bare call.
    calls: list[tuple[str, str]] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.file}:{self.line}:{self.name}"

    @property
    def label(self) -> str:
        return f"{self.parent}.{self.name}" if self.parent else self.name


@dataclass
class FileMap:
    path: str
    language: str
    symbols: list[Symbol]
    module_calls: list[tuple[str, str]]
    # Imported name -> lowercase words of the import statement that brought it
    # in (module path parts), used to pick the right definition across files.
    imports: dict[str, set[str]] = field(default_factory=dict)


@dataclass
class CodeMap:
    root: str
    files: list[FileMap]
    skipped: int = 0          # files over the size or count limits
    partial: bool = False     # parsing stopped at the time limit
    languages: list[str] = field(default_factory=list)  # grammars available

    def __post_init__(self):
        self.symbols = [symbol for file in self.files for symbol in file.symbols]
        language = {file.path: family(file.language) for file in self.files}
        # Classes are included: `Foo()` / `new Foo()` / `<Foo/>` use them.
        by_name: dict[tuple[str, str], list[Symbol]] = defaultdict(list)
        for symbol in self.symbols:
            by_name[(language[symbol.file], symbol.name)].append(symbol)
        self.callers: dict[str, list[str]] = defaultdict(list)   # symbol key -> caller labels
        self.callees: dict[str, list[str]] = defaultdict(list)   # symbol key -> callee labels
        for file in self.files:
            callers = [(symbol, symbol.calls) for symbol in file.symbols]
            callers.append((None, file.module_calls))
            for caller, calls in callers:
                where = caller_label(file.path, caller)
                for name, receiver in calls:
                    candidates = by_name.get((language[file.path], name), ())
                    if not receiver and language[file.path] in IMPORTING:
                        candidates = imported(candidates, file, name)
                    for target in resolve(candidates, file.path, caller, receiver):
                        if caller is not None and target.key == caller.key:
                            continue  # recursion adds noise, not structure
                        if where not in self.callers[target.key]:
                            self.callers[target.key].append(where)
                        if caller is not None and target.label not in self.callees[caller.key]:
                            self.callees[caller.key].append(target.label)


def _path_words(path: str) -> set[str]:
    parts = PurePosixPath(path).parts
    return {part.lower() for part in parts[:-1]} | {PurePosixPath(path).stem.lower()}


def imported(candidates, file: FileMap, name: str) -> list[Symbol]:
    """Python and JS reach another file's function only through an import, so
    keep same-file definitions, or those in a module the import statement names."""
    local = [s for s in candidates if s.file == file.path]
    if local or name not in file.imports:
        return local
    words = file.imports[name]
    return [s for s in candidates if _path_words(s.file) & words]


def caller_label(path: str, symbol: Symbol | None) -> str:
    stem = PurePosixPath(path).stem
    return f"{stem}.{symbol.label}" if symbol else f"{stem} (module)"


def _squash(name: str) -> str:
    return name.lower().replace("_", "")


def resolve(candidates, path: str, caller: Symbol | None, receiver: str) -> list[Symbol]:
    """The definitions a call most likely means, or none when it is ambiguous.

    Bare `name()` matches functions and classes, preferring the same file.
    `self.name()` matches methods of the caller's class. `module.name()` and
    `obj.name()` match by the receiver: a file stem (`local_tools.validate`)
    or a class it names (`store.load` → Store, `manager.x` → ModelManager).
    Otherwise only a unique, uncommon method name is linked.
    """
    if not candidates:
        return []
    if not receiver:
        free = [s for s in candidates if s.kind != "method"]
        local = [s for s in free if s.file == path]
        return local or free[:3]
    methods = [s for s in candidates if s.kind == "method"]
    if receiver == "super":
        return []  # the parent class's method; which one is not known here
    if receiver in SELF:
        klass = caller.parent if caller else ""
        return [s for s in methods if s.file == path and s.parent == klass] or \
            [s for s in methods if s.file == path]
    wanted = _squash(receiver)
    by_module = [s for s in candidates if s.kind != "method" and _squash(PurePosixPath(s.file).stem) == wanted]
    if by_module:
        return by_module
    common = methods[0].name in COMMON or methods[0].name.startswith("__") if methods else True

    def names_class(parent: str) -> bool:
        parent = _squash(parent)
        if parent == wanted:
            return True
        # Suffix matches (manager → ModelManager) need real words, and a name
        # as common as `startswith` needs the exact class (string ≠ UserString).
        if common or len(wanted) < 4 or len(parent) < 4:
            return False
        return parent.endswith(wanted) or wanted.endswith(parent)

    by_class = [s for s in methods if s.parent and names_class(s.parent)]
    if by_class:
        return by_class[:3]
    if len(methods) == 1 and not common:
        return methods
    return []


# --- parsing -----------------------------------------------------------------

def _languages() -> dict:
    if tree_sitter is None:
        return {}
    loaders = {
        "python": (tree_sitter_python, "language"),
        "javascript": (tree_sitter_javascript, "language"),
        "typescript": (tree_sitter_typescript, "language_typescript"),
        "tsx": (tree_sitter_typescript, "language_tsx"),
        "go": (tree_sitter_go, "language"),
        "rust": (tree_sitter_rust, "language"),
        "java": (tree_sitter_java, "language"),
        "c": (tree_sitter_c, "language"),
        "cpp": (tree_sitter_cpp, "language"),
    }
    languages = {}
    for name, (module, attribute) in loaders.items():
        if module is None:
            continue
        try:
            languages[name] = tree_sitter.Language(getattr(module, attribute)())
        except Exception:
            continue
    return languages


def _text(node) -> str:
    return node.text.decode("utf-8", errors="replace") if node is not None else ""


def _last_identifier(node) -> str:
    names = IDENT.findall(_text(node))
    return names[-1] if names else ""


def _def_name(node, language) -> str:
    if node.type == "impl_item":
        return _last_identifier(node.child_by_field_name("type"))
    name = node.child_by_field_name("name")
    if name is not None:
        return _text(name)
    declarator = node.child_by_field_name("declarator")  # C / C++
    while declarator is not None and declarator.type not in {
            "identifier", "field_identifier", "qualified_identifier", "destructor_name", "operator_name"}:
        declarator = declarator.child_by_field_name("declarator")
    return _last_identifier(declarator)


def _params(node) -> str:
    params = node.child_by_field_name("parameters")
    if params is None:
        declarator = node.child_by_field_name("declarator")
        while declarator is not None and params is None:
            params = declarator.child_by_field_name("parameters")
            declarator = declarator.child_by_field_name("declarator")
    text = " ".join(_text(params).split())
    return text if len(text) <= 60 else text[:57] + "...)"


NAME_FIELDS = ("property", "attribute", "field", "name")
OBJECT_FIELDS = ("object", "operand", "value", "argument", "path", "scope")
PLAIN = {"identifier", "property_identifier", "field_identifier", "type_identifier",
         "namespace_identifier", "package_identifier", "this", "self", "super"}


def _field(node, names):
    for name in names:
        child = node.child_by_field_name(name)
        if child is not None:
            return child
    return None


def _receiver(obj) -> str:
    """The identifier a member call is made on; "?" when it is an expression."""
    if obj is None:
        return ""
    if obj.type in PLAIN:
        return _text(obj)
    if obj.type == "call" and _text(obj).startswith("super"):
        return "super"
    inner = _field(obj, NAME_FIELDS)  # self.store.load() → receiver "store"
    if inner is not None and _field(obj, OBJECT_FIELDS) is not None:
        return _last_identifier(inner)
    return "?"


def _callee(node, call_field: str) -> tuple[str, str]:
    """(name, receiver) for a call node; ("", "") when it calls nothing nameable."""
    if node.type == "method_invocation":  # Java keeps object and name on the call
        return _text(node.child_by_field_name("name")), _receiver(node.child_by_field_name("object"))
    target = node.child_by_field_name(call_field)
    if target is None:
        return "", ""
    if node.type in {"jsx_self_closing_element", "jsx_opening_element"}:
        name = _last_identifier(target)
        # Lowercase tags are HTML elements, not components.
        return (name, "") if name[:1].isupper() else ("", "")
    if target.type in PLAIN:
        return _text(target), ""
    name_node, obj = _field(target, NAME_FIELDS), _field(target, OBJECT_FIELDS)
    if name_node is None or obj is None:
        return _last_identifier(target), ""
    return _last_identifier(name_node), _receiver(obj)


def _arrow_name(node) -> str:
    """`const name = () => {}` and `name = function () {}` define `name`."""
    parent = node.parent
    if parent is not None and parent.type in {"variable_declarator", "public_field_definition", "field_definition"}:
        return _text(parent.child_by_field_name("name"))
    if parent is not None and parent.type == "assignment_expression":
        return _last_identifier(parent.child_by_field_name("left"))
    if parent is not None and parent.type == "pair":
        return _last_identifier(parent.child_by_field_name("key"))
    return ""


def parse_file(parser, language: str, source: bytes, path: str) -> FileMap:
    spec = SPECS[language]
    tree = parser.parse(source)
    symbols: list[Symbol] = []
    module_calls: list[tuple[str, str]] = []
    imports: dict[str, set[str]] = {}
    js = language in {"javascript", "typescript", "tsx"}

    # Iterative walk carrying the enclosing definition and class.
    stack = [(tree.root_node, None, "")]
    while stack:
        node, owner, klass = stack.pop()
        if node.type in IMPORT_NODES:
            words = IDENT.findall(_text(node))
            lowered = {word.lower() for word in words}
            for word in words:
                imports.setdefault(word, set()).update(lowered)
            continue
        kind = spec["defs"].get(node.type)
        if kind is None and js and node.type in {"arrow_function", "function_expression", "function"}:
            name = _arrow_name(node)
            kind = "function" if name else None
        else:
            name = _def_name(node, language) if kind else ""
        if kind and name:
            if kind != "class" and klass:
                kind = "method"
            symbol = Symbol(name, kind, path, node.start_point[0] + 1,
                            "" if kind == "class" else _params(node), "" if kind == "class" else klass)
            symbols.append(symbol)
            if kind == "class":
                klass = name
            else:
                owner = symbol
        callee_field = spec["calls"].get(node.type)
        if callee_field:
            call = _callee(node, callee_field)
            if call[0]:
                target = owner.calls if owner is not None else module_calls
                if call not in target:
                    target.append(call)
        for child in reversed(node.named_children):
            stack.append((child, owner, klass))
    return FileMap(path, language, symbols, module_calls, imports)


# --- project walk and cache --------------------------------------------------

_cache: dict[str, tuple[int, int, FileMap]] = {}       # file -> (mtime, size, parsed)
_linked: dict[str, tuple[tuple, "CodeMap"]] = {}         # folder -> (file signature, map)
_cache_lock = threading.Lock()


def _candidate_files(root: Path) -> list[Path]:
    """Source files, honouring .gitignore when the project is a git checkout."""
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        listed = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=root, capture_output=True, timeout=10, creationflags=flags, check=True,
        ).stdout.decode("utf-8", errors="replace").split("\0")
        paths = [root / item for item in listed if item]
    except (OSError, subprocess.SubprocessError):
        paths = []
        for directory, folders, files in os.walk(root):
            folders[:] = sorted(name for name in folders if name not in SKIP_DIRS and not name.startswith("."))
            paths.extend(Path(directory) / name for name in sorted(files))
    keep = []
    for path in paths:
        relative = path.relative_to(root)
        if any(part in SKIP_DIRS for part in relative.parts[:-1]):
            continue
        if path.suffix.lower() in EXTENSIONS and not path.name.endswith((".min.js", ".d.ts")):
            keep.append(path)
    return sorted(keep)


def build(project: str | os.PathLike, subpath: str = "", time_limit: float = PARSE_SECONDS,
          focus: str = "") -> CodeMap:
    """Parse the project (or one folder of it); unchanged files come from cache.

    Parsing stops after `time_limit` seconds of new work and the map is marked
    partial. Files whose path matches `focus` go first, then shallower files,
    so a partial map still covers what matters. Cached files cost almost
    nothing, so each later build picks up where the last one stopped.
    """
    root = Path(project).resolve()
    languages = _languages()
    base = (root / subpath).resolve() if subpath else root
    if base != root and root not in base.parents:
        raise ValueError("The path must be inside the current project.")
    if not base.exists():
        raise ValueError(f"No such folder: {subpath or root}")
    candidates = [path for path in _candidate_files(root) if base == root or base in path.parents or path == base]
    terms = _terms(focus)
    candidates.sort(key=lambda path: (not (terms and _matches(path.as_posix(), terms)), len(path.parts), str(path)))
    parsers = {}
    files, skipped, partial = [], 0, False
    signature = []
    started = time.monotonic()
    for path in candidates:
        language = EXTENSIONS[path.suffix.lower()]
        if language not in languages:
            continue
        if len(files) >= MAX_FILES:
            skipped += 1
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size > MAX_FILE_BYTES:
            skipped += 1
            continue
        key = str(path)
        with _cache_lock:
            cached = _cache.get(key)
        if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
            files.append(cached[2])
            signature.append((key, stat.st_mtime_ns, stat.st_size))
            continue
        if time.monotonic() - started > time_limit:
            partial = True  # out of time for new parsing; cached files still count
            continue
        try:
            source = path.read_bytes()
        except OSError:
            continue
        parser = parsers.get(language) or parsers.setdefault(language, tree_sitter.Parser(languages[language]))
        parsed = parse_file(parser, language, source, path.relative_to(root).as_posix())
        with _cache_lock:
            _cache[key] = (stat.st_mtime_ns, stat.st_size, parsed)
        files.append(parsed)
        signature.append((key, stat.st_mtime_ns, stat.st_size))
    # Linking calls is the slow part for big projects: reuse the last map of
    # this folder when no file changed since.
    signature = (tuple(sorted(signature)), skipped, partial)
    with _cache_lock:
        previous = _linked.get(str(base))
    if previous and previous[0] == signature:
        return previous[1]
    files.sort(key=lambda file: file.path)  # parse order is by priority; maps read by path
    mapped = CodeMap(str(root), files, skipped, partial, sorted(languages))
    with _cache_lock:
        _linked[str(base)] = (signature, mapped)
    return mapped


_warming: set[str] = set()


def warm(project: str | os.PathLike) -> None:
    """Finish parsing a project in the background so later maps are complete."""
    root = str(Path(project).resolve())
    with _cache_lock:
        if root in _warming:
            return
        _warming.add(root)

    def work():
        try:
            for _ in range(30):  # bounded: at most ~10 minutes of parsing
                if not build(root).partial:
                    break
        except Exception:
            pass
        finally:
            with _cache_lock:
                _warming.discard(root)

    threading.Thread(target=work, name="simpld-code-map", daemon=True).start()


# --- system prompt snapshot --------------------------------------------------

# Small enough that a new chat's prompt stays quick to process on modest GPUs;
# the new_code_map tool returns more.
SYSTEM_BUDGET = 8_000
# The first message of a chat waits for this map, so cap new parsing work.
SYSTEM_PARSE_SECONDS = 8
_snapshots: dict[tuple[str, str], str] = {}


def system_map(project: str | os.PathLike, focus: str = "") -> str:
    """The map for a chat's system prompt, built once per (project, focus).

    Callers pass the chat's first user message as `focus`, so the snapshot
    stays identical for the whole conversation. A system prompt that changed
    between turns would make llama.cpp re-read the entire chat every turn.
    """
    if not Path(project).is_dir():
        return ""
    key = (str(Path(project).resolve()), focus)
    with _cache_lock:
        if key in _snapshots:
            return _snapshots[key]
    mapped = build(project, time_limit=SYSTEM_PARSE_SECONDS, focus=focus)
    if mapped.partial:
        warm(project)
    text = render(mapped, SYSTEM_BUDGET, focus=focus) if mapped.files else ""
    with _cache_lock:
        if len(_snapshots) >= 32:
            _snapshots.pop(next(iter(_snapshots)))
        _snapshots[key] = text
    return text


# --- rendering ---------------------------------------------------------------

STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "can", "you", "how", "what", "where", "why", "make",
    "add", "fix", "please", "code", "file", "files", "function", "functions", "from", "into", "does",
    "are", "was", "has", "have", "use", "using", "want", "need", "should", "would", "could", "lets",
    "let", "about", "work", "works", "change", "update", "new", "all", "any", "out", "not", "but",
}
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)(/|$)|(^|/)test_[^/]*$|_test\.|\.(test|spec)\.")
# Detail tiers, most to least: full, callers only, caller count, hidden.
FULL, CALLERS, COUNT, HIDDEN = range(4)
# Rank distance between one detail step and the next (see render): smaller
# keeps more detail on top-ranked code, larger keeps more code listed.
DETAIL_GAP = 0.25


def _terms(focus: str) -> set[str]:
    return {word.lower() for word in WORD.findall(focus or "") if word.lower() not in STOP_WORDS}


def _matches(text: str, terms: set[str]) -> bool:
    lowered = text.lower()
    return any(term in lowered for term in terms)


def _short(items: list[str], limit: int) -> str:
    shown = ", ".join(items[:limit])
    return shown + (f" +{len(items) - limit}" if len(items) > limit else "")


def render(code_map: CodeMap, budget: int = 16_000, focus: str = "", strict: bool = False) -> str:
    """Text map within `budget` characters.

    Every function starts at full detail. While the map is too big, the
    lowest-ranked functions lose detail first (callees, then caller names,
    then the line itself), a slice at a time, so the most-used and most
    relevant code keeps the most context. Rank = how often a function is
    called, plus a large boost when it matches `focus`; tests rank lower.
    With `strict`, only functions matching `focus` and their direct callers
    and callees are mapped at all.
    """
    terms = _terms(focus)
    callers, callees = code_map.callers, code_map.callees
    symbols = list(code_map.symbols)

    if strict and terms:
        hits = {s.key for s in symbols if _matches(s.label, terms) or _matches(s.file, terms)}
        hit_labels = {s.label for s in symbols if s.key in hits}
        hit_callers = {c for s in symbols if s.key in hits for c in callers.get(s.key, ())}
        symbols = [s for s in symbols if s.key in hits
                   or caller_label(s.file, s) in hit_callers                       # calls a hit
                   or any(label in hit_labels for label in callees.get(s.key, ()))]

    # Relevance: focus words found in a symbol's name or path, each weighted
    # by rarity (IDF), so "json" counts for far more than "errors" or "handle"
    # in a project where those appear everywhere.
    matched = {s.key: {t for t in terms if t in s.label.lower() or t in s.file.lower()} for s in symbols} if terms else {}
    frequency = Counter(term for hits in matched.values() for term in hits)
    rarity = {term: math.log((len(symbols) + 1) / (frequency[term] + 1)) + 0.1 for term in terms}

    def score(symbol: Symbol) -> float:
        value = 2.0 * len(callers.get(symbol.key, ())) + 0.5 * len(callees.get(symbol.key, ())) + 1
        if terms:
            # Large enough that relevant code outranks merely popular code.
            value += 200 * sum(rarity[term] for term in matched[symbol.key])
        if TEST_PATH.search(symbol.file):
            value *= 0.3
        return value

    ranked = sorted(symbols, key=score)            # lowest rank first: demoted first
    tier = {symbol.key: FULL for symbol in symbols}
    by_file: dict[str, list[Symbol]] = defaultdict(list)
    for symbol in symbols:
        by_file[symbol.file].append(symbol)
    for items in by_file.values():
        items.sort(key=lambda s: s.line)

    total_functions = sum(1 for s in code_map.symbols if s.kind != "class")
    counts = Counter(file.language for file in code_map.files)
    header = [
        f"Code map of {code_map.root}: {len(code_map.files)} files, {total_functions} functions "
        f"({', '.join(f'{name} {count}' for name, count in counts.most_common())}).",
        "Format: folder/ > file > name(params) :line  <- called from  -> calls"
        " (project code only; '<- 3' means 3 callers).",
    ]
    if code_map.partial or code_map.skipped:
        header.append(f"Note: incomplete map ({code_map.skipped} large or excess files skipped"
                      f"{', parse time limit reached' if code_map.partial else ''}).")
    if strict and terms:
        header.append(f"Filtered to: {', '.join(sorted(terms))} and their direct callers and callees.")
    elif terms:
        header.append(f"Ranked for: {', '.join(sorted(terms))}.")

    def entry(symbol: Symbol, level: int) -> str:
        if symbol.kind == "class":
            return f"class {symbol.name} :{symbol.line}"
        params = (symbol.params or "()") if level <= CALLERS else "()"
        text = f"{symbol.label}{params} :{symbol.line}"
        incoming = callers.get(symbol.key, [])
        if incoming:
            text += f"  <- {_short(incoming, 5)}" if level <= CALLERS else f"  <- {len(incoming)}"
        outgoing = callees.get(symbol.key, [])
        if level == FULL and outgoing:
            text += f"  -> {_short(outgoing, 5)}"
        return text

    folders: dict[str, list[str]] = defaultdict(list)
    for path in sorted(by_file):
        folders[str(PurePosixPath(path).parent)].append(path)

    def tree() -> str:
        lines = list(header)
        hidden_folders = hidden_files = 0
        for folder in sorted(folders):
            shown = [p for p in folders[folder] if any(tier[s.key] < HIDDEN for s in by_file[p])]
            if not shown:
                hidden_folders += 1
                hidden_files += len(folders[folder])
                continue
            lines.append(("." if folder == "." else folder) + "/")
            for path in shown:
                lines.append(f"  {PurePosixPath(path).name}")
                hidden = 0
                for symbol in by_file[path]:
                    if tier[symbol.key] == HIDDEN:
                        hidden += 1
                    else:
                        lines.append(f"    {entry(symbol, tier[symbol.key])}")
                if hidden:
                    lines.append(f"    ... {hidden} more")
            if len(shown) < len(folders[folder]):
                lines.append(f"  ... {len(folders[folder]) - len(shown)} more files")
        if hidden_files:
            lines.append(f"... {hidden_files} files in {hidden_folders} more folders")
        return "\n".join(lines)

    sizer = _Sizer(header, folders, by_file, tier, entry)
    # Demote one step at a time, tracking the exact length of tree(), and stop
    # as soon as the map fits. Steps are interleaved by rank so detail falls
    # off as a gradient: when the top-ranked functions first lose their
    # callees, the bottom-ranked are already down to caller counts, and they
    # disappear well before the top loses anything more.
    count = max(len(ranked), 1)
    steps = sorted((index / count + (level - CALLERS) * DETAIL_GAP, index, level)
                   for index in range(len(ranked)) for level in (CALLERS, COUNT, HIDDEN))
    for _, index, level in steps:
        if sizer.total <= budget:
            return tree()
        sizer.demote(ranked[index], level)
    if sizer.total <= budget:
        return tree()
    return _folders_only(header, by_file, ranked, entry, budget)


class _Sizer:
    """Exact character count of render()'s tree() as symbols are demoted.

    Keeps per-file and per-folder line totals so each demotion updates the
    count in constant time, instead of re-measuring the whole map.
    """

    def __init__(self, header, folders, by_file, tier, entry):
        self.tier, self.entry = tier, entry
        self.cache: dict[tuple[str, int], int] = {}
        self.folder_of = {path: folder for folder, paths in folders.items() for path in paths}
        self.files_in = {folder: len(paths) for folder, paths in folders.items()}
        # Fixed parts of each line, measured once: "\n  name" and "\nfolder/".
        self.file_line = {path: 3 + len(PurePosixPath(path).name) for path in by_file}
        self.folder_line = {folder: 2 + len("." if folder == "." else folder) for folder in folders}
        self.visible = {path: len(items) for path, items in by_file.items()}
        self.hidden = dict.fromkeys(by_file, 0)
        self.body = {path: sum(5 + self.length(s, tier[s.key]) for s in items) for path, items in by_file.items()}
        self.shown = {folder: len(paths) for folder, paths in folders.items()}
        self.files_sum = {folder: sum(self.file_size(p) for p in paths) for folder, paths in folders.items()}
        self.hidden_files = self.hidden_folders = 0
        self.total = len("\n".join(header)) + sum(self.folder_size(f) for f in folders)

    def length(self, symbol, level) -> int:
        key = (symbol.key, level)
        if key not in self.cache:
            self.cache[key] = len(self.entry(symbol, level))
        return self.cache[key]

    def file_size(self, path) -> int:
        if not self.visible[path]:
            return 0
        size = self.file_line[path] + self.body[path]
        if self.hidden[path]:
            size += len(f"\n    ... {self.hidden[path]} more")
        return size

    def folder_size(self, folder) -> int:
        shown = self.shown[folder]
        if not shown:
            return 0
        size = self.folder_line[folder] + self.files_sum[folder]
        if shown < self.files_in[folder]:
            size += len(f"\n  ... {self.files_in[folder] - shown} more files")
        return size

    def tail_size(self) -> int:
        if not self.hidden_files:
            return 0
        return len(f"\n... {self.hidden_files} files in {self.hidden_folders} more folders")

    def demote(self, symbol, level) -> None:
        old = self.tier[symbol.key]
        if old >= level:
            return
        path = symbol.file
        folder = self.folder_of[path]
        before = self.folder_size(folder) + self.tail_size()
        old_file = self.file_size(path)
        self.body[path] -= 5 + self.length(symbol, old)
        if level == HIDDEN:
            self.visible[path] -= 1
            self.hidden[path] += 1
        else:
            self.body[path] += 5 + self.length(symbol, level)
        self.tier[symbol.key] = level
        new_file = self.file_size(path)
        self.files_sum[folder] += new_file - old_file
        if old_file and not new_file:      # the file's last visible entry went
            self.shown[folder] -= 1
            if not self.shown[folder]:
                self.hidden_folders += 1
                self.hidden_files += self.files_in[folder]
        self.total += self.folder_size(folder) + self.tail_size() - before


def _folders_only(header, by_file, ranked, entry, budget) -> str:
    """Last resort for huge projects: folder counts, then the top functions."""
    lines = list(header) + ["Too large to list each file; folders, then the highest-ranked functions:"]
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for path, items in by_file.items():
        folder = str(PurePosixPath(path).parent)
        totals[folder][0] += 1
        totals[folder][1] += sum(1 for s in items if s.kind != "class")
    used = len("\n".join(lines))
    listed = 0
    for folder, (files, functions) in sorted(totals.items()):
        line = f"{'.' if folder == '.' else folder}/  {files} files, {functions} functions"
        if used + len(line) + 1 > budget * 0.6:
            lines.append(f"... {len(totals) - listed} more folders")
            break
        lines.append(line)
        used += len(line) + 1
        listed += 1
    lines.append("Top functions:")
    used = len("\n".join(lines))
    for symbol in reversed(ranked):
        line = f"  {symbol.file} {entry(symbol, COUNT)}"
        if used + len(line) + 1 > budget:
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines)
