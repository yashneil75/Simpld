"""Find, start and stop the inference servers.

Mainline llama.cpp's llama-server comes from the environment override, bundle, or PATH. The Simpld
runtime (an InferSSD fork, github.com/yashneil75/simpld-runtimes) runs models too big for memory by
reading their experts from the SSD.
"""

from __future__ import annotations

import ctypes
import functools
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

_EXE = ".exe" if os.name == "nt" else ""
LLAMA_NAME = "llama-server" + _EXE
# The Simpld runtime's package brings its own Python.
_STREAMING_PYTHON = Path("python", "python.exe") if os.name == "nt" else Path("python", "bin", "python3")
# Its `launch` command, which the packaged `inferssd` leaves out: `serve` always keeps prompts on disk.
# --thread-offset is ours: it shifts the thread counts the launcher chose. They always leave 2 CPU threads free.
_STREAMING_ENTRY = """
import argparse, dataclasses, os, sys
from inferssd.launch import typed, typed_command
parser = argparse.ArgumentParser()
commands = parser.add_subparsers(dest="command", required=True)
typed_command.add_command(commands)
commands.choices["launch"].add_argument("--thread-offset", type=int, default=0)
args = parser.parse_args()
pools, most = typed.threadpools, max((os.cpu_count() or 1) - 2, 1)
def move(count):
    return count if count is None else max(1, min(count + args.thread_offset, most))
def shifted(*given):
    found = pools(*given)
    return dataclasses.replace(found, decode=move(found.decode), batch=move(found.batch))
typed.threadpools = shifted
sys.exit(typed_command.run(args))
"""
# How long the Simpld runtime gets to stop by itself; the desktop shell allows the backend 8 seconds.
STREAMING_STOP_SECONDS = 6


def executable() -> Path | None:
    candidates = []
    if configured := os.environ.get("SIMPLD_LLAMA_SERVER"):
        candidates.append(Path(configured))
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).parent / "llama" / LLAMA_NAME)
    candidates.append(Path(__file__).resolve().parents[1] / "runtime" / "llama" / LLAMA_NAME)
    if found := shutil.which("llama-server"):
        candidates.append(Path(found))
    return next((path.resolve() for path in candidates if path.is_file()), None)


def streaming_package() -> Path | None:
    """The Simpld runtime's package folder."""
    candidates = []
    if configured := os.environ.get("SIMPLD_RUNTIME"):
        candidates.append(Path(configured))
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).parent / "simpld-runtime")
    candidates.append(Path(__file__).resolve().parents[1] / "runtime" / "simpld-runtime")
    return next((path.resolve() for path in candidates if (path / _STREAMING_PYTHON).is_file()), None)


@functools.lru_cache(maxsize=1)
def streaming_architectures() -> frozenset[str]:
    """The GGUF architectures the bundled Simpld runtime can stream, asked of the runtime itself."""
    package = streaming_package()
    if package is None:
        return frozenset()
    try:
        found = subprocess.run(
            [str(package / _STREAMING_PYTHON), "-I", "-B", "-X", "utf8", "-c",
             "import json; from inferssd.launch.typed import SSD_ARCHITECTURES; print(json.dumps(sorted(SSD_ARCHITECTURES)))"],
            capture_output=True, text=True, encoding="utf-8", timeout=30, stdin=subprocess.DEVNULL,
            env=_environment(package / "bin"), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return frozenset(json.loads(found.stdout))
    except (OSError, ValueError, subprocess.SubprocessError):
        return frozenset()


def library_dir() -> Path | None:
    """The folder holding llama.cpp's ggml libraries."""
    path = executable()
    return path.parent if path else None


def _environment(directory: Path) -> dict:
    env = os.environ.copy()
    if sys.platform.startswith("linux"):
        # PyInstaller rewrites LD_LIBRARY_PATH for its own bundle; restore the
        # user's value and put the engine's libraries first.
        original = env.pop("LD_LIBRARY_PATH_ORIG", None) if getattr(sys, "frozen", False) else env.get("LD_LIBRARY_PATH")
        env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [str(directory), original]))
    return env


def _die_with_parent() -> None:
    # Linux: stop the server if the backend dies without cleaning up.
    libc = ctypes.CDLL(None)
    libc.prctl(1, 9)  # PR_SET_PDEATHSIG, SIGKILL


_job = None


