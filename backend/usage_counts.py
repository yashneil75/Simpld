"""Anonymous usage counts, kept by GitHub's own download counters.

The repository has a pre-release tagged `usage-counts` with tiny files named after what they count. Fetching one
adds 1 to its public download count, and that is all the app ever does: it sends no ID, no version and no content, so
nothing ties two counts to the same copy. .github/workflows/usage-stats.yml adds the counts up once a day.

A copy counts itself once, then at most once a day: that it was used that day, week and month, and the tokens
processed since last time, in thousands. Nothing is counted before the person has seen the notice, when it is off in
Settings → General, when DO_NOT_TRACK is set, or by a copy run from source.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime, timezone

import requests

log = logging.getLogger("simpld.usage_counts")

BASE = "https://github.com/yashneil75/Simpld/releases/download/usage-counts/"
SYSTEM = {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")
# tokens-1k, tokens-2k, tokens-4k …: a day's tokens are the sum of the files fetched, each at most once.
TOKEN_FILES = 18
# Copies that have processed this many thousands of tokens in all.
MILESTONES = {"10k": 10, "100k": 100, "1m": 1_000, "10m": 10_000, "100m": 100_000}


def _read(store, key: str, default):
    saved = store.setting(key)
    return default if saved is None else json.loads(saved)


def allowed(store) -> bool:
    return (_read(store, "usage_counts", True) is True and _read(store, "usage_notice", False) is True
            and os.environ.get("DO_NOT_TRACK", "0") in ("", "0"))


def _add(name: str) -> None:
    requests.get(BASE + name, timeout=15, headers={"User-Agent": "Simpld"}).raise_for_status()


def count_if_due(store) -> bool:
    """Whether today's counts are done."""
    now = datetime.now(timezone.utc)
    year, week, _ = now.isocalendar()
    today = {"day": now.date().isoformat(), "week": f"{year}-{week}", "month": f"{now:%Y-%m}"}
    done = _read(store, "usage_counted", {})
    if not allowed(store):
        return False
    if done.get("day") == today["day"]:
        return True

    def add(name: str, **after) -> None:
        # Kept after each one, so a dropped connection never counts the same thing twice.
        _add(name)
        done.update(after)
        store.set_setting("usage_counted", json.dumps(done))

    try:
        if not done.get("installed"):
            add(f"installed-{SYSTEM}", installed=True)
        total = sum(day["prompt"] + day["output"] for day in store.usage()) // 1000
        new = min(max(total - done.get("tokens", 0), 0), 2**TOKEN_FILES - 1)
        for power in range(TOKEN_FILES):
            if new >> power & 1:
                add(f"tokens-{2**power}k", tokens=done.get("tokens", 0) + 2**power)
        for name, thousands in MILESTONES.items():
            if total >= thousands and name not in done.get("reached", []):
                add(f"reached-{name}", reached=[*done.get("reached", []), name])
        for period in ("month", "week", "day"):  # the day last: it marks today as done
            if done.get(period) != today[period]:
                add(f"active-{period}", **{period: today[period]})
    except requests.RequestException as exc:
        log.info("The usage counts weren't added (%s).", type(exc).__name__)
        return False
    return True


def run(store) -> None:
    """Runs in a thread for as long as the app does."""
    if not getattr(sys, "frozen", False):
        return
    while True:
        time.sleep(60)
        try:
            done = count_if_due(store)
        except Exception:  # noqa: BLE001 - never worth troubling the person about
            log.exception("The usage counts failed.")
            done = True
        time.sleep(3600 if done else 600)


def files() -> list[str]:
    """Every counter the release needs."""
    return [*(f"installed-{system}" for system in ("windows", "mac", "linux")),
            *(f"active-{period}" for period in ("day", "week", "month")),
            *(f"tokens-{2**power}k" for power in range(TOKEN_FILES)), *(f"reached-{name}" for name in MILESTONES)]
