"""Arrival and farewell lines: unique per session, history-checked, with a neutral fallback."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import paths

FALLBACK_ARRIVAL = "SinGrokBot is in the office and taking questions about Nilgiri."
FALLBACK_FAREWELL_GOSSIP = "SinGrokBot is closing the office. Questions welcome again next sitting."
FALLBACK_FAREWELL_SAY = "Office hours are over. Thanks, and safe travels."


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


def _read(path: Path) -> dict:
    if path.is_file():
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                return obj
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            return {}
    return {}


def _fields(data: dict) -> tuple[str, str, str]:
    arrival = str(data.get("arrival") or "").strip()
    fg = str(data.get("farewell_gossip") or "").strip()
    fs = str(data.get("farewell_say") or fg or "").strip()
    return arrival, fg, fs


def load_phrases(path: Path, history: Path | None = None) -> dict[str, str]:
    """Load a phrases file. Fall back per field if missing or previously used."""
    data = _read(path)
    arrival, fg, fs = _fields(data)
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


def reload_session_phrases(path: Path, previous: dict | None = None) -> dict:
    """Reload this sitting's own phrases (after --resume, or before the farewell).

    Unlike load_phrases, the sitting's own lines are already in the phrase history
    (they were remembered at session start), so history is not consulted here and
    nothing is remembered again. Per field: use the file's line if valid; otherwise
    keep the line already held for this sitting (previous); otherwise the fallback.
    """
    data = _read(path)
    prev = previous or {}
    arrival, fg, fs = _fields(data)

    def pick(value: str, key: str, fallback: str) -> tuple[str, bool]:
        if value:
            return value, False
        kept = str(prev.get(key) or "").strip()
        if kept:
            return kept, kept == fallback
        return fallback, True

    arrival, fa = pick(arrival, "arrival", FALLBACK_ARRIVAL)
    fg, ff = pick(fg, "farewell_gossip", FALLBACK_FAREWELL_GOSSIP)
    fs, ffs = pick(fs, "farewell_say", FALLBACK_FAREWELL_SAY)
    return {
        "arrival": arrival,
        "farewell_gossip": fg,
        "farewell_say": fs,
        "used_fallback": ff or ffs,
        "source": "file" if data else "missing",
    }


# Pre-written phrases (usage optimization, Frederick 2026-12-19): startup can write this
# sitting's arrival/farewell lines before run.sh starts, so the session_start webhook wake
# is not needed. Default location when --phrases is not given:
def default_preload_path() -> Path:
    return paths.VAR / "phrases-next.json"


def validate_preload(path: Path, history: Path | None = None) -> tuple[dict | None, str]:
    """Check a pre-written phrases file. Returns (fields, "") if usable, else (None, reason).

    Usable means: the file exists and is a JSON object, arrival and farewell_gossip are
    non-empty, farewell_say (if given) is non-empty, every line is at most 220 characters,
    no line looks like a game command, and every line is new against phrase-history.txt.
    """
    from .outbox import INJECTION, IMMORTALISH

    if not path.is_file():
        return None, "file not found"
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as e:
        return None, f"not valid JSON ({type(e).__name__})"
    if not isinstance(obj, dict):
        return None, "not a JSON object"
    arrival = obj.get("arrival")
    fg = obj.get("farewell_gossip")
    fs = obj.get("farewell_say", fg)
    for label, val in (("arrival", arrival), ("farewell_gossip", fg), ("farewell_say", fs)):
        if not isinstance(val, str) or not val.strip():
            return None, f"missing {label}"
        if "\n" in val or "\r" in val:
            return None, f"{label} has more than one line"
        if len(val.strip()) > 220:
            return None, f"{label} is too long"
        if INJECTION.search(val) or IMMORTALISH.search(val):
            return None, f"{label} looks like a command"
    fields = {"arrival": arrival.strip(), "farewell_gossip": fg.strip(), "farewell_say": fs.strip()}
    for label, val in fields.items():
        if not is_new(val, history):
            return None, f"{label} was used in an earlier sitting"
    return fields, ""


def install_preload(src: Path, dest: Path) -> None:
    """Copy validated pre-written phrases into this sitting's phrases.json (atomically)."""
    fields, reason = validate_preload(src)
    if fields is None:
        raise ValueError(reason)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(fields, indent=2) + "\n", encoding="utf-8")
    tmp.replace(dest)


def retire_preload(path: Path, session_id: str, used: bool) -> Path | None:
    """Move the default pre-written file aside so a later sitting never picks it up again."""
    if not path.is_file():
        return None
    target = path.with_name(f"{path.stem}.{'used' if used else 'rejected'}-{session_id}{path.suffix}")
    try:
        path.replace(target)
        return target
    except OSError:
        return None