def _windows_job():
    """A job object that kills its processes when the backend exits, however it exits."""
    global _job
    if _job is None:
        from ctypes import wintypes

        class Limits(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Counters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Limits), ("IoInfo", Counters),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        info = ExtendedLimits()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        _job = (kernel32, job)
    return _job


def start(arguments: list[str], log_path: Path) -> subprocess.Popen:
    path = executable()
    if path is None:
        raise RuntimeError("Simpld's AI engine (llama-server) is missing. Reinstall Simpld, "
                           "or run `npm run runtime:bundle` in a source checkout.")
    return _spawn(path, arguments, log_path, _environment(path.parent))


def _spawn(path: Path, arguments: list[str], log_path: Path, env: dict) -> subprocess.Popen:
    # On Windows the process starts suspended, so it is in the job before it can start others.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | (0x4 if os.name == "nt" else 0)  # CREATE_SUSPENDED
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [str(path), *arguments], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            env=env, cwd=str(path.parent), creationflags=flags,
            preexec_fn=_die_with_parent if sys.platform.startswith("linux") else None,
        )
    if os.name == "nt":
        try:
            kernel32, job = _windows_job()
            kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            kernel32.AssignProcessToJobObject(job, int(process._handle))
        except OSError:
            pass  # Shutdown still stops it; this only covers a crashed backend.
        finally:
            ntdll = ctypes.WinDLL("ntdll")
            ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
            ntdll.NtResumeProcess(int(process._handle))
    return process


def _stop_file(home: Path) -> Path:
    # The launcher watches for this file and then stops its server in order.
    return home / "state" / "runtime.stop"


def _clear_old_runs(home: Path, keep: int = 3) -> None:
    """Each launch leaves a folder of logs and settings: keep the newest few."""
    found = sorted((home / "state" / "runs").glob("*"), key=lambda path: path.stat().st_mtime, reverse=True)
    for path in found[keep:]:
        shutil.rmtree(path, ignore_errors=True)


def start_streaming(arguments: list[str], log_path: Path, home: Path, key: str) -> subprocess.Popen:
    """Start the Simpld runtime, keeping its state in `home`. It measures the computer on its first run."""
    import psutil

    package = streaming_package()
    if package is None:
        raise RuntimeError("Simpld's engine for this AI model is missing. Reinstall Simpld, "
                           "or run `npm run runtime:bundle` in a source checkout.")
    state = home / "state"
    state.mkdir(parents=True, exist_ok=True)
    _stop_file(home).unlink(missing_ok=True)
    try:
        _clear_old_runs(home)
    except OSError:
        pass  # Only tidying.
    # The whole computer is the limit: the expert cache's own arguments say what stays free.
    policy = state / "policy.json"
    policy.write_text(json.dumps({
        "platform": {"win32": "windows"}.get(sys.platform, sys.platform),
        "lock_path": str(state / "runtime.lock"), "stop_path": str(_stop_file(home)),
        "memory_budget_bytes": psutil.virtual_memory().total,
        "minimum_memlock_bytes": 0, "cleanup_seconds": 30,
    }), encoding="utf-8")
    env = _environment(package / "bin")
    # The server reads these itself, so the key is in no command line.
    env.update(LLAMA_API_KEY=key, LLAMA_ARG_ENDPOINT_METRICS="1")
    # Not resolved: python3 is a link to a versioned name.
    return _spawn(package / _STREAMING_PYTHON, [
        # On a Mac, compiled files written into the app would break its signature.
        "-I", *(["-B"] if sys.platform == "darwin" else []), "-X", "utf8", "-c", _STREAMING_ENTRY,
        "launch", "--execute", "--resources", str(package / "engine-resources.json"),
        "--runtime-policy", str(policy), "--output-dir", str(state / "runs" / uuid4().hex),
        "--no-layer-events", *arguments,
    ], log_path, env)


def stop_streaming(process: subprocess.Popen, home: Path) -> None:
    """Stop the launcher and the server it started, which are separate processes."""
    import psutil

    if process.poll() is not None:
        return
    stop = _stop_file(home)
    stop.parent.mkdir(parents=True, exist_ok=True)
    stop.touch()
    try:
        process.wait(STREAMING_STOP_SECONDS)
    except subprocess.TimeoutExpired:  # still measuring the computer, say
        try:
            tree = psutil.Process(process.pid).children(recursive=True)
        except psutil.Error:
            tree = []
        process.kill()
        for child in tree:
            try:
                child.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(tree, timeout=5)
        process.wait()
    finally:
        stop.unlink(missing_ok=True)
