"""V1.5 Interaction Playground (Stage E).

Covers:
  - gesture detection: pet (sustained touch), scoop (under-lift),
    drag (button held + move), release
  - deterministic latched gesture_* events on the bus
  - responses scale with interaction.level; passive disables play but
    never reflexes
  - interaction sessions extend on tactile stimuli, boost engagement,
    and bias roaming toward the player
"""

import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from zwoop.sim.brain import Brain, Params, Percept, State, _ILEVEL
from zwoop.sim.region import Rect, Region
from zwoop.sim.world import Sim

DT = 1.0 / 120.0
DESKTOP = Region([Rect(0, 0, 1920, 1080)])


def _sim(settle=60, **kw):
    sim = Sim(DESKTOP, Params(**kw), seed=11)
    for _ in range(settle):
        sim.step(DT)
    sim.brain._intent_seq.clear()
    return sim


def _touch_pos(sim, dx=30.0):
    """A cursor position inside the skin TOUCH band."""
    c = sim.body.center
    return np.array([c[0] + dx, c[1]])


class TestGestureDetection(unittest.TestCase):
    def test_pet_fires_on_sustained_touch(self):
        sim = _sim()
        pos = _touch_pos(sim)
        fired = 0
        for _ in range(int(1.2 / DT)):
            sim.feed_cursor(pos)
            sim.step(DT)
            for ev in sim.brain.events.drain(sim.brain.t):
                if ev.kind == "gesture_pet":
                    fired += 1
        self.assertEqual(fired, 1, "pet should fire exactly once per hold")

    def test_pet_refires_after_release(self):
        sim = _sim()
        for _ in range(int(1.0 / DT)):
            sim.feed_cursor(_touch_pos(sim))
            sim.step(DT)
        for _ in range(int(0.5 / DT)):
            sim.feed_cursor(_touch_pos(sim) + np.array([600.0, 0.0]))
            sim.step(DT)
        fired = 0
        for _ in range(int(1.2 / DT)):
            sim.feed_cursor(_touch_pos(sim))   # track the live body
            sim.step(DT)
            for ev in sim.brain.events.drain(sim.brain.t):
                if ev.kind == "gesture_pet":
                    fired += 1
        self.assertEqual(fired, 1)

    def test_scoop_detects_under_lift(self):
        sim = _sim()
        c = sim.body.center
        fired = 0
        for i in range(int(0.5 / DT)):
            pos = np.array([c[0] + 20.0,
                            c[1] + 60.0 - i * DT * 400.0])
            sim.feed_cursor(pos)
            sim.step(DT)
            for ev in sim.brain.events.drain(sim.brain.t):
                if ev.kind == "gesture_scoop":
                    fired += 1
        self.assertGreaterEqual(fired, 1)

    def test_drag_and_release_edges(self):
        sim = _sim()
        pos = _touch_pos(sim)
        sim.feed_cursor(pos)
        sim.step(DT)
        kinds = []
        sim.feed_click(True)
        for i in range(int(0.6 / DT)):
            sim.feed_cursor(pos + np.array([i * 2.0, 0.0]))
            sim.step(DT)
            for ev in sim.brain.events.drain(sim.brain.t):
                kinds.append(ev.kind)
        sim.feed_click(False)
        for _ in range(int(0.3 / DT)):
            sim.feed_cursor(pos + np.array([900.0, 0.0]))
            sim.step(DT)
            for ev in sim.brain.events.drain(sim.brain.t):
                kinds.append(ev.kind)
        self.assertIn("gesture_drag", kinds)
        self.assertIn("gesture_release", kinds)

    def test_no_touch_no_gestures(self):
        sim = _sim()
        pos = _touch_pos(sim, dx=500.0)   # far away, not touching
        kinds = set()
        for _ in range(int(1.5 / DT)):
            sim.feed_cursor(pos)
            sim.step(DT)
            for ev in sim.brain.events.drain(sim.brain.t):
                kinds.add(ev.kind)
        self.assertFalse(kinds & {"gesture_pet", "gesture_drag"})


class TestIntensityLevels(unittest.TestCase):
    def test_levels_defined(self):
        for lvl in ("passive", "gentle", "playful", "interactive"):
            self.assertIn(lvl, _ILEVEL)

    def test_passive_blocks_play_not_reflexes(self):
        sim = _sim(interaction_level="passive")
        self.assertEqual(sim.brain._ilevel("play"), 0.0)
        self.assertEqual(sim.brain._ilevel("gesture"), 0.0)
        c = sim.body.center
        sim.brain.t_since_decision = sim.brain.DECISION_DT
        # a poke still produces the tactile reflex path (no dance)
        from zwoop.sim.events import StimEvent, PRI_TOUCH
        sim.brain._poke_ev = StimEvent(
            eid=1, kind="poke", t=sim.brain.t,
            pos=np.array([c[0] + 30.0, c[1]]), priority=PRI_TOUCH, ttl=0.8)
        sim.last_percept = Percept(
            cursor_pos=np.array([c[0] + 30.0, c[1]]), dist_cursor=30.0)
        sim.step(DT)
        # never a perform state from a poke on passive
        self.assertNotEqual(sim.brain.state, State.PERFORM)

    def test_interact_off_zeroes_all_play(self):
        sim = _sim(interact=False)
        self.assertEqual(sim.brain._ilevel("play"), 0.0)
        self.assertEqual(sim.brain._ilevel("gesture"), 0.0)


class TestSession(unittest.TestCase):
    def test_poke_extends_session(self):
        sim = _sim()
        c = sim.body.center
        self.assertFalse(sim.brain.in_session())
        sim.feed_cursor(np.array([c[0] + 30.0, c[1]]))
        sim.step(DT)
        sim.feed_click(True)
        for _ in range(20):
            sim.feed_cursor(np.array([c[0] + 30.0, c[1]]))
            sim.step(DT)
        self.assertTrue(sim.brain.in_session(),
                        "a poke must open an interaction session")

    def test_session_boosts_engagement(self):
        sim = _sim()
        sim.brain.ctx.engagement = 0.2
        sim.brain._extend_session(np.array([100.0, 100.0]))
        eng0 = sim.brain.ctx.engagement
        for _ in range(int(2.0 / DT)):
            sim.step(DT)
        self.assertGreater(sim.brain.ctx.engagement, eng0 + 0.1)

    def test_session_focus_biases_waypoint(self):
        sim = _sim()
        focus = np.array([300.0, 300.0])
        sim.brain._extend_session(focus)
        sim.brain.state = State.WANDER
        sim.brain._new_waypoint(sim.body.center)
        d = np.linalg.norm(sim.brain.waypoint - focus)
        self.assertLess(d, 800.0,
                        "session should keep roaming near the player")


class TestDragPhysics(unittest.TestCase):
    def test_drag_pulls_body(self):
        sim = _sim()
        c0 = sim.body.center.copy()
        # inject the percept directly: lmb held + touching + moving.
        # (A scripted feed_cursor ramp trips cursor_sudden/evade — this
        # test isolates the drag-pull physics, not approach reflexes.)
        for i in range(int(1.5 / DT)):
            p = c0 + np.array([30.0 + 110.0 * i * DT, 0.0])
            sim.last_percept = Percept(
                cursor_pos=p, dist_cursor=30.0, cursor_speed=110.0,
                contact="touch", contact_pos=p.copy(), lmb_down=True)
            sim.step(DT)
        moved = sim.body.center - c0
        self.assertGreater(moved[0], 40.0,
                           "drag pull produced no body displacement")
        self.assertTrue(np.isfinite(sim.body.pos).all())


if __name__ == "__main__":
    unittest.main()
