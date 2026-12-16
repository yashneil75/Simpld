"""Shared paths and model catalogue for the Simpld backend."""

import os
from pathlib import Path

MODEL_DIR = Path(os.environ.get("SIMPLD_MODEL_DIR", Path.home() / ".simpld"))
MODEL_DIR.mkdir(parents=True, exist_ok=True)

WORKSPACE = MODEL_DIR / "workspace"
WORKSPACE.mkdir(parents=True, exist_ok=True)

PORT = int(os.environ.get("SIMPLD_PORT", "8000"))

# New installs start on Simpld Large Eco.
DEFAULT_MODEL = "Qwen4-35B-A3B-UD-IQ1_S"

QWEN4_DFLASH2 = {
    "repo": "foobarbif/Qwen4-35B-A3B-DFlash2-GGUF",
    "file": "dflash2-Qwen4-35B-A3B-Q8_0.gguf",
}

# Native reasoning_effort values accepted by the GGUF's chat template, for
# models that do not list their own.
REASONING_LEVELS = ("medium", "xhigh")
# Every level the app knows. "off" turns thinking off (enable_thinking=False).
ALL_REASONING_LEVELS = ("off", "low", "medium", "high", "xhigh")

MODELS = {
    "Qwen4-35B-A3B-IQ3_XXS": {
        "label": "Simpld Large",
        "repo": "ukisai/Swift-Qwen4-35B-A3B-GSQ-RCO-GGUF",
        # Split GGUF: llama-server loads the first shard and finds the rest. The
        # weights come from the Swift repo; the second shard is the n-gram (engram)
        # table, which stays in ISTA-DASLab's repo (shared by every build in ngram/):
        # it is saved under the weights' shard name.
        "files": [
            "Swift-Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf",
            {"path": "ngram/Qwen4-35B-A3B-ngram-Q8_0.gguf",
             "repo": "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF",
             "save_as": "Swift-Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00002-of-00002.gguf"},
        ],
        "mmproj": "mmproj-Qwen4-35B-A3B-BF16.gguf",
        "mmproj_repo": "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF",
        # 256K of the model's 1M trained context. Only one layer in four is full
        # attention (the rest are linear), so the q4_0 KV cache is about 1.6 GB at 256K.
        "ctx": 262144,
        "reasoning": True,
        # Qwen4's native reasoning_effort levels; high is its default.
        "reasoning_levels": ["off", "low", "high", "xhigh"],
        # Includes both shards, the projector and the shared DFlash 2 draft.
        "size_gb": 38.63,
        # The n-gram table stays on the SSD. The 15.5 GB first shard, projector,
        # draft and KV cache have to fit. --fit puts the attention layers
        # on the GPU and leaves the experts in RAM.
        "min_vram_gb": 18,
        "min_ram_gb": 20,
        "arch": "Qwen4 MoE (3B active)",
        "quant": "GSQ-RCO IQ3_XXS",
        "description": "For tricky questions and long jobs. A big download, but its word table stays on your SSD, so it needs far less memory than its size.",
        # Qwen4 card, thinking mode, and non-thinking mode for "off".
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
        "sampling_off": {"temperature": 0.7, "top_p": 0.8, "top_k": 20,
                         "min_p": 0.0, "presence_penalty": 1.5, "repeat_penalty": 1.0},
        "dflash2": QWEN4_DFLASH2,
        # The second shard is only the n-gram (engram) table. --lazy-mode on reads
        # its rows from the SSD on demand instead of keeping it resident (it needs
        # mmap), so it takes no VRAM and little RAM; --fit offloads what is left to RAM.
        "engram_on_disk": True,
        "server_args": ["--load-mode", "mmap", "--lazy-mode", "on"],
    },
    DEFAULT_MODEL: {
        "label": "Simpld Large Eco",
        "repo": "unsloth/Qwen4-35B-A3B-GGUF",
        # The second shard holds the IQ4_NL n-gram table.
        "files": [
            "UD-IQ1_S/Qwen4-35B-A3B-UD-IQ1_S-00001-of-00002.gguf",
            "UD-IQ1_S/Qwen4-35B-A3B-UD-IQ1_S-00002-of-00002.gguf",
        ],
        "mmproj": "mmproj-BF16.gguf",
        "ctx": 262144,
        "reasoning": True,
        "reasoning_levels": ["off", "low", "high", "xhigh"],
        "size_gb": 22.61,
        "min_vram_gb": 12,
        "min_ram_gb": 14,
        "arch": "Qwen4 MoE (3B active)",
        "quant": "UD-IQ1_S",
        "description": "A more compact version of Simpld Large for computers with less memory.",
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
        "sampling_off": {"temperature": 0.7, "top_p": 0.8, "top_k": 20,
                         "min_p": 0.0, "presence_penalty": 1.5, "repeat_penalty": 1.0},
        "dflash2": QWEN4_DFLASH2,
        "engram_on_disk": True,
        "server_args": ["--load-mode", "mmap", "--lazy-mode", "on"],
    },
}

# Models Simpld no longer offers, each with the model that replaces it (None:
# no replacement). A person on one moves to its replacement, and its downloaded
# weights are deleted at startup (download.reap_retired).
RETIRED_MODELS = {
    "lite": None,
    "medium": None,
    "pro": None,
    "inkling-2-mini": None,
    "Ornith 1.5 9B": DEFAULT_MODEL,
    "Ornith-1.5-9B": DEFAULT_MODEL,
    "Qwen 3.8 27B": None,
    "Nanbeige4.2-3B": None,
    "MiniCPM5-15B-A2.5B": DEFAULT_MODEL,
    "MiniCPM5-15B-A2.5B-Q3_K_XL": DEFAULT_MODEL,
    "Qwen4-35B-A3B-Q2": "Qwen4-35B-A3B-IQ3_XXS",
    "Qwen4-35B-A3B-Q4": "Qwen4-35B-A3B-IQ3_XXS",
    "Qwen4-35B-A3B-Q6": "Qwen4-35B-A3B-IQ3_XXS",
    "LFM3-Omni-2B-Heretic": DEFAULT_MODEL,
    "Kintsugi-27b": "Qwen4-35B-A3B-IQ3_XXS",
    "Qwen3.5-4B": DEFAULT_MODEL,
}
