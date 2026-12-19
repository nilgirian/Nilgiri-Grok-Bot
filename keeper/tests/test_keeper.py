import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import var_isolation  # noqa: E402,F401  (points all keeper var/ paths at a temp dir)
from singrokbot_keeper.outbox import TellDeduper, Outbox
from singrokbot_keeper.mud import Mud, MudError
from singrokbot_keeper.logpack import redact

ARES = [
    "Ares: about your loot bug, it's confirmed. A fix is waiting for review. Until it's live, use 'get all from corpse' instead of 'get all corpse'.",
    "Ares: the dirty iron ring comes from Gno the bum in Newtonia, so you were right. He wanders and flees when hurt, and he returns after the zone resets.",
    "Ring: Gno the bum in Newtonia wears the dirty iron ring. He wanders, flees when hurt, and returns after the zone resets. Start at A cobblestone road, just inside the zone.",
    "Loot: confirmed, `get all corpse` picks up the corpse instead of looting. A fix is awaiting review. Until live, use `get all from corpse`.",
    "Swords: elven sword of silver (ice golem, Barrik's Keep; anti-evil), jagged scimitar (goblin guards, Miden'Nir), or a large broad sword from the Midgaard weaponsmith. More in the wiki.",
]


class DedupeTests(unittest.TestCase):
    def test_ares_duplicates_dropped(self):
        d = TellDeduper()
        sent = []
        for t in ARES:
            if not d.is_repeat("Ares", t):
                d.remember("Ares", t)
                sent.append(t)
        self.assertEqual(len(sent), 3)  # loot, ring, swords once each

    def test_other_player_not_affected(self):
        d = TellDeduper()
        d.remember("Ares", ARES[0])
        self.assertFalse(d.is_repeat("Farsis", ARES[0]))

    def test_new_topic_allowed(self):
        d = TellDeduper()
        d.remember("Ares", ARES[0])
        self.assertFalse(d.is_repeat("Ares", "Ares: recall needs an origin, set it at a banker with naturalize."))


