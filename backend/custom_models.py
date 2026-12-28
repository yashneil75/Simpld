"""Models people add themselves: a GGUF from Hugging Face, or one already on this computer.

Each becomes an ordinary config.MODELS entry marked "custom" (and "local" when the file is the
person's own), so the rest of Simpld treats it like a built-in one. The entries are kept in
custom-models.json. A local file is never copied, moved or deleted.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlsplit

import requests

from backend import config, download, gguf, runtime

log = logging.getLogger("simpld.custom_models")

GIB = 1024**3
_lock = threading.Lock()
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
_SHARD = re.compile(r"(.+)-(\d{5})-of-(\d{5})\.gguf", re.I)
_QUANT = re.compile(r"(?:UD-)?(?:I?Q\d(?:_[A-Z0-9]+)*|BF16|F16|F32)", re.I)
# Files that help another model (draft heads, calibration data) and can't chat alone.
_HELPER = re.compile(r"(dflash|mtp|draft|eagle3?|imatrix)[-_.]", re.I)
# Models that turn text into numbers, not into replies.
_NOT_CHAT = {"bert", "nomic-bert", "nomic-bert-moe", "jina-bert-v2", "jina-bert-v3", "modern-bert", "neo-bert",
             "gemma-embedding", "t5encoder", "clip", "wavtokenizer-dec"}
_CONTEXTS = (131_072, 65_536, 32_768, 16_384, 8_192)
MIN_CONTEXT = 2_048
# The automatic context takes at most this much memory.
_KV_BUDGET = 2 * GIB
# Compute buffers and headroom beside the weights and the KV cache.
_OVERHEAD = 1.5 * GIB


def _path() -> Path:
    return Path(config.MODEL_DIR) / "custom-models.json"


def load() -> None:
    """Put the saved models in the catalogue. A damaged file loses the list, never the app."""
    try:
        saved = json.loads(_path().read_text(encoding="utf-8"))
        entries = saved["models"]
    except FileNotFoundError:
        return
    except (OSError, ValueError, KeyError, TypeError):
        log.exception("Could not read the added models.")
        return
    needed = {"label", "repo", "ctx", "size_gb", "min_vram_gb", "min_ram_gb", "arch", "quant", "description"}
    for name, spec in entries.items() if isinstance(entries, dict) else []:
        if name not in config.MODELS and isinstance(spec, dict) and needed <= spec.keys() and (
                spec.get("files") or spec.get("file")):
            config.MODELS[name] = {**spec, "custom": True}


def _save() -> None:
    entries = {name: spec for name, spec in list(config.MODELS.items()) if spec.get("custom")}
    temporary = _path().with_suffix(".tmp")
    temporary.write_text(json.dumps({"models": entries}, indent=2), encoding="utf-8")
    os.replace(temporary, _path())


# --- finding the file --------------------------------------------------------

def parse_source(text: str) -> tuple[str, str | None]:
    """(repo, file or None) from a Hugging Face link or owner/name."""
    text = text.strip()
    if "://" in text or text.lower().startswith(("huggingface.co/", "hf.co/", "www.huggingface.co/")):
        url = urlsplit(text if "://" in text else "https://" + text)
        if url.scheme not in ("http", "https") or (url.hostname or "").lower() not in (
                "huggingface.co", "www.huggingface.co", "hf.co"):
            raise ValueError("Paste a link from huggingface.co, or choose a .gguf file.")
        parts = [unquote(part) for part in url.path.split("/") if part]
        repo, rest = "/".join(parts[:2]), parts[2:]
        file = "/".join(rest[2:]) if len(rest) > 2 and rest[0] in ("blob", "resolve") else None
    else:
        repo, _, _tag = text.partition(":")
        file = None
    if not _REPO.fullmatch(repo):
        raise ValueError("That doesn't look like a Hugging Face model. It should be like owner/model-GGUF.")
    if file is not None and (not file.lower().endswith(".gguf") or ".." in PurePosixPath(file).parts):
        raise ValueError("That link is to a file Simpld can't use. It needs a .gguf file.")
    return repo, file


def _get(url: str, **options) -> requests.Response:
    for wait in (0.5, 1, 2, None):  # some networks drop a connection now and then
        try:
            response = requests.get(url, timeout=30, **options)
            break
        except requests.RequestException as error:
            if wait is None or isinstance(error, requests.Timeout):
                raise ValueError("Couldn't reach Hugging Face. Check your internet and try again.") from None
            time.sleep(wait)
    if response.status_code in (401, 403):
        raise ValueError("That model is private, needs you to accept its terms, or doesn't exist.")
    if response.status_code == 404:
        raise ValueError("Hugging Face has no model at that address.")
    if not response.ok:
        raise ValueError(f"Hugging Face didn't answer properly ({response.status_code}). Try again in a moment.")
    return response


def _listing(repo: str) -> dict[str, int]:
    """Every .gguf file in the repo, with its size."""
    files: dict[str, int] = {}
    url = f"https://huggingface.co/api/models/{quote(repo)}/tree/main?recursive=true"
    for _page in range(10):
        response = _get(url)
        try:
            for entry in response.json():
                if entry.get("type") == "file" and str(entry.get("path", "")).lower().endswith(".gguf"):
                    files[entry["path"]] = int((entry.get("lfs") or {}).get("size") or entry.get("size") or 0)
        except (ValueError, AttributeError, TypeError):
            raise ValueError("Hugging Face didn't answer properly. Try again in a moment.") from None
        url = response.links.get("next", {}).get("url")
        if not url or urlsplit(url).hostname != "huggingface.co":
            break
    return files


def _is_projector(path: str) -> bool:
    return "mmproj" in PurePosixPath(path).name.lower()


def _shards_of(path: str, names) -> list[str]:
    """Every part of a split model, first part first. ValueError when some are missing."""
    match = _SHARD.fullmatch(path)
    if not match:
        return [path]
    stem, _part, total = match.groups()
    if not 1 <= int(total) <= 500:
        raise ValueError("That model is split in a way Simpld can't read.")
    parts = [f"{stem}-{index:05d}-of-{total}.gguf" for index in range(1, int(total) + 1)]
    if any(part not in names for part in parts):
        raise ValueError(f"Some of this model's {int(total)} files are missing.")
    return parts


def _quant(name: str) -> str:
    found = _QUANT.findall(PurePosixPath(name).name)
    return found[-1] if found else ""


def choices(source: str) -> dict:
    """The versions of a Hugging Face model a person can pick from, smallest first."""
    repo, asked = parse_source(source)
    files = _listing(repo)
    found = []
    for path in files:
        match = _SHARD.fullmatch(path)
        if _is_projector(path) or _HELPER.match(PurePosixPath(path).name) or match and int(match.group(2)) != 1:
            continue
        try:
            parts = _shards_of(path, files)
        except ValueError:
            continue
        found.append({"file": path, "quant": _quant(path), "size_bytes": sum(files[part] for part in parts)})
    if not found:
        raise ValueError("That page has no GGUF files. Look for a version of the model with “GGUF” in its name.")
    found.sort(key=lambda item: item["size_bytes"])
    if asked is not None and not any(item["file"] == asked for item in found):
        asked = next((path for path in _shards_of(asked, files) if any(item["file"] == path for item in found)), None)
    return {"repo": repo, "files": found, "asked": asked, "vision": any(map(_is_projector, files))}


# --- describing it -----------------------------------------------------------

def _first(value):
    return next((item for item in value if item), 0) if isinstance(value, list) else value


def _kv_bytes_per_token(metadata: dict, arch: str) -> float:
    """An upper estimate: every layer full attention, in the Q4_0 cache llama-server gets."""
    get = lambda key: metadata.get(f"{arch}.{key}")
    layers, width = get("block_count") or 32, get("embedding_length") or 4096
    heads = _first(get("attention.head_count")) or 32
    kv_heads = _first(get("attention.head_count_kv")) or heads
    key = get("attention.key_length") or width / heads
    value = get("attention.value_length") or width / heads
    return layers * kv_heads * (key + value) * 0.5625


def reasoning_levels(template: str | None) -> list[str]:
    """The effort levels a chat template names, and whether thinking can be turned off."""
    template = template or ""
    levels = []
    if "reasoning_effort" in template:
        levels = [level for level in ("low", "medium", "high", "xhigh") if re.search(rf"['\"]{level}['\"]", template)]
        # Templates that print whatever they are given take the usual three.
        levels = levels or ["low", "medium", "high"]
    if "enable_thinking" in template:
        levels = ["off", *(levels or ["high"])]
    return levels


def describe(metadata: dict, *, size: int, projector_size: int, name: str, ctx: int | None) -> dict:
    """The catalogue fields a GGUF's header gives."""
    arch = metadata.get("general.architecture")
    if not isinstance(arch, str) or not arch:
        raise ValueError("This file doesn't say what kind of model it is, so Simpld can't run it.")
    if arch in _NOT_CHAT or metadata.get("general.type") in ("adapter", "mmproj", "vocab", "imatrix"):
        raise ValueError("This file isn't a chat model, so it can't be used on its own.")
    trained = metadata.get(f"{arch}.context_length")
    trained = trained if isinstance(trained, int) and trained > 0 else 8_192
    per_token = _kv_bytes_per_token(metadata, arch)
    if ctx is None:
        ctx = next((size for size in _CONTEXTS if size <= trained and size * per_token <= _KV_BUDGET), min(trained, 8_192))
    elif ctx < MIN_CONTEXT:
        raise ValueError(f"The context needs to be at least {MIN_CONTEXT:,} tokens.")
    ctx = min(ctx, trained)
    kv = int(ctx * per_token)
    needs = math.ceil((size + projector_size + kv + _OVERHEAD) / GIB)
    experts = metadata.get(f"{arch}.expert_count")
    template = metadata.get("tokenizer.chat_template")
    return {
        "ctx": ctx, "trained_ctx": trained, "kv_cache_bytes": kv, "resident_bytes": size,
        "reasoning": True, "reasoning_levels": reasoning_levels(template if isinstance(template, str) else None),
        "size_gb": (size + projector_size) / 1e9, "min_vram_gb": needs, "min_ram_gb": needs,
        "gguf_arch": arch, "moe": isinstance(experts, int) and experts > 0,
        "arch": f"{arch} (mixture of experts)" if experts else arch,
        "quant": _quant(name) or gguf.file_type(metadata) or "Unknown",
        # The GGUF's own sampling settings apply (llama-server reads them) where it has any.
    }


