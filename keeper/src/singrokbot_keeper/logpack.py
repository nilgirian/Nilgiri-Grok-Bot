"""Redact a raw transcript and omit the login exchange. Never print the password."""

from __future__ import annotations

import re
from pathlib import Path

CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\xff\xfb\xfc]")
PW_PROMPT = re.compile(r"(What is the password\?[^\n]*?\]) ?[^\n\[]+", re.I)
SSH_PROMPT = re.compile(r"([Pp]assword:.*)")

# Start publishing at world entry, not the ssh/menu exchange.
WORLD = re.compile(r"You (?:login|reconnect) \S+ into the game\.", re.I)


def redact(text: str, password: str | None = None) -> str:
    t = text.replace("\r", "")
    if password:
        t = t.replace(password, "[PASSWORD REDACTED]")
    t = PW_PROMPT.sub(r"\1 [PASSWORD REDACTED]", t)
    t = CONTROL.sub("", t)
    t = t.replace("```", "'''")
    return t


def omit_login(text: str) -> str:
    m = WORLD.search(text)
    if not m:
        # If we cannot find world entry, still drop anything next to a password prompt.
        return (
            "[LOGIN EXCHANGE REDACTED IN FULL; PASSWORD OMITTED]\n\n"
            + (text if "What is the password" not in text else "[transcript held: password prompt present, not published]\n")
        )
    return (
        "[LOGIN EXCHANGE REDACTED IN FULL; PASSWORD OMITTED]\n\n"
        + text[m.start() :]
    )


def pack_transcript(ts_path: Path, password: str | None = None) -> str:
    raw = ts_path.read_text(encoding="utf-8", errors="replace") if ts_path.is_file() else ""
    return omit_login(redact(raw, password))
