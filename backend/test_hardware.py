"""GPU-first load settings across discrete GPU, iGPU, and CPU-only machines."""

import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend import hardware

GIB = 1024**3
CTX = 262144


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.path = MagicMock(spec=Path)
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
        self.assertEqual(result["n_gpu_layers"], -1)
        self.assertEqual(result["n_ctx"], CTX)
        self.assertEqual(result["n_ubatch"], 2048)
        self.assertEqual(result["n_threads"], 4)

    def test_discrete_gpu_shrinks_context_before_spilling_layers(self):
        result = self.settings([(hardware._DEV_GPU, 11 * GIB)])
        self.assertEqual(result["n_gpu_layers"], -1)
        self.assertLess(result["n_ctx"], CTX)
        self.assertGreaterEqual(result["n_ctx"], hardware._MIN_CTX)
        self.assertEqual(result["n_ctx"] % 1024, 0)

    def test_small_discrete_gpu_keeps_agent_context_and_offloads_what_fits(self):
        result = self.settings([(hardware._DEV_GPU, 6 * GIB)])
        self.assertEqual(result["n_ctx"], hardware._MIN_CTX)
        self.assertTrue(0 < result["n_gpu_layers"] < 64)
        self.assertEqual(result["n_threads"], 8)

    def test_context_never_exceeds_trained_length(self):
        with patch.object(hardware, "_shape", return_value=(64, 4 * GIB / CTX, 131072)):
            result = self.settings([(hardware._DEV_GPU, 48 * GIB)])
        self.assertEqual(result["n_ctx"], 131072)

    def test_igpu_only_offloads_everything(self):
        result = self.settings([(hardware._DEV_IGPU, 16 * GIB)])
        self.assertEqual(result["n_gpu_layers"], -1)
        self.assertEqual(result["n_ctx"], CTX)
        self.assertEqual(result["n_threads"], 4)

    def test_small_igpu_shortens_context_but_keeps_every_layer(self):
        result = self.settings([(hardware._DEV_IGPU, 10 * GIB)])
        self.assertEqual(result["n_gpu_layers"], -1)
        self.assertEqual(result["n_ctx"], hardware._MIN_CTX)

    def test_igpu_budget_is_capped_by_free_system_ram(self):
        # The iGPU reports 16 GiB free, but other programs left only 10 GiB of RAM.
        with patch.object(hardware, "_ram_available", return_value=10 * GIB):
            result = self.settings([(hardware._DEV_IGPU, 16 * GIB)])
        self.assertEqual(result["n_ctx"], hardware._MIN_CTX)

    def test_fully_offloaded_models_are_read_not_memory_mapped(self):
        for devices in ([(hardware._DEV_IGPU, 16 * GIB)], [(hardware._DEV_GPU, 24 * GIB)]):
            self.assertIs(self.settings(devices)["use_mmap"], False)

    def test_partial_offload_and_cpu_keep_memory_mapping(self):
        self.assertNotIn("use_mmap", self.settings([(hardware._DEV_GPU, 6 * GIB)]))
        self.assertNotIn("use_mmap", self.settings([]))

    def test_cpu_only_leaves_a_core_free(self):
        result = self.settings([])
        self.assertEqual(result["n_gpu_layers"], 0)
        self.assertEqual(result["n_threads"], 8)
        self.assertEqual(result["n_ctx"], CTX)

    def test_unreadable_metadata_still_prefers_gpu(self):
        with patch.object(hardware, "_shape", side_effect=RuntimeError("bad")):
            result = self.settings([(hardware._DEV_GPU, 8 * GIB)])
        self.assertEqual(result["n_gpu_layers"], -1)


if __name__ == "__main__":
    unittest.main()
