"""FastAPI backend for the Simpld desktop app.

Replaces ui.py's pywebview Api with HTTP + SSE so a React frontend (served by
Vite in dev, by the Tauri shell from dist/ in prod) can drive the same SQLite store
and the same llama.cpp models.

Run:  python -m backend.app            -> http://127.0.0.1:8000
       SIMPLD_PORT=8001 python -m backend.app
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import sys
import threading
import time
from datetime import date
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend import changes, config, custom_models, download as download_mod, images as images_mod, memory, processes, skills, usage_counts
from backend.api_server import ApiServer, router as api_router
from backend.mcp_servers import McpManager, router as mcp_router
from backend.model import Phase, manager
from backend.tool_chat import events as tool_events
from backend.toolbox import Toolbox
from backend.store import Store

log = logging.getLogger("simpld.backend")


@asynccontextmanager
async def lifespan(_app):
    try:
        # Returns at once; connectors come up in the background.
        await mcp_manager.start()
        await api_server.start()
        yield
    finally:
        await api_server.close()
        await asyncio.to_thread(processes.stop_all)
        try:
            await mcp_manager.close()
        except Exception:
            log.exception("Could not shut the connectors down cleanly.")
        await manager.close()


_desktop_token = os.environ.get("SIMPLD_BACKEND_TOKEN", "")
_origins = {"http://localhost:5173", "http://127.0.0.1:5173"}
if _desktop_token:
    # The packaged Tauri window: tauri://localhost on macOS and Linux, http://tauri.localhost on Windows.
    _origins.update({"tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"})


async def _authorize(request: Request):
    if request.url.path == "/api/health":
        return
    origin = request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/") and origin not in _origins:
        raise HTTPException(status_code=403, detail="Unrecognized request origin.")
    supplied = request.headers.get("X-Simpld-Token", "").encode()
    if _desktop_token and not secrets.compare_digest(supplied, _desktop_token.encode()):
        raise HTTPException(status_code=401, detail="Invalid desktop session.")


app = FastAPI(title="Simpld backend", lifespan=lifespan, dependencies=[Depends(_authorize)])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(_origins),
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-Simpld-Token"],
)

store = Store()
manager.on_usage = lambda prompt, output: store.add_usage(prompt, output)


def _setting(key: str, default):
    stored = store.setting(key)
    return default if stored is None else json.loads(stored)


mcp_manager = McpManager()
# Most characters of connector (MCP) tool definitions sent with each message, so
# a pile of connectors cannot crowd the conversation out of the model's context.
MCP_TOOL_BUDGET = 32_000
_state_lock = threading.Lock()
_project = str(config.WORKSPACE)
store.ensure_project(_project)
_conversation: int | None = store.newest(_project)

manager.streaming_mode = _setting("streaming_mode", "standard")
manager.engines = dict(_setting("engines", {}))
manager.on_speed = lambda name, timings: store.add_speed(
    name, int(timings.get("prompt_n") or 0), float(timings.get("prompt_ms") or 0),
    # The first token comes with the prompt, so it takes no time of its own.
    max(int(timings.get("predicted_n") or 0) - 1, 0), float(timings.get("predicted_ms") or 0))
api_server = ApiServer(manager, store)
# The person's own models join the catalogue before the last one used is looked up in it.
custom_models.load()

# Start on whichever model the person used last, if it still exists.
_last_model = store.setting("last_model")
if _last_model is not None:
    _last_model = json.loads(_last_model)
    # Someone on a retired model moves to its replacement, if it has one.
    _last_model = config.RETIRED_MODELS.get(_last_model, _last_model)
    if _last_model in config.MODELS:
        manager.name = _last_model


@dataclass
class ChatRun:
    conversation: int | None
    messages: list[dict]
    reasoning_level: str = "medium"
    finished: asyncio.Event = field(default_factory=asyncio.Event)
    tool_runs: list[dict] = field(default_factory=list)
    tool_history: list[dict] = field(default_factory=list)
    started_at: float = field(default_factory=time.monotonic)
    current_date: str | None = None
    work_seconds: float = 0
    project: str = ""
    permission_mode: str = "read_only"
    approvals: dict = field(default_factory=dict)
    toolbox: Toolbox = field(default_factory=Toolbox)


_active_chat: ChatRun | None = None
_session_revision = 0


# --- schemas ---------------------------------------------------------------

class OpenProjectBody(BaseModel):
    path: str
    draft_revision: int | None = None


class DeleteProjectBody(BaseModel):
    path: str


class ChatBody(BaseModel):
    content: str
    # Pictures the person attached, as data: URLs (the app sends them at 720p).
    images: list[str] = []
    revision: int | None = None
    reasoning_level: Literal["off", "low", "medium", "high", "xhigh"] = "medium"
    current_date: date | None = None


class SelectModelBody(BaseModel):
    name: str


class CustomSourceBody(BaseModel):
    source: str


class CustomModelBody(BaseModel):
    # A Hugging Face model and one of its files, or the path of a file on this computer.
    source: str = ""
    file: str = ""
    path: str = ""
    label: str | None = None
    ctx: int | None = None


class EngineBody(BaseModel):
    engine: Literal["llama", "simpld"]


class SettingBody(BaseModel):
    value: Any


class ApprovalBody(BaseModel):
    allow: bool
    remember: bool = False  # "always allow" this tool from now on


# --- helpers ---------------------------------------------------------------

def _get_project() -> str:
    with _state_lock:
        return _project


def _get_conversation() -> int | None:
    with _state_lock:
        return _conversation


def _set_project(path: str, *, resume: bool = True) -> int | None:
    global _project, _conversation, _session_revision
    store.ensure_project(path)
    _project, _conversation = path, store.newest(path) if resume else None
    _session_revision += 1
    return _conversation


def _begin_chat(body: ChatBody) -> ChatRun:
    global _conversation, _active_chat
    text = body.content.strip()
    if not text and not body.images:
        raise HTTPException(status_code=400, detail="Empty message")
    if len(body.images) > images_mod.MAX_IMAGES:
        raise HTTPException(status_code=400, detail=f"Attach up to {images_mod.MAX_IMAGES} pictures to one message.")
    try:
        pictures = [images_mod.from_data_url(url) for url in body.images]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    prompt = {"role": "user", "content": text, **({"images": pictures} if pictures else {})}
    with _state_lock:
        if body.revision is not None and body.revision != _session_revision:
            raise HTTPException(status_code=409, detail="The chat changed before your message was sent. Please try again.")
        if _active_chat is not None or manager.phase == Phase.UNLOADING:
            raise HTTPException(status_code=409, detail="Simpld is still answering. Please wait for it to finish.")
        if _conversation is None:
            _conversation = store.new_conversation(_project)
        # Notes changed since the model last knew them ride along on this message,
        # so nothing earlier in the chat has to change.
        note = memory.begin_turn(store, _conversation)
        if note:
            prompt = {**prompt, "memory_note": note}
        store.append(_conversation, prompt)
        _active_chat = ChatRun(_conversation, store.load(_conversation), body.reasoning_level)
        _active_chat.project = _project
        _active_chat.permission_mode = _setting("permission_mode", "read_only")
        _active_chat.current_date = body.current_date.isoformat() if body.current_date else date.today().isoformat()
        return _active_chat


# --- tool providers (skills, MCP) -------------------------------------------

async def _tool_providers(project: str, conversation: int | None = None) -> list:
    """Per-turn tool providers (see toolbox.py) for a chat in `project`."""
    # Finding skills reads folders, which can be slow (a network drive): keep it off
    # the event loop. The connectors' snapshot is taken on the loop that owns them.
    found = await asyncio.to_thread(skills.provider, store, project)
    return [memory.provider(store, conversation), found, mcp_manager.provider(MCP_TOOL_BUDGET)]


async def _toolbox(project: str, conversation: int | None = None) -> Toolbox:
    # A broken provider must never stop a message from being sent.
    try:
        return Toolbox(await _tool_providers(project, conversation))
    except Exception:
        log.exception("Could not set up extra tools; using the built-in ones.")
        return Toolbox()


def _finish_chat(run: ChatRun, reply: str) -> None:
    global _active_chat
    with _state_lock:
        try:
            if run.conversation is not None and (reply or run.tool_runs):
                run.work_seconds = max(0, time.monotonic() - run.started_at)
                message = {"role": "assistant", "content": reply, "work_seconds": run.work_seconds}
                if run.tool_runs:
                    for entry in run.tool_runs:
                        if entry["status"] in {"running", "awaiting_permission"}:
                            entry["status"] = "cancelled"
                    completed = {item.get("tool_call_id") for item in run.tool_history if item["role"] == "tool"}
                    missing = [call for item in run.tool_history for call in item.get("tool_calls", []) if call["id"] not in completed]
                    for call in missing:
                        run.tool_history.append({"role": "tool", "tool_call_id": call["id"], "name": call["function"]["name"], "content": '{"error": "Tool run stopped before completion."}'})
                    message.update(tool_runs=run.tool_runs, tool_history=run.tool_history)
                store.append(run.conversation, message)
            if any(entry.get("name") in memory.NAMES and entry.get("status") == "done" for entry in run.tool_runs):
                memory.mark_known(store, run.conversation)
        except Exception:
            log.exception("Could not finish saving the chat.")
            raise
        finally:
            for decision in run.approvals.values():
                if not decision.done():
                    decision.cancel()
            run.approvals.clear()
            _active_chat = None
            run.finished.set()


def _change_recorder(run: ChatRun):
    return lambda path: changes.record(store, run.conversation, path)


def _projects() -> list[dict]:
    return [{"path": path, "name": Path(path).name or path} for path in store.projects()]


# --- routes ----------------------------------------------------------------

app.include_router(skills.router(store, _get_project))
app.include_router(memory.router(store))
app.include_router(mcp_router(mcp_manager))
app.include_router(api_router(api_server))


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/system")
def system_info() -> dict:
    import psutil

    from backend import hardware

    ram = psutil.virtual_memory()
    gib = 1024**3
    # Ask llama.cpp itself, so CUDA, Vulkan (Intel/AMD, including iGPUs) and
    # Metal devices are all seen, not just NVIDIA cards.
    gpu = hardware.gpu()
    return {
        "ram_total_gb": round(ram.total / gib, 1),
        "ram_available_gb": round(ram.available / gib, 1),
        "vram_total_gb": round(gpu["total_bytes"] / gib, 1) if gpu else None,
        "vram_available_gb": round(gpu["free_bytes"] / gib, 1) if gpu else None,
        "gpu_type": gpu["type"] if gpu else "none",
        "gpu_name": gpu["name"] if gpu else None,
    }


@app.get("/api/models")
async def get_models() -> dict:
    return manager.status()


@app.get("/api/models/stats")
async def get_model_stats() -> dict:
    return await manager.stats()


@app.get("/api/usage")
def get_usage() -> dict:
    return {"days": store.usage()}


@app.post("/api/models/select")
async def select_model(body: SelectModelBody) -> dict:
    if _active_chat is not None:
        raise HTTPException(status_code=409, detail="Please wait for the current answer to finish, then try switching again.")
    try:
        status = await manager.select(body.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    store.set_setting("last_model", json.dumps(body.name))
    return status


@app.post("/api/models/load")
async def load_model() -> dict:
    return manager.load_in_background()


def _library() -> list[dict]:
    """The catalogue with each model's engine and how fast it has run here."""
    entries, speeds = download_mod.library(), store.speeds()
    for entry in entries:
        spec = config.MODELS.get(entry["id"])
        if spec is None:
            continue  # removed since
        engine = manager.engine(entry["id"])
        entry.update(engine=engine, engines=custom_models.engines(spec), speed=speeds.get(entry["id"]))
        if engine == "llama" and spec.get("llama_min_gb"):
            entry.update(min_vram_gb=spec["llama_min_gb"], min_ram_gb=spec["llama_min_gb"])
        elif engine == "simpld" and entry["custom"]:
            # What it needs depends on how much it reads from the SSD, which hasn't been measured.
            entry.update(min_vram_gb=None, min_ram_gb=None)
    return entries


