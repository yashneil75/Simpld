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

# Native reasoning_effort values accepted by the GGUF's chat template.
REASONING_LEVELS = ("medium", "xhigh")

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
        "description": "Small and fast. Works on most computers, including laptops. The best place to start.",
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
        "description": "A good middle ground. Smarter than the small one and still quick on a computer with a graphics card.",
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
        "description": "The smartest choice. Best for big or tricky jobs, but needs a powerful computer and a big download.",
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },
    "MiniCPM5-15B-A2.5B": {
        # Needs llama.cpp b12847+ (MiniCPM5 MoE support).
        "label": "MiniCPM5 15B",
        "repo": "bartowski/MiniCPM5-15B-A2.5B-GGUF",
        "file": "MiniCPM5-15B-A2.5B-Q4_K_M.gguf",
        "ctx": 262144,
        "reasoning": True,
        # The chat template has no reasoning_effort setting.
        "reasoning_levels": [],
        "size_gb": 9.78,
        "min_vram_gb": 8,
        "min_ram_gb": 12,
        "arch": "MiniCPM5 MoE (2.5B active)",
        "quant": "Q4_K_M",
        "tool_format": "minicpm5",
        "description": "Smart, and usually faster to run than its size suggests: it only uses a small part of itself for each word. Needs a big download.",
        # MiniCPM5 card, thinking mode for general tasks.
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 0,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },
}
