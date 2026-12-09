"""Catalogue entries Simpld no longer ships, kept so the tests still cover what they
exercised: split (sharded) downloads, MTP drafting, a projector in another repo and per-model reasoning levels.
Tests patch them into config.MODELS (see with_extra_models)."""

from unittest.mock import patch

from backend import config

EXTRA_MODELS = {
    "Qwen3.5-4B": {
        "label": "Simpld Small",
        "repo": "mradermacher/Huihui-Qwen3.5-4B-abliterated-i1-GGUF",
        "file": "Huihui-Qwen3.5-4B-abliterated.i1-Q4_K_M.gguf",
        # The vision projector: lets the model see images (pictures it reads,
        # browser screenshots). Downloaded with the weights, saved beside them.
        # The imatrix repo has none, so it comes from the plain quant repo.
        "mmproj_repo": "mradermacher/Huihui-Qwen3.5-4B-abliterated-GGUF",
        "mmproj": "Huihui-Qwen3.5-4B-abliterated.mmproj-Q8_0.gguf",
        "ctx": 131072,
        "reasoning": True,
        "reasoning_levels": [],
        "size_gb": 3.07,  # 2.71 GB model + 0.37 GB projector
        "min_vram_gb": 4,
        "min_ram_gb": 6,
        "arch": "Qwen3.5",
        "quant": "i1-Q4_K_M",
        "description": "Quick and light, with no built-in refusals. Runs on almost any computer, including laptops. The best place to start.",
        # Qwen3.5 card, thinking mode for precise coding tasks.
        "sampling": {"temperature": 0.6, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },
    "Ornith-1.5-9B": {
        "label": "Simpld Small",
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
        "description": "Quick and capable for everyday writing, coding and questions. Runs well on a computer with a graphics card.",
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
        "description": "A much bigger model in a small download. Better at tricky questions and longer jobs.",
        "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                     "min_p": 0.0, "presence_penalty": 0.0, "repeat_penalty": 1.0},
    },
}


def with_extra_models():
    """Patch the retired entries into config.MODELS; returns the patcher (already started)."""
    patcher = patch.dict(config.MODELS, EXTRA_MODELS)
    patcher.start()
    return patcher
