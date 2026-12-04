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
    "Qwen4-35B-A3B-Q2": {
        "label": "Qwen 4 35B (Q2)",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
        # Split GGUF: llama-server loads the first shard and finds the rest.
        "files": [
            "UD-Q2_K_XL/Qwen4-35B-A3B-UD-Q2_K_XL-00001-of-00002.gguf",
            "UD-Q2_K_XL/Qwen4-35B-A3B-UD-Q2_K_XL-00002-of-00002.gguf",
        ],
        "ctx": 262144,
        "reasoning": True,
        # Qwen4's native reasoning_effort levels; high is its default.
        "reasoning_levels": ["off", "low", "high", "xhigh"],
        "size_gb": 27.68,
        # Engram stays on disk: only the 16.2 GB first shard must fit.
        "min_vram_gb": 18,
        "min_ram_gb": 20,
        "arch": "Qwen4 MoE (3B active)",
        "quant": "UD-Q2_K_XL",
        "description": "Qwen's newest large model, packed as small as it goes. It only wakes a small part of itself for each word, so it answers faster than its size suggests. Its word table stays on your SSD, so it needs less memory than its download size.",
        # Qwen4 card, thinking mode, and non-thinking mode for "off".
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
        "sampling_off": {"temperature": 0.7, "top_p": 0.8, "top_k": 20,
                         "min_p": 0.0, "presence_penalty": 1.5, "repeat_penalty": 1.0},
        # The second shard is only the n-gram (engram) table. Keep it memory-
        # mapped from disk on the CPU side: rows are read from the SSD as needed,
        # so it takes no VRAM and little RAM.
        "engram_on_disk": True,
        "server_args": ["--load-mode", "mmap", "--lazy-mode", "on",
                        "--override-tensor", "per_layer_token_embd=CPU"],
    },
    "Qwen4-35B-A3B-Q4": {
        "label": "Qwen 4 35B (Q4)",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
        # Split GGUF: llama-server loads the first shard and finds the rest.
        "files": [
            "UD-Q4_K_M/Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf",
            "UD-Q4_K_M/Qwen4-35B-A3B-UD-Q4_K_M-00002-of-00002.gguf",
        ],
        "ctx": 262144,
        "reasoning": True,
        # Qwen4's native reasoning_effort levels; high is its default.
        "reasoning_levels": ["off", "low", "high", "xhigh"],
        "size_gb": 35.18,
        # Engram stays on disk: only the 23.7 GB first shard must fit.
        "min_vram_gb": 26,
        "min_ram_gb": 28,
        "arch": "Qwen4 MoE (3B active)",
        "quant": "UD-Q4_K_M",
        "description": "The same Qwen 4 model with sharper, more reliable answers. The best balance of quality and size for a powerful computer.",
        # Qwen4 card, thinking mode, and non-thinking mode for "off".
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
        "sampling_off": {"temperature": 0.7, "top_p": 0.8, "top_k": 20,
                         "min_p": 0.0, "presence_penalty": 1.5, "repeat_penalty": 1.0},
        # The second shard is only the n-gram (engram) table. Keep it memory-
        # mapped from disk on the CPU side: rows are read from the SSD as needed,
        # so it takes no VRAM and little RAM.
        "engram_on_disk": True,
        "server_args": ["--load-mode", "mmap", "--lazy-mode", "on",
                        "--override-tensor", "per_layer_token_embd=CPU"],
    },
    "Qwen4-35B-A3B-Q6": {
        "label": "Qwen 4 35B (Q6)",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
        # Split GGUF: llama-server loads the first shard and finds the rest.
        "files": [
            "UD-Q6_K/Qwen4-35B-A3B-UD-Q6_K-00001-of-00002.gguf",
            "UD-Q6_K/Qwen4-35B-A3B-UD-Q6_K-00002-of-00002.gguf",
        ],
        "ctx": 262144,
        "reasoning": True,
        # Qwen4's native reasoning_effort levels; high is its default.
        "reasoning_levels": ["off", "low", "high", "xhigh"],
        "size_gb": 50.95,
        # Engram stays on disk: only the 29.2 GB first shard must fit.
        "min_vram_gb": 32,
        "min_ram_gb": 34,
        "arch": "Qwen4 MoE (3B active)",
        "quant": "UD-Q6_K",
        "description": "The highest-quality Qwen 4 version, nearly as good as the original. For computers with lots of memory and disk space.",
        # Qwen4 card, thinking mode, and non-thinking mode for "off".
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
        "sampling_off": {"temperature": 0.7, "top_p": 0.8, "top_k": 20,
                         "min_p": 0.0, "presence_penalty": 1.5, "repeat_penalty": 1.0},
        # The second shard is only the n-gram (engram) table. Keep it memory-
        # mapped from disk on the CPU side: rows are read from the SSD as needed,
        # so it takes no VRAM and little RAM.
        "engram_on_disk": True,
        "server_args": ["--load-mode", "mmap", "--lazy-mode", "on",
                        "--override-tensor", "per_layer_token_embd=CPU"],
    }
}
