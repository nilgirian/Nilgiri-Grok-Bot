"""One-line sitting health, with no secrets. Used by run.sh --status."""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import paths
from .session_state import format_pt, load as load_state, now_epoch, pid_alive

STATUS_PATH = paths.STATE_DIR / "status.json"

# Values --status may print. Never include secrets, URLs with tokens, or passwords.
OK = {"idle", "starting", "up", "exited", "published"}
BAD = {"error", "dead"}


def write(status: str, **fields) -> None:
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"status": status, "updated_pt": format_pt(), "pid": os.getpid(), **fields}
    # Drop empty or secret-looking keys.
    clean = {k: v for k, v in payload.items() if v is not None and k.lower() not in {"password", "secret", "token"}}
    tmp = STATUS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(clean, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(STATUS_PATH)


def read() -> dict:
    if not STATUS_PATH.is_file():
        return {}
    try:
        obj = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _line(data: dict) -> str:
    keys = (
        "status",
        "session",
        "pid",
        "alive",
        "world",
        "office",
        "remaining_s",
        "error",
        "log_repo",
        "updated_pt",
    )
    parts = []
    for k in keys:
        if k in data and data[k] not in (None, ""):
            parts.append(f"{k}={data[k]}")
    return " ".join(parts) if parts else "status=idle"


def snapshot() -> tuple[str, int]:
    """Return (health line, exit code). Exit 1 for dead or error."""
    st = load_state()
    data = read()
    if st is None and not data:
        return "status=idle", 0

    session = (st.session_id if st else None) or data.get("session") or data.get("session_id")
    pid = data.get("pid") or (st.pid if st else None)
    alive = bool(pid and pid_alive(int(pid)))
    remaining = int(st.remaining_seconds()) if st and not st.overdue() else 0
    if st and st.overdue():
        remaining = 0

    status = data.get("status") or "idle"
    # A sitting that should still be running, but whose process is gone, is dead.
    in_progress = bool(st and not st.overdue() and not st.exit_started and not st.published)
    if in_progress and not alive:
        status = "dead"
        error = data.get("error") or "process_gone"
    else:
        error = data.get("error")

    world = data.get("world")
    if world is None and st is not None:
        world = "yes" if st.world_entered else "no"
    office = data.get("office")

    line = _line(
        {
            "status": status,
            "session": session,
            "pid": pid if pid else None,
            "alive": "yes" if alive else "no",
            "world": world if world in {"yes", "no"} or world is None else world,
            "office": office,
            "remaining_s": remaining if st else data.get("remaining_s"),
            "error": error,
            "log_repo": data.get("log_repo"),
            "updated_pt": data.get("updated_pt"),
        }
    )
    code = 1 if status in BAD or (in_progress and not alive) else 0
    return line, code
