"""Download and discover the supported GGUF files."""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from contextlib import contextmanager, nullcontext
from enum import StrEnum
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import requests

from backend import config

log = logging.getLogger("simpld.download")

class Phase(StrEnum):
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    DONE = "done"
    ERROR = "error"


_ACTIVE = {Phase.QUEUED, Phase.DOWNLOADING, Phase.CANCELLING}
_changed = threading.Condition()
_draft_lock = threading.Lock()
_progress: dict[str, dict] = {}


def spec_for(name: str) -> dict:
    if name not in config.MODELS:
        raise ValueError(f"Unknown model {name!r}. Available: {', '.join(config.MODELS)}")
    return config.MODELS[name]


def _shards(name: str) -> list[tuple[str, str]]:
    """(repo path, saved file name) of each of the model's weight files.

    A file is a repo path, saved under its own name, or a {"path", "save_as"}
    entry for one stored in the repo under another name (Qwen 4's n-gram table,
    shared by every build, is saved as the build's second shard).
    """
    spec = spec_for(name)
    files = []
    for file in spec.get("files") or [spec["file"]]:
        if isinstance(file, dict):
            files.append((file["path"], file["save_as"]))
        else:
            files.append((file, Path(file).name))
    return files


def _files(name: str) -> list[tuple[str, str]]:
    """The model's own files: its shards and, if present, its vision projector."""
    projector = spec_for(name).get("mmproj")
    return _shards(name) + ([(projector, Path(projector).name)] if projector else [])


def remote_files(name: str) -> list[str]:
    """Repo paths of every file to download, including a shared draft."""
    files = [path for path, _saved in _files(name)]
    if draft := spec_for(name).get("dflash2"):
        files.append(draft["file"])
    return files


def local_path(name: str) -> Path:
    """Where the model is saved: the file llama-server opens (the first shard)."""
    return config.MODEL_DIR / name / _shards(name)[0][1]


def shard_paths(name: str, first: Path) -> list[Path]:
    """Every weight file of the model, saved next to its first file."""
    return [first.with_name(saved) for _path, saved in _shards(name)]


def projector_path(name: str, first: Path) -> Path | None:
    """The vision projector, saved next to the first shard; None for a text-only model."""
    projector = spec_for(name).get("mmproj")
    return first.with_name(Path(projector).name) if projector else None


def draft_path(name: str) -> Path | None:
    """The DFlash 2 sidecar shared between compatible models."""
    if draft := spec_for(name).get("dflash2"):
        return config.MODEL_DIR / ".cache" / "drafts" / Path(draft["file"]).name
    return None


def file_paths(name: str, first: Path) -> list[Path]:
    """The shards and projector stored beside the first shard."""
    return [first.with_name(saved) for _path, saved in _files(name)]


def _complete(name: str, first: Path) -> bool:
    return all(path.is_file() for path in file_paths(name, first))


def find_local(name: str) -> Path | None:
    if name not in config.MODELS:
        return None
    draft = draft_path(name)
    if draft is not None and not draft.is_file():
        return None
    return _find_model_files(name)


def _find_model_files(name: str) -> Path | None:
    canonical = local_path(name)
    if _complete(name, canonical):
        return canonical
    for path in config.MODEL_DIR.rglob(canonical.name):
        if ".cache" not in path.relative_to(config.MODEL_DIR).parts and _complete(name, path):
            return path
    return None


def _size(name: str, first: Path) -> int:
    paths = file_paths(name, first)
    if draft := draft_path(name):
        paths.append(draft)
    return sum(path.stat().st_size for path in paths)


def is_downloaded(name: str) -> bool:
    return find_local(name) is not None


