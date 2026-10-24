"""Regard — the creature's gaze.

The inner light looks before the body commits. These tests cover the
look itself (saccade, doze, wake, haunts), the one physical glance,
the shader, and the env_change habituation bug that made windows
permanently novel.
"""

import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from zwoop.render.rasterizer import Rasterizer
from zwoop.sim.body import BodyParams, SoftBody, SomaticState
from zwoop.sim.brain import Params, State
from zwoop.sim.context import BehavioralContext
from zwoop.sim.regard import MODES, Regard
from zwoop.sim.region import Rect, Region
from zwoop.sim.world import Sim
from zwoop.sim import steering as st
from zwoop.trails.reactive import ReactiveController
from zwoop.trails.schema import default_behavior_modifiers

DT = 1.0 / 120.0
DESKTOP = Region([Rect(0, 0, 1920, 1080)])


def _args(**kw):
    base = dict(
        state="WANDER",
        pos=np.array([400.0, 300.0]),
        vel=np.zeros(2),
        cursor=None,
        cursor_vel=None,
        dist_cursor=1.0e9,
        cursor_speed=0.0,
        interest_radius=460.0,
        energy=0.8,
        comfort=0.55,
        engagement=0.0,
        perched=False,
        rest_age=0.0,
        intent_dir=None,
        intent_phase=None,
        intent_anticipation=0.0,
        touching=False,
    )
    base.update(kw)
    return base


def _tick(r, n, dt, **kw):
    args = _args(**kw)
    for i in range(n):
        r.update(dt, i * dt, **args)


class TestGazeMotion(unittest.TestCase):
    def test_notice_saccade_aligns_and_stays_unit(self):
        r = Regard()
        r.notice(np.array([500.0, 300.0]), 0.0, salience=1.0)  # due east
        args = _args(pos=np.array([400.0, 300.0]))
        for i in range(40):
            r.update(DT, i * DT, **args)
            self.assertAlmostEqual(float(np.linalg.norm(r.dir)), 1.0, places=5)
            self.assertTrue(np.isfinite(r.dir).all())
        self.assertEqual(r.mode, "notice")
        self.assertGreater(r.dir[0], 0.75)
        self.assertGreater(r.openness, 0.9)
        self.assertGreater(r.hold, 0.75)

    def test_weaker_glance_does_not_steal_a_hotter_one(self):
        r = Regard()
        r.notice(np.array([10.0, 0.0]), 0.0, salience=1.0)
        held = r._notice_point.copy()
        r.notice(np.array([-10.0, 0.0]), 0.05, salience=0.3)
        np.testing.assert_allclose(r._notice_point, held)

    def test_doze_closes_slowly(self):
        r = Regard()
        open0 = r.openness
        _tick(r, 360, DT, state="REST", rest_age=2.0, energy=0.4)
        self.assertEqual(r.mode, "doze")
        self.assertLess(r.openness, 0.45)
        self.assertLess(r.openness, open0)
        # droop is downward (+Y on the desktop)
        self.assertGreater(r.dir[1], 0.35)

    def test_intent_outranks_a_glance(self):
        r = Regard()
        r.notice(np.array([0.0, 300.0]), 0.0, salience=1.0)
        aim = np.array([1.0, 0.0])
        _tick(r, 36, DT, state="PERFORM", intent_dir=aim,
              intent_phase="orient", intent_anticipation=0.8,
              pos=np.array([400.0, 300.0]))
        self.assertEqual(r.mode, "intent")
        self.assertGreater(r.dir[0], 0.55)

    def test_disabled_is_inert(self):
        r = Regard(enabled=False)
        r.notice(np.array([800.0, 0.0]), 0.0, salience=1.0)
        before = r.dir.copy()
        _tick(r, 20, DT, state="REST", rest_age=3.0)
        np.testing.assert_allclose(r.dir, before)
        self.assertEqual(r.as_dict(), {})
        self.assertFalse(r.consume_stir())


