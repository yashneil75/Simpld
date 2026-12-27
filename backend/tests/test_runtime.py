"""The Simpld runtime: its command line, expert cache room, and stopping it with the processes it started."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import psutil

from backend import config, hardware, model, runtime

NEMOCHONK = "NemoChonk-Nano-95B-A7B-GSQ-RCO-IQ3_XXS"


class ExpertCacheTest(unittest.TestCase):
    def arguments(self, device, platform="win32", mode="standard"):
        with patch.object(hardware, "gpu", return_value=device), patch.object(sys, "platform", platform):
            return hardware.expert_cache_arguments(mode)

    def test_eco_leaves_more_free_and_performance_less(self):
        for mode, host, vram in (("eco", 4096, 4096), ("performance", 1024, 1024)):
            self.assertEqual(self.arguments({"type": "discrete"}, mode=mode), [
                "--set", f"host.headroom_mib={host}", "--set", f"vram.reserve_mib={vram}"])
        self.assertEqual(self.arguments({"type": "integrated"}, mode="eco"), ["--set", "host.headroom_mib=8192"])

    def test_an_integrated_gpu_leaves_4_gb_of_the_shared_memory(self):
        self.assertEqual(self.arguments({"type": "integrated"}), ["--set", "host.headroom_mib=4096"])

    def test_a_graphics_card_leaves_2_gb_of_each_memory(self):
        self.assertEqual(self.arguments({"type": "discrete"}), [
            "--set", "host.headroom_mib=2048", "--set", "vram.reserve_mib=2048"])

    def test_apple_gpus_share_memory_whatever_they_are_called(self):
        self.assertEqual(self.arguments({"type": "discrete"}, "darwin"), ["--set", "host.headroom_mib=4096"])

    def test_without_a_gpu_2_gb_stay_free(self):
        self.assertEqual(self.arguments(None), ["--set", "host.headroom_mib=2048"])


class StreamingTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name) / "home"
        self.log = Path(directory.name) / "server.log"

    def test_qwen4_and_nemochonk_use_it(self):
        self.assertEqual([name for name, spec in config.MODELS.items() if model.streams_experts(spec)],
                         [config.DEFAULT_MODEL, NEMOCHONK])

    def test_command_line_keeps_the_key_out_and_prompts_off_the_disk(self):
        package = self.home / "package"
        with patch.object(runtime, "streaming_package", return_value=package), \
                patch.object(runtime, "_spawn") as spawn, \
                patch.object(hardware, "expert_cache_arguments", return_value=["--set", "host.headroom_mib=4096"]):
            arguments = model.streaming_arguments(Path("model.gguf"), 262_144, 1234)
            for _ in range(5):
                runtime.start_streaming(arguments, self.log, self.home, "secret")
        python, command, _log, env = spawn.call_args.args
        self.assertEqual(python, package / runtime._STREAMING_PYTHON)
        flags = dict(zip(command, command[1:]))
        self.assertEqual((flags["--port"], flags["--context"], flags["--prompt-cache"]), ("1234", "262144", "off"))
        self.assertEqual(flags["--set"], "host.headroom_mib=4096")
        self.assertNotIn("secret", " ".join(command))
        self.assertEqual(env["LLAMA_API_KEY"], "secret")
        policy = json.loads(Path(flags["--runtime-policy"]).read_text(encoding="utf-8"))
        self.assertEqual(Path(policy["stop_path"]), runtime._stop_file(self.home))

    def test_modes_shift_the_thread_counts(self):
        with patch.object(hardware, "expert_cache_arguments", return_value=[]):
            for mode, expected in (("eco", "-2"), ("standard", None), ("performance", "2")):
                arguments = model.streaming_arguments(Path("m.gguf"), 4096, 1, mode=mode)
                self.assertEqual(dict(zip(arguments, arguments[1:])).get("--thread-offset"), expected, mode)

    def test_old_runs_are_cleared(self):
        runs = self.home / "state" / "runs"
        for index in range(5):
            (runs / str(index)).mkdir(parents=True)
            os.utime(runs / str(index), (index, index))
        runtime._clear_old_runs(self.home)
        self.assertEqual(sorted(path.name for path in runs.iterdir()), ["2", "3", "4"])

    def launcher(self, watches):
        """A stand-in launcher that starts a server of its own, and may watch for the stop file."""
        stop = runtime._stop_file(self.home)
        script = (
            "import pathlib, subprocess, sys, time\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            f"stop = pathlib.Path({str(stop)!r})\n"
            "print(child.pid, flush=True)\n"
            f"while not ({watches} and stop.exists()): time.sleep(0.05)\n"
            "child.kill(); child.wait()\n")
        process = runtime._spawn(Path(sys.executable), ["-c", script], self.log, os.environ.copy())
        self.addCleanup(lambda: process.poll() is None and process.kill())
        for _ in range(200):
            if text := self.log.read_text().strip():
                return process, int(text)
            time.sleep(0.05)
        self.fail("the launcher did not start")

    def test_stops_in_order_through_the_stop_file(self):
        process, child = self.launcher(True)
        runtime.stop_streaming(process, self.home)
        self.assertEqual(process.returncode, 0)
        self.assertFalse(psutil.pid_exists(child))
        self.assertFalse(runtime._stop_file(self.home).exists())

    def test_a_launcher_that_does_not_stop_is_killed_with_its_server(self):
        process, child = self.launcher(False)
        with patch.object(runtime, "STREAMING_STOP_SECONDS", 0.5):
            runtime.stop_streaming(process, self.home)
        self.assertIsNotNone(process.returncode)
        self.assertFalse(psutil.pid_exists(child))
        self.assertFalse(runtime._stop_file(self.home).exists())


if __name__ == "__main__":
    unittest.main()