def library() -> list[dict]:
    entries = []
    for name, spec in config.MODELS.items():
        path = find_local(name)
        try:
            size = _size(name, path) if path is not None else None
        except FileNotFoundError:
            path, size = None, None
        entries.append({
            "id": name,
            "label": spec["label"],
            "remote_bytes": int(spec["size_gb"] * 1e9),
            "description": spec["description"],
            "downloaded": path is not None,
            "size_bytes": size,
            "path": str(path) if path is not None else None,
            "ctx": spec["ctx"],
            "min_vram_gb": spec["min_vram_gb"],
            "min_ram_gb": spec["min_ram_gb"],
            "arch": spec["arch"],
            "quant": spec["quant"],
            "repo": spec["repo"],
        })
    return entries


def delete(name: str) -> bool:
    with _changed:
        path = _find_model_files(name)
        # Also clear files kept from an unfinished download.
        partial = [shard for shard in file_paths(name, local_path(name)) if shard.is_file()]
        if path is None and not partial:
            return False
        for shard in (file_paths(name, path) if path else []) + partial:
            shard.unlink(missing_ok=True)
        _progress.pop(name, None)
        return True


def reap_retired() -> list[str]:
    """Delete the downloaded weights of models Simpld no longer offers.

    Only each retired model's own folder (config.MODEL_DIR / <id>) is touched,
    and in it only GGUF files and unfinished downloads: anything else someone
    put there stays, and so does the folder then. Returns the ids reaped.
    """
    reaped = []
    for name in config.RETIRED_MODELS:
        if name in config.MODELS or Path(name).name != name or name in {".", ".."}:
            continue
        folder = config.MODEL_DIR / name
        if folder.is_symlink() or not folder.is_dir():
            continue
        freed = 0
        # os.walk does not follow links into other folders.
        for root, dirs, files in os.walk(folder, topdown=False):
            for file in files:
                path = Path(root, file)
                if not file.endswith((".gguf", ".gguf.part")):
                    continue
                try:
                    size = path.lstat().st_size
                    path.unlink()
                    freed += size
                except OSError as exc:  # in use, or read-only: try again next start
                    log.warning("Could not delete %s: %s", path, exc)
            for directory in dirs:
                try:
                    Path(root, directory).rmdir()  # only when empty
                except OSError:
                    pass
        try:
            folder.rmdir()
        except OSError:
            pass
        if freed:
            log.info("Deleted retired model %s (%.1f GB).", name, freed / 1e9)
            reaped.append(name)
    return reaped


def download_progress() -> dict[str, dict]:
    with _changed:
        return {name: dict(entry) for name, entry in _progress.items()}


def _start_locked(name: str) -> dict:
    spec_for(name)
    entry = _progress.get(name)
    if entry and entry["status"] in _ACTIVE:
        return entry
    path = find_local(name)
    size = _size(name, path) if path else 0
    entry = _progress[name] = {
        "downloaded": size, "total": size or None,
        "status": Phase.DONE if path else Phase.QUEUED, "error": None,
    }
    if not path:
        try:
            threading.Thread(target=_worker, args=(name, entry), daemon=True).start()
        except RuntimeError as exc:
            entry.update(status=Phase.ERROR, error=str(exc))
    return entry


def start_download(name: str) -> dict:
    with _changed:
        return dict(_start_locked(name))


def cancel_download(name: str) -> None:
    spec_for(name)
    with _changed:
        entry = _progress.get(name)
        if entry and entry["status"] in {Phase.QUEUED, Phase.DOWNLOADING}:
            entry["status"] = Phase.CANCELLING


class _Cancelled(Exception):
    pass


def _check_cancelled(entry: dict) -> None:
    if entry["status"] == Phase.CANCELLING:
        raise _Cancelled


@contextmanager
def _download_draft(entry: dict):
    # Allow the waiting job to cancel while another model fetches the draft.
    while not _draft_lock.acquire(timeout=0.25):
        with _changed:
            _check_cancelled(entry)
    try:
        yield
    finally:
        _draft_lock.release()


