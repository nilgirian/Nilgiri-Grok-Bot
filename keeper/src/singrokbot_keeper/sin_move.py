"""Sin-only movement allowlist. Approved by Frederick, 3 Dec 2026."""

from __future__ import annotations

import re

ALLOWED_COMMANDS = (
    "look",
    "north",
    "south",
    "east",
    "west",
    "up",
    "down",
    "open door",
)

# One at a time, from the Temple of Midgaard to room 70.
TEMPLE_TO_OFFICE = (
    "south",
    "south",
    "south",
    "south",
    "south",
    "south",
    "west",
    "south",
    "open door",
    "east",
    "east",
)

OFFICE_HINTS = ("singrokbot's office", "singrokbot office")
RUSS_HINTS = ("russ' house", "russ house")
TEMPLE_HINTS = ("temple of midgaard",)

COME = re.compile(
    r"^\s*(?:please\s+)?(?:you\s+can\s+)?(?:come|go|walk|move|head)\s+"
    r"(?P<dir>north|south|east|west|up|down)\s*\.?\s*$",
    re.I,
)
BARE_DIR = re.compile(r"^\s*(?P<dir>north|south|east|west|up|down|look)\s*\.?\s*$", re.I)
BACK_OFFICE = re.compile(
    r"^\s*(?:please\s+)?(?:you\s+can\s+)?(?:go\s+)?back\s+to\s+your\s+office\b"
    r"|^\s*(?:please\s+)?go\s+to\s+your\s+office\b"
    r"|^\s*(?:please\s+)?return\s+to\s+(?:your\s+)?office\b",
    re.I,
)
COME_WEST = re.compile(r"^\s*come\s+west\b", re.I)


def is_sin_movement(text: str) -> bool:
    t = text.strip()
    if not t:
        return False
    if BACK_OFFICE.search(t) or COME_WEST.search(t) or COME.match(t) or BARE_DIR.match(t):
        return True
    return False


def commands_for(text: str, look_text: str = "") -> list[str]:
    """Map Sin's words to allowed commands. Empty if nothing we can do."""
    t = text.strip()
    loc = look_text.lower()
    if BACK_OFFICE.search(t) or re.search(r"go\s+back\s+to\s+your\s+office", t, re.I):
        if any(h in loc for h in OFFICE_HINTS):
            return ["look"]
        if any(h in loc for h in RUSS_HINTS):
            return ["east"]
        if any(h in loc for h in TEMPLE_HINTS) or "temple square" in loc:
            return list(TEMPLE_TO_OFFICE)
        # Unknown room: look, then east (office is east of Russ' House).
        return ["look", "east"]
    m = COME.match(t) or BARE_DIR.match(t)
    if m:
        d = m.group("dir").lower()
        return [d]
    if COME_WEST.search(t):
        return ["west"]
    return []


def allowed(command: str) -> bool:
    return command.strip().lower() in ALLOWED_COMMANDS
