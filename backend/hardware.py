"""Choose llama-server settings that keep inference on the GPU.

Order of preference: a discrete GPU, then an integrated GPU, and only then the
CPU. The context is shortened to fit memory (never below 120K, the practical
floor for agent work) before any layer is moved off a discrete GPU. When the
GPU does the work, only a few CPU threads are started so idle workers do not
spin, heat the machine, and slow down other apps.

Which layers sit on the GPU is left to llama-server's --fit, which measures the
real buffer sizes. The context is chosen here because --fit only shrinks a
context it was not given, and each model's cap in config.py must hold.
"""

from __future__ import annotations

import ctypes
import os
import re
import struct
from pathlib import Path

from backend import runtime

GIB = 1024**3

# ggml_backend_dev_type
_DEV_GPU, _DEV_IGPU = 1, 2
# Bytes per element of the Q4_0 KV cache that model.py requests.
_KV_BYTES_PER_ELEMENT = 18 / 32
# Compute buffers, CUDA/Vulkan context, and headroom for the desktop.
_RESERVE = int(1.25 * GIB)
# Never shrink the context below this to fit memory; agents need the room.
_MIN_CTX = 120 * 1024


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
    """(registry library, base library) from the bundled llama.cpp, loaded once."""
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


# GGUF value types: struct format for scalars; 8 is a string, 9 an array.
_GGUF_SCALARS = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}


def gguf_metadata(path: Path) -> dict:
    """The key/value header of a GGUF file. Long arrays (the vocabulary) are skipped."""
    with open(path, "rb") as file:
        def read(fmt: str):
            size = struct.calcsize("<" + fmt)
            data = file.read(size)
            if len(data) != size:
                raise ValueError("Truncated GGUF header.")
            return struct.unpack("<" + fmt, data)[0]

        def string() -> str:
            return file.read(read("Q")).decode("utf-8", errors="replace")

        def value(kind: int):
            if kind in _GGUF_SCALARS:
                return read(_GGUF_SCALARS[kind])
            if kind == 8:
                return string()
            if kind == 9:
                item, count = read("I"), read("Q")
                if count <= 4096:
                    return [value(item) for _ in range(count)]
                if item in _GGUF_SCALARS:
                    file.seek(count * struct.calcsize("<" + _GGUF_SCALARS[item]), 1)
                else:
                    for _ in range(count):
                        value(item)
                return None
            raise ValueError(f"Unknown GGUF value type {kind}.")

        if file.read(4) != b"GGUF":
            raise ValueError("Not a GGUF file.")
        if read("I") < 2:
            raise ValueError("Unsupported GGUF version.")
        read("Q")  # tensor count
        metadata = {}
        for _ in range(read("Q")):
            key = string()
            metadata[key] = value(read("I"))
        return metadata


def _shape(path: Path) -> tuple[int, float, int]:
    """(layer count, KV bytes per context token, trained context) from GGUF metadata."""
    metadata = gguf_metadata(path)
    arch = metadata.get("general.architecture") or ""

    def ints(key: str) -> list[int]:
        found = metadata.get(f"{arch}.{key}")
        if found is None:
            return []
        return [int(item) for item in (found if isinstance(found, list) else [found])]

    layers = (ints("block_count") or [0])[0]
    if layers <= 0:
        raise RuntimeError("Model metadata has no layer count.")
    trained = (ints("context_length") or [0])[0]
    heads = ints("attention.head_count")
    if not heads:  # purely recurrent (state-space) models keep no KV cache
        return layers, 0.0, trained
    kv_heads = ints("attention.head_count_kv") or heads
    embd = (ints("embedding_length") or [0])[0]
    key = (ints("attention.key_length") or [embd // max(max(heads), 1)])[0]
    value = (ints("attention.value_length") or [key])[0]
    if len(kv_heads) == layers:  # per-layer list; recurrent layers have 0
        elements = sum(kv_heads) * (key + value)
    else:
        interval = (ints("full_attention_interval") or [1])[0]
        elements = (layers // max(interval, 1)) * kv_heads[0] * (key + value)
    return layers, elements * _KV_BYTES_PER_ELEMENT, trained


def _weights(path: Path) -> int:
    """Bytes of the model's weights, adding up every shard of a split GGUF."""
    split = re.search(r"-00001-of-(\d{5})\.gguf$", path.name)
    if not split:
        return path.stat().st_size
    stem = path.name[:split.start()]
    return sum(
        path.with_name(f"{stem}-{index:05d}-of-{split.group(1)}.gguf").stat().st_size
        for index in range(1, int(split.group(1)) + 1)
    )


def _threads(on_gpu: bool) -> dict:
    physical, _ = _cpu_counts()
    # A fully offloaded model barely uses the CPU; extra threads only spin.
    # CPU decoding is memory-bound, so past ~8 threads adds heat, not speed.
    # Leave a core free either way so the rest of the system stays responsive.
    count = min(4, max(physical // 2, 1)) if on_gpu else min(8, max(physical - 1, 1))
    return {"n_threads": count, "n_threads_batch": count}


def _ram_available() -> int:
    import psutil

    return psutil.virtual_memory().available


def settings(path: Path, n_ctx: int, first_shard_only: bool = False, extra_bytes: int = 0) -> dict:
    """Context, batch and thread settings for llama-server on this machine.

    first_shard_only sizes just the first shard, for a split model whose other
    shards stay memory-mapped on disk (default: every shard must fit).
    extra_bytes is loaded beside the weights (the vision projector).
    """
    devices = _gpu_devices()
    discrete = [free for kind, free, *_ in devices if kind == _DEV_GPU]
    on_gpu = bool(devices)
    full = {"n_batch": 2048, "n_ubatch": 512, **_threads(on_gpu)}

    try:
        _layers, kv_per_token, trained = _shape(path)
    except Exception:
        return {"n_ctx": n_ctx, **full}
    if trained > 0:
        n_ctx = min(n_ctx, trained)
    weights = (path.stat().st_size if first_shard_only else _weights(path)) + extra_bytes
    if discrete:
        budget = sum(discrete) - _RESERVE
    elif devices:
        budget = max(free for _, free, *_ in devices) - _RESERVE
    else:
        budget = _ram_available() - _RESERVE

    # Shorten the context to fit memory, but never below the agent floor.
    if kv_per_token > 0 and weights + kv_per_token * n_ctx > budget:
        fits = int((budget - weights) / kv_per_token) // 1024 * 1024
        n_ctx = max(min(n_ctx, fits), min(n_ctx, _MIN_CTX))
    if not discrete:
        return {"n_ctx": n_ctx, **full}

    needed = weights + kv_per_token * n_ctx
    if needed <= budget:
        spare = budget - needed
        # Larger micro-batches speed up prompt processing when VRAM allows.
        ubatch = 2048 if spare >= 2 * GIB else 1024 if spare >= GIB else 512
        return {"n_ctx": n_ctx, "n_batch": 2048, "n_ubatch": ubatch, **_threads(True)}

    # Still too big: --fit keeps some layers on the CPU, so give it more threads.
    return {"n_ctx": n_ctx, "n_batch": 2048, "n_ubatch": 512, **_threads(False)}