def _identifier(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-.")[:80] or "model"
    name, count = f"my-{slug}", 2
    taken = {item.lower() for item in [*config.MODELS, *config.RETIRED_MODELS]}
    while name.lower() in taken:
        name, count = f"my-{slug}-{count}", count + 1
    return name


def _label(given: str | None, fallback: str) -> str:
    label = " ".join((given or "").split())[:60] or fallback[:60]
    if any(spec["label"].lower() == label.lower() for spec in list(config.MODELS.values())):
        raise ValueError(f"You already have a model called “{label}”. Give this one another name.")
    return label


def _add(label: str | None, fallback: str, spec: dict) -> str:
    with _lock:
        spec = {"label": _label(label, fallback), **spec, "custom": True}
        name = _identifier(fallback)
        config.MODELS[name] = spec
        try:
            _save()
        except OSError:
            del config.MODELS[name]
            raise
    return name


def add_remote(source: str, file: str, label: str | None = None, ctx: int | None = None) -> str:
    repo, _ = parse_source(source)
    files = _listing(repo)
    if file not in files or _is_projector(file):
        raise ValueError("That file isn't in the model's page any more. Look it up again.")
    parts = _shards_of(file, files)
    size = sum(files[part] for part in parts)
    # The smallest 8-bit or better projector: enough for pictures at the size Simpld sends them.
    projectors = sorted((path for path in files if _is_projector(path)),
                        key=lambda path: (not re.search(r"q8|f16", path, re.I), files[path]))
    projector = projectors[0] if projectors else None
    url = f"https://huggingface.co/{quote(repo)}/resolve/main/{quote(parts[0])}"
    with _get(url, headers={"Accept-Encoding": "identity"}, stream=True) as response:
        try:
            metadata = gguf.read_metadata(response.raw)
        except ValueError:
            raise
        except Exception:  # noqa: BLE001 - urllib3's read errors
            raise ValueError("The connection to Hugging Face dropped. Try again.") from None
    fallback = re.sub(r"(-\d{5}-of-\d{5})?\.gguf$", "", PurePosixPath(file).name, flags=re.I)
    spec = {"repo": repo, "files": parts, **({"mmproj": projector} if projector else {}),
            "description": f"Added by you, from {repo} on Hugging Face.",
            **describe(metadata, size=size, projector_size=files[projector] if projector else 0, name=file, ctx=ctx)}
    return _add(label, fallback, spec)


def _local_projector(first: Path, width) -> Path | None:
    """A projector beside the file, only if it was made for a model this wide."""
    for path in sorted(first.parent.glob("*mmproj*.gguf")):
        try:
            with path.open("rb") as source:
                if width and gguf.read_metadata(source).get("clip.vision.projection_dim") == width:
                    return path
        except (OSError, ValueError):
            continue
    return None


def add_local(path: str, label: str | None = None, ctx: int | None = None) -> str:
    chosen = Path(path.strip().strip('"')).expanduser()
    if not chosen.is_absolute():
        raise ValueError("Give the file's full path.")
    if chosen.suffix.lower() != ".gguf":
        raise ValueError("Simpld runs GGUF models, so the file's name should end in .gguf.")
    if not chosen.is_file():
        raise ValueError("There is no file at that path.")
    if _is_projector(chosen.name):
        raise ValueError("That is a model's picture reader. Choose the model file itself.")
    parts = _shards_of(chosen.name, {item.name for item in chosen.parent.glob("*.gguf")})
    first = chosen.resolve().with_name(parts[0]) if len(parts) > 1 else chosen.absolute()
    for spec in list(config.MODELS.values()):
        if spec.get("local") and Path(spec["local"]) == first:
            raise ValueError(f"You already added this file, as “{spec['label']}”.")
    with first.open("rb") as source:
        metadata = gguf.read_metadata(source)
    size = sum(first.with_name(part).stat().st_size for part in parts)
    projector = _local_projector(first, metadata.get(f"{metadata.get('general.architecture')}.embedding_length"))
    fallback = re.sub(r"(-\d{5}-of-\d{5})?\.gguf$", "", first.name, flags=re.I)
    spec = {"repo": "This computer", "local": str(first), "files": parts,
            **({"mmproj": projector.name} if projector else {}),
            "description": "Added by you, from a file on this computer.",
            **describe(metadata, size=size, projector_size=projector.stat().st_size if projector else 0,
                       name=first.name, ctx=ctx)}
    return _add(label, fallback, spec)


def forget(name: str) -> None:
    """Take a model off the list, with the weights Simpld downloaded; the person's own file stays."""
    spec = config.MODELS.get(name)
    if not spec or not spec.get("custom"):
        raise ValueError("Only models you added can be removed from the list.")
    if not spec.get("local"):
        download.delete(name)
        try:
            (Path(config.MODEL_DIR) / name).rmdir()  # only when empty
        except OSError:
            pass
    with _lock:
        config.MODELS.pop(name, None)
        _save()


# --- engines -----------------------------------------------------------------

def engines(spec: dict) -> list[str]:
    """The engines that can run a model: "llama" (llama.cpp) and "simpld" (the Simpld runtime)."""
    if spec.get("custom"):
        # The Simpld runtime streams a mixture-of-experts model's experts; others have none.
        can_stream = spec.get("moe") and spec.get("gguf_arch") in runtime.streaming_architectures()
        return ["llama", "simpld"] if can_stream else ["llama"]
    if spec.get("runtime") == "simpld":
        return ["simpld", "llama"] if spec.get("llama_fallback") or spec.get("llama_optional") else ["simpld"]
    return ["llama"]
