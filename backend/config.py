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
        # Runs on BigMoeOnEdge's bmoe-server like Simpld Large: a 15B MoE that
        # only uses 2.5B parameters per token, so --auto streams its experts
        # where the machine is short of memory. No vision projector in the repo.
        "engine": "bmoe",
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
        "server_args": ["--auto"],
    },
    "Qwen4-35B-A3B-IQ3_XXS": {
        "label": "Simpld Large",
        "repo": "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF",
        # Split GGUF: the engine loads the first shard and finds the rest. The
        # second shard is the n-gram (engram) table, which the repo keeps once in
        # ngram/ for every build: it is saved under the build's shard name.
        "files": [
            "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf",
            {"path": "ngram/Qwen4-35B-A3B-ngram-BF16.gguf",
             "save_as": "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00002-of-00002.gguf"},
        ],
        "mmproj": "mmproj-Qwen4-35B-A3B-BF16.gguf",
        # Runs on BigMoeOnEdge's bmoe-server, which streams the experts from the
        # SSD and keeps the most-used ones cached in RAM (and VRAM where it helps).
        "engine": "bmoe",
        # 256K of the model's 1M trained context. The KV cache shares RAM with the
        # expert cache, but only one layer in four is full attention (the rest are
        # linear) and bmoe keeps it at q8_0: about 2.9 GB at 256K, 1.4 GB more than 128K.
        "ctx": 262144,
        "reasoning": True,
        # Qwen4's native reasoning_effort levels; high is its default.
        "reasoning_levels": ["off", "low", "high", "xhigh"],
        # 15.54 GB model + 40.96 GB n-gram table + 0.90 GB projector.
        "size_gb": 57.4,
        # Experts stream from disk, so the model needs far less memory than its
        # download: bmoe runs 35B-A3B MoEs on 16 GB laptops and 12 GB cards.
        "min_vram_gb": 12,
        "min_ram_gb": 16,
        "arch": "Qwen4 MoE (3B active)",
        "quant": "GSQ-RCO IQ3_XXS",
        "description": "For tricky questions and long jobs. A big download, but it reads what it needs from your SSD, so 16 GB of memory is enough.",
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
        # The build carries Qwen4's MTP head; the plan turns drafting on itself
        # (spec mtp) where it times faster, so it is not forced here.
        "server_args": ["--auto"],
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