class MudTests(unittest.TestCase):
    def test_start_offset_skips_stale_log(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            (run / "out.log").write_text("player@x's password: stale Do you want text color")
            m = Mud(run)
            m._secrets = ["hunter2"]
            m._stamp("echo hunter2 here")
            self.assertNotIn("hunter2", (run / "out.log").read_text())
            self.assertNotIn("hunter2", (run / "ts.log").read_text())

    def test_connected_false_after_eof(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            m = Mud(Path(d))
            class C:
                def isalive(self): return True
            m.child = C()
            self.assertTrue(m.connected())
            m.eof = True
            self.assertFalse(m.connected())

    def test_logpack_redacts(self):
        self.assertNotIn("sekrit", redact("pw sekrit here", "sekrit"))


if __name__ == "__main__":
    unittest.main()


class DetectAddressTests(unittest.TestCase):
    def c(self, line):
        from singrokbot_keeper.detect import classify_line
        return classify_line(line)

    def test_name_at_end_is_mention(self):
        t = self.c('Ares gossips, "thanks SinGrokBot"')
        self.assertIsNotNone(t); self.assertEqual(t.kind, "mention")

    def test_name_in_middle_is_mention(self):
        t = self.c('Jorg gossips, "what do you think, SinGrok?"')
        self.assertIsNotNone(t); self.assertEqual(t.kind, "mention")

    def test_name_in_say_comment_is_mention(self):
        t = self.c('Muse says, "nice office you have, SinGrokBot."')
        self.assertIsNotNone(t); self.assertEqual(t.kind, "mention")

    def test_name_with_bug_is_bug(self):
        t = self.c('Ares gossips, "that is broken, SinGrokBot"')
        self.assertIsNotNone(t); self.assertEqual(t.kind, "bug")

    def test_say_question_without_name_is_mention(self):
        t = self.c('Muse asks, "how do I learn the strength spell?"')
        self.assertIsNotNone(t); self.assertEqual(t.kind, "mention"); self.assertEqual(t.channel, "say")
        t = self.c('Muse says, "where is the banker"')
        self.assertIsNotNone(t); self.assertEqual(t.kind, "mention")

    def test_say_statement_without_name_is_ignored(self):
        self.assertIsNone(self.c('Muse says, "nice weather today."'))

    def test_gossip_question_still_gossip_question(self):
        t = self.c('Jorg gossips, "why would a newt kill another newt?"')
        self.assertIsNotNone(t); self.assertEqual(t.kind, "gossip_question")

    def test_self_echo_ignored(self):
        self.assertIsNone(self.c('You gossip, "hello SinGrokBot fans, why not?"'))
        self.assertIsNone(self.c('You say, "how are you?"'))

    def test_noise_ignored(self):
        self.assertIsNone(self.c('Auction gossips, "SinGrokBot bids on a sword?"'))


class OutboxResumeTests(unittest.TestCase):
    def _setup(self, d):
        import json
        p = Path(d) / "outbox.jsonl"
        o = Outbox(p, session_id="s")
        o.set_start(None, resume=False)
        with p.open("a") as f:
            f.write(json.dumps({"session_id": "s", "channel": "gossip", "text": "hello there"}) + chr(10))
        self.assertEqual(len(o.read_new()), 1)
        return p

    def test_resume_with_saved_offset_resends_nothing(self):
        import tempfile
        from singrokbot_keeper.outbox import Outbox as _O
        with tempfile.TemporaryDirectory() as d:
            p = self._setup(d)
            saved = p.stat().st_size
            o2 = _O(p, session_id="s")
            o2.set_start(saved, resume=True)
            self.assertEqual(o2.read_new(), [])

    def test_resume_without_saved_offset_starts_at_end(self):
        import tempfile
        from singrokbot_keeper.outbox import Outbox as _O
        with tempfile.TemporaryDirectory() as d:
            p = self._setup(d)
            o2 = _O(p, session_id="s")
            o2.set_start(None, resume=True)
            self.assertEqual(o2.read_new(), [])

    def test_fresh_start_reads_from_zero(self):
        import tempfile, json
        from singrokbot_keeper.outbox import Outbox as _O
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "outbox.jsonl"
            p.write_text(json.dumps({"session_id": "s", "channel": "gossip", "text": "first"}) + chr(10))
            o = _O(p, session_id="s")
            o.set_start(None, resume=False)
            self.assertEqual(len(o.read_new()), 1)

    def test_stop_flag_parsed(self):
        from singrokbot_keeper.__main__ import build_parser
        self.assertTrue(build_parser().parse_args(["--stop"]).stop)


class SpeechDedupeTests(unittest.TestCase):
    def _keeper(self, d, resume):
        from singrokbot_keeper import keeper as km, paths
        from singrokbot_keeper.session_state import SessionState
        import time
        paths.VAR = Path(d)
        paths.SESSIONS_DIR = Path(d) / "sessions"
        km.session_dir = lambda sid: (paths.SESSIONS_DIR / sid)
        (paths.SESSIONS_DIR / "s1").mkdir(parents=True, exist_ok=True)
        run = Path(d) / "run"; run.mkdir(exist_ok=True)
        st = SessionState(session_id="s1", login_epoch=time.time(), deadline_epoch=time.time() + 3600, hours=1, pid=1)
        cfg = km.Config() if hasattr(km, "Config") else None
        if cfg is None:
            from singrokbot_keeper.config import Config
            cfg = Config()
        k = km.Keeper(cfg, st, run, resume=resume)
        sent = []
        k.mud.send = lambda t: sent.append(t)
        return k, sent, st

    def test_identical_gossip_and_say_not_sent_twice_across_resume(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            k, sent, st = self._keeper(d, False)
            k._send("gossip hello everyone")
            k._send("gossip hello everyone")
            k._send("say hi there")
            k._send("say hi there")
            self.assertEqual(sent, ["gossip hello everyone", "say hi there"])
            # record as the keeper would, then simulate --resume
            k._event(type="reply", channel="gossip", to=None, text="hello everyone")
            k._event(type="reply", channel="say", to=None, text="hi there")
            k2, sent2, _ = self._keeper(d, True)
            k2._send("gossip hello everyone")
            k2._send("say hi there")
            k2._send("gossip something new")
            self.assertEqual(sent2, ["gossip something new"])


class PublishStdinTests(unittest.TestCase):
    def test_large_log_is_sent_on_stdin_not_argv(self):
        import base64, json, tempfile
        from unittest import mock
        from singrokbot_keeper import publish as pub

        big = b"# log" + bytes([10]) + b"x" * 3_000_000
        calls = []
        state = {"published": False}

        def fake_run(cmd, check=False, capture_output=True, input=None):
            calls.append((list(cmd), input))
            r = mock.Mock()
            r.returncode = 0
            r.stderr = b""
            if "-X" in cmd:
                state["published"] = True
                r.stdout = json.dumps({"commit": {"sha": "abc123"}}).encode()
            elif state["published"] and any("/contents/" in c for c in cmd):
                r.stdout = json.dumps({"content": base64.b64encode(big).decode(), "sha": "f"}).encode()
            elif any("/contents/" in c for c in cmd):
                r.returncode = 1
                r.stdout = b""
            else:
                r.stdout = json.dumps({"name": "main"}).encode()
            return r

        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "big.md"
            f.write_bytes(big)
            with mock.patch.object(pub.subprocess, "run", side_effect=fake_run):
                sha = pub.publish(f, "big.md", "msg", repo="o/r", branch="main", directory="logs")
        self.assertEqual(sha, "abc123")
        put = [(c, i) for c, i in calls if "-X" in c]
        self.assertEqual(len(put), 1)
        cmd, inp = put[0]
        self.assertIn("--input", cmd)
        self.assertTrue(all(len(a) < 1000 for a in cmd))
        self.assertEqual(base64.b64decode(json.loads(inp)["content"]), big)


class UnansweredWakeTests(unittest.TestCase):
    def _keeper(self, d):
        from singrokbot_keeper import keeper as km, paths
        from singrokbot_keeper.config import Config
        from singrokbot_keeper.session_state import SessionState
        import time
        paths.SESSIONS_DIR = Path(d) / "sessions"
        km.session_dir = lambda sid: _mk(paths.SESSIONS_DIR / sid)
        run = Path(d) / "run"; run.mkdir(exist_ok=True)
        st = SessionState(session_id="s2", login_epoch=time.time(), deadline_epoch=time.time() + 3600, hours=1, pid=1)
        cfg = Config()
        cfg.quiet_test = True  # never POST in tests
        return km.Keeper(cfg, st, run, resume=False)

    def _events(self, k):
        import json
        if not k.events_path.exists():
            return []
        return [json.loads(l) for l in k.events_path.read_text().splitlines() if l.strip()]

    def test_unanswered_wake_flagged_once_and_logged(self):
        import tempfile, time
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            k._awaiting.append({"at": time.time() - 200, "kind": "mention", "player": "Bezos",
                                "channel": "gossip", "text": "singrok have the protection spells been fixed?", "flagged": False})
            k._check_unanswered()
            k._check_unanswered()
            ev = self._events(k)
            self.assertEqual(sum(1 for e in ev if e["type"] == "wake_unanswered"), 1)
            self.assertEqual(sum(1 for e in ev if e["type"] == "keeper_error" and e["reason"] == "wake_unanswered"), 1)
            self.assertIn("Bezos", (k.sess_dir / "unanswered.md").read_text())

    def test_reply_before_timeout_not_flagged(self):
        import tempfile, time
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            k._awaiting.append({"at": time.time() - 200, "kind": "mention", "player": "A", "channel": "gossip", "text": "q", "flagged": False})
            k._mark_answered(_Item("gossip", "A, here is the answer"))
            k._check_unanswered()
            self.assertFalse(any(e["type"] == "wake_unanswered" for e in self._events(k)))

    def test_late_reply_after_flag_does_not_resend_or_reflag(self):
        import tempfile, time
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            k._awaiting.append({"at": time.time() - 200, "kind": "tell", "player": "A", "channel": "tell", "text": "q", "flagged": False})
            k._check_unanswered()
            k._mark_answered(_Item("tell", "late answer", to="A"))
            k._check_unanswered()
            ev = self._events(k)
            self.assertEqual(sum(1 for e in ev if e["type"] == "wake_unanswered"), 1)
            self.assertEqual(sum(1 for e in ev if e["type"] == "wake_answered_late"), 1)
            self.assertEqual(k._awaiting, [])

    def test_rejected_burst_reported_once(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            for _ in range(5):
                k._note_rejected("invalid JSON")
            ev = self._events(k)
            self.assertEqual(sum(1 for e in ev if e["type"] == "keeper_error" and e["reason"] == "outbox_rejected"), 1)


def _mk(p):
    p.mkdir(parents=True, exist_ok=True)
    return p


class BugsMdSummaryTests(unittest.TestCase):
    def _render(self, bugs, md):
        from singrokbot_keeper.summary import render
        return render(session_id="s", login_pt="a", exit_pt="b", deadline_pt="c", online=[], events=[],
                      deliveries=[], still_pending=[], bugs=bugs, drops=[], exit_note="x", phrases={},
                      used_fallback=False, bugs_md_lines=md)

    def test_bugs_md_entries_appear(self):
        out = self._render([], ["- Bezos (gossip): Miracle text shows (caster_hitpoints) - https://github.com/nilgirian/Nilgiri-IM-Client/issues/221"])
        self.assertIn("issues/221", out)
        self.assertNotIn("## Bug reports (unverified player observations)" + chr(10) + "- None.", out)

    def test_none_when_empty(self):
        out = self._render([], [])
        self.assertIn("## Bug reports (unverified player observations)" + chr(10) + "- None.", out)


class _Item:
    def __init__(self, channel, text="", to=None, wake_id=None):
        self.channel, self.text, self.to, self.wake_id = channel, text, to, wake_id


class ReplyMatchingTests(unittest.TestCase):
    def _keeper(self, d):
        return UnansweredWakeTests._keeper(self, d)

    def _events(self, k):
        return UnansweredWakeTests._events(self, k)

    def _two(self, k):
        import time
        t = time.time() - 200
        k._awaiting.append({"at": t, "kind": "mention", "player": "Bezos", "players": ["Bezos"], "channel": "gossip", "text": "q1", "flagged": False, "wake_id": "w1"})
        k._awaiting.append({"at": t, "kind": "mention", "player": "Prometheus", "players": ["Prometheus"], "channel": "gossip", "text": "q2", "flagged": False, "wake_id": "w2"})

    def _flagged(self, k):
        return sorted(e["player"] for e in self._events(k) if e["type"] == "wake_unanswered")

    def test_two_open_one_answered_by_name_other_flagged(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            self._two(k)
            k._mark_answered(_Item("gossip", "Bezos, here is your answer."))
            k._check_unanswered()
            self.assertEqual(self._flagged(k), ["Prometheus"])

    def test_match_by_wake_id(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            self._two(k)
            k._mark_answered(_Item("gossip", "no names here", wake_id="w2"))
            k._check_unanswered()
            self.assertEqual(self._flagged(k), ["Bezos"])

    def test_tell_matches_recipient(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            self._two(k)
            k._mark_answered(_Item("tell", "answer", to="prometheus"))
            k._check_unanswered()
            self.assertEqual(self._flagged(k), ["Bezos"])

    def test_name_match_is_whole_word_and_case_insensitive(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            self._two(k)
            k._mark_answered(_Item("say", "bezosian things"))  # not a whole-word match
            k._mark_answered(_Item("say", "hello BEZOS"))
            k._check_unanswered()
            self.assertEqual(self._flagged(k), ["Prometheus"])

    def test_unmatched_line_clears_nothing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            self._two(k)
            k._mark_answered(_Item("gossip", "Office hours continue."))
            k._check_unanswered()
            self.assertEqual(self._flagged(k), ["Bezos", "Prometheus"])

    def test_outbox_accepts_wake_id(self):
        import json
        from singrokbot_keeper.outbox import parse_line
        item = parse_line(json.dumps({"session_id": "s", "channel": "gossip", "text": "hi", "wake_id": "w3"}), session_id="s")
        self.assertEqual(item.wake_id, "w3")
        item = parse_line(json.dumps({"session_id": "s", "channel": "gossip", "text": "hi"}), session_id="s")
        self.assertIsNone(item.wake_id)


class ClockJumpTests(unittest.TestCase):
    def test_clock_jumped_cases(self):
        from singrokbot_keeper.mud import clock_jumped
        self.assertFalse(clock_jumped(100.0, 50.0, 100.2, 50.2))
        self.assertTrue(clock_jumped(100.0, 50.0, 400.0, 50.2))   # wall only (frozen box)
        self.assertTrue(clock_jumped(100.0, 50.0, 100.2, 350.0))  # monotonic only
        self.assertTrue(clock_jumped(100.0, 50.0, 400.0, 350.0))  # both

    def test_probe_survives_freeze_mid_probe(self):
        """A freeze during the 15 s wait must not count as a miss when the answer is already there."""
        import tempfile
        from singrokbot_keeper import mud as mm

        class FakeTime:
            def __init__(self):
                self.now = 1000.0
                self.mono = 10.0
                self.sleeps = 0
            def time(self):
                return self.now
            def monotonic(self):
                return self.mono
            def sleep(self, s):
                self.sleeps += 1
                self.now += s
                self.mono += s
                if self.sleeps == 1:
                    self.now += 600.0  # box frozen for 10 minutes
                    self.mono += 600.0
                    (self.out / "out.log").open("a").write("Visible players: 3\n")
            def strftime(self, fmt):
                return "00:00:00"

        class Child:
            def send(self, payload): pass
            def isalive(self): return True

        with tempfile.TemporaryDirectory() as d:
            m = mm.Mud(Path(d))
            m.child = Child()
            ft = FakeTime()
            ft.out = Path(d)
            real = mm.time
            mm.time = ft
            try:
                chunk = m.probe(timeout=15.0)
            finally:
                mm.time = real
            self.assertIsNotNone(chunk)
            self.assertIn("Visible players: 3", chunk)
            self.assertTrue(m.paused_in_probe)


class BoxPauseTests(unittest.TestCase):
    _keeper = UnansweredWakeTests._keeper
    _events = UnansweredWakeTests._events

    class FakeMud:
        def __init__(self, answer):
            self.answer = answer
            self.probes = []
        def probe(self, timeout=12.0):
            self.probes.append(timeout)
            return self.answer

    def test_pause_with_dead_link_reconnects_at_once_without_alert(self):
        import tempfile
        from singrokbot_keeper.mud import MudError
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            k.mud = self.FakeMud(None)
            with self.assertRaises(MudError) as cm:
                k._on_box_pause(1993.0)
            self.assertIn("box paused 1993s", str(cm.exception))
            self.assertEqual(k.mud.probes, [8.0])  # one short probe, not 2 x 15 s
            ev = self._events(k)
            bp = [e for e in ev if e["type"] == "box_pause"]
            self.assertEqual(len(bp), 1)
            self.assertFalse(bp[0]["link_alive"])
            # Since 2026-12-19 a recoverable box pause is logged but posts no keeper_error webhook.
            self.assertEqual(sum(1 for e in ev if e["type"] == "keeper_error"), 0)

    def test_pause_with_live_link_does_not_reconnect(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            k.mud = self.FakeMud("Visible players: 2\n")
            k._ingest = lambda chunk: None
            k._on_box_pause(300.0)  # must not raise
            bp = [e for e in self._events(k) if e["type"] == "box_pause"]
            self.assertTrue(bp[0]["link_alive"])

    def test_short_pause_does_not_alert(self):
        import tempfile
        from singrokbot_keeper.mud import MudError
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            k.mud = self.FakeMud(None)
            with self.assertRaises(MudError):
                k._on_box_pause(90.0)
            self.assertFalse([e for e in self._events(k) if e["type"] == "keeper_error"])

    def test_pending_wake_timer_shifted_so_pause_is_not_unanswered(self):
        import tempfile, time
        from singrokbot_keeper.mud import MudError
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            k.mud = self.FakeMud(None)
            k._awaiting.append({"at": time.time() - 1500, "kind": "tell", "player": "Bezos",
                                "channel": "tell", "text": "hi", "flagged": False})
            with self.assertRaises(MudError):
                k._on_box_pause(1500.0)
            k._check_unanswered()
            self.assertFalse([e for e in self._events(k) if e["type"] == "wake_unanswered"])


class SessionPhraseTests(unittest.TestCase):
    """After --resume the farewell must use this sitting's phrases.json (2026-12-13)."""

    PHRASES = {
        "session_id": "s1",
        "channel": "phrases",
        "arrival": "SinGrokBot has wandered in, map in one hand and a lukewarm cup of tea in the other.",
        "farewell_gossip": "SinGrokBot is closing the office, locking the door and pocketing the tea.",
        "farewell_say": "Office is closed. Take care out there.",
    }

    def _setup(self, d, phrases):
        import json
        from singrokbot_keeper import paths
        from unittest import mock
        # Hard guard: a unit test must never publish.
        guard = mock.patch("singrokbot_keeper.keeper.publish", side_effect=AssertionError("publish called from test"))
        guard.start()
        self.addCleanup(guard.stop)
        k, sent, st = SpeechDedupeTests._keeper(self, d, resume=True)
        # Keep phrase history and session state inside the temp dir, never the real var/.
        from singrokbot_keeper import session_state
        self._old = (paths.PHRASE_HISTORY, paths.STATE_DIR, session_state.paths.STATE_DIR)
        paths.PHRASE_HISTORY = Path(d) / "phrase-history.txt"
        paths.STATE_DIR = Path(d) / "state"
        session_state.paths.STATE_DIR = Path(d) / "state"
        self._ss = session_state
        from singrokbot_keeper import status as status_mod
        self._status = status_mod
        self._old_status = status_mod.STATUS_PATH
        status_mod.STATUS_PATH = Path(d) / "state" / "status.json"
        if phrases is not None:
            k.phrases_path.write_text(phrases if isinstance(phrases, str) else json.dumps(phrases))
        return k, sent, st

    def _teardown(self):
        from singrokbot_keeper import paths
        paths.PHRASE_HISTORY, paths.STATE_DIR, self._ss.paths.STATE_DIR = self._old
        self._status.STATUS_PATH = self._old_status

    def test_start_remembers_then_reload_keeps_session_lines(self):
        import tempfile
        from singrokbot_keeper import phrases
        with tempfile.TemporaryDirectory() as d:
            k, _, _ = self._setup(d, self.PHRASES)
            try:
                first = phrases.load_phrases(k.phrases_path)  # session start: records history
                self.assertEqual(first["farewell_gossip"], self.PHRASES["farewell_gossip"])
                # The old resume path re-ran load_phrases, which saw the lines in history:
                again = phrases.load_phrases(k.phrases_path)
                self.assertEqual(again["farewell_gossip"], phrases.FALLBACK_FAREWELL_GOSSIP)
                reloaded = phrases.reload_session_phrases(k.phrases_path)
                self.assertEqual(reloaded["arrival"], self.PHRASES["arrival"])
                self.assertEqual(reloaded["farewell_gossip"], self.PHRASES["farewell_gossip"])
                self.assertEqual(reloaded["farewell_say"], self.PHRASES["farewell_say"])
                self.assertFalse(reloaded["used_fallback"])
            finally:
                self._teardown()

    def test_farewell_after_resume_uses_phrases_json(self):
        import tempfile
        from singrokbot_keeper import phrases
        with tempfile.TemporaryDirectory() as d:
            k, sent, st = self._setup(d, self.PHRASES)
            calls = []
            k._send = lambda t: calls.append(t)
            k.mud.exit_cleanly = lambda: "connection closed"
            try:
                phrases.load_phrases(k.phrases_path)  # session start remembered the lines
                self.assertEqual(k.phrase_set, {})  # fresh process after --resume
                k.cfg.quiet_test = True  # never publish from a unit test
                k.mud.connected = lambda: True
                k.exit_and_publish(game_password=None)
                self.assertEqual(k.phrase_set["farewell_gossip"], self.PHRASES["farewell_gossip"])
                self.assertEqual(k.phrase_set["farewell_say"], self.PHRASES["farewell_say"])
                self.assertFalse(k.used_fallback)
                self.assertIn("gossip " + self.PHRASES["farewell_gossip"], calls)
                self.assertIn("say " + self.PHRASES["farewell_say"], calls)
                self.assertFalse([c for c in calls if phrases.FALLBACK_FAREWELL_GOSSIP in c])
            finally:
                self._teardown()

    def test_resume_with_missing_phrases_falls_back(self):
        import tempfile
        from singrokbot_keeper import phrases
        with tempfile.TemporaryDirectory() as d:
            k, sent, st = self._setup(d, None)
            try:
                r = phrases.reload_session_phrases(k.phrases_path)
                self.assertEqual(r["source"], "missing")
                self.assertEqual(r["farewell_gossip"], phrases.FALLBACK_FAREWELL_GOSSIP)
                self.assertEqual(r["farewell_say"], phrases.FALLBACK_FAREWELL_SAY)
                k.cfg.quiet_test = True  # never publish from a unit test
                k.mud.connected = lambda: True
                k.exit_and_publish(game_password=None)
                self.assertEqual(k.phrase_set["farewell_gossip"], phrases.FALLBACK_FAREWELL_GOSSIP)
            finally:
                self._teardown()

    def test_resume_with_invalid_phrases_falls_back(self):
        import tempfile
        from singrokbot_keeper import phrases
        with tempfile.TemporaryDirectory() as d:
            k, sent, st = self._setup(d, "{not json")
            try:
                r = phrases.reload_session_phrases(k.phrases_path)
                self.assertEqual(r["farewell_gossip"], phrases.FALLBACK_FAREWELL_GOSSIP)
                self.assertTrue(r["used_fallback"])
            finally:
                self._teardown()

    def test_missing_file_keeps_lines_already_held(self):
        import tempfile
        from singrokbot_keeper import phrases
        with tempfile.TemporaryDirectory() as d:
            k, sent, st = self._setup(d, None)
            try:
                r = phrases.reload_session_phrases(k.phrases_path, dict(self.PHRASES))
                self.assertEqual(r["farewell_gossip"], self.PHRASES["farewell_gossip"])
            finally:
                self._teardown()

    def test_resume_branch_never_sends_arrival_and_uses_reload(self):
        import inspect
        from singrokbot_keeper import __main__ as m
        src = inspect.getsource(m._run_live)
        resume_branch = src.split("if not resume or not st.phrases_ready:", 1)[1].split("\n        else:", 1)[1].split("k.loop_until_deadline", 1)[0]
        self.assertIn("reload_session_phrases", resume_branch)
        self.assertNotIn("load_phrases(", resume_branch)
        self.assertNotIn("arrival", resume_branch)
        self.assertNotIn("session_start_wake", resume_branch)


class SinGossipTests(unittest.TestCase):
    """Any gossip from Sin counts as addressed to SinGrokBot (Frederick, 2026-12-13)."""

    def test_sin_gossip_without_name_is_mention(self):
        from singrokbot_keeper.detect import classify_line
        t = classify_line('Sin gossips, "I was wondering if you were still with us and able to respond"')
        self.assertIsNotNone(t)
        self.assertEqual((t.kind, t.player, t.channel), ("mention", "Sin", "gossip"))
        self.assertTrue(t.addressed())

    def test_sin_gossip_with_prompt_prefix(self):
        from singrokbot_keeper.detect import classify_line
        t = classify_line('<30h 100m 97v> [13:04:00] Sin gossips, "still there?"')
        self.assertEqual((t.kind, t.player, t.channel), ("mention", "Sin", "gossip"))

    def test_names_starting_with_sin_do_not_match(self):
        from singrokbot_keeper.detect import classify_line
        self.assertIsNone(classify_line('SinMuseBot gossips, "hello everyone"'))
        self.assertIsNone(classify_line('SinGrokBot gossips, "hello everyone"'))
        self.assertIsNone(classify_line('Sinclair gossips, "hello everyone"'))

    def test_own_gossip_never_triggers(self):
        from singrokbot_keeper.detect import classify_line
        self.assertIsNone(classify_line('You gossip, "I was wondering if you were still with us"'))

    def test_other_players_statement_still_ignored(self):
        from singrokbot_keeper.detect import classify_line
        self.assertIsNone(classify_line('Bezos gossips, "nice weather today"'))

    def test_sin_movement_gossip_stays_sin_move(self):
        from singrokbot_keeper.detect import classify_line
        t = classify_line('Sin gossips, "north"')
        self.assertEqual(t.kind, "sin_move")


class ReconnectGossipTests(unittest.TestCase):
    """SOP (Frederick, 2026-12-19): arrival on gossip only once, at the start of office hours.
    Reconnects after a drop or linkdead never announce arrival or "back online"."""

    ARRIVAL = "SinGrokBot lights the office lamp and opens the suggestion box for the evening."

    def _setup(self, d):
        import json
        from unittest import mock
        from singrokbot_keeper import keeper as km, paths
        from singrokbot_keeper import session_state
        # Hard guard: a unit test must never publish or read real credentials.
        for target in ("singrokbot_keeper.keeper.publish",):
            g = mock.patch(target, side_effect=AssertionError("publish called from test"))
            g.start(); self.addCleanup(g.stop)
        k = UnansweredWakeTests._keeper(self, d)
        k.cfg.quiet_test = False  # speech goes to the fake mud below, never to the game
        k.cfg.ssh_password = lambda: "test-ssh"
        g = mock.patch.object(km, "read_game_password", return_value="test-game")
        g.start(); self.addCleanup(g.stop)
        self._old_hist = paths.PHRASE_HISTORY
        paths.PHRASE_HISTORY = Path(d) / "phrase-history.txt"
        self._old_state = (paths.STATE_DIR, session_state.paths.STATE_DIR)
        paths.STATE_DIR = session_state.paths.STATE_DIR = Path(d) / "state"
        self._paths, self._ss = paths, session_state
        self.addCleanup(self._restore)
        k.phrases_path.write_text(json.dumps({
            "session_id": "s2", "channel": "phrases", "arrival": self.ARRIVAL,
            "farewell_gossip": "SinGrokBot turns the office lamp down until next sitting.",
            "farewell_say": "Office hours are over. Good night.",
        }))
        sent = []
        k.mud.send = lambda t: sent.append(t)
        k.mud.read_new = lambda: ""
        k.mud.close = lambda: None
        k.mud.login = lambda ssh_password, game_password: "IN_WORLD (reconnected)"
        k._ensure_office = lambda: None
        k._check_followups = lambda force_who: None
        return k, sent

    def _restore(self):
        self._paths.PHRASE_HISTORY = self._old_hist
        self._paths.STATE_DIR, self._ss.paths.STATE_DIR = self._old_state

    def test_session_start_announces_arrival_on_gossip(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            k, sent = self._setup(d)
            with mock.patch("singrokbot_keeper.keeper.time.sleep"):
                k.session_start_wake()
            self.assertIn(f"gossip {self.ARRIVAL}", sent)
            ev = UnansweredWakeTests._events(self, k)
            self.assertEqual([e["text"] for e in ev if e["type"] == "arrival"], [self.ARRIVAL])

    def test_reconnects_after_drop_send_no_gossip(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            k, sent = self._setup(d)
            with mock.patch("singrokbot_keeper.keeper.time.sleep"):
                k.session_start_wake()
                start_gossip = [t for t in sent if t.startswith("gossip ")]
                sent.clear()
                k._recover("link dead: no answer to who")
                k._recover("box paused 1151s: link dead")
            self.assertEqual(start_gossip, [f"gossip {self.ARRIVAL}"])
            self.assertEqual([t for t in sent if t.lower().startswith(("gossip ", "say ", "tell "))], [])
            ev = UnansweredWakeTests._events(self, k)
            self.assertEqual(sum(1 for e in ev if e["type"] == "reconnect"), 2)
            skipped = [e for e in ev if e["type"] == "reconnect_gossip_skipped"]
            self.assertEqual(len(skipped), 2)
            self.assertFalse(any(e["type"] == "reconnect_gossip" for e in ev))
            self.assertEqual(k.state.drops, 2)
