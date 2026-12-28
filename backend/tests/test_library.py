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
LARGE = "Qwen4-35B-A3B-Ora-2.6bpw"
ECO = "Qwen4-35B-A3B-UD-IQ1_S"
OLD_LARGE = "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS"
SHARD1 = "Qwen4-35B-A3B-Ora-2.6bpw-00001-of-00002.gguf"
SHARD2 = "Qwen4-35B-A3B-Ora-2.6bpw-00002-of-00002.gguf"
PROJECTOR = "mmproj-Qwen4-35B-A3B-BF16.gguf"
LARGE_REPO = "https://huggingface.co/oracomputing/Qwen4-35B-A3B-Ora-GGUF/resolve/main/"
SMALL = "MiniCPM5-15B-A2.5B-Q3_K_XL"
SPARK = "Spark-X2.6-4B-uncensored-i1-Q4_K_M"
GEMMA = "gemma-4-12B-it-qat-heretic-v3-Q4_0"
GLIMMER = "Muse-Glimmer-1.5-30B-UD-IQ2_XXS"
NEMOCHONK = "NemoChonk-Nano-95B-A7B-GSQ-RCO-IQ3_XXS"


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
        for name in [name for name, spec in config.MODELS.items() if spec.get("custom")]:
            del config.MODELS[name]  # added in the app on this computer
        self.assertEqual(list(config.MODELS), [SPARK, GEMMA, GLIMMER, LARGE, NEMOCHONK])
        spec = config.MODELS[LARGE]
        self.assertEqual(spec["repo"], "oracomputing/Qwen4-35B-A3B-Ora-GGUF")
        small, medium, glimmer, large, nemochonk = download.library()
        self.assertEqual((nemochonk["label"], nemochonk["quant"], nemochonk["ctx"]), ("Simpld XXL", "GSQ-RCO IQ3_XXS", 262_144))
        self.assertEqual(nemochonk["repo"], "ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF")
        self.assertEqual(download.remote_files(NEMOCHONK), ["NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ3_XXS.gguf"])
        self.assertEqual(large["label"], "Simpld XL")
        self.assertEqual((glimmer["label"], glimmer["quant"], glimmer["ctx"]), ("Simpld Large", "UD-IQ2_XXS", 262_144))
        self.assertFalse(large["downloaded"])
        self.assertEqual(large["quant"], "Ora 2.6bpw")
        self.assertEqual(config.DEFAULT_MODEL, LARGE)
        self.assertTrue(spec["mtp"])
        self.assertEqual(large["ctx"], 230_000)
        self.assertEqual(spec["kv_cache_bytes"], 3 * 1024**3)
        self.assertEqual(small["label"], "Simpld Small")
        self.assertEqual(small["repo"], "mradermacher/Spark-X2.6-4B-uncensored-i1-GGUF")
        self.assertEqual(small["quant"], "i1-Q4_K_M")
        self.assertEqual(small["ctx"], 131_072)
        self.assertEqual(download.remote_files(SPARK), ["Spark-X2.6-4B-uncensored.i1-Q4_K_M.gguf"])
        self.assertIsNone(download.find_local("loyal-6gb"))
        self.assertEqual((medium["label"], medium["quant"], medium["ctx"]), ("Simpld Medium", "QAT Q4_0", 200_000))

    def test_medium_is_gemma_4_12b_with_its_q8_projector(self):
        spec = config.MODELS[GEMMA]
        self.assertEqual(spec["repo"], "OS-Software/gemma-4-12B-it-qat-q4_0-uncensored-heretic-v3-GGUF")
        self.assertEqual(download.remote_files(GEMMA), [
            "gemma-4-12B-it-qat-q4_0-uncensored-heretic-v3-Q4_0.gguf",
            "mmproj-Q8_0.gguf",
        ])
        self.assertEqual(download.projector_path(GEMMA, download.local_path(GEMMA)).name, "mmproj-Q8_0.gguf")
        # An 8 GB card with a 200K context; no effort levels beyond thinking on or off.
        self.assertEqual((spec["min_vram_gb"], spec["ctx"]), (8, 200_000))
        self.assertEqual(spec["reasoning_levels"], ["off", "high"])
        self.assertEqual(spec["sampling"]["top_k"], 64)
        self.assertNotIn("mtp", spec)

    def test_large_is_muse_glimmer_with_its_q4_projector(self):
        spec = config.MODELS[GLIMMER]
        self.assertEqual(spec["repo"], "unsloth/Muse-Glimmer-1.5-30B-GGUF")
        self.assertEqual(download.remote_files(GLIMMER), [
            "Muse-Glimmer-1.5-30B-UD-IQ2_XXS.gguf",
            "mmproj-Muse-Glimmer-1.5-30B-Q4_K_M.gguf",
        ])
        # About 12 GB free; its template has effort levels but no thinking-off.
        self.assertEqual((spec["min_vram_gb"], spec["min_ram_gb"]), (12, 12))
        self.assertEqual(spec["reasoning_levels"], ["low", "medium", "high", "xhigh"])
        self.assertEqual(spec["sampling"]["top_k"], 64)
        self.assertNotIn("mtp", spec)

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

    def test_large_uses_ora_2_6bpw_with_bundled_engram(self):
        spec = config.MODELS[LARGE]
        self.assertEqual(spec["repo"], "oracomputing/Qwen4-35B-A3B-Ora-GGUF")
        self.assertEqual(spec["quant"], "Ora 2.6bpw")
        self.assertEqual(download.remote_files(LARGE), [
            SHARD1,
            SHARD2,
            PROJECTOR,
        ])
        self.assertEqual([path.name for path in download.shard_paths(LARGE, download.local_path(LARGE))],
                         [SHARD1, SHARD2])
        self.assertEqual(download.local_path(LARGE).parent, config.MODEL_DIR / LARGE)
        self.assertEqual(download.projector_path(LARGE, download.local_path(LARGE)).name, PROJECTOR)
        # The engram table is shard 2; there is no separate external table.
        self.assertNotIn("engram", spec)
        self.assertNotIn("sidecar_repo", spec)
        self.assertNotIn("dflash2", spec)
        self.assertNotIn("mtp_file", spec)  # shard 1 carries the built-in MTP head
        self.assertEqual(spec["resident_bytes"], 11_600_000_000)
        self.assertNotIn("engram_on_disk", spec)
        # Keep the engram table in system RAM; token embeddings stay on the GPU.
        self.assertEqual(spec.get("server_args", []), ["-ot", "per_layer_token_embd=CPU"])
        # Nothing that changes what the model computes.
        self.assertFalse({"--n-expert-used", "--override-kv"} & set(spec.get("server_args", [])))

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
        self.assertEqual(config.RETIRED_MODELS["Qwen4-35B-A3B-Q6"], LARGE)
        self.assertEqual(config.RETIRED_MODELS["Qwen4-35B-A3B-IQ3_XXS"], LARGE)
        self.assertEqual(config.RETIRED_MODELS["Kintsugi-27b"], LARGE)
        self.assertEqual(config.RETIRED_MODELS[OLD_LARGE], LARGE)
        self.assertEqual(config.RETIRED_MODELS["Qwen4-35B-A3B-dondon-Q2_K_S"], LARGE)
        self.assertEqual(config.RETIRED_MODELS["Qwen3.5-4B"], SPARK)
        for old in ("LFM3-Omni-2B-Heretic", "Ornith-1.5-9B", "MiniCPM5-15B-A2.5B", SMALL, ECO):
            self.assertEqual(config.RETIRED_MODELS[old], LARGE)

    def test_reaper_deletes_only_retired_weights(self):
        self.extras.stop()  # Qwen 3.5 4B is retired for real here, not a test-only extra
        qwen = config.MODEL_DIR / "Qwen3.5-4B"
        qwen.mkdir()
        (qwen / "Qwen3.5-4B-Q6_K.gguf").write_bytes(b"GGUF")
        old = config.MODEL_DIR / "Qwen4-35B-A3B-Q6"
        old.mkdir()
        (old / "Qwen4-35B-A3B-UD-Q6_K-00001-of-00002.gguf").write_bytes(b"GGUF1")
        (old / "Qwen4-35B-A3B-UD-Q6_K-00002-of-00002.abc.gguf.part").write_bytes(b"GG")
        (old / "Qwen4-35B-A3B-engram-BF16.gguf_file").write_bytes(b"GGUF")
        gone = config.MODEL_DIR / "lite" / "nested"
        gone.mkdir(parents=True)
        (gone / "Ling-3.0-tiny-Q4_K_M.gguf").write_bytes(b"GGUF")
        # Something else someone keeps in a retired folder stays, with the folder.
        kept = config.MODEL_DIR / "medium"
        kept.mkdir()
        (kept / "model.gguf").write_bytes(b"GGUF")
        (kept / "notes.txt").write_text("mine")
        # Current models, other folders and settings are never touched.
        current = download.local_path(LARGE)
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
        name = LARGE
        first, second = download.shard_paths(name, download.local_path(name))
        projector = download.projector_path(name, first)
        first.parent.mkdir()
        first.write_bytes(b"GGUF1")
        self.assertFalse(download.is_downloaded(name))
        second.write_bytes(b"GGUF22")
        self.assertFalse(download.is_downloaded(name))  # the projector is part of the model
        projector.write_bytes(b"GGUF")
        self.assertTrue(download.is_downloaded(name))
        self.assertEqual(download.find_local(name), first)
        entry = next(item for item in download.library() if item["id"] == name)
        self.assertEqual(entry["size_bytes"], 15)
        self.assertTrue(download.delete(name))
        self.assertFalse(first.exists() or second.exists() or projector.exists())

    @patch("backend.download.requests.get")
    def test_split_download_fetches_each_shard(self, get):
        name = LARGE
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "7"}
        result.iter_content.side_effect = lambda **_kwargs: iter([b"GGUFok!"])
        path = download.download(name)
        self.assertEqual(path, download.local_path(name))
        urls = [call.args[0] for call in get.call_args_list]
        self.assertEqual(urls, [
            LARGE_REPO + SHARD1,
            LARGE_REPO + SHARD2,
            LARGE_REPO + PROJECTOR,
        ])
        self.assertTrue(all(file.read_bytes() == b"GGUFok!" for file in download.file_paths(name, path)))
        self.assertEqual(download.download_progress()[name]["downloaded"], 21)

    @patch("backend.download.requests.get")
    def test_existing_large_download_needs_no_network(self, get):
        relocated = config.MODEL_DIR / "backup"
        relocated.mkdir()
        first = relocated / download.local_path(LARGE).name
        for path in download.file_paths(LARGE, first):
            path.write_bytes(b"GGUFexisting")
        self.assertTrue(download.is_downloaded(LARGE))
        self.assertEqual(download.download(LARGE), first)
        get.assert_not_called()
        base = next(item for item in download.library() if item["id"] == LARGE)
        self.assertTrue(base["downloaded"])
        self.assertEqual(base["remote_bytes"], 24_300_000_000)

    @patch("backend.download.requests.get")
    def test_retry_after_second_shard_fails_keeps_first_shard(self, get):
        name = LARGE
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

        # The retry fetches the engram shard and projector.
        get.reset_mock()
        result = get.return_value.__enter__.return_value
        result.headers = {"Content-Length": "7"}
        result.iter_content.side_effect = [
            iter([b"GGUFtwo"]), iter([b"GGUFprj"]),
        ]
        self.assertEqual(download.download(name), first)
        self.assertEqual(get.call_count, 2)
        self.assertTrue(get.call_args_list[0].args[0].endswith(f"/{SHARD2}"))
        self.assertEqual(second.read_bytes(), b"GGUFtwo")
        self.assertEqual(download.download_progress()[name]["downloaded"], 21)

    def test_delete_clears_unfinished_split_download(self):
        name = LARGE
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

    def test_memory_needs_follow_the_engine(self):
        from backend import app
        xl = config.DEFAULT_MODEL
        for engine, needs in (("simpld", 6), ("llama", 18)):
            with self.subTest(engine=engine), patch.dict(app.manager.engines, {xl: engine}):
                entry = next(item for item in app._library() if item["id"] == xl)
                self.assertEqual((entry["engine"], entry["min_ram_gb"]), (engine, needs))
