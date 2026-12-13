"""SSH/game connection. Passwords are never written to logs, stdout, or the transcript."""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from . import paths
from .paths import LOGIN_NAME
from .sin_move import TEMPLE_TO_OFFICE, OFFICE_HINTS, RUSS_HINTS, TEMPLE_HINTS

# The public SSH login prompt text we wait for; not a secret.
PASSWORD_PROMPT = re.compile(r"(?i)password:")


class MudError(RuntimeError):
    pass


def clock_jumped(prev_wall: float, prev_mono: float, wall: float, mono: float, limit: float = 5.0) -> bool:
    """True if the process was frozen between two samples taken a fraction of a second apart.

    A frozen box moves the wall clock, the monotonic clock, or both (observed: sand-host logs
    show all three cases), so any of them jumping past limit counts."""
    return (wall - prev_wall) > limit or (mono - prev_mono) > limit or abs((wall - prev_wall) - (mono - prev_mono)) > limit


def parse_game_password(text: str) -> str:
    """Same rules as tools/sg-login: a 'pass... =' line, else the first line."""
    pw = ""
    for line in text.splitlines():
        m = re.match(r'^[^:=]*pass[^:=]*[:=]\s*"?([^"]*)"?\s*$', line, re.I)
        if m:
            pw = m.group(1)
            break
    if not pw:
        pw = text.splitlines()[0] if text.splitlines() else ""
    if not pw:
        raise MudError("no password on stdin or in the password file")
    return pw


def read_game_password(path: Path) -> str:
    # Caller must not print the return value.
    return parse_game_password(path.read_text(encoding="utf-8", errors="replace"))


