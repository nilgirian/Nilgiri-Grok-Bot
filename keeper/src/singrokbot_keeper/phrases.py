"""Arrival and farewell lines: unique per session, history-checked, with a neutral fallback."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import paths

FALLBACK_ARRIVAL = "SinGrokBot is in the office and taking questions about Nilgiri."
FALLBACK_FAREWELL_GOSSIP = "SinGrokBot is closing the office. Questions welcome again next sitting."
FALLBACK_FAREWELL_SAY = "Office hours are over. Thanks, and safe travels."
RECONNECT = "SinGrokBot is back in the office after a drop. Questions welcome."


def _norm(s: str) -> str:
    s = s.strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s


def history_set(path: Path | None = None) -> set[str]:
    path = path or paths.PHRASE_HISTORY
    if not path.is_file():
        return set()
    return {_norm(x) for x in path.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()}


def remember(lines: list[str], path: Path | None = None) -> None:
    path = path or paths.PHRASE_HISTORY
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = history_set(path)
    with path.open("a", encoding="utf-8") as f:
        for line in lines:
            n = _norm(line)
            if n and n not in existing:
                f.write(line.strip() + "\n")
                existing.add(n)


def is_new(line: str, path: Path | None = None) -> bool:
    if not line or not line.strip():
        return False
    return _norm(line) not in history_set(path)


def load_phrases(path: Path, history: Path | None = None) -> dict[str, str]:
    """Load a phrases file. Fall back per field if missing or previously used."""
    data = {}
    if path.is_file():
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                data = obj
        except (json.JSONDecodeError, OSError):
            data = {}
    arrival = str(data.get("arrival") or "").strip()
    fg = str(data.get("farewell_gossip") or "").strip()
    fs = str(data.get("farewell_say") or fg or "").strip()
    used_fallback = False
    if not is_new(arrival, history):
        arrival = FALLBACK_ARRIVAL
        used_fallback = True
    if not is_new(fg, history):
        fg = FALLBACK_FAREWELL_GOSSIP
        used_fallback = True
    if not is_new(fs, history):
        fs = FALLBACK_FAREWELL_SAY
        used_fallback = True
    # If the generated lines collided with history, still remember the fallbacks only if new.
    remember([arrival, fg, fs], history)
    return {
        "arrival": arrival,
        "farewell_gossip": fg,
        "farewell_say": fs,
        "used_fallback": used_fallback,
        "source": "file" if data else "missing",
    }