class TestHaunts(unittest.TestCase):
    def test_cap_and_decay_floor(self):
        r = Regard()
        for i in range(40):
            r._note_place(np.array([i * 200.0, 0.0]), 0.5)
        self.assertLessEqual(len(r.haunts), Regard.MAX_HAUNTS)
        # a long quiet stretch forgets them (decay is capped per call)
        for _ in range(12):
            r._decay_haunts(60.0)
        self.assertEqual(len(r.haunts), 0)

    def test_tired_gaze_returns_to_a_resting_place(self):
        r = Regard()
        r._note_place(np.array([100.0, 100.0]), 0.85)
        here = np.array([520.0, 100.0])
        for i in range(90):
            r.update(DT, 5.0 + i * DT, **_args(
                state="WANDER", pos=here, energy=0.2, comfort=0.4))
        self.assertEqual(r.mode, "haunt")
        self.assertLess(r.dir[0], -0.6)          # back toward x=100
        self.assertIsNotNone(r.focus)

    def test_a_flyby_does_not_become_a_place(self):
        r = Regard()
        # fast, so _remember refuses it
        _tick(r, 60, DT, state="WANDER",
              vel=np.array([400.0, 0.0]), comfort=0.9, energy=0.3)
        self.assertEqual(len(r.haunts), 0)


class TestEnvHabituation(unittest.TestCase):
    def test_env_change_is_not_stored_as_approach(self):
        ctx = BehavioralContext()
        ctx.note_event("env_change", 1.0, 0.0)
        self.assertIn("env_change", ctx.habit_exp)
        self.assertNotIn("approach", ctx.habit_exp)
        self.assertLess(ctx.habit("env_change"), 0.8)
        self.assertAlmostEqual(ctx.habit("approach"), 1.0)
        self.assertIn("habit_env_change", ctx.as_dict())

    def test_repeated_changes_become_familiar(self):
        ctx = BehavioralContext()
        for i in range(8):
            ctx.note_event("env_change", 0.6, float(i))
        self.assertLess(ctx.habit("env_change"), 0.5)
        self.assertAlmostEqual(ctx.habit("approach"), 1.0)


