"""noop/skip outbox ack and real-var isolation (Frederick via Nilgiri Bot, 2026-12-19).

- channel "noop" (alias "skip") clears the pending wake it names without sending anything
  to the game, so an intentional silence (for example Sin gossiping to another player)
  is not flagged wake_unanswered. It logs wake_skipped.
- Running the unit tests never touches the real keeper/var/ (state/current.json etc.).
Unit tests only: no network, no game connection, no publish."""
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import var_isolation  # noqa: E402,F401

import test_keeper  # noqa: E402  (module import: keeps unittest from re-collecting its TestCases here)
from singrokbot_keeper import paths, session_state  # noqa: E402
from singrokbot_keeper import status as status_mod  # noqa: E402
from singrokbot_keeper.outbox import OutboxError, parse_line, validate  # noqa: E402

SIN_LINE = 'Sin gossips, "I gave you some money Shishioburn, spend it well"'


class NoopValidationTests(unittest.TestCase):
    def test_noop_and_skip_validate_without_text(self):
        for ch in ("noop", "skip"):
            item = parse_line(json.dumps({"session_id": "s2", "channel": ch, "wake_id": "w1",
                                          "reason": "Sin talking to another player"}), session_id="s2")
            self.assertEqual(item.channel, "noop")  # canonical form
            self.assertEqual(item.wake_id, "w1")
            self.assertEqual(item.reason, "Sin talking to another player")
            self.assertEqual(item.game_lines(), [])

    def test_noop_reason_and_wake_id_optional(self):
        item = validate({"channel": "noop"})
        self.assertIsNone(item.wake_id)
        self.assertIsNone(item.reason)
        self.assertEqual(validate({"channel": "noop", "wake_id": 3}).wake_id, "3")

    def test_noop_bad_fields_rejected(self):
        with self.assertRaises(OutboxError):
            validate({"channel": "noop", "wake_id": ["w1"]})
        with self.assertRaises(OutboxError):
            validate({"channel": "noop", "reason": 5})

    def test_noop_wrong_session_rejected(self):
        with self.assertRaises(OutboxError):
            parse_line('{"session_id":"other","channel":"noop","wake_id":"w1"}', session_id="s2")


