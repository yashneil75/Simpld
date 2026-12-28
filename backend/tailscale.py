"""An HTTPS address for the API server through the person's own Tailscale.

Private ("serve"): only devices in their Tailscale network can connect. Public ("funnel"): anyone can,
through Tailscale's relays, which can't read the traffic: it is decrypted on this computer. The address
stays the same between starts, and answers stream.

Tailscale must be installed and signed in already. The command runs in the foreground, never with --bg:
Tailscale drops the address when the process ends, so it can't outlive Simpld.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from backend import config, runtime
from backend.tunnel import START_TIMEOUT, Tunnel

log = logging.getLogger("simpld.tailscale")

# The only ports Funnel allows.
PORTS = (443, 8443, 10000)
_ADDRESS = re.compile(r"https://[a-z0-9.-]+\.ts\.net(?::\d+)?(?![\w.-])")
_APPROVE = re.compile(r"https://login\.tailscale\.com/[\w./?=&%-]+")
_STATES = {"NeedsLogin": "Open Tailscale and sign in, then try again.",
           "NeedsMachineAuth": "This computer is waiting for approval in your Tailscale network.",
           "Stopped": "Tailscale is turned off. Turn it on, then try again."}


def program() -> Path | None:
    places = {"win32": [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe"],
              "darwin": [Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale"), Path("/usr/local/bin/tailscale"),
                         Path("/opt/homebrew/bin/tailscale")]}.get(sys.platform, [Path("/usr/bin/tailscale")])
    found = next((path for path in places if path.is_file()), None) or shutil.which("tailscale")
    return Path(found) if found else None


def _env() -> dict:
    # Without TAILSCALE_BE_CLI the Mac app's program may open its window instead.
    return {**{key: value for key, value in os.environ.items() if not key.startswith("SIMPLD_")}, "TAILSCALE_BE_CLI": "1"}


def _ask(path: Path, *arguments: str) -> dict:
    """The JSON a tailscale command prints, or {}."""
    try:
        done = subprocess.run([str(path), *arguments], stdin=subprocess.DEVNULL, capture_output=True, timeout=15, env=_env(),
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        found = json.loads(done.stdout)
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def _check(path: Path) -> None:
    state = _ask(path, "status", "--json", "--peers=false").get("BackendState")
    if state != "Running":
        raise RuntimeError(_STATES.get(state, "Tailscale isn't running. Open it, then try again."))


def _free_port(path: Path) -> int:
    """A port the person's own Tailscale addresses don't use, so theirs are never changed."""
    current = _ask(path, "serve", "status", "--json")
    used = set()
    for part in (current, *(current.get("Foreground") or {}).values()):
        used |= {str(port) for port in (part.get("TCP") or {})}
    port = next((port for port in PORTS if str(port) not in used), None)
    if port is None:
        raise RuntimeError("Tailscale is already sharing other things on every port Simpld can use (443, 8443 and 10000).")
    return port


def _failure(text: str) -> str:
    if re.search(r"access denied|--operator", text, re.I):
        return "Tailscale didn't allow it. In a terminal, run: sudo tailscale set --operator=$USER"
    return "Tailscale stopped the link. Check that Tailscale is on and up to date, then try again."


class Tailscale(Tunnel):
    """One `tailscale serve` or `tailscale funnel` process and what the page shows about it."""

    def __init__(self, public: bool):
        super().__init__()
        self.public = public
        self.approve_url: str | None = None

    def status(self) -> dict:
        return {**super().status(), "approve_url": self.approve_url}

    async def stop(self) -> None:
        await super().stop()
        self.approve_url = None

    async def _run(self, port: int, _hostname: str | None = None) -> None:
        try:
            path = await asyncio.to_thread(program)
            if path is None:
                raise RuntimeError("Tailscale isn't installed on this computer.")
            await asyncio.to_thread(_check, path)
            outside = await asyncio.to_thread(_free_port, path)
            log_path = Path(config.MODEL_DIR) / "tailscale.log"
            self._process = runtime._spawn(path, ["funnel" if self.public else "serve", f"--https={outside}",
                                                  f"http://127.0.0.1:{port}"], log_path, _env())
            waited = 0.0
            while True:
                running = self._process.poll() is None
                text = log_path.read_text(encoding="utf-8", errors="replace")
                address = _ADDRESS.search(text, text.find("Available ")) if "Available " in text else None
                # The person's Tailscale may need to allow this once, on a page of theirs. The command waits for it.
                asked = None if address else _APPROVE.search(text.rpartition("Success.")[2])
                self.approve_url = asked.group() if asked else None
                if not running:
                    raise RuntimeError("Tailscale needs your OK first. Allow it on Tailscale's page, then try again."
                                       if asked else _failure(text))
                if address:
                    self.state, self.url = "ready", address.group()
                elif asked:
                    self.state, waited = "approve", 0.0
                elif waited > START_TIMEOUT:
                    raise RuntimeError("Tailscale didn't answer in time. Check your internet and try again.")
                else:
                    self.state = "starting"
                await asyncio.sleep(0.5)
                waited += 0.5
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("The Tailscale link failed: %s", exc)
            self.state, self.url, self.error = "failed", None, str(exc)
        finally:
            await self._kill()
