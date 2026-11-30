"""Shared paths and model catalogue for the Simpld backend."""

import os
from pathlib import Path

MODEL_DIR = Path(os.environ.get("SIMPLD_MODEL_DIR", Path.home() / ".simpld"))
MODEL_DIR.mkdir(parents=True, exist_ok=True)

WORKSPACE = MODEL_DIR / "workspace"
WORKSPACE.mkdir(parents=True, exist_ok=True)

PORT = int(os.environ.get("SIMPLD_PORT", "8000"))

DEFAULT_MODEL = "Kintsugi-27b"

# Native reasoning_effort values accepted by the GGUF's chat template.
REASONING_LEVELS = ("medium", "xhigh")

MODELS = {
    DEFAULT_MODEL: {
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
        "description": "Local agentic chat and coding",
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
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
        "description": "Ornith's official Q5_K_M GGUF for local chat and coding",
        "sampling": {"temperature": 0.6, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },
    "Nanbeige4.2-3B": {
        "label": "Nanbeige 4.2 3B",
        "repo": "bartowski/Nanbeige_Nanbeige4.2-3B-GGUF",
        "file": "Nanbeige_Nanbeige4.2-3B-Q8_0.gguf",
        # 72K: the model loops its layers twice, doubling the KV cache per token.
        "ctx": 73728,
        "reasoning": True,
        "reasoning_levels": [],
        "size_gb": 4.43,
        "min_vram_gb": 6,
        "min_ram_gb": 8,
        "arch": "Nanbeige",
        "quant": "Q8_0",
        "kv_cache": "q4_0",
        "description": "Compact 3B reasoning and agentic model (bartowski Q8_0 GGUF)",
        # Nanbeige card: temp 0.6 for reasoning/chat (1.0 for agentic), top_p 0.95, top_k 20.
        "sampling": {"temperature": 0.6, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },
}
