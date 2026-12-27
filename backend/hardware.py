"""Discover llama.cpp's GPUs and choose prompt batch, thread and expert cache settings."""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

from backend import runtime

GIB = 1024**3

# ggml_backend_dev_type
_DEV_GPU, _DEV_IGPU = 1, 2


# Compute buffers, the GPU driver, and headroom for the desktop.
_RESERVE = int(1.25 * GIB)


def _cpu_counts() -> tuple[int, int]:
    import psutil

    logical = psutil.cpu_count() or os.cpu_count() or 1
    physical = psutil.cpu_count(logical=False) or max(logical // 2, 1)
    return physical, logical


_ggml = None


def _library(directory: Path, stem: str) -> ctypes.CDLL:
    # ggml.dll / libggml.so / libggml.0.dylib, never the ggml-base variant.
    for pattern in (f"{stem}.dll", f"lib{stem}.so", f"lib{stem}.so.*", f"lib{stem}.dylib", f"lib{stem}.*.dylib"):
        for path in sorted(directory.glob(pattern)):
            return ctypes.CDLL(str(path))
    raise FileNotFoundError(stem)


def _ggml_libraries():
    """(registry library, base library) from bundled llama.cpp, loaded once."""
    global _ggml
    if _ggml is None:
        directory = runtime.library_dir()
        if directory is None:
            raise FileNotFoundError("llama-server")
        if os.name == "nt":
            os.add_dll_directory(str(directory))
        base = _library(directory, "ggml-base")
        ggml = _library(directory, "ggml")
        # GPU backends (CUDA, Vulkan, Metal) are separate libraries loaded at runtime.
        ggml.ggml_backend_load_all_from_path.restype = None
        ggml.ggml_backend_load_all_from_path.argtypes = [ctypes.c_char_p]
        ggml.ggml_backend_load_all_from_path(str(directory).encode())
        ggml.ggml_backend_dev_count.restype = ctypes.c_size_t
        ggml.ggml_backend_dev_get.restype = ctypes.c_void_p
        ggml.ggml_backend_dev_get.argtypes = [ctypes.c_size_t]
        base.ggml_backend_dev_type.restype = ctypes.c_int
        base.ggml_backend_dev_type.argtypes = [ctypes.c_void_p]
        base.ggml_backend_dev_memory.restype = None
        base.ggml_backend_dev_memory.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t)]
        base.ggml_backend_dev_description.restype = ctypes.c_char_p
        base.ggml_backend_dev_description.argtypes = [ctypes.c_void_p]
        _ggml = (ggml, base)
    return _ggml


def _gpu_devices() -> list[tuple[int, int, int, str]]:
    """(device type, free bytes, total bytes, name) for each GPU or iGPU llama.cpp sees."""
    try:
        ggml, base = _ggml_libraries()
        devices = []
        for index in range(ggml.ggml_backend_dev_count()):
            device = ggml.ggml_backend_dev_get(index)
            kind = base.ggml_backend_dev_type(device)
            if kind in (_DEV_GPU, _DEV_IGPU):
                free, total = ctypes.c_size_t(), ctypes.c_size_t()
                base.ggml_backend_dev_memory(device, ctypes.byref(free), ctypes.byref(total))
                name = (base.ggml_backend_dev_description(device) or b"").decode(errors="replace")
                devices.append((kind, free.value, total.value, name))
        return devices
    except Exception:
        return []


def gpu() -> dict | None:
    """The GPU llama.cpp will run on: discrete if present, else integrated."""
    devices = _gpu_devices()
    discrete = [device for device in devices if device[0] == _DEV_GPU]
    pool = discrete or devices
    if not pool:
        return None
    kind, free, total, name = max(pool, key=lambda device: device[1])
    return {"type": "discrete" if discrete else "integrated", "name": name,
            "free_bytes": free, "total_bytes": total}


def _threads(on_gpu: bool) -> dict:
    physical, logical = _cpu_counts()
    # A fully offloaded model barely uses the CPU; extra threads only spin.
    # CPU decoding is memory-bound, so past ~8 threads adds heat, not speed.
    # At least 2 CPU threads stay free so the rest of the system stays responsive.
    count = min(4, max(physical // 2, 1)) if on_gpu else min(8, max(physical - 1, 1))
    count = min(count, max(logical - 2, 1))
    return {"n_threads": count, "n_threads_batch": count}


# What the expert cache leaves free (MiB) in each SSD streaming mode, as (each of RAM and VRAM, shared memory):
# an integrated GPU shares the computer's memory with everything else. The less left free, the less is streamed.
STREAMING_MODES = {"eco": (4096, 8192), "standard": (2048, 4096), "performance": (1024, 2048)}


# Added to each thread count the Simpld runtime chooses.
THREAD_OFFSETS = {"eco": -2, "standard": 0, "performance": 2}


def expert_cache_arguments(mode: str = "standard") -> list[str]:
    """Let the Simpld runtime's expert cache fill memory up to what must stay free.

    The runtime tracks free memory as it runs: the cache gives room back when other programs need it.
    A graphics card has a cache of its own beside the one in system memory, so both keep room.
    """
    device = gpu()
    # llama.cpp calls Apple's GPU a discrete one, but its memory is the computer's.
    shared = device is not None and (device["type"] == "integrated" or sys.platform == "darwin")
    free, shared_free = STREAMING_MODES[mode]
    arguments = ["--set", f"host.headroom_mib={shared_free if shared else free}"]
    if device is not None and not shared:
        arguments += ["--set", f"vram.reserve_mib={free}"]
    return arguments


def settings(*, resident_bytes: int, kv_cache_bytes: int, extra_bytes: int = 0) -> dict:
    """Tune prompt batches against estimated weights, KV cache, and sidecars."""
    devices = _gpu_devices()
    discrete = [free for kind, free, *_ in devices if kind == _DEV_GPU]
    if not discrete:
        return {"n_batch": 2048, "n_ubatch": 512, **_threads(bool(devices))}

    spare = sum(discrete) - _RESERVE - resident_bytes - kv_cache_bytes - extra_bytes
    ubatch = 2048 if spare >= 2 * GIB else 1024 if spare >= GIB else 512
    return {"n_batch": 2048, "n_ubatch": ubatch, **_threads(spare >= 0)}
