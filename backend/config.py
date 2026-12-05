"""Shared paths and model catalogue for the Simpld backend."""

import os
from pathlib import Path

MODEL_DIR = Path(os.environ.get("SIMPLD_MODEL_DIR", Path.home() / ".simpld"))
MODEL_DIR.mkdir(parents=True, exist_ok=True)

WORKSPACE = MODEL_DIR / "workspace"
WORKSPACE.mkdir(parents=True, exist_ok=True)

PORT = int(os.environ.get("SIMPLD_PORT", "8000"))

# New installs start on the small model, which runs on most computers.
DEFAULT_MODEL = "Qwen3.5-4B"

# Native reasoning_effort values accepted by the GGUF's chat template, for
# models that do not list their own.
REASONING_LEVELS = ("medium", "xhigh")
# Every level the app knows. "off" turns thinking off (enable_thinking=False).
ALL_REASONING_LEVELS = ("off", "low", "medium", "high", "xhigh")

MODELS = {
    "Qwen3.5-4B": {
        "label": "Qwen 3.5 4B",
        "repo": "unsloth/Qwen3.5-4B-GGUF",
        "file": "Qwen3.5-4B-Q6_K.gguf",
        "ctx": 131072,
        "reasoning": True,
        "reasoning_levels": [],
        "size_gb": 3.53,
        "min_vram_gb": 6,
        "min_ram_gb": 8,
        "arch": "Qwen3.5",
        "quant": "Q6_K",
        "description": "Small and quick. Runs on almost any computer, including laptops. The best place to start.",
        # Qwen3.5 card, thinking mode for precise coding tasks.
        "sampling": {"temperature": 0.6, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },
    "Ornith-1.5-9B": {
        "label": "Ornith 1.5 9B",
        "repo": "ornith-ai/Ornith-1.5-9B-GGUF",
        "file": "Ornith-1.5-9B-Q5_K_M.gguf",
        "ctx": 262144,
        "reasoning": True,
        "reasoning_levels": [],
        "size_gb": 6.64,
        "min_vram_gb": 8,
        "min_ram_gb": 10,
        "arch": "Qwen3.5",
        "quant": "Q5_K_M",
        "description": "A step up from the small one: better at writing and coding, and still quick on a computer with a graphics card.",
        "sampling": {"temperature": 0.6, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },
    "Kintsugi-27b": {
        "label": "Bonsai 2.5 27B",
        "repo": "prism-ml/Ternary-Bonsai-2.5-27B-GGUF",
        "file": "Ternary-Bonsai-2.5-27B-Q2_0-mtp.gguf",
        "ctx": 262144,
        "reasoning": True,
        "size_gb": 7.67,
        "min_vram_gb": 8,
        "min_ram_gb": 10,
        "arch": "Hybrid attention (Qwen3.8)",
        "quant": "Q2_0",
        "description": "A big model squeezed into a small download. Good for tricky questions and longer jobs on a computer with a graphics card.",
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },
    "Qwen4-35B-A3B-Q6": {
        "label": "Qwen 4 35B",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
        # Split GGUF: the engine loads the first shard and finds the rest.
        "files": [
            "UD-Q6_K/Qwen4-35B-A3B-UD-Q6_K-00001-of-00002.gguf",
            "UD-Q6_K/Qwen4-35B-A3B-UD-Q6_K-00002-of-00002.gguf",
        ],
        # Runs on BigMoeOnEdge's bmoe-server, which streams the experts from the
        # SSD and keeps the most-used ones cached in RAM (and VRAM where it helps).
        "engine": "bmoe",
        # The KV cache shares RAM with the expert cache: a smaller context leaves
        # more room for experts and a faster decode.
        "ctx": 131072,
        "reasoning": True,
        # Qwen4's native reasoning_effort levels; high is its default.
        "reasoning_levels": ["off", "low", "high", "xhigh"],
        "size_gb": 50.95,
        # Experts stream from disk, so the model needs far less memory than its
        # download: bmoe runs 35B-A3B MoEs on 16 GB laptops and 12 GB cards.
        "min_vram_gb": 12,
        "min_ram_gb": 16,
        "arch": "Qwen4 MoE (3B active)",
        "quant": "UD-Q6_K",
        "description": "Qwen's newest large model at nearly full quality. It reads the parts it needs for each word from your SSD instead of holding everything in memory, so it runs on computers with far less memory than its download size.",
        # Qwen4 card, thinking mode, and non-thinking mode for "off".
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
        "sampling_off": {"temperature": 0.7, "top_p": 0.8, "top_k": 20,
                         "min_p": 0.0, "presence_penalty": 1.5, "repeat_penalty": 1.0},
        # --auto measures the machine and plans the load: where the model does
        # not fit in memory it streams the routed experts from the SSD
        # (--moe-stream) and serves the n-gram (engram) table's rows from it
        # (--row-stream), and sizes the expert caches, threads and devices.
        # Those two are left to the plan: forced by hand they clash with its
        # in-memory placements and the model is not loaded. Lossless settings
        # only (no dropped or substituted experts).
        "server_args": ["--auto"],
    }
}