@app.post("/api/models/custom/find")
async def find_custom_model(body: CustomSourceBody) -> dict:
    """The versions of a Hugging Face model to choose from."""
    try:
        return await asyncio.to_thread(custom_models.choices, body.source)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/models/custom")
async def add_custom_model(body: CustomModelBody) -> dict:
    try:
        if body.path.strip():
            name = await asyncio.to_thread(custom_models.add_local, body.path, body.label, body.ctx)
        else:
            name = await asyncio.to_thread(custom_models.add_remote, body.source, body.file, body.label, body.ctx)
            download_mod.start_download(name)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"id": name, "label": config.MODELS[name]["label"]}


@app.delete("/api/models/custom/{model_id}")
async def forget_custom_model(model_id: str) -> dict:
    if _active_chat is not None and model_id == manager.name:
        raise HTTPException(status_code=409, detail="Please wait for the current answer to finish, then try removing it again.")
    if download_mod.download_progress().get(model_id, {}).get("status") in ("queued", "downloading", "cancelling"):
        raise HTTPException(status_code=409, detail="Stop the download first.")
    try:
        await manager.forget(model_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    store.set_setting("last_model", json.dumps(manager.name))
    store.set_setting("engines", json.dumps(manager.engines))
    store.clear_speed(model_id)
    return manager.status()


@app.put("/api/models/engine/{model_id}")
async def set_model_engine(model_id: str, body: EngineBody) -> dict:
    if _active_chat is not None and model_id == manager.name:
        raise HTTPException(status_code=409, detail="Please wait for the current answer to finish, then try again.")
    before = manager.engines.get(model_id)
    try:
        await manager.set_engine(model_id, body.engine)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if manager.engines.get(model_id) != before:
        store.set_setting("engines", json.dumps(manager.engines))
        store.clear_speed(model_id)  # the other engine's speed says nothing about this one's
    return manager.status()


@app.get("/api/models/library")
async def get_library() -> dict:
    entries = await asyncio.to_thread(_library)
    return {**manager.status(), "models": entries, "downloads": download_mod.download_progress()}


@app.post("/api/models/download")
async def start_model_download(body: SelectModelBody) -> dict:
    try:
        return download_mod.start_download(body.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/models/download/cancel")
def cancel_model_download(body: SelectModelBody) -> dict:
    try:
        download_mod.cancel_download(body.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"cancelled": body.name}


@app.get("/api/models/download/progress")
def download_progress() -> dict:

    return {"downloads": download_mod.download_progress()}


@app.delete("/api/models/library/{model_id:path}")
async def delete_model(model_id: str) -> dict:
    if _active_chat is not None:
        raise HTTPException(status_code=409, detail="Please wait for the current answer to finish, then try deleting again.")
    try:
        deleted = await manager.delete_weights(model_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="That AI model is not on this computer.")
    return {"deleted": model_id}


@app.get("/api/projects")
def get_projects() -> dict:
    project = _get_project()
    return {
        "current": project,
        "workspace": str(config.WORKSPACE),
        "projects": _projects(),
    }


@app.post("/api/projects/open")
def open_project(body: OpenProjectBody) -> dict:
    with _state_lock:
        draft = body.draft_revision is not None
        if draft and (_conversation is not None or body.draft_revision != _session_revision):
            raise HTTPException(status_code=409, detail="The folder is set once the chat has started.")
        conv = _set_project(body.path, resume=not draft)
    return {"current": body.path, "conversation": conv}


@app.post("/api/projects/delete")
def delete_project(body: DeleteProjectBody) -> dict:
    if body.path == str(config.WORKSPACE):
        raise HTTPException(status_code=400, detail="The main Simpld folder cannot be removed.")
    with _state_lock:
        if _active_chat and _active_chat.conversation is not None:
            if store.project_of(_active_chat.conversation) == body.path:
                _active_chat.conversation = None
        store.delete_project(body.path)
        if body.path == _project:
            _set_project(str(config.WORKSPACE))
        return {"current": _project}


@app.get("/api/session")
async def get_session(settled: bool = False) -> dict:
    run = _active_chat
    if settled and run is not None:
        try:
            await asyncio.wait_for(run.finished.wait(), timeout=3)
        except TimeoutError:
            pass
    return await asyncio.to_thread(_session_snapshot)


def _session_snapshot() -> dict:
    with _state_lock:
        return {
            "revision": _session_revision,
            "currentProject": _project,
            "workspace": str(config.WORKSPACE),
            "projects": _projects(),
            "currentChat": _conversation,
            "messages": store.load(_conversation) if _conversation is not None else [],
            "chats": store.summaries(),
        }


@app.get("/api/history")
def get_history() -> dict:
    with _state_lock:
        conv = _conversation
        return {"messages": store.load(conv) if conv is not None else [], "conversation": conv}


@app.get("/api/conversations")
def get_conversations() -> dict:
    return {"current": _get_conversation(), "chats": store.summaries()}


@app.post("/api/conversations/new")
def new_chat() -> dict:
    global _conversation, _session_revision
    with _state_lock:
        _conversation = None
        _session_revision += 1
    return {"conversation": None}


@app.post("/api/conversations/{conversation_id}/open")
def open_chat(conversation_id: int) -> dict:
    global _conversation, _project, _session_revision
    with _state_lock:
        project = store.project_of(conversation_id)
        if project is None:
            raise HTTPException(status_code=404, detail="That chat no longer exists.")
        _conversation, _project = conversation_id, project
        _session_revision += 1
        return {"conversation": conversation_id, "project": project}


@app.delete("/api/conversations/{conversation_id}")
def delete_chat(conversation_id: int) -> dict:
    global _conversation, _session_revision
    with _state_lock:
        store.delete_conversation(conversation_id)
        if _active_chat and _active_chat.conversation == conversation_id:
            _active_chat.conversation = None
        if conversation_id == _conversation:
            _conversation = None
            _session_revision += 1
        return {"conversation": _conversation}


@app.get("/api/settings")
def get_settings() -> dict:
    return {"confirm_delete": _setting("confirm_delete", True),
            "permission_mode": _setting("permission_mode", "read_only"),
            "streaming_mode": _setting("streaming_mode", "standard"),
            "usage_counts": _setting("usage_counts", True),
            "usage_notice": _setting("usage_notice", False)}


@app.put("/api/settings/{key}")
async def put_setting(key: str, body: SettingBody) -> dict:
    if key == "permission_mode" and body.value not in ("read_only", "accept_edits", "allow_all"):
        raise HTTPException(status_code=400, detail="Invalid permission mode.")
    if key in ("usage_counts", "usage_notice") and not isinstance(body.value, bool):
        raise HTTPException(status_code=400, detail="That setting is on or off.")
    if key == "streaming_mode":
        try:
            await manager.set_streaming_mode(body.value)
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    store.set_setting(key, json.dumps(body.value))
    return {"key": key, "value": body.value}


@app.post("/api/permissions/{approval_id}")
async def decide_permission(approval_id: str, body: ApprovalBody) -> dict:
    run = _active_chat
    decision = run.approvals.get(approval_id) if run else None
    if decision is None or decision.done():
        raise HTTPException(status_code=409, detail="This question has already expired.")
    remember = body.allow and body.remember
    # tool_chat accepts a bare bool or {"allow", "remember"}.
    decision.set_result({"allow": True, "remember": True} if remember else body.allow)
    return {"id": approval_id, "allowed": body.allow, "remember": remember}


@app.get("/api/processes")
def get_processes() -> dict:
    return {"processes": processes.listing()}


@app.post("/api/processes/{process_id}/stop")
def stop_process(process_id: int) -> dict:
    try:
        return processes.stop(process_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="That program is no longer listed.") from None


@app.delete("/api/processes/{process_id}")
def remove_process(process_id: int) -> dict:
    try:
        processes.remove(process_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="That program is no longer listed.") from None
    return {"removed": process_id}


_HIDDEN_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}


@app.get("/api/files")
def list_files(path: str = "") -> dict:
    root = Path(_get_project()).resolve()
    target = (root / path).resolve()
    if target != root and root not in target.parents:
        raise HTTPException(status_code=400, detail="That folder is outside this project.")
    if not target.is_dir():
        raise HTTPException(status_code=404, detail="That folder no longer exists.")
    entries = []
    try:
        children = list(target.iterdir())
    except OSError as exc:
        raise HTTPException(status_code=403, detail=f"Simpld can't open this folder: {exc.strerror or exc}") from exc
    for child in children:
        try:
            is_dir = child.is_dir()
            size = None if is_dir else child.stat().st_size
        except OSError:
            continue
        entries.append({"name": child.name, "path": child.relative_to(root).as_posix(), "dir": is_dir,
                        "size": size, "hidden": child.name.startswith(".") or child.name in _HIDDEN_DIRS})
    entries.sort(key=lambda entry: (not entry["dir"], entry["name"].lower()))
    return {"root": str(root), "path": "" if target == root else target.relative_to(root).as_posix(), "entries": entries}


@app.get("/api/conversations/{conversation_id}/changes")
def get_changes(conversation_id: int) -> dict:
    project = store.project_of(conversation_id)
    if project is None:
        raise HTTPException(status_code=404, detail="That chat no longer exists.")
    return {"conversation": conversation_id, "files": changes.summary(store, conversation_id, project)}


@app.post("/api/chat")
async def chat(body: ChatBody) -> dict:
    run = _begin_chat(body)
    conversation = run.conversation
    parts = []
    try:
        run.toolbox = await _toolbox(run.project, run.conversation)
        async with aclosing(tool_events(manager, run.messages, run.reasoning_level, run.tool_runs, run.tool_history, run.current_date, run.project, run.permission_mode, before_write=_change_recorder(run), toolbox=run.toolbox)) as events:
            async for event in events:
                if event.get("reset"):
                    parts.clear()
                if "token" in event:
                    parts.append(event["token"])
    except Exception as exc:
        log.exception("chat failed")
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        _finish_chat(run, "".join(parts))
    return {"reply": "".join(parts), "conversation": conversation, "tool_runs": run.tool_runs, "work_seconds": run.work_seconds}


class ChatResponse(StreamingResponse):
    async def stream_response(self, send):
        async with aclosing(self.body_iterator):
            await super().stream_response(send)


@app.post("/api/chat/stream")
async def chat_stream(body: ChatBody):
    if not body.content.strip() and not body.images:
        raise HTTPException(status_code=400, detail="Empty message")

    async def event_stream():
        try:
            run = _begin_chat(body)
        except HTTPException as exc:
            yield f"data: {json.dumps({'error': exc.detail})}\n\n"
            return
        parts = []
        error = None
        try:
            run.toolbox = await _toolbox(run.project, run.conversation)
            chats = await asyncio.to_thread(store.summaries)
            yield f"data: {json.dumps({'conversation': run.conversation, 'project': run.project, 'chats': chats})}\n\n"
            if manager.phase != Phase.READY:
                # Tell the UI whether it is waiting on a download or only on
                # loading a model that is already on this computer.
                on_disk = await asyncio.to_thread(download_mod.is_downloaded, manager.name)
                yield f"data: {json.dumps({'model_status': 'loading' if on_disk else 'downloading'})}\n\n"
            async with aclosing(tool_events(manager, run.messages, run.reasoning_level, run.tool_runs, run.tool_history, run.current_date, run.project, run.permission_mode, run.approvals, _change_recorder(run), toolbox=run.toolbox)) as events:
                async for event in events:
                    if event.get("reset"):
                        parts.clear()
                    if "token" in event:
                        parts.append(event["token"])
                    yield f"data: {json.dumps(event)}\n\n"
        except Exception as exc:
            log.exception("chat stream failed")
            error = str(exc)
        finally:
            _finish_chat(run, "".join(parts))
        if error:
            yield f"data: {json.dumps({'error': error})}\n\n"
        yield f"data: {json.dumps({'work_seconds': run.work_seconds})}\n\n"
        yield "data: [DONE]\n\n"

    return ChatResponse(event_stream(), media_type="text/event-stream")


def main() -> None:
    import multiprocessing

    import uvicorn

    multiprocessing.freeze_support()  # no-op unless frozen (PyInstaller on Windows)
    print(f"Simpld backend on http://127.0.0.1:{config.PORT}", flush=True)
    # Free the disk space retired models' weights take, without delaying startup.
    threading.Thread(target=download_mod.reap_retired, name="reap-retired", daemon=True).start()
    threading.Thread(target=usage_counts.run, args=(store,), name="usage-counts", daemon=True).start()
    # Pass the app object (not an import string) so frozen executables,
    # which have no normal import system, can still serve.
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=config.PORT, log_level="info",
        timeout_graceful_shutdown=2,
    ))
    if os.environ.get("SIMPLD_WATCH_STDIN") == "1":
        def watch_parent():
            # The desktop shell owns the write end and closes it when quitting (or dies).
            sys.stdin.buffer.read()
            server.should_exit = True

        threading.Thread(target=watch_parent, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
