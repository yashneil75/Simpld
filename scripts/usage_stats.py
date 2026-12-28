"""Add up the public usage counters (backend/usage_counts.py) for the `usage-stats` branch.

usage_stats.py files FOLDER            make the counter files a new `usage-counts` release needs
usage_stats.py update COUNTS FOLDER    COUNTS is {"name": downloads}; updates FOLDER's history.json and README.md
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.usage_counts import MILESTONES, TOKEN_FILES, files  # noqa: E402


def tokens(counts: dict) -> int:
    return sum(counts.get(f"tokens-{2**power}k", 0) * 2**power * 1000 for power in range(TOKEN_FILES))


def since(history: dict, today: str, name: str, start: str) -> int:
    """How much a counter grew from `start` on: against the last count kept before it."""
    before = [day for day in history if day < start]
    return max(history[today].get(name, 0) - (history[max(before)].get(name, 0) if before else 0), 0)


def page(history: dict) -> str:
    today = max(history)
    counts, date = history[today], datetime.fromisoformat(today)
    installed = {system: counts.get(f"installed-{system}", 0) for system in ("windows", "mac", "linux")}
    total, used = sum(installed.values()), tokens(counts)
    monday = (date - timedelta(days=date.weekday())).date().isoformat()
    rows = [("Installs", f"{total:,}"), ("Windows / Mac / Linux", " / ".join(f"{count:,}" for count in installed.values())),
            ("Active this week", f"{since(history, today, 'active-week', monday):,}"),
            ("Active this month", f"{since(history, today, 'active-month', today[:8] + '01'):,}"),
            ("Tokens processed", f"{used:,}"), ("Average tokens per install", f"{used // total if total else 0:,}"),
            *((f"Installs past {name.replace('k', ',000').replace('m', ' million')} tokens", f"{counts.get(f'reached-{name}', 0):,}") for name in MILESTONES)]
    return "\n".join([
        "# Simpld usage", "", f"Updated {today}. Counted anonymously, by copies of Simpld that have usage counts turned on.", "",
        "| | |", "|---|---:|", *(f"| {name} | {value} |" for name, value in rows), "",
        "An install is one copy on one computer, so a person with two computers counts twice. GitHub counts repeats from one",
        "internet connection once for a while, so people who share one can be missed. Tokens are counted in thousands.",
        "The numbers are the download counts of the tiny files in the `usage-counts` release, so anyone can check them, and",
        "anyone could also raise them. Each day's counts are in `history.json`.", ""])


def update(counts: dict, folder: Path) -> None:
    path = folder / "history.json"
    history = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    history[datetime.now(timezone.utc).date().isoformat()] = {name: counts.get(name, 0) for name in files()}
    path.write_text(json.dumps(history, indent=1) + "\n", encoding="utf-8")
    (folder / "README.md").write_text(page(history), encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1] == "files":
        for name in files():
            (Path(sys.argv[2]) / name).write_text("Simpld counts downloads of this file. See backend/usage_counts.py.\n", encoding="utf-8")
    else:
        update(json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")), Path(sys.argv[3]))
