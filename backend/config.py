"""Shared paths and model catalogue for the Simpld backend."""

import os
from pathlib import Path

MODEL_DIR = Path(os.environ.get("SIMPLD_MODEL_DIR", Path.home() / ".simpld"))
MODEL_DIR.mkdir(parents=True, exist_ok=True)

WORKSPACE = MODEL_DIR / "workspace"
WORKSPACE.mkdir(parents=True, exist_ok=True)

# The Simpld runtime's lock, settings and logs. It keeps its measurements of this computer in its own data folder.
RUNTIME_HOME = MODEL_DIR / "simpld-runtime"

PORT = int(os.environ.get("SIMPLD_PORT", "8000"))

DEFAULT_MODEL = "Qwen4-35B-A3B-Ora-2.6bpw"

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

    "gemma-4-12B-it-qat-heretic-v3-Q4_0": {
        "label": "Simpld Medium",
        "repo": "OS-Software/gemma-4-12B-it-qat-q4_0-uncensored-heretic-v3-GGUF",
        "file": "gemma-4-12B-it-qat-q4_0-uncensored-heretic-v3-Q4_0.gguf",
        "mmproj": "mmproj-Q8_0.gguf",
        # 200K of the model's 256K trained context. Only 8 of its 48 layers are
        # full attention (one KV head each); the rest keep a 1,024-token sliding
        # window, so the Q4_0 cache is about 1 GB here.
        "ctx": 200_000,
        "kv_cache_bytes": int(1.1 * 1024**3),
        "reasoning": True,
        # Gemma 4 thinks or doesn't (enable_thinking); it has no effort levels.
        "reasoning_levels": ["off", "high"],
        # The Q4_0 weights (6.72 GB) and the Q8_0 vision projector (0.16 GB).
        "size_gb": 6.88,
        "resident_bytes": 6_716_000_000,
        "min_vram_gb": 8,
        "min_ram_gb": 8,
        "arch": "Gemma 4 12B (dense)",
        "quant": "QAT Q4_0",
        "description": "The middle ground: sharper than Small and a much smaller download than Large. Sees images, and runs on an 8 GB graphics card.",
        # The model card's (and the GGUF's) recommended sampling.
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 64,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },

    "Muse-Glimmer-1.5-30B-UD-IQ2_XXS": {
        "label": "Simpld Large",
        "repo": "unsloth/Muse-Glimmer-1.5-30B-GGUF",
        "file": "Muse-Glimmer-1.5-30B-UD-IQ2_XXS.gguf",
        "mmproj": "mmproj-Muse-Glimmer-1.5-30B-Q4_K_M.gguf",
        # 256K of the model's 1M trained context. Only 13 of its 52 layers are
        # full attention (two KV heads each); the rest keep a 2,048-token sliding
        # window, so the Q4_0 cache is about 1 GB here.
        "ctx": 262_144,
        "kv_cache_bytes": int(1.1 * 1024**3),
        "reasoning": True,
        # The GGUF's template accepts these four (xhigh is its default) and has
        # no thinking-off switch.
        "reasoning_levels": ["low", "medium", "high", "xhigh"],
        # The UD-IQ2_XXS weights (10.74 GB) and the Q4_K_M vision projector (1.66 GB).
        "size_gb": 12.4,
        "resident_bytes": 10_740_000_000,
        # The card's 2-bit estimate is 12-14 GB of RAM plus VRAM.
        "min_vram_gb": 12,
        "min_ram_gb": 12,
        "arch": "Muse Glimmer 1.5 30B (dense)",
        "quant": "UD-IQ2_XXS",
        "description": "Strong at coding and tool use, and about half the download of XL. Sees images, and needs about 12 GB free.",
        # Meta's generation config, per the Unsloth card.
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 64,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },

    DEFAULT_MODEL: {
        "label": "Simpld XL",
        "repo": "oracomputing/Qwen4-35B-A3B-Ora-GGUF",
        # The second shard is Unsloth's IQ4_NL n-gram (engram) table, shared by
        # both Ora builds; llama.cpp finds it beside the first shard.
        "files": [
            "Qwen4-35B-A3B-Ora-2.6bpw-00001-of-00002.gguf",
            "Qwen4-35B-A3B-Ora-2.6bpw-00002-of-00002.gguf",
        ],
        "mmproj": "mmproj-Qwen4-35B-A3B-BF16.gguf",
        # The Simpld runtime reads its experts from the SSD, so it needs less memory. Where that can't
        # start, llama.cpp runs it with the settings below that name it.
        "runtime": "simpld",
        "llama_fallback": True,
        "ctx": 230_000,
        "kv_cache_bytes": 3 * 1024**3,
        "reasoning": True,
        # Qwen4's native reasoning_effort levels; high is its default.
        "reasoning_levels": ["off", "low", "high", "xhigh"],
        # Both shards and the projector (23.4 GB of weights, 11.5 GB of it the
        # shared n-gram table).
        "size_gb": 24.3,
        # The weights on GPU per the model card: 11.1 GB, plus the built-in
        # MTP head (0.49 GB). The engram table stays in system RAM via -ot.
        "resident_bytes": 11_600_000_000,
        # On the Simpld runtime: 230K context and a 1,200-token prompt ran inside a hard 6 GB limit
        # (4 tokens a second; 4 GB loads but answers too slowly to use). llama.cpp holds it all.
        "min_vram_gb": 16,
        "min_ram_gb": 6,
        "llama_min_gb": 18,
        "arch": "Qwen4 MoE (3B active)",
        "quant": "Ora 2.6bpw",
        "description": "For tricky questions and long jobs. A big download, with strong quality for its size.",
        # Qwen4 card, thinking mode, and non-thinking mode for "off".
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
        "sampling_off": {"temperature": 0.7, "top_p": 0.8, "top_k": 20,
                         "min_p": 0.0, "presence_penalty": 1.5, "repeat_penalty": 1.0},
        "mtp": True,
        # Mainline llama.cpp: keep the 11.52 GB engram table in system RAM; the
        # token embeddings stay on the GPU. llama-server keeps only the last -ot,
        # so more patterns go in one, comma-separated.
        "server_args": ["-ot", "per_layer_token_embd=CPU"],
        # Published by the people who made this exact build.
        "scores": [{"name": "Competition math (AIME 2025)", "value": 87.9, "source": "https://huggingface.co/oracomputing/Qwen4-35B-A3B-Ora-GGUF"}],
    },

    "NemoChonk-Nano-95B-A7B-GSQ-RCO-IQ3_XXS": {
        "label": "Simpld XXL",
        "repo": "ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF",
        "file": "NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ3_XXS.gguf",
        # Runs on the Simpld runtime unless the person picks llama.cpp: 4 GB of the weights stay in memory
        # and the 32.7 GB of experts are read from the SSD, through a cache that takes the memory
        # to spare (hardware.expert_cache_arguments).
        "runtime": "simpld",
        # llama.cpp can run it too, but only when asked: it keeps all 37 GB in memory, so a failed
        # start never switches to it by itself.
        "llama_optional": True,
        "llama_min_gb": 40,
        "resident_bytes": 37_000_000_000,
        "kv_cache_bytes": int(0.6 * 1024**3),
        # 256K of the model's 1M trained context: 2 GB of F16 KV cache.
        "ctx": 262_144,
        "reasoning": True,
        # The GGUF's template accepts low, high (its default) and max, and can't turn thinking off.
        "reasoning_levels": ["low", "high"],
        "size_gb": 37.0,
        # Measured the same way as XL's: 3.5 tokens a second inside a hard 8 GB limit.
        "min_vram_gb": 16,
        "min_ram_gb": 8,
        "arch": "NemoChonk MoE (7B active)",
        "quant": "GSQ-RCO IQ3_XXS",
        "description": "The biggest AI here, for when quality matters more than speed. It reads from your SSD as it answers, so it is slow, and more free memory makes it faster.",
        # The GGUF's own recommended sampling.
        "sampling": {"temperature": 1.0, "top_p": 1.0, "top_k": 0,
                     "min_p": 0.005, "presence_penalty": 0.0, "repeat_penalty": 1.0},
        "scores": [{"name": "Competition math (AIME 2025)", "value": 92.1, "source": "https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF"}],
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
    "Qwen4-35B-A3B-dondon-Q2_K_S": DEFAULT_MODEL,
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
