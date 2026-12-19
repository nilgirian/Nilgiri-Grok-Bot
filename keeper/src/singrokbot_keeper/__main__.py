"""CLI: run.sh forwards here. Live login happens only for --hours / --resume."""

from __future__ import annotations

import argparse
import os
import signal
import sys
from pathlib import Path

from . import paths
from . import status as health
from .check_outbox import run as run_outbox_checks
from .config import load
from .dry_parse import default_dirs, format_report, run as run_dry_parse
from .session_state import (
    SessionState,
    format_pt,
    load as load_state,
    now_epoch,
    save,
    session_id_from,
)


def _die(msg: str, code: int = 1) -> None:
    print(msg, file=sys.stderr)
    raise SystemExit(code)


def cmd_dry_parse(args: argparse.Namespace) -> int:
    dirs = [Path(p) for p in args.paths] if args.paths else default_dirs()
    result = run_dry_parse(dirs)
    print(format_report(result))
    return 0


def cmd_check_outbox(_args: argparse.Namespace) -> int:
    passed, nfail, failed = run_outbox_checks()
    print(f"outbox checks: {passed} passed, {nfail} failed")
    for line in failed:
        print(line, file=sys.stderr)
    return 1 if nfail else 0


def cmd_status(_args: argparse.Namespace) -> int:
    line, code = health.snapshot()
    print(line)
    return code


def _require_live(cfg) -> None:
    if cfg.require_webhook_for_live and not cfg.webhook_configured():
        _die(
            "Refusing to start a live sitting: webhook URL and secret are not configured. "
            "Set SINGROKBOT_WEBHOOK_URL and SINGROKBOT_WEBHOOK_SECRET (or the files in config.toml). "
            "See keeper/config.example.toml and keeper/README.md."
        )
    if not Path(cfg.game_password_file).is_file():
        _die("Refusing to start: game password file is missing.")
    if not cfg.ssh_password():
        _die(
            "Refusing to start: SSH password is not configured. "
            "Set SINGROKBOT_SSH_PASSWORD or the file named in config.toml."
        )


def cmd_hours(args: argparse.Namespace) -> int:
    cfg = load()
    cfg.quiet_test = bool(getattr(args, "quiet_test", False))
    if cfg.quiet_test:
        args.allow_unconfigured = True
    if not args.allow_unconfigured:
        _require_live(cfg)
    hours = float(args.hours)
    login_epoch = now_epoch()
    st = SessionState(
        session_id=session_id_from(login_epoch),
        login_epoch=login_epoch,
        deadline_epoch=login_epoch + hours * 3600,
        hours=hours,
        pid=os.getpid(),
    )
    paths.VAR.mkdir(parents=True, exist_ok=True)
    run_dir = paths.RUN_DIR
    run_dir.mkdir(parents=True, exist_ok=True)
    for name in ("out.log", "ts.log", "outbox.jsonl"):
        (run_dir / name).write_text("", encoding="utf-8")
    save(st)
    health.write(
        "starting",
        session=st.session_id,
        world="no",
        office="no",
        remaining_s=int(st.remaining_seconds()),
        log_repo=cfg.log_repo_resolved(),
    )
    return _run_live(cfg, st, resume=False, phrases_arg=getattr(args, "phrases", None))


def cmd_stop(args: argparse.Namespace) -> int:
    """Deliberately stop the running keeper without a keeper_error alert. Leaves --resume possible."""
    import signal as _sig
    import time as _time
    st = load_state()
    if st is None or not st.pid:
        print("No keeper pid in saved state.")
        return 1
    pid = int(st.pid)
    try:
        os.kill(pid, 0)
    except OSError:
        print(f"Keeper pid {pid} is not running.")
        return 1
    paths.RUN_DIR.mkdir(parents=True, exist_ok=True)
    (paths.RUN_DIR / "deliberate-stop").write_text("1\n")
    os.kill(pid, _sig.SIGTERM)
    for _ in range(50):
        _time.sleep(0.2)
        try:
            os.kill(pid, 0)
        except OSError:
            print(f"Keeper pid {pid} stopped cleanly (no keeper_error). Resume with: run.sh --resume")
            return 0
    print(f"Keeper pid {pid} did not exit within 10 s.")
    return 1


def cmd_resume(args: argparse.Namespace) -> int:
    """Manual only. The schedule must not call this to auto-restart a dead sitting."""
    cfg = load()
    cfg.quiet_test = bool(getattr(args, "quiet_test", False))
    if cfg.quiet_test:
        args.allow_unconfigured = True
    if not getattr(args, "allow_unconfigured", False):
        _require_live(cfg)
    st = load_state()
    if st is None:
        _die("No persisted session state to resume.")
    if st.overdue() and not st.log_written:
        print("Deadline has passed; will try an orderly publish if a transcript exists.", file=sys.stderr)
    st.pid = os.getpid()
    save(st)
    return _run_live(cfg, st, resume=True)