class NoopWakeTests(unittest.TestCase):
    _events = test_keeper.UnansweredWakeTests.__dict__["_events"]
    
    def _keeper(self, d):
        k = test_keeper.UnansweredWakeTests._keeper(self, d)
        k.cfg.quiet_test = False
        self.sent = []
        k.mud.send = lambda t: self.sent.append(t)
        self.fired = []

        def fire(payload, **kw):
            self.fired.append(payload)
            return True
        k._fire = fire
        return k

    def _wake(self, k, *lines):
        for line in lines:
            k._ingest(line + "\n")
        k.bucket_open -= 1000
        with mock.patch("singrokbot_keeper.keeper.time.sleep"):
            k._flush_bucket()
        return self.fired[-1]

    def _out(self, k, *objs):
        with k.outbox.path.open("a", encoding="utf-8") as f:
            for o in objs:
                f.write(json.dumps({"session_id": k.state.session_id, **o}) + "\n")
        with mock.patch("singrokbot_keeper.keeper.time.sleep"):
            k._drain_outbox()

    def _skipped(self, k):
        return [e for e in self._events(k) if e["type"] == "wake_skipped"]

    def _unanswered(self, k):
        return [e for e in self._events(k) if e["type"] == "wake_unanswered"]

    def _age(self, k, seconds=300):
        for w in k._awaiting:
            w["at"] -= seconds

    def test_sin_gossip_to_other_player_still_wakes_as_designed(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, SIN_LINE)
            self.assertEqual(p["kind"], "mention")
            self.assertEqual(p["player"], "Sin")
            self.assertEqual(len(k._awaiting), 1)

    def test_noop_clears_pending_wake_sends_nothing_and_logs(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, SIN_LINE)
            self._out(k, {"channel": "noop", "wake_id": p["wake_id"],
                          "reason": "Sin gossiped to Shishioburn, not to SinGrokBot"})
            self.assertEqual(self.sent, [])
            self.assertEqual(k._awaiting, [])
            ev = self._skipped(k)
            self.assertEqual(len(ev), 1)
            self.assertEqual(ev[0]["wake_id"], p["wake_id"])
            self.assertEqual(ev[0]["reason"], "Sin gossiped to Shishioburn, not to SinGrokBot")
            self.assertEqual(ev[0]["cleared"], 1)
            self.assertIn("ts", ev[0])
            self.assertFalse([e for e in self._events(k) if e["type"] == "reply"])
            self._age(k)
            k._check_unanswered()
            self.assertEqual(self._unanswered(k), [])
            self.assertFalse([e for e in self._events(k)
                              if e["type"] == "keeper_error" and e.get("reason") == "wake_unanswered"])
            self.assertFalse((k.sess_dir / "unanswered.md").exists())

    def test_skip_alias_works_like_noop(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, SIN_LINE)
            self._out(k, {"channel": "skip", "wake_id": p["wake_id"]})
            self.assertEqual(self.sent, [])
            self.assertEqual(k._awaiting, [])
            self.assertEqual(len(self._skipped(k)), 1)
            self._age(k)
            k._check_unanswered()
            self.assertEqual(self._unanswered(k), [])

    def test_noop_with_text_never_sends_text(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, SIN_LINE)
            self._out(k, {"channel": "noop", "wake_id": p["wake_id"], "text": "should not be said"})
            self.assertEqual(self.sent, [])
            self.assertEqual(k._awaiting, [])

    def test_without_noop_the_same_wake_is_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            self._wake(k, SIN_LINE)
            self._age(k)
            k._check_unanswered()
            self.assertEqual(len(self._unanswered(k)), 1)

    def test_noop_clears_only_the_named_wake(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p1 = self._wake(k, SIN_LINE)
            p2 = self._wake(k, 'Bob tells you, "how do I get to the bank?"')
            self.assertNotEqual(p1["wake_id"], p2["wake_id"])
            self._out(k, {"channel": "noop", "wake_id": p1["wake_id"], "reason": "not for me"})
            self.assertEqual([w["wake_id"] for w in k._awaiting], [p2["wake_id"]])
            self._age(k)
            k._check_unanswered()
            un = self._unanswered(k)
            self.assertEqual(len(un), 1)
            self.assertEqual(un[0]["player"], "Bob")

    def test_noop_unknown_wake_id_clears_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, SIN_LINE)
            self._out(k, {"channel": "noop", "wake_id": "w999"})
            self.assertEqual([w["wake_id"] for w in k._awaiting], [p["wake_id"]])
            ev = self._skipped(k)
            self.assertEqual(ev[0]["cleared"], 0)
            self.assertIn("note", ev[0])
            self.assertFalse([e for e in self._events(k) if e["type"] == "outbox_rejected"])

    def test_noop_without_wake_id_clears_single_open_wake(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            self._wake(k, SIN_LINE)
            self._out(k, {"channel": "noop", "reason": "general gossip question not in sources"})
            self.assertEqual(k._awaiting, [])
            self.assertEqual(self._skipped(k)[0]["cleared"], 1)

    def test_noop_without_wake_id_and_two_open_wakes_clears_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            self._wake(k, SIN_LINE)
            self._wake(k, 'Bob tells you, "how do I get to the bank?"')
            self._out(k, {"channel": "noop"})
            self.assertEqual(len(k._awaiting), 2)
            self.assertEqual(self._skipped(k)[0]["cleared"], 0)

    def test_noop_late_after_flag_logs_answered_late(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, SIN_LINE)
            self._age(k)
            k._check_unanswered()
            self._out(k, {"channel": "noop", "wake_id": p["wake_id"]})
            self.assertEqual(k._awaiting, [])
            self.assertEqual(len([e for e in self._events(k) if e["type"] == "wake_answered_late"]), 1)

    def test_wrong_session_noop_is_rejected_and_clears_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, SIN_LINE)
            with k.outbox.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"session_id": "other", "channel": "noop", "wake_id": p["wake_id"]}) + "\n")
            k._drain_outbox()
            self.assertEqual(len(k._awaiting), 1)
            self.assertEqual(self._skipped(k), [])
            self.assertEqual(len([e for e in self._events(k) if e["type"] == "outbox_rejected"]), 1)

    def test_noop_does_not_break_normal_reply_after_it(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p1 = self._wake(k, SIN_LINE)
            p2 = self._wake(k, 'Bob gossips, "how do I get to the bank?"')
            self._out(k, {"channel": "noop", "wake_id": p1["wake_id"]},
                      {"channel": "gossip", "text": "Bob, the bank is in Market Square.", "wake_id": p2["wake_id"]})
            self.assertEqual(self.sent, ["gossip Bob, the bank is in Market Square."])
            self.assertEqual(k._awaiting, [])


class VarIsolationTests(unittest.TestCase):
    def test_var_paths_point_at_temp_dir(self):
        real = var_isolation.REAL_VAR.resolve()
        for p in (paths.STATE_DIR, paths.RUN_DIR, paths.SESSIONS_DIR, paths.PHRASE_HISTORY,
                  paths.DELIVERIES, session_state.state_path(), status_mod.STATUS_PATH):
            self.assertFalse(str(Path(p).resolve()).startswith(str(real) + "/"), str(p))
            # (tests may point it at their own TemporaryDirectory instead)

    def test_state_save_and_report_error_do_not_touch_real_state(self):
        from singrokbot_keeper import keeper as km
        from singrokbot_keeper.config import Config
        real_cur = var_isolation.REAL_VAR / "state" / "current.json"
        real_status = var_isolation.REAL_VAR / "state" / "status.json"

        def snap(p):
            return (p.read_bytes(), p.stat().st_mtime_ns) if p.exists() else None
        before = (snap(real_cur), snap(real_status))
        with tempfile.TemporaryDirectory() as d:
            st = session_state.SessionState(session_id="iso-test", login_epoch=time.time(),
                                            deadline_epoch=time.time() + 60, hours=1, pid=1)
            session_state.save(st)
            self.assertEqual(session_state.load().session_id, "iso-test")
            self.assertTrue(str(session_state.state_path()).startswith(str(var_isolation.TEST_VAR)))
            cfg = Config()
            cfg.quiet_test = True
            run = Path(d) / "run"; run.mkdir()
            k = km.Keeper(cfg, st, run, resume=False)
            k.report_error("login_failed", "x")
            self.assertTrue(status_mod.STATUS_PATH.exists())
        self.assertEqual((snap(real_cur), snap(real_status)), before)

    def test_full_suite_in_subprocess_leaves_real_var_untouched(self):
        """Run the other test modules in a fresh process and compare the real keeper/var/."""
        real = var_isolation.REAL_VAR
        before = var_isolation._snapshot(real)
        keeper_dir = Path(__file__).resolve().parents[1]
        proc = subprocess.run(
            [sys.executable, "-m", "unittest", "tests.test_keeper", "tests.test_gossip_cap",
             "tests.test_usage_optimizations"],
            cwd=str(keeper_dir), capture_output=True, text=True, timeout=600,
            env={**__import__("os").environ, "PYTHONPATH": "src"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        self.assertIn("OK", proc.stderr)
        after = var_isolation._snapshot(real)
        changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        self.assertEqual(changed, [], f"unit tests modified real keeper/var/: {changed}")


if __name__ == "__main__":
    unittest.main()
