"""Shell commands that keep running in the background after the model moves on."""

from __future__ import annotations

import os
import subprocess
import threading
import time
from itertools import count

OUTPUT_LIMIT = 200_000  # characters of recent output kept per process
_NO_WINDOW = 0x08000000

_lock = threading.Lock()
_ids = count(1)
_processes: dict[int, dict] = {}


def shell_command(command: str) -> list[str]:
    if os.name == "nt":
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command]
    return ["/bin/sh", "-c", command]


def kill_tree(pid: int) -> None:
    """Stop a process and everything it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW, check=False)
    else:
        import signal
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _collect(entry: dict, process: subprocess.Popen) -> None:
    for chunk in iter(lambda: process.stdout.read1(8192), b""):
        text = chunk.decode("utf-8", errors="replace")
        with _lock:
            entry["output"] = (entry["output"] + text)[-OUTPUT_LIMIT:]
    code = process.wait()
    with _lock:
        entry["exit_code"] = code
        entry["finished"] = time.time()
        if entry["status"] == "running":
            entry["status"] = "exited"


def start(command: str, project: str) -> dict:
    process = subprocess.Popen(
        shell_command(command), cwd=project, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        **({"creationflags": _NO_WINDOW} if os.name == "nt" else {"start_new_session": True}),
    )
    with _lock:
        entry = {"id": next(_ids), "command": command, "project": project, "pid": process.pid,
                 "status": "running", "exit_code": None, "started": time.time(), "finished": None,
                 "output": "", "_process": process}
        _processes[entry["id"]] = entry
    threading.Thread(target=_collect, args=(entry, process), daemon=True).start()
    return snapshot(entry["id"])


def snapshot(process_id: int, tail: int | None = None) -> dict:
    with _lock:
        entry = _processes.get(process_id)
        if entry is None:
            raise KeyError(process_id)
        public = {key: value for key, value in entry.items() if not key.startswith("_")}
    if tail is not None:
        public["truncated"] = len(public["output"]) > tail
        public["output"] = public["output"][-tail:]
    return public


def listing(tail: int = 4000) -> list[dict]:
    with _lock:
        ids = sorted(_processes, reverse=True)
    return [snapshot(process_id, tail) for process_id in ids]


def stop(process_id: int) -> dict:
    with _lock:
        entry = _processes.get(process_id)
        if entry is None:
            raise KeyError(process_id)
        process = entry["_process"]
        running = process.poll() is None
        if running:
            entry["status"] = "stopped"
    if running:
        kill_tree(process.pid)
    return snapshot(process_id)


def remove(process_id: int) -> None:
    """Forget a process, stopping it first if it is still running."""
    stop(process_id)
    with _lock:
        _processes.pop(process_id, None)


def stop_all() -> None:
    with _lock:
        ids = list(_processes)
    for process_id in ids:
        try:
            stop(process_id)
        except KeyError:
            pass
