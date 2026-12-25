"""Motivation and expeditions — the autonomous heart, pinned.

Every boundary exact: what feeds the urge, what does not, when the
creature may act on it, and how expeditions pace. No engagement
mechanics, no punishment, no time-alone pressure — the urge is the
life held, or it is nothing.
"""

import unittest

from diffy.creature.motivation import (EXPEDITION_COOLDOWN_S,
                                       FIRST_MAKING_MOMENTS,
                                       MEANINGFUL_KINDS,
                                       MIN_OWNER_IDLE_S,
                                       expedition_ready,
                                       making_readiness,
                                       meaningful_moments)


class TestMeaningfulMoments(unittest.TestCase):
    def test_shared_life_counts(self):
        counts = {"duet": 2, "discovery": 1, "homecoming": 3}
        self.assertEqual(meaningful_moments(counts), 6)

    def test_bookkeeping_does_not_count(self):
        # adoption and placement are facts, not creative pressure —
        # the urge is what the life HELD
        counts = {"adopted": 1, "placement": 5}
        self.assertEqual(meaningful_moments(counts), 0)

    def test_every_listed_kind_counts(self):
        for kind in MEANINGFUL_KINDS:
            self.assertEqual(meaningful_moments({kind: 1}), 1)


class TestMakingReadiness(unittest.TestCase):
    def test_no_identity_no_making(self):
        r = making_readiness(adopted=False,
                             counts={"duet": 99}, materials=5,
                             history=0)
        self.assertFalse(r["ready"])
        self.assertIn("identity", r["why"])

    def test_bare_bench_no_making(self):
        r = making_readiness(adopted=True, counts={"duet": 5},
                             materials=2, history=0)
        self.assertFalse(r["ready"])
        self.assertIn("bench", r["why"])

    def test_first_making_needs_one_shared_moment(self):
        # the milestone scenario exactly: adopted, one duet shared,
        # bench ready — the urge is live
        r = making_readiness(adopted=True,
                             counts={"duet": FIRST_MAKING_MOMENTS},
                             materials=3, history=0)
        self.assertTrue(r["ready"])
        # and without that one moment, honestly not yet
        r2 = making_readiness(adopted=True, counts={}, materials=3,
                              history=0)
        self.assertFalse(r2["ready"])
        self.assertIn("nothing shared", r2["why"])

    def test_later_makings_need_new_life(self):
        # four moments existed at the last making; three more is not
        # enough, four more is
        base = {"duet": 4}
        r = making_readiness(adopted=True, counts={"duet": 7},
                             materials=3, history=1,
                             moments_at_last_make=meaningful_moments(base))
        self.assertFalse(r["ready"])
        self.assertIn("gathering", r["why"])
        r2 = making_readiness(adopted=True, counts={"duet": 8},
                              materials=3, history=1,
                              moments_at_last_make=meaningful_moments(base))
        self.assertTrue(r2["ready"])

    def test_reasons_are_data(self):
        r = making_readiness(adopted=True, counts={}, materials=3,
                             history=0)
        self.assertIsInstance(r["why"], str)
        self.assertIn("urge", r)
        self.assertGreaterEqual(r["urge"], 0.0)
        self.assertLessEqual(r["urge"], 1.0)


class TestExpeditionTiming(unittest.TestCase):
    def test_owner_present_no_expedition(self):
        ready = {"ready": True}
        self.assertFalse(expedition_ready(
            ready, idle_s=60.0, since_last_expedition=1e9))

    def test_owner_away_urge_live_expedition(self):
        ready = {"ready": True}
        self.assertTrue(expedition_ready(
            ready, idle_s=MIN_OWNER_IDLE_S + 1.0,
            since_last_expedition=1e9))

    def test_cooldown_paces_trips(self):
        ready = {"ready": True}
        self.assertFalse(expedition_ready(
            ready, idle_s=MIN_OWNER_IDLE_S + 1.0,
            since_last_expedition=EXPEDITION_COOLDOWN_S - 1.0,
            first_expedition=False))
        self.assertTrue(expedition_ready(
            ready, idle_s=MIN_OWNER_IDLE_S + 1.0,
            since_last_expedition=EXPEDITION_COOLDOWN_S + 1.0,
            first_expedition=False))

    def test_no_urge_no_trip(self):
        self.assertFalse(expedition_ready(
            {"ready": False}, idle_s=99999.0, since_last_expedition=1e9))


class TestRuntimeExpedition(unittest.TestCase):
    """The runtime seam: the room opens itself and the recall begins
    exactly as an owner-opened one would."""

    def _runtime(self):
        import os
        import tempfile

        import numpy as np
        from diffy.den.runtime import DenRuntime
        from diffy.den.store import DenStore
        from diffy.sim.region import Rect, Region
        from diffy.sim.world import Sim
        d = tempfile.mkdtemp()
        rt = DenRuntime(DenStore(os.path.join(d, "den.json")))
        rt.enabled = True
        rt.set_form_provider(lambda: "piv")
        union = Region([Rect(0, 0, 2560, 1440)])
        sim = Sim(union, seed=11, center=(200.0, 200.0))
        # the meeting already happened — adoption precedes expeditions
        rt.world["meet_done"] = True
        return rt, sim, union

    def test_closed_room_opens_and_recalls(self):
        rt, sim, union = self._runtime()
        self.assertEqual(rt.state, "closed")
        ok = rt.expedition(sim, union, [union.rects[0]])
        self.assertTrue(ok)
        self.assertEqual(rt.state, "recall")
        self.assertIn("expedition_started", rt.events)

    def test_meet_never_interrupted(self):
        rt, sim, union = self._runtime()
        rt.world["meet_done"] = False
        # force the meet state path: no form chosen either
        rt.set_form_provider(lambda: None)
        ok = rt.expedition(sim, union, [union.rects[0]])
        self.assertFalse(ok)
        self.assertEqual(rt.state, "meet")

    def test_home_already_is_done(self):
        rt, sim, union = self._runtime()
        rt.state = "home"
        self.assertTrue(rt.expedition(sim, union, [union.rects[0]]))

    def test_disabled_room_never_opens(self):
        rt, sim, union = self._runtime()
        rt.enabled = False
        self.assertFalse(rt.expedition(sim, union, [union.rects[0]]))
        self.assertEqual(rt.state, "closed")


if __name__ == "__main__":
    unittest.main()
