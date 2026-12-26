"""Local tools. Authorization is enforced by tool_chat before execution."""
import asyncio
import os
from pathlib import Path

from backend import images, mcp_auth, processes, web_tools

DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 3600
READ_LINES = 2000          # lines read_file returns when no limit is given
READ_CHARS = 60000         # most characters one read_file call returns


def schema(name, description, properties, required):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": {key: {"type": "string", "description": value} for key, value in properties.items()},
                           "required": required, "additionalProperties": False}}}


TOOLS = web_tools.TOOLS + [
    schema("read_file", f"Read a UTF-8 text file, or look at an image (PNG, JPEG, GIF, WebP or BMP; images larger than "
           "720p are scaled down). Relative paths use the current project. For text, returns up to "
           f"{READ_LINES} lines (at most {READ_CHARS} characters) starting at offset. If more remains, the result has "
           "next_offset: call again with that offset to keep reading.",
           {"path": "File path", "offset": "Line number to start at, counting from 1 (default 1)",
            "limit": f"Most lines to return (default {READ_LINES})"}, ["path"]),
    schema("write_file", "Create or replace a UTF-8 file. Creates parent directories.", {"path": "File path", "content": "Complete file content"}, ["path", "content"]),
    schema("edit_file", "Replace one exact occurrence of old_text in a UTF-8 file. Fails if the match is missing or ambiguous.", {"path": "File path", "old_text": "Exact text to replace", "new_text": "Replacement text"}, ["path", "old_text", "new_text"]),
    schema("shell", "Run a shell command in the current project (PowerShell on Windows). It is stopped after `timeout` seconds (default 60). "
           "For servers, watchers or anything long-running, set background to true: it starts, returns an id right away, and keeps running; "
           "check it with background_output.",
           {"command": "Command to execute",
            "timeout": f"Seconds to wait before stopping the command (default {DEFAULT_TIMEOUT}, max {MAX_TIMEOUT}). Ignored when background is true.",
            "background": "true to run in the background and return immediately; false (default) to wait for it to finish."},
           ["command"]),
    schema("background_output", "Show the status and recent output of a background command started by shell. Omit id to list all of them.",
           {"id": "Background command id (optional)"}, []),
    schema("stop_background", "Stop a background command started by shell, including any programs it started.",
           {"id": "Background command id"}, ["id"]),
]
NAMES = {tool["function"]["name"] for tool in TOOLS}
AUTO = {
    "read_only": {"read_file", "search_web", "web_fetch", "background_output"},
    "accept_edits": {"read_file", "search_web", "web_fetch", "background_output", "write_file", "edit_file"},
    "allow_all": NAMES,
}


def file_path(arguments, project):
    raw = arguments.get("path")
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("Provide a file path.")
    path = Path(raw).expanduser()
    path = (Path(project) / path).resolve() if not path.is_absolute() else path.resolve()
    if mcp_auth.is_private(path):
        raise ValueError("That file holds the person's sign-ins, so it is off limits.")
    return path


def validate(name, arguments):
    if name not in NAMES:
        raise ValueError(f"Unknown tool: {name}")
    spec = next(tool["function"]["parameters"] for tool in TOOLS if tool["function"]["name"] == name)
    if not isinstance(arguments, dict) or set(arguments) - set(spec["properties"]):
        raise ValueError("Invalid tool arguments.")
    if any(key not in arguments for key in spec["required"]) or any(not isinstance(value, str) for value in arguments.values()):
        raise ValueError("Required tool arguments must be strings.")
    if sum(len(value) for value in arguments.values()) > 1_000_000:
        raise ValueError("Tool arguments exceed 1 MB.")