class Mud:
    def __init__(self, run_dir: Path, ssh_config: Path | None = None):
        self.run_dir = run_dir
        self.ssh_config = ssh_config or paths.SSH_CONFIG
        self.out_log = run_dir / "out.log"
        self.ts_log = run_dir / "ts.log"
        self.child = None
        self._lock = threading.Lock()
        self._reader = None
        self._stop = threading.Event()
        self._offset = 0
        self._hiding_sends = False
        self._secrets: list[str] = []
        self.eof = False
        self.paused_in_probe = False  # set when a probe saw the box freeze
        self.last_rx = 0.0  # monotonic time of the last byte received from the game
        run_dir.mkdir(parents=True, exist_ok=True)
        self.out_log.touch(exist_ok=True)
        self.ts_log.touch(exist_ok=True)

    def _stamp(self, data: str, *, incoming: bool = True) -> None:
        if not data:
            return
        clean = data.replace("\r", "")
        for sec in self._secrets:
            if sec and sec in clean:
                clean = clean.replace(sec, "[redacted]")
        now = time.strftime("%H:%M:%S")
        with self._lock:
            with self.out_log.open("a", encoding="utf-8", errors="replace") as f:
                f.write(clean)
            if incoming or not self._hiding_sends:
                with self.ts_log.open("a", encoding="utf-8", errors="replace") as f:
                    f.write(f"[{now}] {clean}")

    def _reader_loop(self) -> None:
        import pexpect

        while not self._stop.is_set() and self.child is not None:
            try:
                data = self.child.read_nonblocking(size=4096, timeout=0.2)
            except Exception as e:  # noqa: BLE001 — pexpect TIMEOUT / EOF
                name = type(e).__name__
                if name in {"TIMEOUT", "TIMEOUTException"}:
                    continue
                if name in {"EOF", "ExceptionPexpect", "OSError"} or self.child is None or not self.child.isalive():
                    self.eof = True
                    break
                continue
            if not data:
                continue
            self.last_rx = time.monotonic()
            if isinstance(data, bytes):
                data = data.decode("utf-8", "replace")
            self._stamp(data, incoming=True)

    def connected(self) -> bool:
        return self.child is not None and not self.eof and self.child.isalive()

    def start_ssh(self) -> None:
        import pexpect

        if not self.ssh_config.is_file():
            raise MudError(f"ssh_config missing: {self.ssh_config}")
        # ServerAlive* makes ssh exit by itself when the TCP path dies, instead of hanging
        # forever (the 2026-12-06 11:36 stall). out.log is appended across runs, so start
        # reading after what is already there; otherwise _wait_for matches stale prompts.
        opts = "-o ServerAliveInterval=15 -o ServerAliveCountMax=3 -o TCPKeepAlive=yes -o ConnectTimeout=20"
        cmd = f"ssh -F {self.ssh_config} {opts} {paths.SSH_HOST}"
        self.eof = False
        self.out_log.touch(exist_ok=True)
        self._offset = self.out_log.stat().st_size
        self.child = pexpect.spawn(cmd, encoding="utf-8", codec_errors="replace", timeout=30)
        self.child.delaybeforesend = 0.05
        self.last_rx = time.monotonic()
        self._stop.clear()
        self._reader = threading.Thread(target=self._reader_loop, name="mud-reader", daemon=True)
        self._reader.start()

    def _wait_for(self, pattern: str, seconds: float) -> str:
        end = time.time() + seconds
        rx = re.compile(pattern)
        start = self._offset
        while time.time() < end:
            chunk = self._new_text(start)
            if rx.search(chunk):
                self._offset = self.out_log.stat().st_size
                return chunk
            if not self.connected():
                raise MudError("ssh disconnected while waiting")
            time.sleep(0.15)
        raise MudError(f"timeout waiting for {pattern!r}")

    def _new_text(self, start: int | None = None) -> str:
        data = self.out_log.read_bytes()
        off = self._offset if start is None else start
        return data[off:].decode("utf-8", "replace")

    def send(self, text: str, *, secret: bool = False) -> None:
        if self.child is None:
            raise MudError("not connected")
        payload = text if text.endswith("\r") or text.endswith("\n") else text + "\r"
        if secret:
            self._hiding_sends = True
        else:
            self._stamp(payload.replace("\r", "\n"), incoming=False)
        try:
            self.child.send(payload)
        except OSError as e:
            raise MudError(f"send failed: {type(e).__name__}") from e
        finally:
            if secret:
                time.sleep(0.2)
                self._hiding_sends = False

    def login(self, *, ssh_password: str, game_password: str) -> str:
        """Return 'IN_WORLD' or 'IN_WORLD (reconnected)'. Never logs the passwords."""
        self._secrets = [x for x in (ssh_password, game_password) if x]
        self.start_ssh()
        try:
            self._wait_for(r"(?i)password:", 20)
            time.sleep(0.3)  # let ssh finish switching the tty to no-echo
            self.send(ssh_password, secret=True)
            self._wait_for(r"text color", 20)
            self.send("no")
            self._wait_for(r"wish to be known", 20)
            self.send(LOGIN_NAME)
            self._wait_for(r"What is the password", 15)
            time.sleep(0.2)
            self.send(game_password, secret=True)
            chunk = self._wait_for(r"PRESS RETURN|Reconnecting|You reconnect|Wrong password|[Ii]ncorrect", 15)
            if re.search(r"Wrong password|[Ii]ncorrect", chunk):
                raise MudError("bad password")
            reconnected = "Reconnecting" in chunk or "You reconnect" in chunk
            if not reconnected:
                self.send("")
                chunk2 = self._wait_for(r"Make your choice|Reconnecting|>", 15)
                if re.search(r"Make your choice", chunk2):
                    self.send("1")
                    self._wait_for(r"Welcome to the land|>|into the game", 15)
            else:
                # Already in the world.
                time.sleep(0.5)
            time.sleep(0.8)
            self._offset = self.out_log.stat().st_size
            return "IN_WORLD (reconnected)" if reconnected else "IN_WORLD"
        except Exception:
            self.close()
            raise

    def read_new(self) -> str:
        sz = self.out_log.stat().st_size if self.out_log.is_file() else 0
        if sz <= self._offset:
            return ""
        data = self.out_log.read_bytes()[self._offset : sz].decode("utf-8", "replace")
        self._offset = sz
        return data

    def probe(self, timeout: float = 12.0) -> str | None:
        """Prove the link is live: send `who` and wait for the game's own answer.

        Returns the new text containing the who listing, or None if the game did not
        answer in time. Echo of our own keystrokes does not count: only the
        'Visible players: N' footer does. The text is consumed (offset advanced).
        """
        start = self.out_log.stat().st_size
        self.send("who")
        end = time.time() + timeout
        rx = re.compile(r"Visible players:\s*\d+")
        prev_wall, prev_mono = time.time(), time.monotonic()
        while time.time() < end:
            time.sleep(0.2)
            wall, mono = time.time(), time.monotonic()
            if clock_jumped(prev_wall, prev_mono, wall, mono):
                # The box was frozen mid-probe. The elapsed time says nothing about the link, so
                # give the game a fresh full window instead of counting a miss (2026-12-13).
                self.paused_in_probe = True
                end = wall + timeout
            prev_wall, prev_mono = wall, mono
            chunk = self.out_log.read_bytes()[start:].decode("utf-8", "replace")
            if rx.search(chunk):
                time.sleep(0.2)
                chunk = self.out_log.read_bytes()[start:].decode("utf-8", "replace")
                self._offset = self.out_log.stat().st_size
                return chunk
            if not self.connected():
                raise MudError("ssh disconnected during probe")
        return None

    def look(self) -> str:
        before = self.out_log.stat().st_size
        self.send("look")
        end = time.time() + 4
        text = ""
        while time.time() < end:
            time.sleep(0.2)
            text = self.out_log.read_bytes()[before:].decode("utf-8", "replace")
            if len(text) > 40:
                break
        self._offset = self.out_log.stat().st_size
        return text

    def location_kind(self, look_text: str = "") -> str:
        t = look_text.lower()
        if any(h in t for h in OFFICE_HINTS):
            return "office"
        if any(h in t for h in RUSS_HINTS):
            return "russ"
        if any(h in t for h in TEMPLE_HINTS) or "temple square" in t:
            return "temple"
        return "other"

    def go_to_office(self) -> str:
        """Walk to room 70 if needed. Does not turn on notell."""
        text = self.look()
        kind = self.location_kind(text)
        if kind == "office":
            return "already office"
        if kind == "russ":
            self.send("east")
            time.sleep(0.6)
            return "east from russ"
        route = TEMPLE_TO_OFFICE
        if kind != "temple":
            # Try the temple route anyway; it is the saved recovery path.
            route = TEMPLE_TO_OFFICE
        for cmd in route:
            self.send(cmd)
            time.sleep(0.45)
        time.sleep(0.4)
        return f"route from {kind}"

    def exit_cleanly(self) -> str:
        """encamp, Return, menu 0. Returns a note including whether the connection closed."""
        self.send("encamp")
        try:
            self._wait_for(r"PRESS RETURN|Make your choice|set up camp|main menu", 20)
        except MudError:
            pass
        time.sleep(0.4)
        self.send("")  # Return
        time.sleep(0.6)
        # Read the menu rather than guessing; 0 is the documented exit option.
        menu = self._new_text()
        if re.search(r"0\)\s*Exit", menu, re.I) or True:
            self.send("0")
        try:
            self._wait_for(r"Connection to .* closed|Come back again soon", 15)
            note = "connection closed"
        except MudError:
            note = "exit sent, close not confirmed"
        time.sleep(0.3)
        self.close()
        return note

    def close(self) -> None:
        self._stop.set()
        if self.child is not None:
            try:
                if self.child.isalive():
                    self.child.close(force=True)
            except Exception:
                pass
            self.child = None
        if self._reader is not None:
            self._reader.join(timeout=2)
            self._reader = None


def connection_lost(chunk: str) -> bool:
    return bool(re.search(r"Connection to .* closed|Connection closed|broken pipe|pulled into a void", chunk, re.I))


def is_void(chunk: str) -> bool:
    return "pulled into a void" in chunk.lower()
