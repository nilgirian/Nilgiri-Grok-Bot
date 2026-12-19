"""Validate and apply routine outbox JSON lines."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .sin_move import allowed as move_allowed

CHANNELS = frozenset({"tell", "gossip", "say", "look", "move", "phrases", "noop", "skip"})
# Intentional no-reply ack (2026-12-19): clears a pending wake without sending anything.
NOOP_CHANNELS = frozenset({"noop", "skip"})
MAX_LEN = 230
MAX_PARTS = 6
INJECTION = re.compile(
    r"(?i)(?:^|[\n\r])\s*(?:quit|encamp|environment\b|%\w+|pass(?:word)?\s*[:=])"
)
IMMORTALISH = re.compile(r"(?i)(?:^|[\n\r])\s*%(?:select|show|explain|describe|set|goto|stat|advance)\b")


class OutboxError(ValueError):
    pass


def split_text(text: str, limit: int = MAX_LEN, parts: int = MAX_PARTS) -> list[str]:
    t = text.strip()
    out: list[str] = []
    while t and len(out) < parts:
        if len(t) <= limit:
            out.append(t)
            t = ""
            break
        chunk = t[:limit]
        if " " in chunk:
            chunk = chunk.rsplit(" ", 1)[0]
        if not chunk:
            raise OutboxError("cannot split text at the length cap")
        out.append(chunk)
        t = t[len(chunk) :].lstrip()
    if t:
        raise OutboxError(f"text exceeds {parts} lines of {limit} characters")
    return out


def _require_str(obj: dict, key: str) -> str:
    v = obj.get(key)
    if not isinstance(v, str) or not v.strip():
        raise OutboxError(f"missing or empty {key!r}")
    return v


@dataclass
class OutboxItem:
    channel: str
    text: str = ""
    to: str | None = None
    command: str | None = None
    authorized_by: str | None = None
    session_id: str | None = None
    arrival: str | None = None
    farewell_gossip: str | None = None
    farewell_say: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    wake_id: str | None = None
    reason: str | None = None

    def game_lines(self) -> list[str]:
        """Commands to send in-game. Empty for phrases and noop/skip."""
        if self.channel in {"phrases", "noop"}:
            return []
        if self.channel == "look":
            return ["look"]
        if self.channel == "move":
            assert self.command
            return [self.command]
        parts = split_text(self.text)
        if self.channel == "tell":
            if not self.to:
                raise OutboxError("tell requires 'to'")
            return [f"tell {self.to} {p}" for p in parts]
        return [f"{self.channel} {p}" for p in parts]


def validate(obj: Any, *, session_id: str | None = None) -> OutboxItem:
    if not isinstance(obj, dict):
        raise OutboxError("outbox line must be a JSON object")
    channel = obj.get("channel") or obj.get("cmd")
    if channel not in CHANNELS:
        raise OutboxError(f"channel {channel!r} is not allowed")
    if session_id and obj.get("session_id") and obj["session_id"] != session_id:
        raise OutboxError("session_id does not match the current session")

    if channel in NOOP_CHANNELS:
        # {"session_id": "<id>", "channel": "noop", "wake_id": "w3", "reason": "..."}
        # "skip" is an alias; "noop" is canonical. text is not required and never sent.
        wid = obj.get("wake_id")
        if wid is not None and not isinstance(wid, (str, int)):
            raise OutboxError("wake_id must be a string")
        if isinstance(wid, str):
            wid = wid.strip() or None
        elif wid is not None:
            wid = str(wid)
        reason = obj.get("reason")
        if reason is not None and not isinstance(reason, str):
            raise OutboxError("reason must be a string")
        return OutboxItem(
            channel="noop",
            session_id=obj.get("session_id"),
            raw=obj,
            wake_id=wid,
            reason=(reason.strip()[:200] or None) if isinstance(reason, str) else None,
        )

    if channel == "phrases":
        arrival = _require_str(obj, "arrival")
        fg = _require_str(obj, "farewell_gossip")
        fs = obj.get("farewell_say") or fg
        if not isinstance(fs, str) or not fs.strip():
            raise OutboxError("missing farewell_say")
        for label, val in (("arrival", arrival), ("farewell_gossip", fg), ("farewell_say", fs)):
            if INJECTION.search(val) or IMMORTALISH.search(val):
                raise OutboxError(f"{label} looks like a command")
            if len(val) > 220:
                raise OutboxError(f"{label} is too long")
        return OutboxItem(
            channel="phrases",
            session_id=obj.get("session_id"),
            arrival=arrival.strip(),
            farewell_gossip=fg.strip(),
            farewell_say=str(fs).strip(),
            raw=obj,
        )

    if channel == "look":
        return OutboxItem(channel="look", session_id=obj.get("session_id"), raw=obj)

    if channel == "move":
        command = (obj.get("command") or obj.get("direction") or obj.get("text") or "").strip().lower()
        auth = (obj.get("authorized_by") or obj.get("requester") or "").strip()
        if auth.lower() != "sin":
            raise OutboxError("move is allowed only when authorized_by is Sin")
        if not move_allowed(command):
            raise OutboxError(f"move command {command!r} is not on the allowlist")
        return OutboxItem(
            channel="move",
            command=command,
            authorized_by="Sin",
            session_id=obj.get("session_id"),
            raw=obj,
        )

    text = _require_str(obj, "text")
    if INJECTION.search(text) or IMMORTALISH.search(text):
        raise OutboxError("text looks like a command or a secret")
    to = obj.get("to") or obj.get("player")
    if channel == "tell":
        if not isinstance(to, str) or not to.strip():
            raise OutboxError("tell requires 'to'")
        to = to.strip()
        if re.search(r"[\s;\"']", to) or to.lower() in {"all", "sinmuse", "sinmusebot"}:
            raise OutboxError(f"tell target {to!r} is not allowed")
    else:
        to = None
    # Force split now so overlong text fails closed.
    split_text(text)
    wid = obj.get("wake_id")
    if wid is not None and not isinstance(wid, (str, int)):
        raise OutboxError("wake_id must be a string")
    return OutboxItem(channel=channel, text=text.strip(), to=to, session_id=obj.get("session_id"), raw=obj,
                      wake_id=(str(wid).strip() or None) if wid is not None else None)


def parse_line(line: str, *, session_id: str | None = None) -> OutboxItem:
    line = line.strip()
    if not line:
        raise OutboxError("empty line")
    try:
        obj = json.loads(line)
    except json.JSONDecodeError as e:
        raise OutboxError(f"invalid JSON: {e}") from e
    return validate(obj, session_id=session_id)


class Outbox:
    def __init__(self, path: Path, session_id: str | None = None):
        self.path = path
        self.session_id = session_id
        self._offset = 0
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
        # Offset persistence (2026-12-12): the keeper state owns the offset.
        self._offset_path = path.with_name(path.name + ".offset")
        self._on_offset = None

    def set_start(self, saved: int | None, resume: bool) -> None:
        """Fresh sitting: start at 0. Resume: start at the saved offset, or at the END of the
        file when nothing is saved. A resume never starts from 0 by default."""
        size = self.path.stat().st_size
        if saved is not None and 0 <= saved <= size:
            self._offset = saved
        elif resume:
            self._offset = size
        else:
            self._offset = 0

    def _save_offset(self) -> None:
        try:
            self._offset_path.write_text(str(self._offset))
        except OSError:
            pass
        if self._on_offset:
            try:
                self._on_offset(self._offset)
            except Exception:
                pass

    def append_raw(self, obj: dict) -> None:
        line = json.dumps(obj, ensure_ascii=False)
        validate(obj, session_id=self.session_id)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def read_new(self) -> list[tuple[OutboxItem | None, str, str | None]]:
        """Return (item or None, raw line, error). Advances the offset past each line."""
        data = self.path.read_text(encoding="utf-8", errors="replace")
        chunk = data[self._offset :]
        if not chunk:
            return []
        lines = chunk.splitlines(keepends=True)
        # Keep a trailing partial line unconsumed.
        if lines and not lines[-1].endswith("\n"):
            partial = lines.pop()
        else:
            partial = ""
        consumed = sum(len(x) for x in lines)
        results = []
        for raw in lines:
            s = raw.strip()
            if not s:
                continue
            try:
                results.append((parse_line(s, session_id=self.session_id), s, None))
            except OutboxError as e:
                results.append((None, s, str(e)))
        self._offset += consumed
        self._save_offset()
        return results


# --- per-sitting dedupe of tells (2026-12-06) -------------------------------------
_STOP = frozenset("""a an and are as at be but by can for from has have he her him his i if in into is it its
me my no not of on or our she so that the their them then there they this to up us was we were what when
which who will with you your use until it's about got just also""".split())


