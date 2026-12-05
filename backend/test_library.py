"""Coverage for the model catalogue and download transitions."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import config
from backend import download

MODEL = "Kintsugi-27b"
QWEN4 = "Qwen4-35B-A3B-Q6"


class LibraryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(download._progress.clear)
        patcher = patch.object(config, "MODEL_DIR", Path(directory.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_catalogue_displays_exact_requested_artifact(self):
        self.assertEqual(list(config.MODELS), ["Qwen3.5-4B", "Ornith-1.5-9B", MODEL, QWEN4])
        spec = config.MODELS[MODEL]
        self.assertEqual(spec["repo"], "prism-ml/Ternary-Bonsai-2.5-27B-GGUF")
        self.assertEqual(spec["file"], "Ternary-Bonsai-2.5-27B-Q2_0-mtp.gguf")
        qwen, ornith, entry, _qwen4 = download.library()
        self.assertEqual(entry["label"], "Bonsai 2.5 27B")
        self.assertFalse(entry["downloaded"])
        self.assertEqual(config.MODELS[ornith["id"]]["file"], "Ornith-1.5-9B-Q5_K_M.gguf")
        self.assertEqual(ornith["repo"], "ornith-ai/Ornith-1.5-9B-GGUF")
        self.assertEqual(ornith["quant"], "Q5_K_M")
        self.assertEqual(qwen["repo"], "unsloth/Qwen3.5-4B-GGUF")
        self.assertEqual(config.MODELS[qwen["id"]]["file"], "Qwen3.5-4B-Q6_K.gguf")
        self.assertEqual(qwen["quant"], "Q6_K")

    def test_qwen4_is_the_streamed_q6(self):
        spec = config.MODELS[QWEN4]
        self.assertEqual(spec["repo"], "unsloth/Qwen4-35B-A3B-GGUF")
        self.assertEqual(spec["quant"], "UD-Q6_K")
        self.assertEqual(spec["engine"], "bmoe")
        self.assertEqual(download.remote_files(QWEN4), [
            "UD-Q6_K/Qwen4-35B-A3B-UD-Q6_K-00001-of-00002.gguf",
            "UD-Q6_K/Qwen4-35B-A3B-UD-Q6_K-00002-of-00002.gguf",
        ])
        self.assertEqual(download.local_path(QWEN4).name, "Qwen4-35B-A3B-UD-Q6_K-00001-of-00002.gguf")
        # Lossless streaming only: no flag that changes what the model computes.
        lossy = {"--drop-cold-experts", "--expert-substitute", "--n-expert-used", "--route-ahead"}
        self.assertFalse(lossy & set(spec["server_args"]))

    def test_split_model_needs_every_shard(self):
        name = QWEN4
        first, second = download.shard_paths(name, download.local_path(name))
        first.parent.mkdir()
        first.write_bytes(b"GGUF1")
        self.assertFalse(download.is_downloaded(name))
        second.write_bytes(b"GGUF22")
        self.assertEqual(download.find_local(name), first)
        entry = next(item for item in download.library() if item["id"] == name)
        self.assertEqual(entry["size_bytes"], 11)
        self.assertTrue(download.delete(name))
        self.assertFalse(first.exists() or second.exists())

    @patch("backend.download.requests.get")
    def test_split_download_fetches_each_shard(self, get):
        name = QWEN4
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "7"}
        result.iter_content.side_effect = lambda **_kwargs: iter([b"GGUFok!"])
        path = download.download(name)
        self.assertEqual(path, download.local_path(name))
        urls = [call.args[0] for call in get.call_args_list]
        self.assertEqual([url.rsplit("/", 1)[1] for url in urls],
                         [file.rsplit("/", 1)[1] for file in download.remote_files(name)])
        self.assertTrue(all("/resolve/main/UD-Q6_K/" in url for url in urls))
        self.assertTrue(all(shard.read_bytes() == b"GGUFok!" for shard in download.shard_paths(name, path)))
        self.assertEqual(download.download_progress()[name]["downloaded"], 14)

    @patch("backend.download.requests.get")
    def test_retry_after_second_shard_fails_keeps_first_shard(self, get):
        name = QWEN4
        first, second = download.shard_paths(name, download.local_path(name))
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "7"}
        # The first shard arrives; the second stops partway.
        result.iter_content.side_effect = [iter([b"GGUFone"]), iter([b"GGU"])]
        with self.assertRaisesRegex(RuntimeError, "stopped partway"):
            download.download(name)
        self.assertEqual(first.read_bytes(), b"GGUFone")
        self.assertFalse(second.exists())
        self.assertFalse(download.is_downloaded(name))
        self.assertEqual(list(config.MODEL_DIR.rglob("*.part")), [])

        # The retry asks only for the second shard.
        get.reset_mock()
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "7"}
        result.iter_content.side_effect = [iter([b"GGUFtwo"])]
        self.assertEqual(download.download(name), first)
        self.assertEqual(get.call_count, 1)
        self.assertTrue(get.call_args.args[0].endswith("-00002-of-00002.gguf"))
        self.assertEqual(second.read_bytes(), b"GGUFtwo")
        self.assertEqual(download.download_progress()[name]["downloaded"], 14)

    def test_delete_clears_unfinished_split_download(self):
        name = QWEN4
        first = download.local_path(name)
        first.parent.mkdir()
        first.write_bytes(b"GGUF1")
        self.assertFalse(download.is_downloaded(name))
        self.assertTrue(download.delete(name))
        self.assertFalse(first.exists())
        self.assertFalse(download.delete(name))

    def test_discover_and_delete_nested_artifact(self):
        path = config.MODEL_DIR / "manually-downloaded" / config.MODELS[MODEL]["file"]
        path.parent.mkdir()
        path.write_bytes(b"weights")
        self.assertEqual(download.find_local(MODEL), path)
        entry = next(item for item in download.library() if item["id"] == MODEL)
        self.assertEqual(entry["size_bytes"], 7)
        self.assertTrue(download.delete(MODEL))
        self.assertFalse(download.delete(MODEL))

    def test_old_model_ids_are_rejected(self):
        for name in ("lite", "medium", "pro", "inkling-2-mini"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                download.start_download(name)

    def wait_for_terminal(self):
        with download._changed:
            entry = download._progress[MODEL]
            self.assertTrue(download._changed.wait_for(
                lambda: entry["status"] not in download._ACTIVE, timeout=5,
            ))
            return entry["status"]

    @patch("backend.download.requests.get")
    def test_duplicate_start_and_cancel_are_serialized_and_retryable(self, get):
        entered = threading.Event()
        release = threading.Event()

        def chunks(**_kwargs):
            entered.set()
            release.wait(timeout=5)
            yield b"GGUFok!"

        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "7"}
        result.iter_content.side_effect = chunks
        download.start_download(MODEL)
        try:
            self.assertTrue(entered.wait(timeout=5))
            self.assertEqual(download.start_download(MODEL)["status"], "downloading")
            download.cancel_download(MODEL)
            self.assertEqual(download.start_download(MODEL)["status"], "cancelling")
        finally:
            release.set()
        self.assertEqual(self.wait_for_terminal(), "cancelled")
        self.assertEqual(list(config.MODEL_DIR.rglob("*.part")), [])
        self.assertEqual(get.call_count, 1)
        download.cancel_download(MODEL)  # A repeated cancel must not poison the retry.
        self.assertEqual(download.download(MODEL).read_bytes(), b"GGUFok!")
        self.assertEqual(self.wait_for_terminal(), "done")
        self.assertEqual(get.call_count, 2)

    @patch("backend.download.requests.get")
    def test_truncated_download_never_enters_library(self, get):
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "100"}
        result.iter_content.return_value = [b"partial"]
        with self.assertRaisesRegex(RuntimeError, "stopped partway"):
            download.download(MODEL)
        self.assertEqual(self.wait_for_terminal(), "error")
        self.assertFalse(download.is_downloaded(MODEL))
