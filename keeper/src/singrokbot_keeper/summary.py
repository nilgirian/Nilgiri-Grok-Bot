"""Fill the published-log Summary from a template. No model call."""

from __future__ import annotations

import json
from pathlib import Path


def render(
    *,
    session_id: str,
    login_pt: str,
    exit_pt: str,
    deadline_pt: str,
    online: list[str],
    events: list[dict],
    deliveries: list[dict],
    still_pending: list[str],
    bugs: list[dict],
    drops: list[str],
    bugs_md_lines: list[str] | None = None,
    exit_note: str,
    phrases: dict,
    used_fallback: bool,
) -> str:
    qa_lines = []
    for ev in events:
        if ev.get("type") not in {"wake", "reply", "sin_move"}:
            continue
        if ev.get("type") == "reply":
            continue
        kind = ev.get("kind") or ev.get("type")
        player = ev.get("player") or "?"
        text = (ev.get("text") or "").replace("\n", " ").strip()
        if len(text) > 180:
            text = text[:177] + "..."
        replies = ev.get("replies") or []
        reply = ""
        if replies:
            reply = " Replied: " + " / ".join(replies)[:240]
        qa_lines.append(f"- {player} ({kind}, {ev.get('channel') or 'n/a'}): {text}{reply}")
    if not qa_lines:
        qa_lines = ["- None recorded."]

    deliv = []
    for d in deliveries:
        deliv.append(f"- {d.get('player')}: {d.get('note') or 'delivered'} ({d.get('when_pt') or session_id})")
    if not deliv:
        deliv = ["- None this session."]
    pending = ", ".join(still_pending) if still_pending else "none"

    bugs_md_lines = list(bugs_md_lines or [])
    bug_lines = []
    for b in bugs:
        bug_lines.append(
            f"- UNVERIFIED, {b.get('player') or '?'}: {(b.get('text') or '')[:200]}"
        )
    for line in bugs_md_lines:
        line = line.strip()
        if line and line.lstrip("- ").strip():
            entry = line if line.startswith("- ") else f"- {line}"
            if entry not in bug_lines:
                bug_lines.append(entry)
    if not bug_lines:
        bug_lines = ["- None."]

    drop_txt = "\n".join(f"- {d}" for d in drops) if drops else "- None."
    fallback_note = " Fallback arrival/farewell lines were used." if used_fallback else ""

    return f"""# SinGrokBot session {session_id}

## Summary
- Session window (PT): logged in at {login_pt}; deadline {deadline_pt}; exit {exit_pt}. Info-only office hours in SinGrokBot's Office (room 70 / zone 99). Tells were left open (notell was not turned on).{fallback_note}
- Who was seen on `who`: {', '.join(online) if online else 'not recorded'}.
- Questions and other wakes (filled from the keeper event log, not written by a model):
{chr(10).join(qa_lines)}
- Follow-ups delivered:
{chr(10).join(deliv)}
- Still pending: {pending}.
- Exit: {exit_note}

## Bug reports (unverified player observations)
{chr(10).join(bug_lines)}

## Drops and reconnects
{drop_txt}

## Cost
- This sitting used the no-AI keeper script for login, idle time, exit, and the log commit. Model tokens were spent only on webhook routine wakes. Token counts are not measured here; record them from the routine runs after the sitting.

## Transcript
Timestamps in square brackets are PT (America/Los_Angeles, box-local). The ssh and game login exchanges are omitted; no password appears in this log.

"""


def load_jsonl(path: Path) -> list[dict]:
    rows = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows
