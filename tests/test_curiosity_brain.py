"""DCE curiosity <-> brain hooks (SPEC §10): attend gating, regard
study mode, investigate latch -> curiosity peek -> curiosity_done, and
the rng-determinism guarantee (no interest latched == no rng spent)."""

from __future__ import annotations

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from diffy.sim.region import Region, Rect
from diffy.sim.world import Sim
from diffy.sim.brain import Params, State

DT = 1.0 / 120.0
DESKTOP = Region([Rect(0, 0, 2560, 1440)])

# A huge maneuver cooldown collapses the spontaneous-perform ramp and
# gates every other maneuver beat out, so curiosity tests observe the
# investigate urge in isolation.
QUIET = dict(interact=False, expressiveness=0.0, maneuver_cooldown=1e9)


def make_sim(seed=7, **kw):
    return Sim(DESKTOP, Params(**kw), seed=seed)


def run(sim, seconds, cursor=None, idle=0.0):
    for i in range(int(seconds / DT)):
        pos = cursor(i * DT) if callable(cursor) else cursor
        sim.feed_cursor(pos)
        sim.set_user_idle(idle)
        sim.step(DT)


class TestAttend(unittest.TestCase):
    def test_glance_latches_notice(self):
        sim = make_sim(**QUIET)
        run(sim, 1.0)
        pt = np.array([1400.0, 500.0])
        self.assertTrue(sim.brain.attend(pt, 0.9, "glance", kind="blob"))
        self.assertIsNone(sim.brain._interest)
        # the regard notice latch took the point
        np.testing.assert_allclose(sim.brain.regard._notice_point, pt)
        run(sim, 0.35)
        self.assertEqual(sim.brain.regard.mode, "notice")

    def test_study_holds_mode_about_25s(self):
        sim = make_sim(**QUIET)
        run(sim, 1.0)
        pt = np.array([1500.0, 600.0])
        self.assertTrue(sim.brain.attend(pt, 0.9, "study", kind="window"))
        np.testing.assert_allclose(sim.brain.regard._study_point, pt)
        run(sim, 0.6)
        self.assertEqual(sim.brain.regard.mode, "study")
        run(sim, 1.4)                              # still inside 2.5 s
        self.assertEqual(sim.brain.regard.mode, "study")
        run(sim, 1.2)                              # past the latch
        self.assertNotEqual(sim.brain.regard.mode, "study")

    def test_rejected_while_busy(self):
        sim = make_sim()
        run(sim, 1.0)
        pt = np.array([1400.0, 500.0])
        sim.brain._dragging = True
        for mode in ("glance", "study", "investigate"):
            self.assertFalse(sim.brain.attend(pt, 0.9, mode, cid="x"))
        sim.brain._dragging = False
        sim.brain._enter(State.STARTLE)
        self.assertFalse(sim.brain.attend(pt, 0.9, "investigate",
                                          cid="x"))
        self.assertIsNone(sim.brain._interest)

    def test_rejected_while_keeping_space(self):
        sim = make_sim()
        run(sim, 1.0)
        sim.brain._space_until = sim.brain.t + 30.0
        self.assertTrue(sim.brain.keeping_space())
        self.assertFalse(sim.brain.attend((1400.0, 500.0), 0.9,
                                          "investigate", cid="x"))
        self.assertIsNone(sim.brain._interest)


class TestInvestigate(unittest.TestCase):
    def test_commit_peek_and_done(self):
        sim = make_sim(**QUIET)
        run(sim, 1.0)
        target = np.array([1600.0, 700.0])
        self.assertTrue(sim.brain.attend(target, 0.9, "investigate",
                                         kind="number", cid="c42"))
        self.assertIsNotNone(sim.brain._interest)
        saw_curiosity = False
        t_commit = None
        for i in range(int(8.0 / DT)):
            sim.feed_cursor(None)
            sim.step(DT)
            it = sim.brain.intent_arb.active
            if (sim.brain.state == State.PERFORM and it is not None
                    and it.source == "curiosity"):
                saw_curiosity = True
                if t_commit is None:
                    t_commit = i * DT
            if sim.brain.curiosity_done:
                break
        self.assertTrue(saw_curiosity, "no curiosity peek committed")
        self.assertLess(t_commit, 6.0)
        self.assertIn(("c42", "arrived"), list(sim.brain.curiosity_done))
        self.assertIsNone(sim.brain._interest)

    def test_interest_expires_without_commit(self):
        # interact stays on: keeping_space requires the gesture level
        sim = make_sim(maneuver_cooldown=1e9, expressiveness=0.0)
        run(sim, 1.0)
        self.assertTrue(sim.brain.attend((1600.0, 700.0), 0.9,
                                         "investigate", cid="c9"))
        # keeping_space drains _score_beats and blocks the RECOVER/REST
        # investigate checks, so the latch can never be spent
        sim.brain._space_until = sim.brain.t + 30.0
        self.assertTrue(sim.brain.keeping_space())
        run(sim, 7.5)
        self.assertIsNone(sim.brain._interest)     # ttl dropped it
        self.assertFalse(sim.brain.curiosity_done)

    def test_aborted_peek_reports(self):
        sim = make_sim(**QUIET)
        run(sim, 1.0)
        sim.brain.attend((1600.0, 700.0), 0.9, "investigate", cid="c7")
        committed = False
        for i in range(int(8.0 / DT)):
            sim.feed_cursor(None)
            sim.step(DT)
            it = sim.brain.intent_arb.active
            if (sim.brain.state == State.PERFORM and it is not None
                    and it.source == "curiosity" and not committed):
                committed = True
                sim.brain._abort_intent("test")     # interrupt mid-peek
        self.assertTrue(committed)
        self.assertIn(("c7", "aborted"),
                      list(sim.brain.curiosity_done))


class TestDeterminism(unittest.TestCase):
    def test_no_interest_identical_trajectory(self):
        """A run that calls attend() but never latches an interest must
        consume exactly the rng the plain run does."""
        a = make_sim(seed=42, interact=False)
        b = make_sim(seed=42, interact=False)
        run(a, 12.0)
        # B attends every step — every call is rejected (dragging), so
        # no interest ever latches and no rng may be spent
        for i in range(int(12.0 / DT)):
            b.feed_cursor(None)
            b.set_user_idle(0.0)
            b.brain._dragging = True
            b.brain.attend((1500.0, 700.0), 0.9, "investigate",
                           cid="det")
            b.brain._dragging = False
            b.step(DT)
        np.testing.assert_allclose(a.body.pos, b.body.pos)
        np.testing.assert_allclose(a.body.vel, b.body.vel)

    def test_snapshot_reports_interest(self):
        sim = make_sim(**QUIET)
        run(sim, 1.0)
        snap = sim.snapshot()
        self.assertIn("curiosity", snap)
        self.assertFalse(snap["curiosity"]["interest"])
        self.assertIsNone(snap["curiosity"]["point"])
        sim.brain.attend((1500.0, 700.0), 0.9, "investigate", cid="c1")
        snap = sim.snapshot()
        self.assertTrue(snap["curiosity"]["interest"])
        self.assertEqual(snap["curiosity"]["point"], (1500.0, 700.0))


if __name__ == "__main__":
    unittest.main()
