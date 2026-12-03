"""Parse `who` output. Names only; ignore titles and the bot's own row for follow-ups."""

from __future__ import annotations

import re

from .paths import LOGIN_NAME

ROW = re.compile(r"^\[[^\]]+\]\s+(\S+)\b")
VISIBLE = re.compile(r"Visible players:\s+(\d+|\d+ mighty)", re.I)
UNKNOWN = re.compile(r"Unknown players:\s+(\d+)", re.I)


def parse_who(text: str) -> dict:
    names: list[str] = []
    visible = None
    unknown = None
    for raw in text.splitlines():
        line = raw.replace("\r", "").strip()
        # Drop leading timestamps / prompts.
        line = re.sub(r"^(?:<[^>]*>\s*)?(?:\[\d{2}:\d{2}:\d{2}\]\s*)?", "", line)
        m = ROW.match(line)
        if m:
            names.append(m.group(1))
            continue
        v = VISIBLE.search(line)
        if v:
            tok = v.group(1)
            visible = 1 if "mighty" in tok else int(tok)
        u = UNKNOWN.search(line)
        if u:
            unknown = int(u.group(1))
    others = [n for n in names if n.lower() != LOGIN_NAME.lower()]
    return {"names": names, "others": others, "visible": visible, "unknown": unknown}