def _tokens(text: str) -> frozenset[str]:
    words = re.findall(r"[a-z0-9']+", text.lower())
    out = set()
    for w in words:
        w = w.strip("'")
        if len(w) < 3 or w in _STOP:
            continue
        if w.endswith("s") and len(w) > 4:
            w = w[:-1]
        out.add(w)
    return frozenset(out)


class TellDeduper:
    """Drop a tell to a player when it repeats what that player already got this sitting.

    A tell counts as a repeat when at least `threshold` of the smaller message's content
    words also appear in an earlier tell to the same player (overlap coefficient), or the
    texts are identical. Recipient names are ignored in the comparison.
    """

    def __init__(self, threshold: float = 0.4):
        self.threshold = threshold
        self._sent: dict[str, list[frozenset[str]]] = {}

    def remember(self, to: str, text: str) -> None:
        self._sent.setdefault(to.lower(), []).append(_tokens(_strip_name(text, to)))

    def is_repeat(self, to: str, text: str) -> bool:
        new = _tokens(_strip_name(text, to))
        if not new:
            return False
        for old in self._sent.get(to.lower(), []):
            if not old:
                continue
            inter = len(new & old)
            if inter / min(len(new), len(old)) >= self.threshold:
                return True
        return False


def _strip_name(text: str, to: str) -> str:
    return re.sub(rf"(?i)\b{re.escape(to)}\b[:,]?", " ", text)
