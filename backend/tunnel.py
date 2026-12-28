"""A public HTTPS address for the API server, through Cloudflare's cloudflared.

Without a token this is a "quick tunnel": a free random trycloudflare.com address that changes at
every start, which Cloudflare means for testing and which doesn't stream. With the token of a tunnel
made in the person's own Cloudflare account it is their own, permanent address.

cloudflared is downloaded the first time it is needed: a pinned release, checked by its SHA-256.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import platform
import re
import subprocess
import sys
import tarfile
from contextlib import suppress
from pathlib import Path

import requests

from backend import config, runtime
from backend.mcp_auth import _dpapi

log = logging.getLogger("simpld.tunnel")

VERSION = "2026.12.2"
_BUILDS = {
    ("win32", "x64"): ("cloudflared-windows-amd64.exe", "6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264"),
    ("darwin", "arm64"): ("cloudflared-darwin-arm64.tgz", "9a01239dc2fbdb1af4b7ea7230db612069ae2e6a2ca4466ee70e18b04b7156e3"),
    ("linux", "x64"): ("cloudflared-linux-amd64", "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2"),
}
MAX_DOWNLOAD = 200 * 1024**2
START_TIMEOUT = 60
_QUICK_URL = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")
_TOKEN = re.compile(r"eyJ[A-Za-z0-9_=-]{40,}")


def _folder() -> Path:
    return Path(config.MODEL_DIR) / "cloudflared"


def _build() -> tuple[str, str]:
    machine = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine().lower())
    system = "linux" if sys.platform.startswith("linux") else sys.platform
    try:
        return _BUILDS[system, machine]
    except KeyError:
        raise RuntimeError("Public links don't work on this kind of computer yet.") from None


def _install() -> Path:
    """The pinned cloudflared, downloaded once."""
    name, checksum = _build()
    program = _folder() / VERSION / ("cloudflared.exe" if sys.platform == "win32" else "cloudflared")
    if program.is_file():
        return program
    data = bytearray()
    try:
        with requests.get(f"https://github.com/cloudflare/cloudflared/releases/download/{VERSION}/{name}",
                          stream=True, timeout=30) as response:
            response.raise_for_status()
            for chunk in response.iter_content(1024 * 1024):
                data += chunk
                if len(data) > MAX_DOWNLOAD:
                    raise RuntimeError("The download was larger than expected.")
    except requests.RequestException:
        raise RuntimeError("Couldn't download Cloudflare's tunnel program. Check your internet and try again.") from None
    if hashlib.sha256(data).hexdigest() != checksum:
        raise RuntimeError("Cloudflare's tunnel program didn't download correctly. Try again.")
    if name.endswith(".tgz"):
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            data = archive.extractfile("cloudflared").read()
    program.parent.mkdir(parents=True, exist_ok=True)
    temporary = program.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_bytes(data)
    temporary.chmod(0o755)
    os.replace(temporary, program)
    return program


# --- the person's own tunnel --------------------------------------------------

def _token_path() -> Path:
    return Path(config.MODEL_DIR) / "tunnel-token.json"


def save_token(text: str) -> None:
    """Keep the token, from the token itself or the install command Cloudflare shows. "" forgets it."""
    if not text.strip():
        _token_path().unlink(missing_ok=True)
        return
    found = _TOKEN.search(text)
    if not found:
        raise ValueError("That isn't a tunnel token. Copy the whole command Cloudflare shows for your tunnel.")
    data = found.group().encode()
    content = {"token": data.decode()}
    if sys.platform == "win32":
        content = {"protected": base64.b64encode(_dpapi(data, protect=True)).decode()}
    temporary = _token_path().with_name(f".tunnel-token.json.{os.getpid()}.tmp")
    temporary.unlink(missing_ok=True)
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        json.dump(content, file)
    os.replace(temporary, _token_path())


def saved_token() -> str | None:
    try:
        content = json.loads(_token_path().read_text(encoding="utf-8"))
        if "protected" in content:
            return _dpapi(base64.b64decode(content["protected"]), protect=False).decode()
        return content["token"]
    except FileNotFoundError:
        return None
    except Exception as exc:  # noqa: BLE001 - another user's, or damaged: paste it again
        log.warning("The saved tunnel token couldn't be read (%s).", type(exc).__name__)
        return None


class Tunnel:
    """One cloudflared process and what the page shows about it."""

    def __init__(self):
        self.state, self.url, self.error = "off", None, None
        self._task: asyncio.Task | None = None
        self._process: subprocess.Popen | None = None

    def status(self) -> dict:
        return {"state": self.state, "url": self.url, "error": self.error}

    async def start(self, port: int, hostname: str | None) -> None:
        await self.stop()
        self.state = "starting"
        self._task = asyncio.create_task(self._run(port, hostname))

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        self.state, self.url, self.error = "off", None, None

    async def _run(self, port: int, hostname: str | None) -> None:
        try:
            token = await asyncio.to_thread(saved_token) if hostname else None
            if hostname and not token:
                raise RuntimeError("Add your tunnel's token to use your own address.")
            self.state = "downloading"
            program = await asyncio.to_thread(_install)
            self.state = "starting"
            log_path = _folder() / "cloudflared.log"
            # An empty config, so the person's own cloudflared settings don't change this tunnel.
            settings = _folder() / "empty.yml"
            settings.write_text("", encoding="utf-8")
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith(("SIMPLD_", "TUNNEL_"))}
            arguments = ["tunnel", "--config", str(settings), "--no-autoupdate"]
            if token:
                env["TUNNEL_TOKEN"] = token  # not on the command line, where other programs could read it
                arguments += ["run"]
            else:
                arguments += ["--url", f"http://127.0.0.1:{port}"]
            self._process = runtime._spawn(program, arguments, log_path, env)
            waited = 0.0
            while self._process.poll() is None:
                if self.state != "ready":
                    text = log_path.read_text(encoding="utf-8", errors="replace")
                    found = f"https://{hostname}" if hostname else next(iter(_QUICK_URL.findall(text)), None)
                    if found and "Registered tunnel connection" in text:
                        self.state, self.url, self.error = "ready", found, None
                    elif waited > START_TIMEOUT:
                        raise RuntimeError("Cloudflare didn't answer in time. Check your internet and try again.")
                await asyncio.sleep(0.5)
                waited += 0.5
            raise RuntimeError("The public link stopped. " + (
                "Check that the tunnel's token is right." if token else "Try turning it on again."))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("The public link failed: %s", exc)
            self.state, self.url, self.error = "failed", None, str(exc)
        finally:
            await self._kill()

    async def _kill(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                await asyncio.to_thread(process.wait, 3)
            except subprocess.TimeoutExpired:
                process.kill()
