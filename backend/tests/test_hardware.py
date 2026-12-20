"""llama.cpp batch tuning on discrete GPUs, integrated GPUs, and CPUs."""

import unittest
from unittest.mock import patch

from backend import hardware

GIB = 1024**3


class SettingsTest(unittest.TestCase):
    def settings(self, devices, *, extra_bytes=0):
        with patch.object(hardware, "_gpu_devices", return_value=devices), patch.object(
            hardware, "_cpu_counts", return_value=(16, 32),
        ):
            return hardware.settings(resident_bytes=7 * GIB, kv_cache_bytes=3 * GIB,
                                     extra_bytes=extra_bytes)

    def test_large_discrete_gpu_uses_bigger_batches(self):
        result = self.settings([(hardware._DEV_GPU, 24 * GIB)])
        self.assertEqual(result["n_ubatch"], 2048)
        self.assertEqual(result["n_threads"], 4)

    def test_kv_and_sidecar_estimates_reduce_batch_size(self):
        devices = [(hardware._DEV_GPU, 13 * GIB)]
        self.assertEqual(self.settings(devices)["n_ubatch"], 1024)
        self.assertEqual(self.settings(devices, extra_bytes=GIB)["n_ubatch"], 512)

    def test_small_discrete_gpu_keeps_small_batches_and_more_threads(self):
        result = self.settings([(hardware._DEV_GPU, 10 * GIB)])
        self.assertEqual(result["n_ubatch"], 512)
        self.assertEqual(result["n_threads"], 8)
        self.assertNotIn("n_ctx", result)

    def test_igpu_leaves_cpu_threads_free(self):
        result = self.settings([(hardware._DEV_IGPU, 16 * GIB)])
        self.assertEqual(result["n_ubatch"], 512)
        self.assertEqual(result["n_threads"], 4)

    def test_cpu_only_leaves_a_core_free(self):
        result = self.settings([])
        self.assertEqual(result["n_ubatch"], 512)
        self.assertEqual(result["n_threads"], 8)
