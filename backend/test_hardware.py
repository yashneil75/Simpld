"""GPU-first load settings across discrete GPU, iGPU, and CPU-only machines."""

import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend import hardware

GIB = 1024**3
CTX = 262144


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.path = MagicMock(spec=Path)
        self.path.name = "model.gguf"
        self.path.stat.return_value.st_size = 7 * GIB
        # 64 layers, 4 GiB of KV cache at the full 256K context.
        patches = [
            patch.object(hardware, "_shape", return_value=(64, 4 * GIB / CTX, CTX)),
            patch.object(hardware, "_cpu_counts", return_value=(16, 32)),
            patch.object(hardware, "_ram_available", return_value=32 * GIB),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def settings(self, devices):
        with patch.object(hardware, "_gpu_devices", return_value=devices):
            return hardware.settings(self.path, CTX)

    def test_large_discrete_gpu_takes_everything_with_bigger_batches(self):
        result = self.settings([(hardware._DEV_GPU, 24 * GIB)])
        self.assertNotIn("n_gpu_layers", result)  # llama-server --fit places layers
        self.assertEqual(result["n_ctx"], CTX)
        self.assertEqual(result["n_ubatch"], 2048)
        self.assertEqual(result["n_threads"], 4)

    def test_discrete_gpu_shrinks_context_before_spilling_layers(self):
        result = self.settings([(hardware._DEV_GPU, 11 * GIB)])
        self.assertNotIn("n_gpu_layers", result)  # llama-server --fit places layers
        self.assertLess(result["n_ctx"], CTX)
        self.assertGreaterEqual(result["n_ctx"], hardware._MIN_CTX)
        self.assertEqual(result["n_ctx"] % 1024, 0)

    def test_small_discrete_gpu_keeps_agent_context_and_offloads_what_fits(self):
        result = self.settings([(hardware._DEV_GPU, 6 * GIB)])
        self.assertEqual(result["n_ctx"], hardware._MIN_CTX)
        self.assertEqual(result["n_threads"], 8)

    def test_context_never_exceeds_trained_length(self):
        with patch.object(hardware, "_shape", return_value=(64, 4 * GIB / CTX, 131072)):
            result = self.settings([(hardware._DEV_GPU, 48 * GIB)])
        self.assertEqual(result["n_ctx"], 131072)

    def test_igpu_only_offloads_everything(self):
        result = self.settings([(hardware._DEV_IGPU, 16 * GIB)])
        self.assertNotIn("n_gpu_layers", result)  # llama-server --fit places layers
        self.assertEqual(result["n_ctx"], CTX)
        self.assertEqual(result["n_threads"], 4)

    def test_small_igpu_shortens_context_but_keeps_every_layer(self):
        result = self.settings([(hardware._DEV_IGPU, 10 * GIB)])
        self.assertNotIn("n_gpu_layers", result)  # llama-server --fit places layers
        self.assertEqual(result["n_ctx"], hardware._MIN_CTX)

    def test_cpu_only_leaves_a_core_free(self):
        result = self.settings([])
        self.assertNotIn("n_gpu_layers", result)  # llama-server --fit places layers
        self.assertEqual(result["n_threads"], 8)
        self.assertEqual(result["n_ctx"], CTX)

    def test_unreadable_metadata_still_prefers_gpu(self):
        with patch.object(hardware, "_shape", side_effect=RuntimeError("bad")):
            result = self.settings([(hardware._DEV_GPU, 8 * GIB)])
        self.assertNotIn("n_gpu_layers", result)  # llama-server --fit places layers



def _gguf(path, metadata):
    """Write a minimal GGUF v3 header (no tensors)."""
    def string(text):
        data = text.encode()
        return struct.pack("<Q", len(data)) + data

    out = b"GGUF" + struct.pack("<IQQ", 3, 0, len(metadata))
    for key, value in metadata.items():
        out += string(key)
        if isinstance(value, str):
            out += struct.pack("<I", 8) + string(value)
        elif isinstance(value, list) and value and isinstance(value[0], str):
            out += struct.pack("<IIQ", 9, 8, len(value)) + b"".join(string(item) for item in value)
        elif isinstance(value, list):
            out += struct.pack("<IIQ", 9, 4, len(value)) + struct.pack(f"<{len(value)}I", *value)
        else:
            out += struct.pack("<II", 4, value)
    path.write_bytes(out)


class SplitWeightsTest(unittest.TestCase):
    def test_split_gguf_counts_every_shard(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / "m-00001-of-00002.gguf").write_bytes(b"x" * 3)
        (root / "m-00002-of-00002.gguf").write_bytes(b"x" * 5)
        (root / "single.gguf").write_bytes(b"x" * 2)
        self.assertEqual(hardware._weights(root / "m-00001-of-00002.gguf"), 8)
        self.assertEqual(hardware._weights(root / "single.gguf"), 2)


class GgufTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "model.gguf"

    def test_reads_shape_and_skips_vocabulary(self):
        _gguf(self.path, {
            "general.architecture": "demo",
            "tokenizer.ggml.tokens": [f"t{index}" for index in range(5000)],
            "demo.block_count": 4, "demo.context_length": 8192,
            "demo.attention.head_count": 8, "demo.attention.head_count_kv": [2, 0, 2, 0],
            "demo.attention.key_length": 64, "demo.embedding_length": 512,
        })
        self.assertIsNone(hardware.gguf_metadata(self.path)["tokenizer.ggml.tokens"])
        layers, kv_per_token, trained = hardware._shape(self.path)
        self.assertEqual((layers, trained), (4, 8192))
        self.assertEqual(kv_per_token, 4 * (64 + 64) * hardware._KV_BYTES_PER_ELEMENT)

    def test_recurrent_model_has_no_kv_cache(self):
        _gguf(self.path, {"general.architecture": "ssm", "ssm.block_count": 12, "ssm.context_length": 4096})
        self.assertEqual(hardware._shape(self.path), (12, 0.0, 4096))

    def test_rejects_other_files(self):
        self.path.write_bytes(b"not a model")
        with self.assertRaises(ValueError):
            hardware.gguf_metadata(self.path)


if __name__ == "__main__":
    unittest.main()
