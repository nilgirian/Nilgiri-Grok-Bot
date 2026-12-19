"""Keeper usage optimizations (Frederick, 2026-12-19):
1. box pauses no longer post a keeper_error webhook wake;
2. tiny casual Sin gossip ("ya", "ok", "lol") no longer wakes the bot;
3. phrases written before start skip the session_start webhook wake.
Unit tests only: no network, no game connection, no publish."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import var_isolation  # noqa: E402,F401  (points all keeper var/ paths at a temp dir)

from test_keeper import UnansweredWakeTests, ReconnectGossipTests  # noqa: E402


class BoxPauseNoWebhookTests(unittest.TestCase):
    _events = UnansweredWakeTests._events

    class FakeMud:
        def __init__(self, answer):
            self.answer = answer
            self.probes = []
        def probe(self, timeout=12.0):
            self.probes.append(timeout)
            return self.answer

    def _keeper(self, d):
        k = UnansweredWakeTests._keeper(self, d)
        k.cfg.quiet_test = False  # a POST would be recorded by the patch below
        return k

    def _run(self, d, gap, answer):
        from singrokbot_keeper.mud import MudError
        k = self._keeper(d)
        k.mud = self.FakeMud(answer)
        k._ingest = lambda chunk: None
        posted = []
        raised = None
        with mock.patch("singrokbot_keeper.keeper.post_event", side_effect=lambda cfg, p, **kw: (posted.append(p), (True, "http 200"))[1]), \
             mock.patch("singrokbot_keeper.webhook.post_event", side_effect=lambda cfg, p, **kw: (posted.append(p), (True, "http 200"))[1]):
            try:
                k._on_box_pause(gap)
            except MudError as e:
                raised = e
        return k, posted, raised

    def test_long_pause_with_dead_link_logs_but_posts_no_webhook(self):
        with tempfile.TemporaryDirectory() as d:
            k, posted, raised = self._run(d, 1993.0, None)
            self.assertIsNotNone(raised)
            self.assertIn("box paused 1993s", str(raised))  # still reconnects at once via _recover
            self.assertEqual(k.mud.probes, [8.0])
            ev = self._events(k)
            bp = [e for e in ev if e["type"] == "box_pause"]
            self.assertEqual(len(bp), 1)
            self.assertFalse(bp[0]["link_alive"])
            self.assertFalse([e for e in ev if e["type"] in {"keeper_error", "keeper_error_posted"}])
            self.assertEqual(posted, [])

    def test_long_pause_with_live_link_logs_but_posts_no_webhook(self):
        with tempfile.TemporaryDirectory() as d:
            k, posted, raised = self._run(d, 1500.0, "Visible players: 2\n")
            self.assertIsNone(raised)
            ev = self._events(k)
            bp = [e for e in ev if e["type"] == "box_pause"]
            self.assertEqual(len(bp), 1)
            self.assertTrue(bp[0]["link_alive"])
            self.assertFalse([e for e in ev if e["type"] in {"keeper_error", "keeper_error_posted"}])
            self.assertEqual(posted, [])
            # A survived pause is still listed under "Drops and reconnects" in the session log.
            self.assertEqual(len([x for x in k.drops if "box paused 1500s: link survived" in x]), 1)

    def test_short_pause_still_silent(self):
        with tempfile.TemporaryDirectory() as d:
            k, posted, raised = self._run(d, 90.0, None)
            self.assertIsNotNone(raised)
            self.assertEqual(posted, [])

    def test_timer_shift_still_applies(self):
        import time
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            k.mud = self.FakeMud("Visible players: 2\n")
            k._ingest = lambda chunk: None
            before = time.time() - 1500
            k._awaiting.append({"at": before, "kind": "tell", "player": "Bezos",
                                "channel": "tell", "text": "hi", "flagged": False})
            k._on_box_pause(1500.0)
            self.assertAlmostEqual(k._awaiting[0]["at"], before + 1500.0, delta=1.0)

    def test_real_keeper_errors_still_post(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            posted = []
            with mock.patch("singrokbot_keeper.keeper.post_event", side_effect=lambda cfg, p, **kw: (posted.append(p), (True, "http 200"))[1]):
                k.report_error("login_failed", "x")
            self.assertEqual(len(posted), 1)
            self.assertEqual(posted[0]["kind"], "keeper_error")


class SinGossipChatterTests(unittest.TestCase):
    SKIP = ["ya", "ya me too", "ok", "okay", "lol", "lmao", "haha", "thanks", "thx", "ty", "nice",
            "cool", "yep", "yup", "nope", "no", "yes", "sure", "hmm", "oof", "wow", "ah", "oh",
            "heh", "true", "word", "np", "gg", "brb", "afk", "Ya.", "LOL!", "ok thanks", "haha nice one",
            "very cool", "...", "k"]
    WAKE = ["weird.. it doesn't show", "I was wondering if you were still with us...",
            "I was wondering if you were still with us and able to respond",
            "still there?", "ok?", "ya?", "are you there", "what happened", "why so quiet",
            "stop", "quit", "reload", "encamp now", "check the board", "come back", "stay here",
            "please stop", "thanks SinGrok", "ok bot", "nice one SinGrokBot", "hey bot",
            "it's broken", "good morning everyone all"]

    def c(self, text, who="Sin"):
        from singrokbot_keeper.detect import classify_line
        return classify_line(f'{who} gossips, "{text}"')

    def test_tiny_casual_sin_gossip_is_skipped(self):
        for t in self.SKIP:
            with self.subTest(t=t):
                self.assertIsNone(self.c(t))

    def test_questions_commands_names_and_substantive_lines_still_wake(self):
        for t in self.WAKE:
            with self.subTest(t=t):
                r = self.c(t)
                self.assertIsNotNone(r)
                self.assertIn(r.kind, {"mention", "bug"})

    def test_prompt_prefix_chatter_skipped(self):
        from singrokbot_keeper.detect import classify_line
        self.assertIsNone(classify_line('<30h 100m 97v> [13:04:00] Sin gossips, "ya me too"'))
        self.assertIsNotNone(classify_line('<30h 100m 97v> [13:04:00] Sin gossips, "still there?"'))

    def test_sin_tells_are_never_filtered(self):
        from singrokbot_keeper.detect import classify_line
        r = classify_line('Sin tells you, "ok"')
        self.assertIsNotNone(r)
        self.assertEqual(r.kind, "tell")

    def test_other_players_naming_bot_still_wake_with_short_text(self):
        from singrokbot_keeper.detect import classify_line
        r = classify_line('Bezos gossips, "thanks SinGrokBot"')
        self.assertEqual(r.kind, "mention")

    def test_sin_movement_still_sin_move(self):
        self.assertEqual(self.c("north").kind, "sin_move")

    def test_continuation_does_not_revive_sin_chatter(self):
        import time
        from singrokbot_keeper.detect import continuation
        recent = {"sin": time.time() + 300, "bezos": time.time() + 300}
        self.assertIsNone(continuation('Sin gossips, "lol"', recent, time.time()))
        self.assertIsNotNone(continuation('Sin gossips, "weird.. it doesn\'t show"', recent, time.time()))
        self.assertIsNotNone(continuation('Bezos says, "ok"', recent, time.time()))


PHRASES = {
    "arrival": "SinGrokBot unlocks the office, dusts the suggestion box and sets out fresh index cards.",
    "farewell_gossip": "SinGrokBot files the last index card, turns off the office lamp and heads out.",
    "farewell_say": "The office is closed for now. Thanks for stopping by.",
}


class PreloadedPhrasesTests(unittest.TestCase):
    _restore = ReconnectGossipTests._restore
    ARRIVAL = ReconnectGossipTests.ARRIVAL
    def _setup(self, d):
        k, sent = ReconnectGossipTests._setup(self, d)
        k.phrases_path.unlink()  # nothing written yet for this sitting
        k.cfg.phrases_wait_seconds = 0.0
        fired = []
        k._fire = lambda payload: fired.append(payload) or True
        return k, sent, fired

    def _events(self, k):
        return UnansweredWakeTests._events(self, k)

    def _start(self, k, **kw):
        with mock.patch("singrokbot_keeper.keeper.time.sleep"):
            k.session_start_wake(**kw)

    def test_valid_preload_skips_session_start_wake_and_announces_once(self):
        from singrokbot_keeper import paths
        with tempfile.TemporaryDirectory() as d:
            k, sent, fired = self._setup(d)
            src = Path(d) / "my-phrases.json"
            src.write_text(json.dumps(PHRASES))
            self._start(k, preload=src, preload_explicit=True)
            self.assertEqual(fired, [])
            self.assertEqual([t for t in sent if t.startswith("gossip ")], ["gossip " + PHRASES["arrival"]])
            saved = json.loads(k.phrases_path.read_text())
            self.assertEqual(saved["arrival"], PHRASES["arrival"])
            self.assertEqual(saved["farewell_gossip"], PHRASES["farewell_gossip"])
            self.assertEqual(saved["farewell_say"], PHRASES["farewell_say"])
            self.assertEqual(k.phrase_set["farewell_gossip"], PHRASES["farewell_gossip"])
            self.assertFalse(k.used_fallback)
            self.assertTrue(k.state.phrases_ready)
            hist = paths.PHRASE_HISTORY.read_text()
            for line in PHRASES.values():
                self.assertIn(line, hist)
            ev = self._events(k)
            self.assertEqual(len([e for e in ev if e["type"] == "phrases_preloaded"]), 1)
            self.assertTrue(src.is_file())  # an explicit --phrases file is left alone

    def test_farewell_say_optional(self):
        with tempfile.TemporaryDirectory() as d:
            k, sent, fired = self._setup(d)
            src = Path(d) / "p.json"
            src.write_text(json.dumps({k2: v for k2, v in PHRASES.items() if k2 != "farewell_say"}))
            self._start(k, preload=src, preload_explicit=True)
            self.assertEqual(fired, [])
            self.assertEqual(k.phrase_set["farewell_say"], PHRASES["farewell_gossip"])

    def test_default_file_is_used_and_retired(self):
        from singrokbot_keeper import paths, phrases
        with tempfile.TemporaryDirectory() as d:
            k, sent, fired = self._setup(d)
            old_var = paths.VAR
            paths.VAR = Path(d)
            try:
                default = phrases.default_preload_path()
                self.assertEqual(default, Path(d) / "phrases-next.json")
                default.write_text(json.dumps(PHRASES))
                self._start(k, preload=default, preload_explicit=False)
                self.assertEqual(fired, [])
                self.assertFalse(default.exists())
                self.assertTrue(list(Path(d).glob("phrases-next.used-*.json")))
            finally:
                paths.VAR = old_var

    def _assert_fallback(self, d, k, fired, src):
        self._start(k, preload=src, preload_explicit=True)
        self.assertEqual([p["kind"] for p in fired], ["session_start"])
        ev = self._events(k)
        self.assertEqual(len([e for e in ev if e["type"] == "phrases_preload_rejected"]), 1)

    def test_missing_preload_falls_back_to_session_start(self):
        with tempfile.TemporaryDirectory() as d:
            k, sent, fired = self._setup(d)
            self._assert_fallback(d, k, fired, Path(d) / "nope.json")

    def test_invalid_json_falls_back_to_session_start(self):
        with tempfile.TemporaryDirectory() as d:
            k, sent, fired = self._setup(d)
            src = Path(d) / "p.json"; src.write_text("{not json")
            self._assert_fallback(d, k, fired, src)

    def test_missing_field_falls_back_to_session_start(self):
        with tempfile.TemporaryDirectory() as d:
            k, sent, fired = self._setup(d)
            src = Path(d) / "p.json"; src.write_text(json.dumps({"arrival": PHRASES["arrival"]}))
            self._assert_fallback(d, k, fired, src)

    def test_reused_line_falls_back_to_session_start(self):
        from singrokbot_keeper import paths
        with tempfile.TemporaryDirectory() as d:
            k, sent, fired = self._setup(d)
            paths.PHRASE_HISTORY.write_text(PHRASES["farewell_gossip"].upper() + "\n")
            src = Path(d) / "p.json"; src.write_text(json.dumps(PHRASES))
            self._assert_fallback(d, k, fired, src)

    def test_command_like_line_falls_back(self):
        with tempfile.TemporaryDirectory() as d:
            k, sent, fired = self._setup(d)
            src = Path(d) / "p.json"; src.write_text(json.dumps({**PHRASES, "arrival": "quit"}))
            self._assert_fallback(d, k, fired, src)

    def test_no_preload_keeps_session_start_wake(self):
        with tempfile.TemporaryDirectory() as d:
            k, sent, fired = self._setup(d)
            self._start(k)
            self.assertEqual([p["kind"] for p in fired], ["session_start"])

    def test_cli_accepts_phrases_flag(self):
        from singrokbot_keeper.__main__ import build_parser
        args = build_parser().parse_args(["--hours", "3", "--phrases", "/tmp/x.json"])
        self.assertEqual(args.phrases, "/tmp/x.json")
        self.assertEqual(args.hours, 3.0)
        self.assertIsNone(build_parser().parse_args(["--hours", "3"]).phrases)

    def test_start_path_passes_preload_and_resume_does_not(self):
        import inspect
        from singrokbot_keeper import __main__ as m
        src = inspect.getsource(m._run_live)
        start = src.split("if not resume or not st.phrases_ready:", 1)[1].split("\n        else:", 1)[0]
        self.assertIn("session_start_wake(preload=preload", start)
        self.assertIn("default_preload_path", start)
        self.assertNotIn("preload", inspect.getsource(m.cmd_resume))


if __name__ == "__main__":
    unittest.main()