def _line_number(arguments, key, default):
    raw = arguments.get(key, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{key} must be a whole number of lines.") from None
    if value < 1:
        raise ValueError(f"{key} must be 1 or more.")
    return value


def read_file(path, arguments):
    """One page of a text file: `limit` lines from line `offset`, capped at READ_CHARS characters."""
    offset = _line_number(arguments, "offset", 1)
    limit = _line_number(arguments, "limit", READ_LINES)
    parts, size, total, cut, partial = [], 0, 0, False, False
    with path.open("r", encoding="utf-8", newline="") as handle:
        for total, line in enumerate(handle, 1):
            if total < offset or len(parts) >= limit or cut:
                continue
            if size + len(line) > READ_CHARS:
                if not parts:  # one line longer than a page: return its start
                    parts.append(line[:READ_CHARS])
                    size, partial = READ_CHARS, True
                cut = True
                continue
            parts.append(line)
            size += len(line)
    if offset > max(total, 1):
        raise ValueError(f"offset {offset} is past the end of the file, which has {total} lines.")
    end = offset + len(parts) - 1  # offset - 1 for an empty file
    result = {"path": str(path), "content": "".join(parts), "start_line": offset, "end_line": end, "total_lines": total}
    if end < total:
        result["next_offset"] = end + 1
    if partial:
        result["note"] = f"Line {offset} is longer than {READ_CHARS} characters; only its start is shown."
    return result


def execute_file(name, arguments, project):
    path = file_path(arguments, project)
    if name == "read_file":
        return images.read(path) if images.is_image(path) else read_file(path, arguments)
    if name == "edit_file":
        with path.open("r", encoding="utf-8", newline="") as handle:
            content = handle.read(1_000_001)
        if len(content) > 1_000_000:
            raise ValueError("File exceeds the 1 MB limit.")
        old = arguments["old_text"]
        if not old or content.count(old) != 1:
            raise ValueError("old_text must match exactly once. Read the file and retry.")
        content = content.replace(old, arguments["new_text"], 1)
    else:
        content = arguments["content"]
        path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(content)
    return {"path": str(path), "characters_written": len(content)}


def _timeout(arguments):
    raw = arguments.get("timeout", "").strip()
    if not raw:
        return DEFAULT_TIMEOUT
    try:
        value = float(raw)
    except ValueError:
        raise ValueError("timeout must be a number of seconds.") from None
    if not 0 < value <= MAX_TIMEOUT:
        raise ValueError(f"timeout must be between 1 and {MAX_TIMEOUT} seconds.")
    return value


def _process_id(arguments):
    try:
        return int(arguments["id"].strip())
    except ValueError:
        raise ValueError("id must be a background command number.") from None


def _background(name, arguments, project):
    if name == "stop_background":
        try:
            return processes.stop(_process_id(arguments))
        except KeyError:
            raise ValueError("No background command has that id.") from None
    if arguments.get("id", "").strip():
        try:
            return processes.snapshot(_process_id(arguments), tail=20000)
        except KeyError:
            raise ValueError("No background command has that id.") from None
    return {"background_commands": [{key: value for key, value in entry.items() if key != "output"}
                                    for entry in processes.listing(tail=0)]}


async def execute(name, arguments, project):
    if name in {"search_web", "web_fetch"}:
        return await asyncio.wait_for(asyncio.to_thread(web_tools.execute, name, arguments), 30)
    if name in {"background_output", "stop_background"}:
        return await asyncio.to_thread(_background, name, arguments, project)
    if name != "shell":
        return await asyncio.to_thread(execute_file, name, arguments, project)
    if not arguments["command"].strip():
        raise ValueError("Provide a command.")
    background = arguments.get("background", "").strip().lower()
    if background not in {"", "true", "false"}:
        raise ValueError("background must be true or false.")
    if background == "true":
        started = await asyncio.to_thread(processes.start, arguments["command"], project)
        await asyncio.sleep(1)  # Catch commands that fail immediately.
        return {**processes.snapshot(started["id"], tail=4000), "background": True,
                "note": "Running in the background. Use background_output to check on it."}
    timeout = _timeout(arguments)
    process = await asyncio.create_subprocess_exec(*processes.shell_command(arguments["command"]), cwd=project,
                                                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT,
                                                **({"creationflags": 0x08000000} if os.name == "nt" else {"start_new_session": True}))
    output = bytearray()
    timed_out = False
    async def collect():
        while chunk := await process.stdout.read(8192):
            if len(output) < 60000:
                output.extend(chunk[:60000 - len(output)])
        await process.wait()
    try:
        await asyncio.wait_for(collect(), timeout)
    except TimeoutError:
        timed_out = True
    finally:
        if process.returncode is None:
            await asyncio.to_thread(processes.kill_tree, process.pid)
            await process.wait()
    result = {"exit_code": process.returncode, "output": output.decode("utf-8", errors="replace"), "truncated": len(output) >= 60000}
    if timed_out:
        result.update(timed_out=True, note=f"Stopped after {timeout:g} seconds. Use a longer timeout, or background true for long-running programs.")
    return result