def _fetch(url: str, tmp: Path, entry: dict, before: int) -> int:
    """Stream one file to tmp; progress counts the files already done."""
    with requests.get(
        url,
        headers={"Accept-Encoding": "identity"}, stream=True, timeout=30,
    ) as response:
        response.raise_for_status()
        length = response.headers.get("Content-Length")
        total = int(length) if length else None
        if total is not None:
            with _changed:
                _check_cancelled(entry)
                if entry["total"] is None:
                    entry["total"] = before + total
        done = 0
        with tmp.open("wb") as output:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                with _changed:
                    _check_cancelled(entry)
                output.write(chunk)
                done += len(chunk)
                with _changed:
                    entry["downloaded"] = before + done
    if not done or (total is not None and done != total):
        raise RuntimeError("The download stopped partway. Check your internet connection and try again.")
    with tmp.open("rb") as downloaded:
        if downloaded.read(4) != b"GGUF":
            raise RuntimeError("The download did not work. Check your internet connection and try again.")
    return done


def _worker(name: str, entry: dict) -> None:
    spec = spec_for(name)
    temporary: list[Path] = []
    try:
        first = _find_model_files(name) or local_path(name)
        files = [(file, first.with_name(saved)) for file, saved in _files(name)]
        draft = draft_path(name)
        file_repos = {f["path"]: f["repo"] for f in spec.get("files", []) if isinstance(f, dict) and f.get("repo")}
        if projector := spec.get("mmproj"):
            file_repos.setdefault(projector, spec.get("mmproj_repo", spec["repo"]))
        if draft is not None:
            file = spec["dflash2"]["file"]
            files.append((file, draft))
            file_repos[file] = spec["dflash2"]["repo"]
        with _changed:
            _check_cancelled(entry)
            entry["status"] = Phase.DOWNLOADING
            # Total of every file, so progress covers the whole model.
            entry["total"] = int(spec["size_gb"] * 1e9) if len(files) > 1 else None
        done = 0
        for file, dest in files:
            with _download_draft(entry) if dest == draft else nullcontext():
                with _changed:
                    _check_cancelled(entry)
                if dest.is_file():
                    done += dest.stat().st_size
                    with _changed:
                        entry["downloaded"] = done
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_suffix(f".{uuid4().hex}.gguf.part")
                temporary.append(tmp)
                repo = file_repos.get(file, spec["repo"])
                url = f"https://huggingface.co/{quote(repo)}/resolve/main/{quote(file)}"
                done += _fetch(url, tmp, entry, done)
                with _changed:
                    _check_cancelled(entry)
                    # Keep verified files so retries only fetch missing ones.
                    if dest.is_file():
                        tmp.unlink()
                    else:
                        tmp.replace(dest)
        with _changed:
            _check_cancelled(entry)
            entry.update(status=Phase.DONE, total=done, downloaded=done)
            _changed.notify_all()
    except Exception as exc:
        for tmp in temporary:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        with _changed:
            if entry["status"] == Phase.CANCELLING:
                entry["status"] = Phase.CANCELLED
            else:
                entry.update(status=Phase.ERROR, error=str(exc))
            _changed.notify_all()


def _completed_path(name: str, entry: dict) -> Path:
    if entry["status"] != Phase.DONE:
        raise RuntimeError(entry["error"] or "Download cancelled")
    path = find_local(name)
    if path is None:
        raise RuntimeError("The downloaded AI model was removed. Please download it again in Settings.")
    return path


async def download_for_runtime(name: str) -> Path:
    # Retain the exact job so a retry cannot replace the result we await.
    with _changed:
        entry = _start_locked(name)
    while True:
        with _changed:
            if entry["status"] not in _ACTIVE:
                return _completed_path(name, entry)
        await asyncio.sleep(0.25)


def download(name: str) -> Path:
    """Join the same download used by Settings if the file is missing."""
    with _changed:
        entry = _start_locked(name)
        _changed.wait_for(lambda: entry["status"] not in _ACTIVE)
        return _completed_path(name, entry)


if __name__ == "__main__":
    import sys

    for name in sys.argv[1:] or [config.DEFAULT_MODEL]:
        print(f"{name}: {download(name)}")
