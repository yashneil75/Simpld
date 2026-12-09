"""Find and start Simpld's inference server, llama.cpp's llama-server.

Search order: SIMPLD_LLAMA_SERVER, the copy shipped beside the frozen backend
(resources/backend/llama), runtime/llama in a source checkout (filled by
`npm run runtime:bundle`), then llama-server on PATH.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from pathlib import Path

_EXE = ".exe" if os.name == "nt" else ""
NAME = "llama-server" + _EXE


def executable() -> Path | None:
    candidates = []
    if configured := os.environ.get("SIMPLD_LLAMA_SERVER"):
        candidates.append(Path(configured))
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).parent / "llama" / NAME)
    candidates.append(Path(__file__).resolve().parents[1] / "runtime" / "llama" / NAME)
    if found := shutil.which("llama-server"):
        candidates.append(Path(found))
    return next((path.resolve() for path in candidates if path.is_file()), None)


def library_dir() -> Path | None:
    """The folder holding llama-server's ggml libraries."""
    path = executable()
    return path.parent if path else None


def _environment(directory: Path) -> dict:
    env = os.environ.copy()
    if sys.platform.startswith("linux"):
        # PyInstaller rewrites LD_LIBRARY_PATH for its own bundle; restore the
        # user's value and put the llama.cpp libraries first.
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
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [str(path), *arguments], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            env=_environment(path.parent), cwd=str(path.parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            preexec_fn=_die_with_parent if sys.platform.startswith("linux") else None,
        )
    if os.name == "nt":
        try:
            kernel32, job = _windows_job()
            kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            kernel32.AssignProcessToJobObject(job, int(process._handle))
        except OSError:
            pass  # Shutdown still stops it; this only covers a crashed backend.
    return process
