"""Read-only pending-follow-up list from the answers files, minus local deliveries."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import paths

HEADING = re.compile(r"^###\s+\d+\.\s+([A-Za-z][\w'-]*)\s+[—-]")
# Alternate: "### Name —" without a number
HEADING2 = re.compile(r"^###\s+([A-Za-z][\w'-]*)\s+[—-]")


def _headings(text: str) -> list[str]:
    names: list[str] = []
    for line in text.splitlines():
        m = HEADING.match(line) or HEADING2.match(line)
        if m:
            name = m.group(1)
            if name.lower() not in {n.lower() for n in names}:
                names.append(name)
    return names


def pending_from_answers(answers_dir: Path | None = None) -> list[str]:
    answers_dir = answers_dir or paths.ANSWERS_DIR
    names: list[str] = []
    if not answers_dir.is_dir():
        return names
    for path in sorted(answers_dir.glob("answers-*.md")) + sorted(answers_dir.glob("bug-outcomes-*.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for n in _headings(text):
            if n.lower() not in {x.lower() for x in names}:
                names.append(n)
    return names


def delivered_players(path: Path | None = None) -> set[str]:
    path = path or paths.DELIVERIES
    done: set[str] = set()
    if not path.is_file():
        return done
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        p = obj.get("player")
        if isinstance(p, str) and p.strip():
            done.add(p.strip().lower())
    return done


def still_pending(answers_dir: Path | None = None, deliveries: Path | None = None) -> list[str]:
    done = delivered_players(deliveries)
    return [n for n in pending_from_answers(answers_dir) if n.lower() not in done]


def record_delivery(player: str, session_id: str, when_pt: str, note: str = "", path: Path | None = None) -> None:
    path = path or paths.DELIVERIES
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {"player": player, "session_id": session_id, "when_pt": when_pt, "note": note}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
