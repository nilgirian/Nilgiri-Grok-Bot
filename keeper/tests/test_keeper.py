import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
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
