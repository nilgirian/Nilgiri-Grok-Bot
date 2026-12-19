"""Imported first by every keeper test module: keep every unit test out of the real keeper/var/ (2026-12-19).

Some tests build a Keeper whose outbox offset is saved to keeper/var/state/current.json,
and report_error writes keeper/var/state/status.json. Before this guard, running the suite
overwrote the real files (current.json with a test session "s2", status.json with
error=login_failed). Here every var path is pointed at a fresh temporary directory for the
whole test process, and a safety net fails the run if the real var/ changed anyway.
"""
from __future__ import annotations

import atexit
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from singrokbot_keeper import paths  # noqa: E402
from singrokbot_keeper import status as _status  # noqa: E402

REAL_VAR = Path(paths.VAR)
_TEST_VAR = Path(tempfile.mkdtemp(prefix="singrokbot-keeper-tests-"))

paths.VAR = _TEST_VAR
paths.STATE_DIR = _TEST_VAR / "state"
paths.RUN_DIR = _TEST_VAR / "run"
paths.SESSIONS_DIR = _TEST_VAR / "sessions"
paths.PHRASE_HISTORY = _TEST_VAR / "phrase-history.txt"
paths.DELIVERIES = _TEST_VAR / "deliveries.jsonl"
_status.STATUS_PATH = paths.STATE_DIR / "status.json"
TEST_VAR = _TEST_VAR


def _snapshot(root: Path) -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    if not root.exists():
        return out
    for p in root.rglob("*"):
        try:
            st = p.stat()
        except OSError:
            continue
        out[str(p.relative_to(root))] = (st.st_mtime_ns, st.st_size)
    return out


REAL_VAR_BEFORE = _snapshot(REAL_VAR)


def real_var_changes() -> list[str]:
    after = _snapshot(REAL_VAR)
    changed = [k for k in set(REAL_VAR_BEFORE) | set(after) if REAL_VAR_BEFORE.get(k) != after.get(k)]
    return sorted(changed)


def _check_real_var_untouched() -> None:
    changed = real_var_changes()
    if changed:
        print(f"FAIL: unit tests modified the real keeper/var/: {changed}", file=sys.stderr)
        sys.stdout.flush()
        sys.stderr.flush()
        import os
        os._exit(3)


atexit.register(_check_real_var_untouched)
