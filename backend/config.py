"""Shared paths and model catalogue for the Simpld backend."""

import os
from pathlib import Path

MODEL_DIR = Path(os.environ.get("SIMPLD_MODEL_DIR", Path.home() / ".simpld"))
MODEL_DIR.mkdir(parents=True, exist_ok=True)

WORKSPACE = MODEL_DIR / "workspace"
WORKSPACE.mkdir(parents=True, exist_ok=True)

PORT = int(os.environ.get("SIMPLD_PORT", "8000"))

# New installs start on the small model (Simpld Small).
DEFAULT_MODEL = "MiniCPM5-15B-A2.5B-Q3_K_XL"

# Native reasoning_effort values accepted by the GGUF's chat template, for
# models that do not list their own.
REASONING_LEVELS = ("medium", "xhigh")
# Every level the app knows. "off" turns thinking off (enable_thinking=False).
ALL_REASONING_LEVELS = ("off", "low", "medium", "high", "xhigh")

MODELS = {
    "MiniCPM5-15B-A2.5B-Q3_K_XL": {
        "label": "Simpld Small",
        "repo": "maternion/MiniCPM5-15B-A2.5B-GGUF",
        "file": "MiniCPM5-15B-A2.5B-Q3_K_XL-4.33bpw.gguf",
        # A 15B MoE that only uses 2.5B parameters per token; llama-server's --fit
        # keeps the experts that do not fit on the GPU in RAM. No vision projector
        # in the repo.
        "ctx": 262144,
        "reasoning": True,
        # The chat template has no reasoning_effort setting.
        "reasoning_levels": [],
        "size_gb": 8.12,
        "min_vram_gb": 8,
        "min_ram_gb": 12,
        "arch": "MiniCPM5 MoE (2.5B active)",
        "quant": "Q3_K_XL",
        "description": "Quick and capable for everyday writing, coding and questions. It only uses a small part of itself for each word, so it stays fast.",
        # MiniCPM5 card, thinking mode, with the repeat penalty nudged up.
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 0,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.05},
    },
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
        # 15.54 GB model + 21.8 GB Q8_0 n-gram table + 0.90 GB projector.
        "size_gb": 38.2,
        # The n-gram table stays on the SSD, so only the 15.5 GB first shard (plus
        # the projector and KV cache) has to fit: --fit puts the attention layers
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
        # The build carries Qwen4's MTP head: llama-server drafts with it (model.MTP_ARGS).
        "mtp": True,
        # The second shard is only the n-gram (engram) table. --lazy-mode on reads
        # its rows from the SSD on demand instead of keeping it resident (it needs
        # mmap), so it takes no VRAM and little RAM; --fit offloads what is left to RAM.
        "engram_on_disk": True,
        "server_args": ["--load-mode", "mmap", "--lazy-mode", "on"],
    },
}

# Models Simpld no longer offers, each with the model that replaces it (None:
# no replacement). A person on one moves to its replacement, and its downloaded
# weights are deleted at startup (download.reap_retired).
SMALL = DEFAULT_MODEL
RETIRED_MODELS = {
    "lite": None,
    "medium": None,
    "pro": None,
    "inkling-2-mini": None,
    "Ornith 1.5 9B": SMALL,
    "Ornith-1.5-9B": SMALL,
    "Qwen 3.8 27B": None,
    "Nanbeige4.2-3B": None,
    "MiniCPM5-15B-A2.5B": SMALL,
    "Qwen4-35B-A3B-Q2": "Qwen4-35B-A3B-IQ3_XXS",
    "Qwen4-35B-A3B-Q4": "Qwen4-35B-A3B-IQ3_XXS",
    "Qwen4-35B-A3B-Q6": "Qwen4-35B-A3B-IQ3_XXS",
    "LFM3-Omni-2B-Heretic": SMALL,
    "Kintsugi-27b": "Qwen4-35B-A3B-IQ3_XXS",
    "Qwen3.5-4B": SMALL,
}
