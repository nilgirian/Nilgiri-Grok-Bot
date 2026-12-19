"""Gossip response cap (Frederick, 2026-12-19):
- unaddressed/general gossip question: at most 1 gossip message;
- gossip question addressed to SinGrokBot: at most 2 gossip messages;
- excess gossip lines are dropped and logged; tell and say are not capped.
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

from test_keeper import UnansweredWakeTests  # noqa: E402
from singrokbot_keeper import keeper as km  # noqa: E402
from singrokbot_keeper.detect import classify_line  # noqa: E402


class GossipCapTests(unittest.TestCase):
    _events = UnansweredWakeTests._events

    def _keeper(self, d):
        k = UnansweredWakeTests._keeper(self, d)
        k.cfg.quiet_test = False  # webhook is patched; mud.send is captured
        self.sent = []
        k.mud.send = lambda t: self.sent.append(t)
        self.fired = []

        def fire(payload, **kw):
            self.fired.append(payload)
            k._event(type="wake", kind=payload.get("kind"), player=payload.get("player"),
                     wake_id=payload.get("wake_id"),
                     **({"gossip_reply_limit": payload["gossip_reply_limit"],
                         "players": kw.get("wake_players") or []} if payload.get("gossip_reply_limit") else {}))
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

    def _gossip(self):
        return [s for s in self.sent if s.startswith("gossip ")]

    def _dropped(self, k):
        return [e for e in self._events(k) if e["type"] == "gossip_cap_dropped"]

    def test_limits_by_kind(self):
        gq = classify_line('Bob gossips, "how do I get to the bank?"')
        mn = classify_line('Bob gossips, "SinGrokBot how do I get to the bank?"')
        sin = classify_line('Sin gossips, "what do you think of the new zone layout"')
        tell = classify_line('Bob tells you, "how do I get to the bank?"')
        self.assertEqual(gq.kind, "gossip_question")
        self.assertEqual(mn.kind, "mention")
        self.assertEqual(km.gossip_reply_limit([gq]), 1)
        self.assertEqual(km.gossip_reply_limit([mn]), 2)
        self.assertEqual(km.gossip_reply_limit([sin]), 2)
        self.assertEqual(km.gossip_reply_limit([gq, mn]), 2)
        self.assertIsNone(km.gossip_reply_limit([tell]))

    def test_general_gossip_question_one_message(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, 'Bob gossips, "how do I get to the bank?"')
            self.assertEqual(p["kind"], "gossip_question")
            self.assertEqual(p["gossip_reply_limit"], 1)
            self.assertIn("office", p["gossip_reply_rule"])
            wid = p["wake_id"]
            self._out(k,
                      {"channel": "gossip", "text": "Bob: the bank is in Market Square.", "wake_id": wid},
                      {"channel": "gossip", "text": "Bob: bankers also hold your coins.", "wake_id": wid},
                      {"channel": "gossip", "text": "Bob: and they charge a small fee.", "wake_id": wid})
            self.assertEqual(self._gossip(), ["gossip Bob: the bank is in Market Square."])
            self.assertEqual(len(self._dropped(k)), 2)
            self.assertEqual(k._awaiting, [])

    def test_addressed_gossip_two_messages(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, 'Bob gossips, "SinGrokBot how do I get to the bank?"')
            self.assertEqual(p["kind"], "mention")
            self.assertEqual(p["gossip_reply_limit"], 2)
            wid = p["wake_id"]
            self._out(k,
                      {"channel": "gossip", "text": "Bob: the bank is in Market Square.", "wake_id": wid},
                      {"channel": "gossip", "text": "Bob: more detail? Come see me at my office.", "wake_id": wid},
                      {"channel": "gossip", "text": "Bob: a third gossip line.", "wake_id": wid})
            self.assertEqual(len(self._gossip()), 2)
            self.assertEqual(len(self._dropped(k)), 1)

    def test_long_reply_split_counts_each_game_message(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, 'Bob gossips, "where can I buy a sword?"')
            long_text = "Bob: " + " ".join(f"detail{i}" for i in range(90))
            self._out(k, {"channel": "gossip", "text": long_text, "wake_id": p["wake_id"]})
            self.assertEqual(self._gossip(), [])
            self.assertGreater(self._dropped(k)[0]["messages"], 1)
            # Nothing was sent, so the wake stays open and can still be answered within the cap.
            self.assertEqual(len(k._awaiting), 1)
            self._out(k, {"channel": "gossip", "text": "Bob: the Midgaard weaponsmith sells swords.",
                          "wake_id": p["wake_id"]})
            self.assertEqual(len(self._gossip()), 1)

    def test_tell_and_say_not_capped(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, 'Bob gossips, "how do I get to the bank?"')
            wid = p["wake_id"]
            self._out(k, {"channel": "gossip", "text": "Bob: the bank is in Market Square.", "wake_id": wid})
            self._out(k,
                      {"channel": "tell", "to": "Bob", "text": "More detail one.", "wake_id": wid},
                      {"channel": "tell", "to": "Bob", "text": "Bankers store coins safely there.", "wake_id": wid},
                      {"channel": "say", "text": "Bob, more detail three.", "wake_id": wid},
                      {"channel": "say", "text": "Bob, the vault is guarded.", "wake_id": wid})
            self.assertEqual(len([s for s in self.sent if s.startswith("tell ")]), 2)
            self.assertEqual(len([s for s in self.sent if s.startswith("say ")]), 2)
            self.assertEqual(self._dropped(k), [])

    def test_tell_wake_has_no_gossip_limit_and_gossip_uncapped(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, 'Bob tells you, "how do I get to the bank?"')
            self.assertNotIn("gossip_reply_limit", p)
            wid = p["wake_id"]
            self._out(k, *[{"channel": "gossip", "text": f"Bob answer part {i}.", "wake_id": wid}
                           for i in range(3)])
            self.assertEqual(len(self._gossip()), 3)

    def test_no_wake_id_matches_by_player_name(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            self._wake(k, 'Bob gossips, "how do I get to the bank?"')
            self._out(k,
                      {"channel": "gossip", "text": "Bob: the bank is in Market Square."},
                      {"channel": "gossip", "text": "bob, bankers hold coins too."})
            self.assertEqual(len(self._gossip()), 1)
            self.assertEqual(len(self._dropped(k)), 1)

    def test_no_wake_id_single_open_gossip_wake(self):
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            self._wake(k, 'Bob gossips, "SinGrok how do I get to the bank?"')
            self._out(k,
                      {"channel": "gossip", "text": "The bank is in Market Square."},
                      {"channel": "gossip", "text": "Bankers also hold your coins."},
                      {"channel": "gossip", "text": "Come see me at my office for more."})
            self.assertEqual(len(self._gossip()), 2)
            self.assertEqual(len(self._dropped(k)), 1)

    def test_resume_keeps_counts(self):
        from singrokbot_keeper.session_state import SessionState
        import time
        with tempfile.TemporaryDirectory() as d:
            k = self._keeper(d)
            p = self._wake(k, 'Bob gossips, "how do I get to the bank?"')
            self._out(k, {"channel": "gossip", "text": "Bob: the bank is in Market Square.",
                          "wake_id": p["wake_id"]})
            run = Path(d) / "run"
            st = SessionState(session_id="s2", login_epoch=time.time(), deadline_epoch=time.time() + 3600,
                              hours=1, pid=1)
            k2 = km.Keeper(k.cfg, st, run, resume=True)
            self.assertEqual(k2._gossip_caps.get(p["wake_id"]), 1)
            self.assertEqual(k2._gossip_used.get(p["wake_id"]), 1)


if __name__ == "__main__":
    unittest.main()
