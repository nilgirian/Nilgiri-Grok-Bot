"""Persisted session state for in-sitting reconnects and --status."""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from . import paths


def now_epoch() -> float:
    return time.time()


def format_pt(epoch: float | None = None) -> str:
    return time.strftime("%Y-%m-%d %I:%M:%S %p PT", time.localtime(epoch if epoch is not None else time.time()))


def session_id_from(epoch: float | None = None) -> str:
    return time.strftime("%Y-%m-%d_%H%M-PT", time.localtime(epoch if epoch is not None else time.time()))


@dataclass
class SessionState:
    session_id: str
    login_epoch: float
    deadline_epoch: float
    hours: float
    pid: int
    world_entered: bool = False
    reconnected: bool = False
    drops: int = 0
    phrases_ready: bool = False
    exit_started: bool = False
    log_written: bool = False
    published: bool = False
    commit: str = ""
    last_who: list[str] | None = None
    followups_fired: list[str] | None = None
    outbox_offset: int | None = None
    reconnect_gossip_sent: bool = False

    def remaining_seconds(self) -> float:
        return max(0.0, self.deadline_epoch - now_epoch())

    def overdue(self) -> bool:
        return now_epoch() >= self.deadline_epoch

    def deadline_pt(self) -> str:
        return format_pt(self.deadline_epoch)

    def login_pt(self) -> str:
        return format_pt(self.login_epoch)

    def to_json(self) -> dict:
        d = asdict(self)
        return d


def state_path() -> Path:
    return paths.STATE_DIR / "current.json"


def load() -> SessionState | None:
    p = state_path()
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return SessionState(**{k: d[k] for k in SessionState.__dataclass_fields__ if k in d})
    except (json.JSONDecodeError, TypeError, OSError):
        return None


def save(state: SessionState) -> None:
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    p = state_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state.to_json(), indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)


def clear() -> None:
    p = state_path()
    if p.is_file():
        p.unlink()


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def session_dir(session_id: str) -> Path:
    d = paths.SESSIONS_DIR / session_id
    d.mkdir(parents=True, exist_ok=True)
    return d