class TestBrainWiring(unittest.TestCase):
    def _quiet(self, seed=4, **kw):
        p = dict(curiosity=0.0, expressiveness=0.0, adaptive=True)
        p.update(kw)
        sim = Sim(DESKTOP, Params(**p), seed=seed)
        sim.brain.t_since_maneuver = 0.0
        sim.brain._intent_seq.clear()
        return sim

    def test_snapshot_exposes_regard(self):
        sim = self._quiet()
        sim.step(DT)
        reg = sim.snapshot()["regard"]
        self.assertIn(reg["mode"], MODES)
        self.assertEqual(len(reg["dir"]), 2)
        self.assertGreaterEqual(reg["openness"], 0.0)
        self.assertLessEqual(reg["openness"], 1.0)

    def test_adaptive_off_leaves_no_gaze(self):
        sim = self._quiet(adaptive=False)
        for _ in range(30):
            sim.step(DT)
        self.assertEqual(sim.snapshot()["regard"], {})
        self.assertIsNone(sim.last_out.somatic.gaze_dir)
        self.assertEqual(sim.last_out.somatic.gaze_shape, 0.0)
        np.testing.assert_allclose(sim.brain.regard.dir, [0.0, -1.0],
                                   atol=1e-6)

    def test_approach_earns_a_glance(self):
        sim = self._quiet(seed=2)
        c = sim.body.center.copy()
        far = c + np.array([520.0, 0.0])
        sim.feed_cursor(far)
        sim.step(DT)
        sim.feed_cursor(far)
        sim.step(DT)
        pos = far.copy()
        best = -1.0
        saw = False
        for _ in range(70):
            pos = pos + np.array([-4.0, 0.0])
            sim.brain.waypoint = sim.body.center.copy()
            sim.feed_cursor(pos)
            sim.step(DT)
            if sim.brain.regard.mode != "notice":
                continue
            saw = True
            toward = pos - sim.body.center
            toward = toward / (np.linalg.norm(toward) or 1.0)
            best = max(best, float(np.dot(sim.brain.regard.dir, toward)))
        self.assertTrue(saw, "crossing into interest never drew a look")
        self.assertGreater(best, 0.55)

    def test_slow_notice_biases_wander_drive(self):
        sim = self._quiet()
        sim.brain.state = State.WANDER
        sim.brain.waypoint = sim.body.center.copy()
        sim.body.vel[:] = 0
        sim.brain.regard.enabled = True
        sim.brain.regard.mode = "notice"
        sim.brain.regard.interest = 1.0
        sim.brain.regard.dir[:] = (1.0, 0.0)
        out = sim.brain._steer(DT, sim.body, sim.last_percept,
                               sim.body.center.copy())
        self.assertGreater(float(out.drive[0]), 150.0)
        sim.brain.regard.enabled = False
        out2 = sim.brain._steer(DT, sim.body, sim.last_percept,
                                sim.body.center.copy())
        self.assertLess(abs(float(out2.drive[0])), 40.0)

    def test_committed_flight_looks_along_intent(self):
        sim = self._quiet(seed=3)
        for _ in range(10):
            sim.step(DT)
        pos = sim.body.center
        m = st.REGISTRY["dart"](pos, sim.brain.rng, sim.region, scale=1.0)
        sim.brain._enter(State.PERFORM, maneuver=m)
        it = sim.brain.intent_arb.active
        # a hotter-looking distraction in the opposite direction
        sim.brain.regard.notice(pos - it.direction * 300.0, sim.brain.t, 1.0)
        for _ in range(40):
            sim.step(DT)
        self.assertEqual(sim.brain.state, State.PERFORM)
        self.assertEqual(sim.brain.regard.mode, "intent")
        self.assertGreater(
            float(np.dot(sim.brain.regard.dir, it.direction)), 0.55)

    def test_doze_then_close_cursor_lifts_once(self):
        sim = self._quiet(seed=6)
        sim.brain._enter(State.REST)
        sim.brain.waypoint = sim.body.center.copy()
        for _ in range(int(1.6 / DT)):
            sim.set_user_idle(9999.0)
            sim.step(DT)
        self.assertEqual(sim.brain.regard.mode, "doze")
        self.assertLess(sim.brain.regard.openness, 0.55)
        vy0 = float(sim.body.vel[0, 1])
        sim.feed_cursor(sim.body.center + np.array([90.0, 0.0]))
        sim.set_user_idle(9999.0)
        sim.step(DT)
        self.assertNotEqual(sim.brain.regard.mode, "doze")
        self.assertLess(float(sim.body.vel[0, 1]), vy0 - 25.0)
        self.assertFalse(sim.brain.regard._stir_pending)
        vy1 = float(sim.body.vel[0, 1])
        sim.feed_cursor(sim.body.center + np.array([90.0, 0.0]))
        sim.set_user_idle(9999.0)
        sim.step(DT)
        # no second lift
        self.assertGreater(float(sim.body.vel[0, 1]), vy1 - 15.0)

    def test_distant_glance_while_asleep_does_not_lift(self):
        sim = self._quiet(seed=6)
        sim.brain._enter(State.REST)
        sim.brain.waypoint = sim.body.center.copy()
        for _ in range(int(1.6 / DT)):
            sim.set_user_idle(9999.0)
            sim.step(DT)
        self.assertEqual(sim.brain.regard.mode, "doze")
        vy0 = float(sim.body.vel[0, 1])
        far = sim.body.center + np.array([420.0, -180.0])
        sim.brain.regard.notice(far, sim.brain.t, salience=1.0)
        sim.set_user_idle(9999.0)
        sim.step(DT)
        self.assertEqual(sim.brain.regard.mode, "notice")
        self.assertGreater(float(sim.body.vel[0, 1]), vy0 - 20.0)

    def test_replay_is_deterministic(self):
        def run():
            sim = self._quiet(seed=9, curiosity=0.4, expressiveness=0.2)
            c = sim.body.center.copy()
            for i in range(100):
                ang = i * 0.05
                sim.feed_cursor(c + np.array([
                    200.0 + 30.0 * math.cos(ang),
                    40.0 * math.sin(ang)]))
                sim.step(DT)
            return (sim.body.pos.copy(), float(sim.brain.regard.ang),
                    sim.brain.regard.mode, len(sim.brain.regard.haunts))
        a, b = run(), run()
        np.testing.assert_allclose(a[0], b[0], atol=0.0)
        self.assertAlmostEqual(a[1], b[1], places=9)
        self.assertEqual(a[2], b[2])
        self.assertEqual(a[3], b[3])

    def test_long_script_stays_bounded(self):
        sim = self._quiet(seed=1, curiosity=0.5, expressiveness=0.4)
        rng = np.random.default_rng(1)
        for i in range(400):
            if i % 150 < 50:
                sim.feed_cursor(sim.body.center + rng.normal(0, 140, 2))
            else:
                sim.feed_cursor(None)
            sim.step(DT)
            r = sim.brain.regard
            self.assertTrue(np.isfinite(r.dir).all())
            self.assertAlmostEqual(float(np.linalg.norm(r.dir)), 1.0, places=4)
            self.assertLessEqual(len(r.haunts), Regard.MAX_HAUNTS)
            self.assertGreaterEqual(r.openness, 0.0)
            self.assertLessEqual(r.openness, 1.0)
            self.assertIn(r.mode, MODES)
        self.assertTrue(np.isfinite(sim.body.pos).all())
        self.assertLess(sim.body.deformation(), sim.body.p.max_stretch)