def _run_live(cfg, st: SessionState, *, resume: bool, phrases_arg: str | None = None) -> int:
    # Imported here so dry-parse/check-outbox do not load pexpect paths unnecessarily.
    from .keeper import Keeper
    from .mud import read_game_password

    run_dir = paths.RUN_DIR
    run_dir.mkdir(parents=True, exist_ok=True)
    k = Keeper(cfg, st, run_dir, resume=resume)
    stopping = {"done": False}

    def _on_signal(signum, _frame):
        if stopping["done"]:
            return
        stopping["done"] = True
        name = signal.Signals(signum).name
        marker = run_dir / "deliberate-stop"
        if marker.exists():
            # Deliberate stop (run.sh --stop): clean and silent, no keeper_error. --resume still works.
            try:
                marker.unlink()
            except OSError:
                pass
            try:
                k._event(type="stopped", reason="deliberate", detail=name)
                k._health("stopped", office=None)
            except Exception:
                pass
        else:
            try:
                k.report_error("interrupted", name)
            except Exception:
                pass
        try:
            k.mud.close()
        except Exception:
            pass
        raise SystemExit(1)

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    ssh_pw = cfg.ssh_password()
    game_pw = read_game_password(Path(cfg.game_password_file))
    try:
        k.login(ssh_password=ssh_pw or "", game_password=game_pw)
        ssh_pw = None
        k._ensure_office()
        if not resume or not st.phrases_ready:
            from . import phrases as phrases_mod

            preload, explicit = None, bool(phrases_arg)
            if phrases_arg:
                preload = Path(phrases_arg).expanduser()
                if not preload.is_absolute():
                    preload = Path.cwd() / preload
            elif phrases_mod.default_preload_path().is_file():
                preload = phrases_mod.default_preload_path()
            k.session_start_wake(preload=preload, preload_explicit=explicit)
        else:
            from . import phrases as phrases_mod

            # This sitting's own lines are already in the phrase history, so reload them
            # without the history check (load_phrases would swap them for the fallbacks).
            k.phrase_set = phrases_mod.reload_session_phrases(k.phrases_path, k.phrase_set)
            k.used_fallback = bool(k.phrase_set.get("used_fallback"))
            k._event(type="phrases_reloaded", source=k.phrase_set.get("source"), fallback=k.used_fallback)
        k.loop_until_deadline()
        result = k.exit_and_publish(game_password=game_pw)
        game_pw = ""
        print(f"published {result.get('url')} commit {result.get('commit')} exit={result.get('exit')}")
        if not result.get("url"):
            print(f"local log kept at {result.get('local_log') or result.get('path')}")
        return 0
    except Exception as e:
        # Report and stop. Do not restart the process.
        reason = type(e).__name__
        try:
            k.report_error(reason, str(e)[:200])
        except Exception:
            health.write("error", session=st.session_id, error=reason)
        print(f"keeper failed: {reason}", file=sys.stderr)
        return 1
    finally:
        game_pw = ""
        ssh_pw = None
        try:
            k.mud.close()
        except Exception:
            pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="singrokbot-keeper", description="SinGrokBot office-hours keeper")
    p.add_argument("--hours", type=float, nargs="?", const=3.0, default=None, metavar="N",
                   help="start a live sitting lasting N hours (default 3)")
    p.add_argument("--resume", action="store_true", help="manual resume only; the schedule must not auto-restart")
    p.add_argument("--stop", action="store_true", help="deliberately stop the running keeper silently (no keeper_error); --resume can continue the sitting")
    p.add_argument("--status", action="store_true", help="print a one-line health status with no secrets")
    p.add_argument("--dry-parse", action="store_true", help="run trigger regexes over published logs")
    p.add_argument("--check-outbox", action="store_true", help="run outbox validation unit checks")
    p.add_argument("--phrases", metavar="FILE", default=None,
                   help="start: JSON file with this sitting's arrival/farewell lines written before start; "
                        "skips the session_start webhook wake if valid. Without it, keeper/var/phrases-next.json "
                        "is used if it exists")
    p.add_argument("--allow-unconfigured", action="store_true", help="allow a live start without a webhook (not for production)")
    p.add_argument("--quiet-test", action="store_true",
                   help="test only: log in and keep the link, but send no gossip/say/tells, make no webhook POSTs and do not publish")
    p.add_argument("paths", nargs="*", help="optional log dirs or files for --dry-parse")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.dry_parse:
        return cmd_dry_parse(args)
    if args.check_outbox:
        return cmd_check_outbox(args)
    if args.status:
        return cmd_status(args)
    if args.stop:
        return cmd_stop(args)
    if args.resume:
        return cmd_resume(args)
    if args.hours is not None:
        return cmd_hours(args)
    build_parser().print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
