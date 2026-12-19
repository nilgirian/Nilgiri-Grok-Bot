"""Main session loop. Does not go live unless login() is called by __main__."""

from __future__ import annotations

import json
import re
import time
from collections import deque
from pathlib import Path

from . import followups, phrases, paths
from .config import Config
from .detect import Trigger, classify_line, continuation
from .logpack import pack_transcript
from .mud import Mud, MudError, connection_lost, is_void, read_game_password
from .outbox import Outbox, OutboxError, TellDeduper
from .publish import publish, url_for, PublishError
from . import status as health
from .session_state import SessionState, format_pt, now_epoch, save, session_dir, session_id_from
from .sin_move import commands_for
from .summary import load_jsonl, render
from .webhook import post_event
from .paths import DEFAULT_LOG_REPO
from .who import parse_who


def log_event(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    obj = {"ts": format_pt(), **obj}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


class WakeGate:
    def __init__(self, max_per_10: int = 8):
        self.max_per_10 = max_per_10
        self.times: deque[float] = deque()
        self.queue: list[dict] = []

    def allow(self) -> bool:
        now = time.time()
        while self.times and now - self.times[0] > 600:
            self.times.popleft()
        if len(self.times) >= self.max_per_10:
            return False
        self.times.append(now)
        return True


class Keeper:
    def __init__(self, cfg: Config, state: SessionState, run_dir: Path, resume: bool = False):
        self.cfg = cfg
        self.state = state
        self.run_dir = run_dir
        self.sess_dir = session_dir(state.session_id)
        self.events_path = self.sess_dir / "events.jsonl"
        self.outbox = Outbox(run_dir / "outbox.jsonl", session_id=state.session_id)
        self.outbox.set_start(state.outbox_offset, resume)
        self.outbox._on_offset = self._save_outbox_offset
        # Identical gossip/say/tell text is never sent twice in one sitting (persisted via events.jsonl).
        self._sent_speech: set[str] = set()
        # Wakes waiting for a reply (2026-12-12): list of dicts {at, kind, player, channel, text, flagged}
        self._awaiting: list[dict] = []
        # Gossip response cap (Frederick, 2026-12-19): wake_id -> limit / gossip messages sent.
        # Rebuilt from events.jsonl so a --resume keeps the counts.
        self._gossip_caps: dict[str, int] = {}
        self._gossip_cap_players: dict[str, list[str]] = {}
        self._gossip_used: dict[str, int] = {}
        try:
            for ev in load_jsonl(self.events_path):
                wid = ev.get("wake_id")
                if not wid:
                    continue
                if ev.get("type") == "wake" and ev.get("gossip_reply_limit"):
                    self._gossip_caps[wid] = int(ev["gossip_reply_limit"])
                    self._gossip_cap_players[wid] = list(ev.get("players") or ([ev["player"]] if ev.get("player") else []))
                elif ev.get("type") == "reply" and ev.get("channel") == "gossip" and ev.get("gossip_messages"):
                    self._gossip_used[wid] = self._gossip_used.get(wid, 0) + int(ev["gossip_messages"])
        except Exception:  # noqa: BLE001
            pass
        self._reject_burst_reported = False
        self._reject_burst_last = 0.0
        try:
            for ev in load_jsonl(self.events_path):
                if ev.get("type") in {"reply", "arrival", "farewell", "reconnect_gossip"} and ev.get("text"):
                    self._sent_speech.add(self._norm(str(ev["text"])))
                if ev.get("type") == "reconnect_gossip":
                    state.reconnect_gossip_sent = True
        except Exception:  # noqa: BLE001
            pass
        self.phrases_path = self.sess_dir / "phrases.json"
        self.mud = Mud(run_dir)
        self.gate = WakeGate(cfg.max_wakes_per_10_min)
        self.bucket: list[Trigger] = []
        self.bucket_open = 0.0
        self.last_who_at = 0.0
        self.last_in_at = time.time()
        self.last_who: list[str] = list(state.last_who or [])
        self.followups_fired = {n.lower() for n in (state.followups_fired or [])}
        self.pending = followups.still_pending()
        self.used_fallback = False
        self.phrase_set: dict = {}
        self.online_seen: list[str] = []
        self.drops: list[str] = []
        self.deliveries: list[dict] = []
        self.bugs: list[dict] = []
        self._context: deque[str] = deque(maxlen=40)
        self.recent_until: dict[str, float] = {}
        self.sticky_seconds = 480.0
        self.exit_note = "not yet"
        self.last_probe_ok = time.time()
        # Never repeat a tell's content to the same player in one sitting (also across --resume).
        self.tell_dedupe = TellDeduper()
        try:
            for ev in load_jsonl(self.events_path):
                if ev.get("type") == "reply" and ev.get("channel") == "tell" and ev.get("to"):
                    self.tell_dedupe.remember(ev["to"], ev.get("text") or "")
        except Exception:  # noqa: BLE001
            pass
        self._game_password_present = False

    def _event(self, **obj) -> None:
        log_event(self.events_path, obj)

    def _health(self, status: str, **fields) -> None:
        remaining = int(self.state.remaining_seconds()) if not self.state.overdue() else 0
        base = {
            "session": self.state.session_id,
            "world": "yes" if self.state.world_entered else "no",
            "office": None,
            "remaining_s": remaining,
            "log_repo": self.cfg.log_repo_resolved() if hasattr(self.cfg, "log_repo_resolved") else DEFAULT_LOG_REPO,
        }
        base.update(fields)  # caller-supplied values win; never pass a key twice
        health.write(status, **base)

    def report_error(self, reason: str, detail: str = "") -> None:
        """POST kind=keeper_error and record health. Never include secrets."""
        detail = (detail or "")[:200]
        self._health("error", error=reason, office=None)
        self._event(type="keeper_error", reason=reason, detail=detail)
        payload = {
            **self._payload_base(),
            "kind": "keeper_error",
            "player": "",
            "channel": "system",
            "text": reason,
            "lines": [],
            "context": [],
            "error": reason,
            "detail": detail,
        }
        if self.cfg.quiet_test:
            self._event(type="keeper_error_posted", ok=False, webhook="quiet-test: not posted")
            return
        try:
            ok, note = post_event(self.cfg, payload)
            self._event(type="keeper_error_posted", ok=ok, webhook=note)
        except Exception as e:  # noqa: BLE001
            self._event(type="keeper_error_posted", ok=False, webhook=type(e).__name__)

    SPEECH_CMDS = ("gossip ", "say ", "tell ", "shout ", "yell ", "whisper ", "emote ")
    REPLY_KINDS = ("tell", "mention", "gossip_question", "bug", "followup")

    @staticmethod
    def _norm(t: str) -> str:
        return " ".join(t.lower().split())

    def _save_outbox_offset(self, off: int) -> None:
        self.state.outbox_offset = off
        save(self.state)

    def _send(self, text: str) -> bool:
        """Send one command. Returns False only when an identical speech line was deduped."""
        low = text.lower()
        if low.startswith(self.SPEECH_CMDS):
            body = text.split(" ", 1)[1] if " " in text else ""
            if low.startswith("tell ") and " " in body:
                body = body.split(" ", 1)[1]
            key = self._norm(body)
            if key and key in self._sent_speech:
                self._event(type="speech_deduped", cmd=text.split(" ", 1)[0], text=body)
                return False
            if key:
                self._sent_speech.add(key)
        if self.cfg.quiet_test and text.lower().startswith(self.SPEECH_CMDS):
            self._event(type="speech_suppressed", cmd=text.split(" ", 1)[0])
            return True
        self.mud.send(text)
        self.last_in_at = time.time()
        return True

    def login(self, ssh_password: str, game_password: str) -> str:
        status = self.mud.login(ssh_password=ssh_password, game_password=game_password)
        self._game_password_present = True
        self.state.world_entered = True
        save(self.state)
        self._event(type="login", status=status)
        self._health("starting", world="yes", office="no")
        return status

    def _ensure_office(self) -> None:
        note = self.mud.go_to_office()
        self._event(type="office", note=note)
        self.last_in_at = time.time()
        look = self.mud.look() if "already" not in note else ""
        in_office = self.mud.location_kind(look) == "office" if look else "office" in note or "already" in note
        if not look and "already" in note:
            in_office = True
        # Re-look after a walk so health is accurate.
        if not in_office:
            look = self.mud.look()
            in_office = self.mud.location_kind(look) == "office"
        self._health("up" if in_office else "starting", world="yes", office="yes" if in_office else "no")

    def _payload_base(self) -> dict:
        return {
            "session_id": self.state.session_id,
            "pending_followups": followups.still_pending(),
            "online": [n for n in self.last_who if n.lower() != "singrokbot"],
            "deadline_pt": self.state.deadline_pt(),
            "office_room_ok": True,
            "phrases_path": str(self.phrases_path),
            "outbox_path": str(self.outbox.path),
        }

    def _fire(self, payload: dict, wake_players: list[str] | None = None) -> bool:
        if self.cfg.quiet_test:
            self._event(type="wake_skipped", kind=payload.get("kind"), player=payload.get("player"), note="quiet-test")
            return False
        if not self.gate.allow():
            self.gate.queue.append(payload)
            self._event(type="wake_queued", kind=payload.get("kind"))
            return False
        ok, note = post_event(self.cfg, payload)
        extra = {}
        if payload.get("wake_id"):
            extra["wake_id"] = payload["wake_id"]
        if payload.get("gossip_reply_limit"):
            extra["gossip_reply_limit"] = payload["gossip_reply_limit"]
            extra["players"] = list(wake_players or [])
        self._event(type="wake", kind=payload.get("kind"), player=payload.get("player"),
                    channel=payload.get("channel"), text=payload.get("text") or "",
                    webhook=note, ok=ok, replies=[], **extra)
        return ok

    def _flush_queue(self) -> None:
        while self.gate.queue and self.gate.allow():
            payload = self.gate.queue.pop(0)
            if self.cfg.quiet_test:
                continue
            ok, note = post_event(self.cfg, payload)
            extra = {}
            if payload.get("wake_id"):
                extra["wake_id"] = payload["wake_id"]
            if payload.get("gossip_reply_limit"):
                extra["gossip_reply_limit"] = payload["gossip_reply_limit"]
                extra["players"] = list(self._gossip_cap_players.get(payload["wake_id"], []))
            self._event(type="wake", kind=payload.get("kind"), player=payload.get("player"),
                        text=payload.get("text") or "", webhook=note, ok=ok, queued=True, **extra)

    def session_start_wake(self, preload: Path | None = None, preload_explicit: bool = False) -> None:
        """Start of the sitting: get phrases, announce arrival once on gossip, check follow-ups.

        preload (usage optimization, Frederick 2026-12-19): a phrases file written before
        run.sh started. If it is valid (see phrases.validate_preload), it is copied to this
        sitting's phrases.json and the session_start webhook wake is skipped. Otherwise the
        session_start wake is posted as before. The arrival gossip is still sent exactly once.
        """
        self._send("who")
        time.sleep(1.0)
        self._ingest(self.mud.read_new())
        preloaded = False
        if preload is not None:
            fields, reason = phrases.validate_preload(Path(preload))
            if fields is not None:
                phrases.install_preload(Path(preload), self.phrases_path)
                preloaded = True
                self._event(type="phrases_preloaded", path=str(preload), session_start_wake="skipped")
            else:
                self._event(type="phrases_preload_rejected", path=str(preload), reason=reason,
                            session_start_wake="posted")
            if not preload_explicit and Path(preload) == phrases.default_preload_path():
                phrases.retire_preload(Path(preload), self.state.session_id, preloaded)
        if preloaded:
            self._finish_session_start()
            return
        payload = {
            **self._payload_base(),
            "kind": "session_start",
            "player": "",
            "channel": "system",
            "text": "Generate original arrival and farewell lines for this sitting. Write ONLY the phrases (to phrases_path or the outbox as channel=phrases). Do NOT send any tell, say or follow-up now: follow-ups arrive as their own wake. Do not reuse a previous sitting's lines.",
            "lines": [],
            "context": [],
            # Dedupe fix (2026-12-06): the session_start run must not see who is online or
            # who has pending follow-ups, or it delivers them and the followup wake repeats them.
            "pending_followups": [],
            "online": [],
            "phrases_only": True,
        }
        self._fire(payload)
        deadline = time.time() + (0.0 if self.cfg.quiet_test else self.cfg.phrases_wait_seconds)
        while time.time() < deadline:
            self._drain_outbox()
            if self.phrases_path.is_file():
                break
            time.sleep(0.4)
        self._finish_session_start()

    def _finish_session_start(self) -> None:
        self.phrase_set = phrases.load_phrases(self.phrases_path)
        self.used_fallback = bool(self.phrase_set.get("used_fallback") or self.phrase_set.get("source") == "missing")
        self.state.phrases_ready = True
        save(self.state)
        arrival = self.phrase_set["arrival"]
        self._send(f"gossip {arrival}")
        self._event(type="arrival", text=arrival, fallback=self.used_fallback)
        time.sleep(0.5)
        # Follow-ups for anyone already online.
        self._check_followups(force_who=False)

    def _check_followups(self, force_who: bool) -> None:
        if force_who or not self.last_who:
            self._send("who")
            time.sleep(1.0)
            chunk = self.mud.read_new()
            if chunk:
                self._ingest(chunk)
        pending = [p for p in followups.still_pending() if p.lower() not in self.followups_fired]
        online_l = {n.lower(): n for n in self.last_who}
        for name in pending:
            if name.lower() in online_l:
                self.followups_fired.add(name.lower())
                self.state.followups_fired = sorted(self.followups_fired)
                save(self.state)
                payload = {
                    **self._payload_base(),
                    "kind": "followup",
                    "player": online_l[name.lower()],
                    "channel": "system",
                    "text": f"{online_l[name.lower()]} is online and has a pending follow-up.",
                    "lines": [],
                    "context": list(self._context),
                }
                wid = self._new_wake_id()
                payload["wake_id"] = wid
                self._fire(payload)
                self._awaiting.append({
                    "at": time.time(), "kind": "followup", "player": online_l[name.lower()],
                    "players": [online_l[name.lower()]],
                    "channel": "tell", "text": payload["text"], "flagged": False, "wake_id": wid,
                })

    def _ingest(self, chunk: str) -> None:
        if not chunk:
            return
        if is_void(chunk):
            self._send("look")
            self._event(type="void", note="sent look")
        if connection_lost(chunk) and not is_void(chunk):
            raise MudError("disconnected")
        parsed = parse_who(chunk)
        if parsed["names"]:
            self.last_who = parsed["names"]
            self.state.last_who = parsed["names"]
            for n in parsed["others"]:
                if n not in self.online_seen:
                    self.online_seen.append(n)
            save(self.state)
        for line in chunk.splitlines():
            s = line.strip()
            if not s:
                continue
            # Keep speech-like lines in context.
            if "gossips," in s or "tells you," in s or " says," in s or " asks," in s or " exclaims," in s:
                self._context.append(s)
            trig = classify_line(s)
            if not trig:
                trig = continuation(s, self.recent_until, time.time())
            if not trig:
                continue
            if trig.kind in {"tell", "mention", "bug", "sin_move"} or trig.addressed():
                self.recent_until[trig.player.lower()] = time.time() + self.sticky_seconds
            if trig.kind == "friend_login" and trig.player.lower() in {p.lower() for p in followups.still_pending()}:
                self._check_followups(force_who=True)
                continue
            if trig.kind == "sin_move":
                self._handle_sin_move(trig)
                continue
            self.bucket.append(trig)
            if not self.bucket_open:
                self.bucket_open = time.time()
            if "bug" in trig.tags or trig.kind == "bug":
                self.bugs.append({"player": trig.player, "text": trig.text, "line": trig.line})

    def _handle_sin_move(self, trig: Trigger) -> None:
        look = ""
        cmds = commands_for(trig.text, look)
        if not cmds or cmds == ["look", "east"] or "look" in cmds:
            look = self.mud.look()
            cmds = commands_for(trig.text, look)
        for c in cmds:
            self._send(c)
            time.sleep(0.4)
        self._event(type="sin_move", player=trig.player, text=trig.text, commands=cmds)
        # Still wake so the routine can reply if Sin also asked something.
        if trig.text and not _only_move(trig.text):
            self.bucket.append(trig)
            if not self.bucket_open:
                self.bucket_open = time.time()

    def _flush_bucket(self) -> None:
        if not self.bucket:
            return
        wait = self.cfg.debounce_seconds
        if time.time() - self.bucket_open < wait:
            return
        batch = self.bucket
        self.bucket = []
        self.bucket_open = 0.0
        # One payload: prefer tell/mention/bug over a plain gossip_question as the headline.
        rank = {"sin_move": 0, "tell": 1, "mention": 2, "bug": 3, "followup": 4, "gossip_question": 5}
        batch_sorted = sorted(batch, key=lambda t: rank.get(t.kind, 9))
        head = batch_sorted[0]
        payload = {
            **self._payload_base(),
            "kind": head.kind,
            "player": head.player,
            "channel": head.channel,
            "text": head.text,
            "lines": [t.line for t in batch],
            "context": list(self._context),
            "batch": [
                {"kind": t.kind, "player": t.player, "channel": t.channel, "text": t.text} for t in batch
            ],
        }
        cap_players: list[str] | None = None
        if head.kind in self.REPLY_KINDS:
            wid = self._new_wake_id()
            payload["wake_id"] = wid
            players = sorted({t.player for t in batch})
            self._awaiting.append({
                "at": time.time(), "kind": head.kind, "player": head.player,
                "players": players,
                "channel": head.channel, "text": head.text, "flagged": False, "wake_id": wid,
            })
            limit = gossip_reply_limit(batch)
            if limit is not None:
                payload["gossip_reply_limit"] = limit
                payload["gossip_reply_rule"] = GOSSIP_CAP_RULE
                self._gossip_caps[wid] = limit
                self._gossip_cap_players[wid] = players
                cap_players = players
        self._fire(payload, wake_players=cap_players)

    def _gossip_cap_wake(self, item) -> str | None:
        """Which capped gossip wake a gossip outbox line answers (None = no cap applies)."""
        wid = getattr(item, "wake_id", None)
        if wid:
            return wid if wid in self._gossip_caps else None
        text = item.text or ""
        named = []
        for w_id, players in self._gossip_cap_players.items():
            for p in players:
                if p and re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", text, re.I):
                    named.append(w_id)
                    break
        if named:
            return named[-1]
        open_capped = [w["wake_id"] for w in self._awaiting
                       if w.get("wake_id") in self._gossip_caps and not w.get("flagged")]
        if len(set(open_capped)) == 1:
            return open_capped[0]
        return None

    def _bugs_md_lines(self) -> list[str]:
        p = self.sess_dir / "bugs.md"
        try:
            return [l for l in p.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
        except OSError:
            return []

    def _new_wake_id(self) -> str:
        self._wake_seq = getattr(self, "_wake_seq", 0) + 1
        return f"w{self._wake_seq}"

    def _mark_answered(self, item=None) -> None:
        """A valid reply line clears only the wake(s) it answers.

        - If the line carries wake_id, it clears exactly the pending wake with that id.
        - Otherwise a tell clears pending wakes whose player is the tell's recipient.
        - Otherwise a gossip or say line clears pending wakes whose player name appears
          in the text as a whole word (case-insensitive).
        - A line that matches no pending wake clears nothing.
        Late replies are still sent normally (subject to the identical-text dedupe)."""
        if not self._awaiting or item is None:
            return
        matched = []
        wid = getattr(item, "wake_id", None)
        if wid:
            matched = [w for w in self._awaiting if w.get("wake_id") == wid]
        elif item.channel == "tell" and item.to:
            matched = [w for w in self._awaiting
                       if any(p.lower() == item.to.lower() for p in w.get("players") or [w["player"]])]
        elif item.channel in {"gossip", "say"}:
            text = item.text or ""
            for w in self._awaiting:
                for p in w.get("players") or [w["player"]]:
                    if p and re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", text, re.I):
                        matched.append(w)
                        break
        for w in matched:
            if w["flagged"]:
                self._event(type="wake_answered_late", kind=w["kind"], player=w["player"], text=w["text"])
        ids = {id(w) for w in matched}
        self._awaiting = [w for w in self._awaiting if id(w) not in ids]

    def _skip_wake(self, item) -> None:
        """channel noop/skip (2026-12-19): the routine intentionally stays quiet on a wake.

        Sends nothing to the game. Clears the pending wake named by wake_id so it is not
        flagged wake_unanswered. Without wake_id, clears the only open pending wake if there
        is exactly one. Logs wake_skipped in events.jsonl."""
        wid = getattr(item, "wake_id", None)
        matched: list[dict] = []
        note = None
        if wid:
            matched = [w for w in self._awaiting if w.get("wake_id") == wid]
            if not matched:
                note = "no open pending wake with that wake_id"
        else:
            open_wakes = [w for w in self._awaiting if not w.get("flagged")]
            if len(open_wakes) == 1:
                matched = open_wakes
            else:
                note = f"no wake_id and {len(open_wakes)} open pending wakes"
        for w in matched:
            if w.get("flagged"):
                self._event(type="wake_answered_late", kind=w["kind"], player=w["player"], text=w["text"])
        ids = {id(w) for w in matched}
        self._awaiting = [w for w in self._awaiting if id(w) not in ids]
        extra = {"note": note} if note else {}
        self._event(type="wake_skipped", wake_id=wid, reason=getattr(item, "reason", None),
                    cleared=len(matched), **extra)

    def _append_unanswered(self, line: str) -> None:
        try:
            with (self.sess_dir / "unanswered.md").open("a", encoding="utf-8") as f:
                f.write(line.rstrip() + "\n")
        except OSError:
            pass

    def _post_keeper_error(self, reason: str, detail: str, player: str = "", channel: str = "system") -> None:
        """One keeper_error POST (already in the routine filter) without marking health as error."""
        self._event(type="keeper_error", reason=reason, detail=detail[:200])
        if self.cfg.quiet_test:
            self._event(type="keeper_error_posted", ok=False, webhook="quiet-test: not posted")
            return
        payload = {
            **self._payload_base(),
            "kind": "keeper_error",
            "player": player,
            "channel": channel,
            "text": reason,
            "lines": [],
            "context": [],
            "error": reason,
            "detail": detail[:200],
        }
        try:
            ok, note = post_event(self.cfg, payload)
        except Exception as e:  # noqa: BLE001
            ok, note = False, type(e).__name__
        self._event(type="keeper_error_posted", ok=ok, webhook=note)

    def _note_rejected(self, err: str) -> None:
        now = time.time()
        if self._reject_burst_reported and now - self._reject_burst_last < 60:
            self._reject_burst_last = now
            return
        self._reject_burst_reported = True
        self._reject_burst_last = now
        self._post_keeper_error("outbox_rejected", f"Malformed outbox line(s) skipped: {err}")

    def _check_unanswered(self) -> None:
        timeout = float(getattr(self.cfg, "reply_timeout_seconds", 120.0) or 0)
        if timeout <= 0 or not self._awaiting:
            return
        now = time.time()
        due = [w for w in self._awaiting if not w["flagged"] and now - w["at"] >= timeout]
        if not due:
            return
        for w in due:
            w["flagged"] = True
            self._event(type="wake_unanswered", kind=w["kind"], player=w["player"],
                        channel=w["channel"], text=w["text"], waited_s=int(now - w["at"]))
            self._append_unanswered(
                f"- {format_pt()} | {w['player']} | {w['channel']} | {(w['text'] or '')[:200]} "
                f"(no reply within {int(timeout)} s of the {w['kind']} wake)"
            )
        first = due[0]
        extra = f" (+{len(due) - 1} more)" if len(due) > 1 else ""
        self._post_keeper_error(
            "wake_unanswered",
            f"{first['player']} ({first['channel']}, {first['kind']}): {(first['text'] or '')[:150]}{extra}",
            player=first["player"], channel=first["channel"],
        )

    def _drain_outbox(self) -> None:
        for item, raw, err in self.outbox.read_new():
            if err or item is None:
                self._event(type="outbox_rejected", error=err, raw=raw[:200])
                self._note_rejected(err or "invalid outbox line")
                continue
            self._reject_burst_reported = False
            if item.channel == "noop":
                self._skip_wake(item)
                continue
            if item.channel == "phrases":
                obj = {
                    "arrival": item.arrival,
                    "farewell_gossip": item.farewell_gossip,
                    "farewell_say": item.farewell_say,
                    "session_id": self.state.session_id,
                }
                tmp = self.phrases_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
                tmp.replace(self.phrases_path)
                self._event(type="phrases_written")
                continue
            try:
                lines = item.game_lines()
            except OutboxError as e:
                self._event(type="outbox_rejected", error=str(e))
                continue
            if item.channel == "tell" and item.to:
                if self.tell_dedupe.is_repeat(item.to, item.text):
                    self._event(type="reply_deduped", channel="tell", to=item.to, text=item.text)
                    continue
                self.tell_dedupe.remember(item.to, item.text)
            cap_wid = None
            cap_limit = None
            if item.channel == "gossip":
                cap_wid = self._gossip_cap_wake(item)
                if cap_wid is not None:
                    cap_limit = self._gossip_caps[cap_wid]
                    used = self._gossip_used.get(cap_wid, 0)
                    if used + len(lines) > cap_limit:
                        self._event(type="gossip_cap_dropped", wake_id=cap_wid, limit=cap_limit,
                                    already_sent=used, messages=len(lines), text=item.text)
                        if used:
                            # The wake already got its gossip answer(s); do not flag it unanswered.
                            self._mark_answered(item)
                        continue
            sent_msgs = 0
            for line in lines:
                if self._send(line) is not False and item.channel == "gossip":
                    sent_msgs += 1
                time.sleep(0.4)
            if cap_wid is not None and sent_msgs:
                self._gossip_used[cap_wid] = self._gossip_used.get(cap_wid, 0) + sent_msgs
            if item.channel == "tell" and item.to:
                # A tell to a pending player counts as a delivery attempt.
                if item.to.lower() in {p.lower() for p in followups.pending_from_answers()}:
                    when = format_pt()
                    followups.record_delivery(item.to, self.state.session_id, when, note="tell from routine")
                    self.deliveries.append({"player": item.to, "when_pt": when, "note": "tell from routine"})
            reply_extra = {}
            if item.channel == "gossip" and cap_wid is not None and sent_msgs:
                reply_extra = {"wake_id": cap_wid, "gossip_messages": sent_msgs}
            self._event(type="reply", channel=item.channel, to=item.to, text=item.text or item.command or "",
                        **reply_extra)
            if item.channel in {"gossip", "say", "tell"}:
                self._mark_answered(item)

    def loop_until_deadline(self) -> None:
        last_tick = time.time()
        last_tick_mono = time.monotonic()
        while not self.state.overdue():
            try:
                gap = max(time.time() - last_tick, time.monotonic() - last_tick_mono)
                last_tick = time.time()
                last_tick_mono = time.monotonic()
                if gap > 60:
                    # The process (or the whole box) was frozen. ssh and the game link froze with
                    # it, so the character is usually a linkdead statue now: check once, quickly,
                    # and reconnect right away instead of waiting for two 15 s who polls.
                    self._event(type="stall", seconds=int(gap))
                    self._on_box_pause(gap)
                    self.last_who_at = 0.0
                    last_tick = time.time()
                    last_tick_mono = time.monotonic()
                chunk = self.mud.read_new()
                if chunk:
                    self._ingest(chunk)
                self._flush_bucket()
                self._drain_outbox()
                self._flush_queue()
                self._check_unanswered()
                now = time.time()
                if now - self.last_who_at >= self.cfg.who_poll_seconds:
                    self.last_who_at = now
                    self._poll_who()
                    self._check_followups(force_who=False)
                if now - self.last_in_at >= self.cfg.keepalive_seconds:
                    self._send("look")
                if not self.mud.connected():
                    raise MudError("disconnected")
            except MudError as e:
                self._recover(str(e))
            time.sleep(0.2)
        # Flush a last short bucket before exit, without waiting the full debounce.
        if self.bucket:
            self.bucket_open = 0.0
            self._flush_bucket()
            # Give a brief moment for a last outbox write.
            time.sleep(min(8.0, self.cfg.phrases_wait_seconds))
            self._drain_outbox()

    def _on_box_pause(self, gap: float) -> None:
        """The whole box was frozen for gap seconds (2026-12-13: 5 freezes of 5-33 minutes).

        Replies that were pending before the freeze must not be called unanswered because the
        clock jumped, so their timers are shifted. Then one short who probe decides whether the
        link survived; if not, raise MudError so the normal recovery reconnects immediately."""
        for w in self._awaiting:
            w["at"] += gap
        alive = False
        try:
            chunk = self.mud.probe(timeout=8.0)
            alive = chunk is not None
            if alive:
                self.last_in_at = time.time()
                self.last_probe_ok = time.time()
                self._ingest(chunk)
        except MudError:
            alive = False
        self._event(type="box_pause", seconds=int(gap), link_alive=alive)
        # Usage optimization (Frederick, 2026-12-19): a box pause is recoverable, so it no longer
        # posts a keeper_error webhook wake. It is still recorded in events.jsonl (box_pause).
        # If the link died, the MudError below makes _recover log it in "Drops and reconnects".
        # If the link survived, note it there too so every pause shows up in the session log.
        if alive:
            self.drops.append(f"{format_pt()}: box paused {int(gap)}s: link survived")
        if not alive:
            raise MudError(f"box paused {int(gap)}s: link dead")

    def _poll_who(self) -> None:
        """`who` doubles as the liveness probe. The game must answer with its own
        'Visible players' footer; our own echo does not count. Two misses in a row
        (~30s) means the link is dead even if ssh still looks alive."""
        for attempt in (1, 2):
            chunk = self.mud.probe(timeout=15.0)
            self.last_in_at = time.time()
            if chunk is not None:
                self.last_probe_ok = time.time()
                self._ingest(chunk)
                return
            self._event(type="probe_miss", attempt=attempt)
        raise MudError("link dead: no answer to who")

    def _recover(self, why: str) -> None:
        self.drops.append(f"{format_pt()}: {why}")
        self.state.drops += 1
        self.state.reconnected = True
        save(self.state)
        self._event(type="drop", why=why)
        self.mud.close()
        if self.state.overdue():
            return
        ssh = self.cfg.ssh_password()
        if not ssh:
            raise MudError("cannot reconnect: ssh password is not configured")
        gp = read_game_password(Path(self.cfg.game_password_file))
        # Retry every ~2 minutes until the game is back or time is up (session rule).
        while not self.state.overdue():
            try:
                status = self.mud.login(ssh_password=ssh, game_password=gp)
                del gp
                self._event(type="reconnect", status=status)
                self._ensure_office()
                # SOP (Frederick, 2026-12-19 1:19 AM PT): arrival is announced on gossip only once,
                # at the start of office hours. Reconnects after a drop or linkdead never post an
                # arrival or "back online" line, so just log that it was skipped.
                self._event(type="reconnect_gossip_skipped", reason="arrival announced only at session start")
                return
            except MudError as e:
                self._event(type="reconnect_failed", why=str(e))
                time.sleep(120)

    def exit_and_publish(self, game_password: str | None) -> dict:
        self.state.exit_started = True
        save(self.state)
        # Always prefer this sitting's phrases.json (e.g. after --resume); fall back only if missing/invalid.
        self.phrase_set = phrases.reload_session_phrases(self.phrases_path, self.phrase_set)
        if self.phrase_set.get("source") == "file":
            self.used_fallback = bool(self.phrase_set.get("used_fallback"))
        else:
            self.used_fallback = bool(self.used_fallback or self.phrase_set.get("used_fallback"))
        fg = self.phrase_set.get("farewell_gossip") or phrases.FALLBACK_FAREWELL_GOSSIP
        fs = self.phrase_set.get("farewell_say") or phrases.FALLBACK_FAREWELL_SAY
        if self.mud.connected():
            try:
                self._send(f"gossip {fg}")
                time.sleep(0.6)
                self._send(f"say {fs}")
                time.sleep(0.6)
                self.exit_note = self.mud.exit_cleanly()
            except MudError as e:
                self.exit_note = f"exit error: {e}"
                self.mud.close()
        else:
            self.exit_note = "already disconnected; no encamp"
        self._event(type="exit", note=self.exit_note)
        # Build the published log from a template + redacted transcript.
        ts_log = self.run_dir / "ts.log"
        # Copy ts into the session dir first (sg-stop equivalent must not drop it).
        dest_ts = self.sess_dir / "ts.log"
        if ts_log.is_file():
            dest_ts.write_bytes(ts_log.read_bytes())
        if self.cfg.quiet_test:
            self._event(type="quiet_test_exit", note=self.exit_note)
            self._health("exited", world="no", office="no")
            return {"path": "", "url": "", "commit": "", "exit": self.exit_note, "local_log": str(dest_ts)}
        packed = pack_transcript(dest_ts, password=game_password)
        body = render(
            session_id=self.state.session_id,
            login_pt=self.state.login_pt(),
            exit_pt=format_pt(),
            deadline_pt=self.state.deadline_pt(),
            online=self.online_seen,
            events=load_jsonl(self.events_path),
            deliveries=self.deliveries,
            still_pending=followups.still_pending(),
            bugs=self.bugs,
            bugs_md_lines=self._bugs_md_lines(),
            drops=self.drops,
            exit_note=self.exit_note,
            phrases=self.phrase_set or {},
            used_fallback=self.used_fallback,
        )
        body += "```text\n" + packed + "\n```\n"
        filename = f"{self.state.session_id}.md"
        log_path = self.sess_dir / filename
        log_path.write_text(body, encoding="utf-8")
        # Also keep a copy next to earlier session logs.
        archive = paths.LOCAL_PUBLISHED_LOGS / filename
        archive.write_text(body, encoding="utf-8")
        self.state.log_written = True
        save(self.state)
        try:
            message = f"SinGrokBot session log {self.state.session_id.replace('_', ' ').replace('-PT', ' PT')}"
            # Filename is YYYY-MM-DD_HHMM-PT; message follows the existing style.
            repo = self.cfg.log_repo_resolved()
            branch = self.cfg.log_branch_resolved()
            directory = self.cfg.log_dir_resolved()
            commit = publish(
                log_path,
                filename,
                f"SinGrokBot session log {self.state.session_id[:-3].replace('_', ' ')} PT",
                repo=repo,
                branch=branch,
                directory=directory,
            )
            self.state.published = True
            self.state.commit = commit
            save(self.state)
            link = url_for(filename, repo=repo, branch=branch, directory=directory)
        except PublishError as e:
            commit = ""
            link = ""
            self._event(type="publish_failed", error=str(e))
            self.report_error("publish_failed", str(e))
            raise
        self._event(type="published", commit=commit, url=link)
        self._health("published", world="no", office="no")
        return {"path": str(log_path), "url": link, "commit": commit, "exit": self.exit_note, "local_log": str(log_path)}


GOSSIP_CAP_RULE = (
    "Gossip response cap (Frederick, 2026-12-19): answer an unaddressed/general gossip question in at most "
    "1 gossip message, and a gossip question addressed to SinGrokBot in at most 2 gossip messages. "
    "gossip_reply_limit is the limit for this wake. If a fuller answer is needed, use the last allowed "
    "gossip message to invite the player to come see SinGrokBot at his office to talk it out. "
    "Tells and says are not capped by this rule."
)


def gossip_reply_limit(batch) -> int | None:
    """Gossip message limit for a wake batch, or None when the wake is not a gossip question.

    2 if any gossip line in the batch is addressed to SinGrokBot (mention, Sin's gossip, bug
    report naming him); 1 if the batch only has unaddressed/general gossip questions.
    """
    on_gossip = [t for t in batch if t.channel == "gossip" and t.kind in {"gossip_question", "mention", "bug"}]
    if not on_gossip:
        return None
    if any(t.kind == "mention" or t.addressed() for t in on_gossip):
        return 2
    return 1


def _only_move(text: str) -> bool:
    from .sin_move import is_sin_movement
    return is_sin_movement(text) and len(text.strip()) < 48