class TestGazeBody(unittest.TestCase):
    def test_pointing_shifts_silhouette_without_running_away(self):
        def settled():
            rng = np.random.default_rng(3)
            b = SoftBody(BodyParams(), center=(960.0, 540.0), rng=rng)
            for _ in range(180):
                b.step(DT)
            return b
        a, b = settled(), settled()
        b.pos[:] = a.pos
        b.vel[:] = a.vel
        som = SomaticState(gaze_dir=np.array([1.0, 0.0]), gaze_shape=1.0)
        ca, cb = a.center.copy(), b.center.copy()
        for _ in range(240):
            a.step(DT, somatic=SomaticState())
            b.step(DT, somatic=som)
        shift = (b.center - cb) - (a.center - ca)
        self.assertGreater(float(shift[0]), 0.2)     # points east
        self.assertLess(abs(float(shift[0])), 12.0)  # a shape, not a walk
        self.assertLess(abs(float(b.vel[:, 0].mean())), 40.0)


class TestGazeShader(unittest.TestCase):
    def _snap(self, regard=None):
        cx = cy = 160.0
        pos = np.zeros((13, 2), dtype=np.float32)
        pos[0] = (cx, cy)
        for i in range(1, 13):
            a = (i - 1) * 2 * math.pi / 12
            pos[i] = (cx + 50 * math.cos(a), cy + 50 * math.sin(a))
        rad = np.full(13, 22.0, dtype=np.float32)
        rad[0] = 30.0
        snap = {
            "pos": pos, "radius": rad,
            "vel": np.zeros((13, 2), dtype=np.float32),
            "center": np.array([cx, cy], dtype=np.float32),
            "speed": 0.0, "deform": 0.05,
            "behavior": {"energy": 0.7, "arousal": 0.4, "engagement": 0.3},
        }
        if regard is not None:
            snap["regard"] = regard
        return snap

    def _frame(self, snap):
        rz = Rasterizer(320, effects=2)
        frame = np.zeros((320, 320, 4), dtype=np.uint8)
        rz.render(frame, snap, (0.0, 0.0), dt=1 / 60)
        return frame

    def test_light_pools_toward_the_look_and_silhouette_holds(self):
        base = self._frame(self._snap())
        looked = self._frame(self._snap(regard={
            "mode": "notice", "dir": (1.0, 0.0),
            "openness": 1.0, "interest": 1.0,
        }))
        # alpha is the unshifted metaball — a look is not a bulge
        np.testing.assert_array_equal(base[..., 3], looked[..., 3])
        diff = looked[..., :3].astype(np.int16) - base[..., :3].astype(np.int16)
        right = diff[145:175, 175:210].mean()
        left = diff[145:175, 110:145].mean()
        self.assertGreater(right, left + 1.0)

    def test_doze_dims_the_core(self):
        awake = self._frame(self._snap(regard={
            "mode": "drift", "dir": (0.0, -1.0),
            "openness": 0.9, "interest": 0.4,
        }))
        asleep = self._frame(self._snap(regard={
            "mode": "doze", "dir": (0.0, 1.0),
            "openness": 0.28, "interest": 0.12,
        }))
        hot = lambda f: int(np.count_nonzero(f[..., 0] > 180))
        self.assertGreater(hot(awake), hot(asleep))

    def test_premultiplied_with_regard(self):
        frame = self._frame(self._snap(regard={
            "mode": "notice", "dir": (0.6, -0.8),
            "openness": 1.0, "interest": 1.0,
        }))
        a = frame[..., 3].astype(np.int16)
        for ch in range(3):
            self.assertTrue(np.all(frame[..., ch].astype(np.int16) <= a))


class TestTrailRegard(unittest.TestCase):
    def _mod(self, regard, state="WANDER"):
        snap = {
            "state": state, "speed": 180.0,
            "vel": np.array([[180.0, 0.0]]),
            "behavior": {"energy": 0.8, "arousal": 0.4,
                         "engagement": 0.3, "habit_approach": 1.0},
        }
        if regard is not None:
            snap["regard"] = regard
        rc = ReactiveController()
        mod = None
        for _ in range(40):
            mod = rc.update(1 / 30.0, snap, default_behavior_modifiers())
        return mod

    def test_notice_brightens_and_doze_quiets(self):
        base = self._mod(None)
        noticed = self._mod({"mode": "notice", "interest": 1.0})
        asleep = self._mod({"mode": "doze", "interest": 0.1}, state="REST")
        self.assertGreater(noticed.glow_mult, base.glow_mult)
        self.assertLess(asleep.glow_mult, base.glow_mult)


if __name__ == "__main__":
    unittest.main()
