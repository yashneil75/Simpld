"""Models people add: reading GGUF headers, Hugging Face links, local files, and choosing an engine."""

import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import requests

from backend import config, custom_models, download, gguf
from backend.model import ModelManager, Phase

XXL = "NemoChonk-Nano-95B-A7B-GSQ-RCO-IQ3_XXS"
SMALL = "Spark-X2.6-4B-uncensored-i1-Q4_K_M"


def text(value):
    data = value.encode()
    return struct.pack("<Q", len(data)) + data


def header(**values):
    """A GGUF header with these keys ("__" stands for "."), then a vocabulary too long to keep."""
    body = b""
    for key, value in values.items():
        body += text(key.replace("__", "."))
        body += struct.pack("<I", 8) + text(value) if isinstance(value, str) else struct.pack("<II", 4, value)
    body += text("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 2000) + text("ab") * 2000
    return b"GGUF" + struct.pack("<IQQ", 3, 0, len(values) + 1) + body


LLAMA = dict(general__architecture="llama", general__file_type=15, llama__context_length=131_072, llama__block_count=32,
             llama__embedding_length=4096, llama__attention__head_count=32, llama__attention__head_count_kv=8,
             tokenizer__chat_template="{% if enable_thinking %}")


class Response:
    ok, status_code = True, 200

    def __init__(self, data=None, raw=b"", links=None):
        self.data, self.raw, self.links = data, io.BytesIO(raw), links or {}

    def json(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.addCleanup(download._progress.clear)
        for patcher in (patch.object(config, "MODEL_DIR", self.folder / "simpld"),
                        patch.dict(config.MODELS, {name: spec for name, spec in config.MODELS.items() if not spec.get("custom")}, clear=True),
                        patch("backend.runtime.streaming_architectures", return_value=frozenset({"qwen3moe"}))):
            patcher.start()
            self.addCleanup(patcher.stop)
        config.MODEL_DIR.mkdir()

    def file(self, name="My-Llama-Q4_K_M.gguf", data=None):
        path = self.folder / name
        path.write_bytes(header(**LLAMA) if data is None else data)
        return path


class GgufTest(unittest.TestCase):
    def test_reads_the_header_and_skips_the_vocabulary(self):
        found = gguf.read_metadata(io.BytesIO(header(**LLAMA)))
        self.assertEqual((found["general.architecture"], found["llama.block_count"]), ("llama", 32))
        self.assertIsNone(found["tokenizer.ggml.tokens"])
        self.assertEqual(gguf.file_type(found), "Q4_K_M")

    def test_damaged_files_are_refused(self):
        good = header(**LLAMA)
        huge = b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + struct.pack("<Q", 2**60)
        for data in (b"", b"PK\x03\x04", good[:40], b"GGUF" + struct.pack("<IQQ", 3, 0, 2**40), huge,
                     b"GGUF" + struct.pack("<I", 99) + bytes(16)):
            with self.subTest(data=data[:12]), self.assertRaises(ValueError):
                gguf.read_metadata(io.BytesIO(data))


class LocalTest(Case):
    def test_a_local_file_joins_the_catalogue_and_is_never_deleted(self):
        path = self.file()
        name = custom_models.add_local(f'"{path}"', "My Llama")
        spec = config.MODELS[name]
        self.assertEqual((spec["label"], spec["quant"], spec["reasoning_levels"]), ("My Llama", "Q4_K_M", ["off", "high"]))
        self.assertEqual(download.find_local(name), path)
        # 36 KB a token: 32K is the most that stays within the automatic 2 GB.
        self.assertEqual(spec["ctx"], 32_768)
        # Kept for the next start.
        del config.MODELS[name]
        custom_models.load()
        self.assertEqual(config.MODELS[name]["label"], "My Llama")
        self.assertFalse(download.delete(name))
        custom_models.forget(name)
        self.assertTrue(path.is_file())
        self.assertNotIn(name, config.MODELS)
        self.assertEqual(json.loads((config.MODEL_DIR / "custom-models.json").read_text())["models"], {})

    def test_a_moved_file_says_so_instead_of_downloading(self):
        path = self.file()
        name = custom_models.add_local(str(path))
        path.unlink()
        with patch("backend.download.requests.get") as get:
            progress = download.start_download(name)
        self.assertEqual(progress["status"], "error")
        self.assertIn("moved", progress["error"])
        get.assert_not_called()

    def test_what_cannot_be_added(self):
        path = self.file()
        custom_models.add_local(str(path), "Mine")
        for call, message in (
            (lambda: custom_models.add_local(str(path)), "already added"),
            (lambda: custom_models.add_local(str(self.file("other.gguf")), "mine"), "already have"),
            (lambda: custom_models.add_local("model.gguf"), "full path"),
            (lambda: custom_models.add_local(str(self.folder / "gone.gguf")), "no file"),
            (lambda: custom_models.add_local(str(self.file("a.txt"))), "end in .gguf"),
            (lambda: custom_models.add_local(str(self.file("bad.gguf", b"hello there"))), "isn't a GGUF"),
            (lambda: custom_models.add_local(str(self.file("e.gguf", header(general__architecture="bert")))), "chat model"),
            (lambda: custom_models.add_local(str(self.file("x-00001-of-00002.gguf"))), "missing"),
            (lambda: custom_models.forget(XXL), "Only models you added"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                call()

    def test_a_split_model_starts_from_its_first_part(self):
        first, second = self.file("big-00001-of-00002.gguf"), self.file("big-00002-of-00002.gguf")
        name = custom_models.add_local(str(second))
        self.assertEqual(download.shard_paths(name, download.find_local(name)), [first.resolve(), second.resolve()])

    def test_a_damaged_list_does_not_stop_the_app(self):
        (config.MODEL_DIR / "custom-models.json").write_text("{oops")
        custom_models.load()


class RemoteTest(Case):
    def test_links_people_paste(self):
        parse = custom_models.parse_source
        self.assertEqual(parse("unsloth/X-GGUF"), ("unsloth/X-GGUF", None))
        self.assertEqual(parse("unsloth/X-GGUF:Q4_K_M"), ("unsloth/X-GGUF", None))
        self.assertEqual(parse(" https://huggingface.co/a/b/blob/main/sub/m.gguf?download=true"), ("a/b", "sub/m.gguf"))
        self.assertEqual(parse("hf.co/a/b"), ("a/b", None))
        for bad in ("https://evil.example/a/b", "https://huggingface.co.evil.example/a/b", "file:///a/b", "a", "../../x",
                    "https://huggingface.co/a/b/resolve/main/x.bin", "a/b?x"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(bad)

    def listing(self, *files):
        return Response([{"type": "file", "path": path, "size": 10, "lfs": {"size": size}} for path, size in files])

    def test_versions_are_listed_once_with_their_whole_size(self):
        files = self.listing(("m-Q8_0.gguf", 900), ("m-Q4_K_M.gguf", 500), ("mmproj-F16.gguf", 90), ("README.md", 1),
                             ("BF16/m-BF16-00001-of-00002.gguf", 1000), ("BF16/m-BF16-00002-of-00002.gguf", 800),
                             ("half-00001-of-00002.gguf", 5), ("dflash/dflash-m-Q4_K_M.gguf", 7), ("mtp-m-Q8_0.gguf", 8),
                             ("imatrix.gguf", 3))
        with patch("backend.custom_models.requests.get", return_value=files):
            found = custom_models.choices("a/b")
        self.assertEqual([(item["quant"], item["size_bytes"]) for item in found["files"]],
                         [("Q4_K_M", 500), ("Q8_0", 900), ("BF16", 1800)])
        self.assertTrue(found["vision"])

    def test_a_dropped_connection_is_tried_again(self):
        dropped = requests.ConnectionError("reset")
        with patch("backend.custom_models.time.sleep"), \
                patch("backend.custom_models.requests.get", side_effect=[dropped, dropped, self.listing(("m-Q8_0.gguf", 9))]):
            self.assertEqual(len(custom_models.choices("a/b")["files"]), 1)
        with patch("backend.custom_models.time.sleep"), \
                patch("backend.custom_models.requests.get", side_effect=dropped) as get, \
                self.assertRaisesRegex(ValueError, "Couldn't reach"):
            custom_models.choices("a/b")
        self.assertEqual(get.call_count, 4)

    def test_adding_reads_only_the_header_and_keeps_the_projector(self):
        answers = [self.listing(("m-Q4_K_M.gguf", 5_000_000_000), ("mmproj-F16.gguf", 900), ("mmproj-Q8_0.gguf", 500)),
                   Response(raw=header(**LLAMA))]
        with patch("backend.custom_models.requests.get", side_effect=answers) as get:
            name = custom_models.add_remote("a/b", "m-Q4_K_M.gguf", None, 16_384)
        self.assertEqual(get.call_args.args[0], "https://huggingface.co/a/b/resolve/main/m-Q4_K_M.gguf")
        spec = config.MODELS[name]
        self.assertEqual((spec["ctx"], spec["mmproj"], spec["files"]), (16_384, "mmproj-Q8_0.gguf", ["m-Q4_K_M.gguf"]))
        self.assertEqual(download.local_path(name), config.MODEL_DIR / name / "m-Q4_K_M.gguf")
        # Removing it takes what was downloaded too.
        for path in download.file_paths(name, download.local_path(name)):
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"GGUF")
        custom_models.forget(name)
        self.assertFalse((config.MODEL_DIR / name).exists())

    def test_effort_levels_come_from_the_template(self):
        levels = custom_models.reasoning_levels
        self.assertEqual(levels(None), [])
        self.assertEqual(levels("{{ reasoning_effort }}"), ["low", "medium", "high"])
        self.assertEqual(levels("enable_thinking reasoning_effort in ['low', \"high\"]"), ["off", "low", "high"])


class EngineTest(Case):
    def test_which_engines_can_run_a_model(self):
        self.assertEqual(custom_models.engines(config.MODELS[SMALL]), ["llama"])
        self.assertEqual(custom_models.engines(config.MODELS[config.DEFAULT_MODEL]), ["simpld", "llama"])
        self.assertEqual(custom_models.engines(config.MODELS[XXL]), ["simpld", "llama"])
        moe = {**LLAMA, "general__architecture": "qwen3moe", "qwen3moe__expert_count": 64}
        name = custom_models.add_local(str(self.file("moe.gguf", header(**moe))))
        self.assertEqual(custom_models.engines(config.MODELS[name]), ["llama", "simpld"])
        self.assertEqual(ModelManager().engine(name), "llama")
        dense = custom_models.add_local(str(self.file()))
        self.assertEqual(custom_models.engines(config.MODELS[dense]), ["llama"])

    def test_the_choice_decides_what_starts(self):
        async def started(engine):
            manager = ModelManager()
            manager.name = XXL
            await manager.set_engine(XXL, engine)
            manager._open_runtime = AsyncMock()
            with patch("backend.model.download.download_for_runtime", new=AsyncMock(return_value=Path("m.gguf"))):
                await manager._load()
            self.assertEqual(manager.phase, Phase.READY)
            return manager._open_runtime.call_args.args[1]

        import asyncio
        self.assertFalse(asyncio.run(started("llama")))
        self.assertTrue(asyncio.run(started("simpld")))
        with self.assertRaisesRegex(ValueError, "can't run"):
            asyncio.run(ModelManager().set_engine(SMALL, "simpld"))


if __name__ == "__main__":
    unittest.main()
