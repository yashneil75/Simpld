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
        # The vision projector: lets the model see images (pictures it reads,
        # browser screenshots). Downloaded with the weights, saved beside them.
        "mmproj": "mmproj-F16.gguf",
        "ctx": 131072,
        "reasoning": True,
        "reasoning_levels": [],
        "size_gb": 4.20,  # 3.53 GB model + 0.67 GB projector
        "min_vram_gb": 6,
        "min_ram_gb": 8,
        "arch": "Qwen3.5",
        "quant": "Q6_K",
        "description": "Small and quick. Runs on almost any computer, including laptops. The best place to start.",
        # Qwen3.5 card, thinking mode for precise coding tasks.
        "sampling": {"temperature": 0.6, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },
    "LFM3-Omni-2B-Heretic": {
        "label": "LFM3 Omni 2B Heretic",
        "repo": "mradermacher/lfm3-omni-2b-abliterated-heretic-v2-i1-GGUF",
        "file": "lfm3-omni-2b-abliterated-heretic-v2.i1-Q6_K.gguf",
        # The imatrix repo has no projector: it is in the plain quant repo.
        "mmproj_repo": "mradermacher/lfm3-omni-2b-abliterated-heretic-v2-GGUF",
        "mmproj": "lfm3-omni-2b-abliterated-heretic-v2.mmproj-Q8_0.gguf",
        "ctx": 262144,
        "reasoning": True,
        # The template has no reasoning_effort, and turning thinking off is
        # inconsistent on this model: it always thinks, so no selector.
        "reasoning_levels": [],
        "size_gb": 1.93,  # 1.43 GB model + 0.51 GB projector
        "min_vram_gb": 2,
        "min_ram_gb": 4,
        "arch": "LFM3 Omni (tri-hybrid)",
        "quant": "i1-Q6_K",
        "description": "Tiny and very fast, and it can see pictures. It has no built-in refusals (an abliterated build of Liquid AI's LFM3 Omni). Good for quick chats, looking at images and simple tool use on any computer, but not for hard coding or long multi-step jobs.",
        # Liquid AI's card, "General" (chat, tool use, agents): temperature 0.1,
        # top_k 50, repetition_penalty 1.1.
        "sampling": {"temperature": 0.1, "top_k": 50, "min_p": 0.0,
                     "presence_penalty": 0.0, "repeat_penalty": 1.1},
    },
    "Ornith-1.5-9B": {
        "label": "Ornith 1.5 9B",
        "repo": "ornith-ai/Ornith-1.5-9B-GGUF",
        "file": "Ornith-1.5-9B-Q5_K_M.gguf",
        "mmproj": "mmproj-Ornith-1.5-9B-BF16.gguf",
        "ctx": 262144,
        # The GGUF carries its MTP head: llama-server drafts with it (model.MTP_ARGS).
        "mtp": True,
        "reasoning": True,
        "reasoning_levels": [],
        "size_gb": 7.56,  # 6.64 GB model + 0.92 GB projector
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
        "mmproj": "Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf",
        "ctx": 262144,
        # The GGUF carries its MTP head: llama-server drafts with it (model.MTP_ARGS).
        "mtp": True,
        "reasoning": True,
        "size_gb": 8.30,  # 7.67 GB model + 0.63 GB projector
        "min_vram_gb": 8,
        "min_ram_gb": 10,
        "arch": "Hybrid attention (Qwen3.8)",
        "quant": "Q2_0",
        "description": "A big model squeezed into a small download. Good for tricky questions and longer jobs on a computer with a graphics card.",
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },
    "Qwen4-35B-A3B-IQ3_XXS": {
        "label": "Qwen 4 35B",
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
        # The build carries Qwen4's MTP head; the plan turns drafting on itself
        # (spec mtp) where it times faster, so it is not forced here.
        "server_args": ["--auto"],
    }
}

# Models Simpld no longer offers, each with the model that replaces it (None:
# no replacement). A person on one moves to its replacement, and its downloaded
# weights are deleted at startup (download.reap_retired).
RETIRED_MODELS = {
    "lite": None,
    "medium": None,
    "pro": None,
    "inkling-2-mini": None,
    "Ornith 1.5 9B": "Ornith-1.5-9B",
    "Qwen 3.8 27B": None,
    "Nanbeige4.2-3B": None,
    "MiniCPM5-15B-A2.5B": None,
    "Qwen4-35B-A3B-Q2": "Qwen4-35B-A3B-IQ3_XXS",
    "Qwen4-35B-A3B-Q4": "Qwen4-35B-A3B-IQ3_XXS",
    "Qwen4-35B-A3B-Q6": "Qwen4-35B-A3B-IQ3_XXS",
}
