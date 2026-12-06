import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from singrokbot_keeper.outbox import TellDeduper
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
