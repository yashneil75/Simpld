"""Shared paths and model catalogue for the Simpld backend."""

import os
from pathlib import Path

MODEL_DIR = Path(os.environ.get("SIMPLD_MODEL_DIR", Path.home() / ".simpld"))
MODEL_DIR.mkdir(parents=True, exist_ok=True)

WORKSPACE = MODEL_DIR / "workspace"
WORKSPACE.mkdir(parents=True, exist_ok=True)

PORT = int(os.environ.get("SIMPLD_PORT", "8000"))

DEFAULT_MODEL = "Qwen4-35B-A3B-dondon-Q2_K_S"

# Native reasoning_effort values accepted by the GGUF's chat template, for
# models that do not list their own.
REASONING_LEVELS = ("medium", "xhigh")
# Every level the app knows. "off" turns thinking off (enable_thinking=False).
ALL_REASONING_LEVELS = ("off", "low", "medium", "high", "xhigh")

MODELS = {
    "Spark-X2.6-4B-uncensored-i1-Q4_K_M": {
        "label": "Simpld Small",
        "repo": "mradermacher/Spark-X2.6-4B-uncensored-i1-GGUF",
        "file": "Spark-X2.6-4B-uncensored.i1-Q4_K_M.gguf",
        # 128K of the model's 1M trained context. Only one layer in four is full
        # attention; the rest keep llama.cpp's 512-token sliding-window cache.
        "ctx": 131_072,
        "kv_cache_bytes": int(1.5 * 1024**3),
        "reasoning": True,
        # The GGUF's template accepts high and low; "off" turns thinking off.
        "reasoning_levels": ["off", "low", "high"],
        "size_gb": 2.60,
        "resident_bytes": 2_600_000_000,
        "min_vram_gb": 6,
        "min_ram_gb": 6,
        "arch": "Spark 2.5 (hybrid attention)",
        "quant": "i1-Q4_K_M",
        "description": "Quick and light for everyday writing, coding and questions. Runs on almost any computer, including laptops.",
        # The model card's generation config.
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 0,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },

    DEFAULT_MODEL: {
        "label": "Simpld Large",
        "repo": "kaitchup/Qwen4-35B-A3B-dondon-GGUF",
        # The quant's second shard is Unsloth's IQ4_NL n-gram (engram) table;
        # llama.cpp loads both shards when given the first.
        "files": [
            {"path": "Q2_K_S/Qwen4-35B-A3B-dondon-Q2_K_S-00001-of-00002.gguf",
             "save_as": "Qwen4-35B-A3B-dondon-Q2_K_S-00001-of-00002.gguf"},
            {"path": "Q2_K_S/Qwen4-35B-A3B-dondon-Q2_K_S-00002-of-00002.gguf",
             "save_as": "Qwen4-35B-A3B-dondon-Q2_K_S-00002-of-00002.gguf"},
        ],
        "mmproj": "mmproj-BF16.gguf",
        "ctx": 230_000,
        "kv_cache_bytes": 3 * 1024**3,
        "reasoning": True,
        # Qwen4's native reasoning_effort levels; high is its default.
        "reasoning_levels": ["off", "low", "high", "xhigh"],
        # Both shards and the projector. Shard 1 carries the BF16 token
        # embedding and a built-in Q8_0 MTP head.
        "size_gb": 26.4,
        # The dense weights including token_embd (the model card's 12.0 GB
        # on-GPU plus 1.02 GB BF16 embeddings). The engram table and token
        # embeddings stay in system RAM via -ot.
        "resident_bytes": 13_020_000_000,
        "min_vram_gb": 17,
        "min_ram_gb": 19,
        "arch": "Qwen4 MoE (3B active)",
        "quant": "dondon Q2_K_S",
        "description": "For tricky questions and long jobs. A big download with strong quality for its size.",
        # Qwen4 card, thinking mode, and non-thinking mode for "off".
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
        "sampling_off": {"temperature": 0.7, "top_p": 0.8, "top_k": 20,
                         "min_p": 0.0, "presence_penalty": 1.5, "repeat_penalty": 1.0},
        "mtp": True,
        # Mainline llama.cpp: keep the 11.52 GB engram table and BF16 token
        # embedding in system RAM instead of VRAM.
        "server_args": ["-ot", "token_embd.weight=CPU", "-ot", "per_layer_token_embd=CPU"],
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
    "Qwen4-35B-A3B-UD-IQ1_S": DEFAULT_MODEL,
    "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS": DEFAULT_MODEL,
    "Qwen4-35B-A3B-IQ3_XXS": DEFAULT_MODEL,
    "Qwen4-35B-A3B-Q2": DEFAULT_MODEL,
    "Qwen4-35B-A3B-Q4": DEFAULT_MODEL,
    "Qwen4-35B-A3B-Q6": DEFAULT_MODEL,
    "LFM3-Omni-2B-Heretic": DEFAULT_MODEL,
    "Kintsugi-27b": DEFAULT_MODEL,
    "Qwen3.5-4B": "Spark-X2.6-4B-uncensored-i1-Q4_K_M",
    "Spark-X2.6-4B-Q4_K_M": "Spark-X2.6-4B-uncensored-i1-Q4_K_M",
}
