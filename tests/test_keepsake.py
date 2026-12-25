"""Keepsakes — eligibility purity, selection bounds, object honesty."""
import unittest

from diffy.den.keepsake import (KEEPSAKE_CD_S, MAX_KEEPSAKES, Keepsake,
                                crystallized_ids, next_candidate,
                                qualifies)


def _entry(eid, kind, t=1000.0, refs=None, tier="episode"):
    return {"id": eid, "kind": kind, "t": t, "tier": tier,
            "refs": dict(refs or {}), "sig": "sig%d" % eid}


class TestEligibility(unittest.TestCase):
    def test_duet_needs_a_traded_line(self):
        self.assertTrue(qualifies(_entry(1, "duet", refs={"motif": "abc"})))
        self.assertFalse(qualifies(_entry(2, "duet")))   # proximity only

    def test_homecoming_always_qualifies(self):
        self.assertTrue(qualifies(_entry(3, "homecoming")))

    def test_discovery_only_firsts(self):
        self.assertTrue(qualifies(_entry(4, "discovery",
                                         tier="milestone",
                                         refs={"first": True})))
        self.assertFalse(qualifies(_entry(5, "discovery",
                                          refs={"category": "window"})))

    def test_game_session_needs_the_evening(self):
        self.assertTrue(qualifies(_entry(6, "game_session",
                                         refs={"minutes": 90.0})))
        self.assertFalse(qualifies(_entry(7, "game_session",
                                          refs={"minutes": 12.0})))

    def test_everything_else_is_not_keepsake_material(self):
        for kind in ("pet", "placement", "echo", "adopted",
                     "bond_deepened", "den_build", "invention",
                     "dream_woven", "keepsake", "evolution", "nonsense",
                     None):
            self.assertFalse(qualifies(_entry(8, kind)), kind)

    def test_purity(self):
        e = _entry(9, "duet", refs={"motif": "x"})
        self.assertEqual(qualifies(e), qualifies(dict(e)))


class TestSelection(unittest.TestCase):
    def test_oldest_eligible_first(self):
        entries = [_entry(1, "duet", t=500.0, refs={"motif": "a"}),
                   _entry(2, "duet", t=100.0, refs={"motif": "b"})]
        pick = next_candidate(entries, [], now=1000.0)
        self.assertEqual(pick["id"], 2)      # the older moment

    def test_one_moment_one_keepsake_ever(self):
        entries = [_entry(1, "homecoming", t=100.0)]
        class K: origin = {"entry_id": 1}
        pick = next_candidate(entries, [K()], now=1000.0)
        self.assertIsNone(pick)              # already crystallized

    def test_cooldown_blocks_but_first_is_exempt(self):
        entries = [_entry(1, "homecoming", t=100.0)]
        # no keepsakes yet — first-of-life exemption ignores the clock
        self.assertIsNotNone(next_candidate(entries, [], now=100.0))
        # one exists, pressed recently — the cooldown rules
        class K: origin = {"entry_id": 9}
        now = 5000.0
        entries2 = entries + [_entry(9, "homecoming", t=99.0)]
        self.assertIsNone(next_candidate(
            entries2, [K()], now=now, last_born=now - 100.0))
        # after the cooldown it flows again
        self.assertEqual(next_candidate(
            entries2, [K()], now=now,
            last_born=now - KEEPSAKE_CD_S - 1.0)["id"], 1)

    def test_cap_is_absolute(self):
        entries = [_entry(1, "homecoming")]
        class K:
            def __init__(self, i): self.origin = {"entry_id": 100 + i}
        full = [K(i) for i in range(MAX_KEEPSAKES)]
        self.assertIsNone(next_candidate(entries, full, now=1e9))

    def test_crystallized_ids_reads_objects_and_rows(self):
        class K: origin = {"entry_id": 3}
        self.assertEqual(crystallized_ids([K(), {"origin":
                                                 {"entry_id": 4}}]),
                         {3, 4})

    def test_garbage_never_picks(self):
        self.assertIsNone(next_candidate(None, [], now=1.0))
        self.assertIsNone(next_candidate([{"no": "id"}], [], now=1.0))
        self.assertIsNone(next_candidate([], [], now=1.0))


class TestTheObject(unittest.TestCase):
    def test_roundtrip(self):
        k = Keepsake("k1", {"kind": "duet", "entry_id": 4, "t": 50.0},
                     {"form": "contour", "hue": [0.5, 0.5, 1.0],
                      "points": [[0.1, 0.2]]}, 100.0, 200.0, 999.0)
        k.shown = True
        k2 = Keepsake.from_row(k.to_dict())
        self.assertEqual(k2.kid, "k1")
        self.assertEqual(k2.origin["entry_id"], 4)
        self.assertEqual(k2.x, 100.0)
        self.assertTrue(k2.shown)
        self.assertEqual(k2.texture["form"], "contour")

    def test_fx_descriptor_needs_no_clock_of_its_own(self):
        k = Keepsake("k1", {"entry_id": 1}, {"warmth": 0.5}, 0, 0, 0)
        fx = k.fx(123.0)
        self.assertIn("glow", fx)
        self.assertIn("points", fx)
        self.assertEqual(fx["drift"], 123.0)

    def test_corrupt_rows_degrade_to_none(self):
        self.assertIsNone(Keepsake.from_row(None))
        self.assertIsNone(Keepsake.from_row({}))
        self.assertIsNone(Keepsake.from_row({"origin": {}}))   # no entry
        self.assertIsNone(Keepsake.from_row(
            {"origin": {"entry_id": 1}, "x": "nan-ish"}))

    def test_glow_is_session_only(self):
        k = Keepsake("k", {"entry_id": 1}, {}, 0, 0, 0)
        k.glow = 0.9
        row = k.to_dict()
        self.assertNotIn("glow", row)        # never persisted
        k2 = Keepsake.from_row(row)
        self.assertEqual(k2.glow, 0.0)


if __name__ == "__main__":
    unittest.main()
