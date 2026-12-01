"""Choose llama.cpp load settings that keep inference on the GPU.

Order of preference: a discrete GPU, then an integrated GPU, and only then the
CPU. The context is shortened to fit memory (never below 120K, the practical
floor for agent work) before any layer is moved off a discrete GPU. When the
GPU does the work, only a few CPU threads are started so idle workers do not
spin, heat the machine, and slow down other apps.
"""

from __future__ import annotations

import ctypes
import os
import re
from pathlib import Path

GIB = 1024**3

# ggml_backend_dev_type
_DEV_GPU, _DEV_IGPU = 1, 2
# Bytes per element of each KV cache type that model.py can request.
KV_BYTES_PER_ELEMENT = {"q4_0": 18 / 32, "q8_0": 34 / 32}
# Compute buffers, CUDA/Vulkan context, and headroom for the desktop.
_RESERVE = int(1.25 * GIB)
# Never shrink the context below this to fit memory; agents need the room.
_MIN_CTX = 120 * 1024


def _cpu_counts() -> tuple[int, int]:
    import psutil

    logical = psutil.cpu_count() or os.cpu_count() or 1
    physical = psutil.cpu_count(logical=False) or max(logical // 2, 1)
    return physical, logical


def _gpu_devices() -> list[tuple[int, int, int, str]]:
    """(device type, free bytes, total bytes, name) for each GPU or iGPU ggml sees."""
    try:
        from llama_cpp import _ggml
        from llama_cpp._ctypes_extensions import load_shared_library

        ggml = _ggml.libggml
        base = ggml if hasattr(ggml, "ggml_backend_dev_memory") else (
            load_shared_library("ggml-base", _ggml.libggml_base_path))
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


def _shape(path: Path, kv_type: str = "q4_0") -> tuple[int, float, int]:
    """(layer count, KV bytes per context token, trained context) from GGUF metadata."""
    import llama_cpp

    params = llama_cpp.llama_model_default_params()
    params.vocab_only = True
    model = llama_cpp.llama_model_load_from_file(str(path).encode(), params)
    if not model:
        raise RuntimeError("Could not read model metadata.")
    try:
        def ints(key: str) -> list[int]:
            buffer = ctypes.create_string_buffer(8192)
            if llama_cpp.llama_model_meta_val_str(model, key.encode(), buffer, len(buffer)) < 0:
                return []
            return [int(value) for value in re.findall(r"-?\d+", buffer.value.decode())]

        buffer = ctypes.create_string_buffer(256)
        llama_cpp.llama_model_meta_val_str(model, b"general.architecture", buffer, len(buffer))
        arch = buffer.value.decode()
        # llama_model_n_layer() reports 0 for vocab-only loads; read the GGUF key.
        layers = (ints(f"{arch}.block_count") or [0])[0]
        if layers <= 0:
            raise RuntimeError("Model metadata has no layer count.")
        trained = (ints(f"{arch}.context_length") or [0])[0]
        if llama_cpp.llama_model_is_recurrent(model):
            return layers, 0.0, trained
        heads = ints(f"{arch}.attention.head_count") or [1]
        kv_heads = ints(f"{arch}.attention.head_count_kv") or heads
        embd = (ints(f"{arch}.embedding_length") or [0])[0]
        key = (ints(f"{arch}.attention.key_length") or [embd // max(max(heads), 1)])[0]
        value = (ints(f"{arch}.attention.value_length") or [key])[0]
        if len(kv_heads) == layers:  # per-layer list; recurrent layers have 0
            elements = sum(kv_heads) * (key + value)
        else:
            interval = (ints(f"{arch}.full_attention_interval") or [1])[0]
            elements = (layers // max(interval, 1)) * kv_heads[0] * (key + value)
        # Looped models (e.g. Nanbeige: num_loops = 2) run every layer several
        # times, and each pass keeps its own KV cache.
        loops = max((ints(f"{arch}.num_loops") or [1])[0], 1)
        return layers, elements * loops * KV_BYTES_PER_ELEMENT[kv_type], trained
    finally:
        llama_cpp.llama_model_free(model)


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


def settings(path: Path, n_ctx: int, kv_type: str = "q4_0") -> dict:
    """Llama() keyword arguments for this machine."""
    devices = _gpu_devices()
    discrete = [free for kind, free, *_ in devices if kind == _DEV_GPU]
    on_gpu = bool(devices)
    # llama.cpp uses an iGPU only when no discrete GPU exists, and an iGPU
    # always takes every layer: its memory is system RAM, so nothing spills.
    # When every layer lives on the GPU, a memory-mapped GGUF only keeps a second
    # copy of the weights in RAM. On an iGPU that copy competes with the GPU's
    # own (shared) memory and can push Windows into swapping, so read it instead.
    offloaded = {"use_mmap": False} if on_gpu else {}
    full = {"n_gpu_layers": -1 if on_gpu else 0, "n_batch": 2048, "n_ubatch": 512,
            **_threads(on_gpu), **offloaded}

    try:
        layers, kv_per_token, trained = _shape(path, kv_type)
    except Exception:
        return {"n_ctx": n_ctx, **full}
    if trained > 0:
        n_ctx = min(n_ctx, trained)
    weights = path.stat().st_size
    if discrete:
        budget = sum(discrete) - _RESERVE
    elif devices:
        # An iGPU's "free" memory is a share of system RAM that ignores what other
        # programs already use, so never plan past the RAM that is really free.
        budget = min(max(free for _, free, *_ in devices), _ram_available()) - _RESERVE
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
        return {"n_ctx": n_ctx, "n_gpu_layers": -1, "n_batch": 2048, "n_ubatch": ubatch,
                **_threads(True), **offloaded}

    # Still too big: keep as many layers as fit on the GPU (+1 for the output layer).
    gpu_layers = max(int(budget / (needed / (layers + 1))), 0)
    return {"n_ctx": n_ctx, "n_gpu_layers": gpu_layers, "n_batch": 2048, "n_ubatch": 512,
            **_threads(False)}
