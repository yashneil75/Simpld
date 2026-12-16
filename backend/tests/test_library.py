"""Coverage for the model catalogue and download transitions."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import config
from backend import download
from backend.tests.extra_models import EXTRA_MODELS

MODEL = "Kintsugi-27b"
QWEN4 = "Qwen4-35B-A3B-IQ3_XXS"
ECO = "Qwen4-35B-A3B-UD-IQ1_S"
SMALL = "MiniCPM5-15B-A2.5B-Q3_K_XL"
DRAFT = "dflash2-Qwen4-35B-A3B-Q8_0.gguf"
DRAFT_URL = f"https://huggingface.co/foobarbif/Qwen4-35B-A3B-DFlash2-GGUF/resolve/main/{DRAFT}"


class LibraryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(download._progress.clear)
        patcher = patch.object(config, "MODEL_DIR", Path(directory.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        # Models Simpld no longer ships (Qwen 3.5 4B, Bonsai 27B) keep the generic
        # download cases covered; the catalogue test stops this to see the real one.
        self.extras = patch.dict(config.MODELS, EXTRA_MODELS)
        self.extras.start()
        self.addCleanup(self.extras.stop)

    def test_catalogue_displays_exact_requested_artifact(self):
        self.extras.stop()
        self.assertEqual(list(config.MODELS), [QWEN4, ECO])
        spec = config.MODELS[QWEN4]
        self.assertEqual(spec["repo"], "ukisai/Swift-Qwen4-35B-A3B-GSQ-RCO-GGUF")
        entry, eco = download.library()
        self.assertEqual(entry["label"], "Simpld Large")
        self.assertFalse(entry["downloaded"])
        self.assertEqual(entry["quant"], "GSQ-RCO IQ3_XXS")
        self.assertEqual(eco["label"], "Simpld Large Eco")
        self.assertEqual(eco["repo"], "unsloth/Qwen4-35B-A3B-GGUF")
        self.assertEqual(eco["quant"], "UD-IQ1_S")
        self.assertEqual(config.DEFAULT_MODEL, ECO)
        self.assertEqual(download.draft_path(QWEN4), download.draft_path(ECO))

    @patch("backend.download.requests.get")
    def test_projector_can_come_from_another_repo(self, get):
        self.assertEqual(download.remote_files("Qwen3.5-4B"), [
            "Huihui-Qwen3.5-4B-abliterated.i1-Q4_K_M.gguf",
            "Huihui-Qwen3.5-4B-abliterated.mmproj-Q8_0.gguf",
        ])
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "4"}
        result.iter_content.side_effect = lambda **_kwargs: iter([b"GGUF"])
        download.download("Qwen3.5-4B")
        self.assertEqual([call.args[0] for call in get.call_args_list], [
            "https://huggingface.co/mradermacher/Huihui-Qwen3.5-4B-abliterated-i1-GGUF/resolve/main/Huihui-Qwen3.5-4B-abliterated.i1-Q4_K_M.gguf",
            "https://huggingface.co/mradermacher/Huihui-Qwen3.5-4B-abliterated-GGUF/resolve/main/Huihui-Qwen3.5-4B-abliterated.mmproj-Q8_0.gguf",
        ])

    def test_qwen4_is_the_gsq_rco_iq3_xxs(self):
        spec = config.MODELS[QWEN4]
        self.assertEqual(spec["repo"], "ukisai/Swift-Qwen4-35B-A3B-GSQ-RCO-GGUF")
        self.assertEqual(spec["quant"], "GSQ-RCO IQ3_XXS")
        # The second shard is the repo's shared n-gram table, saved under the
        # build's shard name so llama-server finds it next to the first.
        self.assertEqual(download.remote_files(QWEN4), [
            "Swift-Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf",
            "ngram/Qwen4-35B-A3B-ngram-Q8_0.gguf",
            "mmproj-Qwen4-35B-A3B-BF16.gguf",
            DRAFT,
        ])
        self.assertEqual([path.name for path in download.shard_paths(QWEN4, download.local_path(QWEN4))], [
            "Swift-Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf",
            "Swift-Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00002-of-00002.gguf",
        ])
        self.assertEqual(download.local_path(QWEN4).parent, config.MODEL_DIR / QWEN4)
        self.assertEqual(download.projector_path(QWEN4, download.local_path(QWEN4)).name,
                         "mmproj-Qwen4-35B-A3B-BF16.gguf")
        # The table stays on the SSD: mapped, read lazily, never placed on the GPU.
        self.assertTrue(spec["engram_on_disk"])
        self.assertEqual(spec["server_args"][:4], ["--load-mode", "mmap", "--lazy-mode", "on"])
        # Nothing that changes what the model computes.
        self.assertFalse({"--n-expert-used", "--override-kv"} & set(spec["server_args"]))

    def test_a_projector_is_saved_beside_the_weights(self):
        for name, spec in config.MODELS.items():
            if not spec.get("mmproj"):
                continue
            with self.subTest(name=name):
                projector = download.projector_path(name, download.local_path(name))
                self.assertTrue("mmproj" in projector.name)
                self.assertEqual(projector.parent, download.local_path(name).parent)

    @patch("backend.download.requests.get")
    def test_weights_from_before_vision_fetch_only_the_projector(self, get):
        first = download.local_path(MODEL)
        first.parent.mkdir()
        first.write_bytes(b"GGUFweights")
        self.assertFalse(download.is_downloaded(MODEL))
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "7"}
        result.iter_content.side_effect = lambda **_kwargs: iter([b"GGUFprj"])
        self.assertEqual(download.download(MODEL), first)
        self.assertEqual(get.call_count, 1)
        self.assertTrue(get.call_args.args[0].endswith("/Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf"))
        self.assertEqual(first.read_bytes(), b"GGUFweights")

    def test_retired_models_move_to_a_current_one(self):
        self.extras.stop()
        for old, new in config.RETIRED_MODELS.items():
            with self.subTest(old=old):
                self.assertNotIn(old, config.MODELS)
                self.assertTrue(new is None or new in config.MODELS)
        self.assertEqual(config.RETIRED_MODELS["Qwen4-35B-A3B-Q6"], QWEN4)
        self.assertEqual(config.RETIRED_MODELS["Kintsugi-27b"], QWEN4)
        for old in ("Qwen3.5-4B", "LFM3-Omni-2B-Heretic", "Ornith-1.5-9B", "MiniCPM5-15B-A2.5B", SMALL):
            self.assertEqual(config.RETIRED_MODELS[old], ECO)

    def test_reaper_deletes_only_retired_weights(self):
        self.extras.stop()  # Qwen 3.5 4B is retired for real here, not a test-only extra
        qwen = config.MODEL_DIR / "Qwen3.5-4B"
        qwen.mkdir()
        (qwen / "Qwen3.5-4B-Q6_K.gguf").write_bytes(b"GGUF")
        old = config.MODEL_DIR / "Qwen4-35B-A3B-Q6"
        old.mkdir()
        (old / "Qwen4-35B-A3B-UD-Q6_K-00001-of-00002.gguf").write_bytes(b"GGUF1")
        (old / "Qwen4-35B-A3B-UD-Q6_K-00002-of-00002.abc.gguf.part").write_bytes(b"GG")
        gone = config.MODEL_DIR / "lite" / "nested"
        gone.mkdir(parents=True)
        (gone / "Ling-3.0-tiny-Q4_K_M.gguf").write_bytes(b"GGUF")
        # Something else someone keeps in a retired folder stays, with the folder.
        kept = config.MODEL_DIR / "medium"
        kept.mkdir()
        (kept / "model.gguf").write_bytes(b"GGUF")
        (kept / "notes.txt").write_text("mine")
        # Current models, other folders and settings are never touched.
        current = download.local_path(QWEN4)
        current.parent.mkdir()
        current.write_bytes(b"GGUF")
        (config.MODEL_DIR / "workspace").mkdir()
        (config.MODEL_DIR / "workspace" / "a.gguf").write_bytes(b"GGUF")

        self.assertEqual(sorted(download.reap_retired()), ["Qwen3.5-4B", "Qwen4-35B-A3B-Q6", "lite", "medium"])
        self.assertFalse(qwen.exists())
        self.assertFalse(old.exists())
        self.assertFalse((config.MODEL_DIR / "lite").exists())
        self.assertEqual([path.name for path in kept.iterdir()], ["notes.txt"])
        self.assertTrue(current.is_file())
        self.assertTrue((config.MODEL_DIR / "workspace" / "a.gguf").is_file())
        self.assertEqual(download.reap_retired(), [])  # nothing left to do

    def test_split_model_needs_every_shard(self):
        name = QWEN4
        first, second = download.shard_paths(name, download.local_path(name))
        projector = download.projector_path(name, first)
        first.parent.mkdir()
        first.write_bytes(b"GGUF1")
        self.assertFalse(download.is_downloaded(name))
        second.write_bytes(b"GGUF22")
        self.assertFalse(download.is_downloaded(name))  # the projector is part of the model
        projector.write_bytes(b"GGUF")
        self.assertFalse(download.is_downloaded(name))
        draft = download.draft_path(name)
        draft.parent.mkdir(parents=True)
        draft.write_bytes(b"GGUFdraft")
        self.assertEqual(download.find_local(name), first)
        entry = next(item for item in download.library() if item["id"] == name)
        self.assertEqual(entry["size_bytes"], 24)
        self.assertTrue(download.delete(name))
        self.assertFalse(first.exists() or second.exists() or projector.exists())
        self.assertTrue(draft.is_file())

    @patch("backend.download.requests.get")
    def test_split_download_fetches_each_shard(self, get):
        name = QWEN4
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "7"}
        result.iter_content.side_effect = lambda **_kwargs: iter([b"GGUFok!"])
        path = download.download(name)
        self.assertEqual(path, download.local_path(name))
        urls = [call.args[0] for call in get.call_args_list]
        swift = "https://huggingface.co/ukisai/Swift-Qwen4-35B-A3B-GSQ-RCO-GGUF/resolve/main/"
        repo = "https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/resolve/main/"
        self.assertEqual(urls, [swift + "Swift-Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf",
                                repo + "ngram/Qwen4-35B-A3B-ngram-Q8_0.gguf",
                                repo + "mmproj-Qwen4-35B-A3B-BF16.gguf", DRAFT_URL])
        self.assertTrue(all(file.read_bytes() == b"GGUFok!" for file in download.file_paths(name, path)))
        self.assertEqual(download.download_progress()[name]["downloaded"], 28)

    @patch("backend.download.requests.get")
    def test_existing_large_models_only_fetch_one_shared_draft(self, get):
        relocated = config.MODEL_DIR / "backup"
        relocated.mkdir()
        for name in (QWEN4, ECO):
            first = relocated / download.local_path(name).name
            for path in download.file_paths(name, first):
                path.write_bytes(b"GGUFexisting")
            self.assertFalse(download.is_downloaded(name))
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "7"}
        result.iter_content.side_effect = lambda **_kwargs: iter([b"GGUFnew"])
        download.start_download(QWEN4)
        download.start_download(ECO)
        for name in (QWEN4, ECO):
            self.assertEqual(download.download(name).parent, relocated)
        self.assertEqual([call.args[0] for call in get.call_args_list], [DRAFT_URL])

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

        # The retry fetches the remaining shard, projector and draft.
        get.reset_mock()
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "7"}
        result.iter_content.side_effect = [iter([b"GGUFtwo"]), iter([b"GGUFprj"]), iter([b"GGUFnew"])]
        self.assertEqual(download.download(name), first)
        self.assertEqual(get.call_count, 3)
        self.assertTrue(get.call_args_list[0].args[0].endswith("/ngram/Qwen4-35B-A3B-ngram-Q8_0.gguf"))
        self.assertEqual(second.read_bytes(), b"GGUFtwo")
        self.assertEqual(download.download_progress()[name]["downloaded"], 28)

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
        download.projector_path(MODEL, path).write_bytes(b"prj")
        self.assertEqual(download.find_local(MODEL), path)
        entry = next(item for item in download.library() if item["id"] == MODEL)
        self.assertEqual(entry["size_bytes"], 10)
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
        self.assertEqual(get.call_count, 3)  # the cancelled try, then weights and projector

    @patch("backend.download.requests.get")
    def test_truncated_download_never_enters_library(self, get):
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "100"}
        result.iter_content.return_value = [b"partial"]
        with self.assertRaisesRegex(RuntimeError, "stopped partway"):
            download.download(MODEL)
        self.assertEqual(self.wait_for_terminal(), "error")
        self.assertFalse(download.is_downloaded(MODEL))
