"""V1.4: Somatic embodiment — BehavioralContext + spatial contact felt in
the soft body and visible in the creature shader.

Covers:
  - SomaticState -> SoftBody: breathing, tension, perch settling, cursor touch
  - Perch flattening (squashed-droplet silhouette, aspect > 1.12)
  - Local per-particle tactile displacement (indent vs. curious reach)
  - Canonical scale invariance: set_scale() round-trips stay drift-free
    even while somatic forces are active
  - Rasterizer somatic shader: engagement-dilated core, tactile rim light
  - snapshot() exposes the somatic dict for trails/renderer consumers
"""

import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from zwoop.sim.body import SoftBody, BodyParams, SomaticState
from zwoop.sim.region import Rect, Region
from zwoop.sim.world import Sim
from zwoop.sim.brain import Params, Percept, State
from zwoop.render.rasterizer import Rasterizer


def _ring_extent(body):
    """(width, height) of the outer ring bounding box."""
    p = body.pos[1:]
    return (float(p[:, 0].max() - p[:, 0].min()),
            float(p[:, 1].max() - p[:, 1].min()))


def _settled_body(seed=3, steps=240):
    """A body stepped to a calm equilibrium without somatic input."""
    rng = np.random.default_rng(seed)
    body = SoftBody(BodyParams(), center=(960.0, 540.0), rng=rng)
    for _ in range(steps):
        body.step(1 / 120)
    return body


class TestSomaticBody(unittest.TestCase):
    def test_breath_phase_integrates_at_somatic_rate(self):
        body = _settled_body()
        ph0 = body.breath_phase
        som = SomaticState(breath_rate=4.0)
        for _ in range(120):                     # 1 s at 120 Hz
            body.step(1 / 120, somatic=som)
        self.assertAlmostEqual(body.breath_phase - ph0, 4.0, places=1)

    def test_tension_stiffens_springs(self):
        # A tense body resists a fixed displacement more than a relaxed
        # one: same impulse, smaller ring deformation after settling.
        deform = {}
        for name, tension in (("relaxed", -0.25), ("tense", 0.35)):
            body = _settled_body(seed=9)
            som = SomaticState(tension=tension)
            body.impulse((700.0, 0.0))
            for _ in range(90):
                body.step(1 / 120, somatic=som)
            deform[name] = body.deformation()
        self.assertLess(deform["tense"], deform["relaxed"])

    def test_perch_flattens_bottom_ring(self):
        region = Region([Rect(0, 0, 1920, 1080)])
        body = _settled_body()
        # Mirror the brain: the REST waypoint hovers ~34px above the
        # ledge, and arrive() holds the body there while it settles.
        waypoint = body.center.copy()
        perch_y = waypoint[1] + 34.0
        som = SomaticState(perch_y=perch_y, buoyancy_scale=0.2)
        for _ in range(480):                     # 4 s to settle
            drive = (waypoint - body.center) * 6.0 - body.vel[0] * 2.4
            body.step(1 / 120, drive=np.clip(drive, -900, 900),
                      somatic=som, region=region, extra_damping=3.2)
        self.assertTrue(body.perched)
        w, h = _ring_extent(body)
        self.assertGreater(w / max(h, 1e-6), 1.12)
        # still finite & coherent after settling
        self.assertTrue(np.isfinite(body.pos).all())
        self.assertLess(body.deformation(), body.p.max_stretch)

    def test_no_perch_stays_round(self):
        body = _settled_body()
        for _ in range(240):
            body.step(1 / 120, somatic=SomaticState())
        w, h = _ring_extent(body)
        self.assertFalse(body.perched)
        self.assertLess(w / max(h, 1e-6), 1.25)

    def test_cursor_indent_dimples_nearest_particles(self):
        body = _settled_body()
        cx, cy = body.center
        touch = np.array([cx + body.p.ring_radius * 1.1, cy])
        som = SomaticState(cursor_pos=touch, cursor_brush=-1.0)
        d0 = np.linalg.norm(body.pos[1:] - touch, axis=1)
        for _ in range(60):
            body.step(1 / 120, somatic=som)
        d1 = np.linalg.norm(body.pos[1:] - touch, axis=1)
        # the ring side facing the cursor is pushed away (indent)
        nearest = int(np.argmin(d0))
        self.assertGreater(d1[nearest] - d0[nearest], 4.0)
        self.assertGreater(body.tactile_strain, 0.05)

    def test_cursor_reach_pulls_facing_particles(self):
        body = _settled_body()
        cx, cy = body.center
        standoff = np.array([cx + body.p.ring_radius * 1.9, cy])
        som = SomaticState(cursor_pos=standoff, cursor_brush=1.0)
        d0 = np.linalg.norm(body.pos[1:] - standoff, axis=1)
        for _ in range(60):
            body.step(1 / 120, somatic=som)
        d1 = np.linalg.norm(body.pos[1:] - standoff, axis=1)
        nearest = int(np.argmin(d0))
        self.assertGreater(d0[nearest] - d1[nearest], 4.0)

    def test_tactile_strain_decays_when_cursor_leaves(self):
        body = _settled_body()
        cx, cy = body.center
        som = SomaticState(
            cursor_pos=np.array([cx + 40.0, cy]), cursor_brush=-1.0)
        for _ in range(60):
            body.step(1 / 120, somatic=som)
        peak = body.tactile_strain
        self.assertGreater(peak, 0.03)
        for _ in range(240):
            body.step(1 / 120, somatic=SomaticState())
        self.assertLess(body.tactile_strain, peak * 0.4)

    def test_set_scale_round_trip_drift_free_with_somatic(self):
        # Somatic forces must never mutate _p_base/_spring_rest_base.
        body = _settled_body()
        canonical_rest = body._spring_rest_base.copy()
        som = SomaticState(tension=0.3, breath_amp=1.4,
                           perch_y=body.center[1] + 60.0,
                           cursor_pos=body.center + np.array([30.0, 0.0]),
                           cursor_brush=-0.8)
        for _ in range(60):
            body.step(1 / 120, somatic=som)
        np.testing.assert_allclose(body._spring_rest_base, canonical_rest,
                                   atol=0.0)
        for target in (1.6, 0.7, 1.0):
            body.set_scale(target, instant=True)
            for _ in range(30):
                body.step(1 / 120, somatic=som)
        body.set_scale(1.0, instant=True)
        np.testing.assert_allclose(body._spring_rest_base,
                                   canonical_rest, atol=1e-9)
        self.assertAlmostEqual(body.p.ring_radius,
                               body._p_base.ring_radius, places=9)

    def test_somatic_none_matches_legacy(self):
        # step(somatic=None) is the V1.3 path exactly.
        a = _settled_body(seed=4)
        b = _settled_body(seed=4)
        for _ in range(120):
            a.step(1 / 120)                        # legacy call
            b.step(1 / 120, somatic=None)          # explicit default
        np.testing.assert_allclose(a.pos, b.pos, atol=0.0)


class TestBrainSomaticOutput(unittest.TestCase):
    def _brain_sim(self, adaptive=True, seed=7):
        sim = Sim(Region([Rect(0, 0, 1920, 1080)]),
                  Params(adaptive=adaptive), seed=seed)
        return sim

    def test_output_carries_somatic_state(self):
        sim = self._brain_sim()
        out = sim.step(1 / 120)
        self.assertIsNotNone(out.somatic)
        self.assertTrue(1.0 < out.somatic.breath_rate < 4.5)
        self.assertAlmostEqual(sim.body.breath_phase,
                               out.somatic.breath_rate / 120, places=3)

    def test_rest_perch_exposes_ledge(self):
        sim = self._brain_sim()
        sim.brain._enter(State.REST)
        sim.brain.t_state = 1.0
        # hold REST: idle clock keeps the brain from wandering off, and a
        # fixed waypoint stops _steer from re-picking a spatial perch
        sim.set_user_idle(Params().rest_after_idle * 2)
        sim.brain.waypoint = sim.body.center.copy()
        sim.brain._perch_y = sim.brain.waypoint[1] + 34.0
        for _ in range(480):
            sim.set_user_idle(Params().rest_after_idle * 2)
            sim.step(1 / 120)
        self.assertTrue(sim.body.perched)
        w, h = _ring_extent(sim.body)
        self.assertGreater(w / max(h, 1e-6), 1.10)

    def test_close_cursor_brush_is_negative(self):
        # cursor inside the touch radius -> skin indents (brush < 0)
        sim = self._brain_sim()
        c = sim.body.center
        perc = Percept(cursor_pos=np.array([c[0] + 50.0, c[1]]),
                       cursor_vel=np.zeros(2), cursor_speed=10.0,
                       dist_cursor=50.0)
        som = sim.brain._somatic_state(sim.body, perc, c)
        self.assertIsNotNone(som.cursor_pos)
        self.assertLess(som.cursor_brush, 0.0)

    def test_curious_standoff_brush_is_positive(self):
        sim = self._brain_sim()
        sim.brain._enter(State.CURIOUS)
        c = sim.body.center
        d = sim.body.p.ring_radius * 2.0     # standoff band
        perc = Percept(cursor_pos=np.array([c[0] + d, c[1]]),
                       cursor_vel=np.zeros(2), cursor_speed=20.0,
                       dist_cursor=d)
        sim.brain.ctx.engagement = 0.7
        som = sim.brain._somatic_state(sim.body, perc, c)
        self.assertGreater(som.cursor_brush, 0.0)

    def test_adaptive_off_gives_neutral_somatic(self):
        sim = self._brain_sim(adaptive=False)
        out = sim.step(1 / 120)
        self.assertAlmostEqual(out.somatic.breath_rate, 1.9)
        self.assertAlmostEqual(out.somatic.tension, 0.0)
        self.assertAlmostEqual(out.somatic.buoyancy_scale, 1.0)

    def test_snapshot_exposes_somatic_dict(self):
        sim = self._brain_sim()
        sim.step(1 / 120)
        snap = sim.snapshot()
        self.assertIn("somatic", snap)
        s = snap["somatic"]
        self.assertIn("breath_rate", s)
        self.assertIn("tactile", s)
        self.assertIn("perched", s)
        self.assertIn("cursor_pos", s)
        self.assertTrue(0.5 < s["breath_rate"] < 5.0)


class TestSomaticShader(unittest.TestCase):
    def _snap(self, cx=160.0, cy=160.0, behavior=None, somatic=None):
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
            "speed": 0.0, "deform": 0.05, "energy": 0.0,
            "state": "WANDER", "maneuver": None, "waypoint": None,
            "edge_hit": None, "t": 1.0, "size_scale": 1.0,
        }
        if behavior is not None:
            snap["behavior"] = behavior
        if somatic is not None:
            snap["somatic"] = somatic
        return snap

    def _render(self, snap, frames=8):
        rz = Rasterizer(320, effects=2)
        frame = np.zeros((320, 320, 4), dtype=np.uint8)
        for _ in range(frames):
            rz.render(frame, snap, (0.0, 0.0), dt=1 / 60)
        return frame, rz

    def test_engagement_dilates_core(self):
        dim, _ = self._render(self._snap(
            behavior={"energy": 0.3, "arousal": 0.1, "engagement": 0.0}))
        lit, _ = self._render(self._snap(
            behavior={"energy": 0.9, "arousal": 0.8, "engagement": 1.0}))
        # high-engagement core covers more pixels in the hot band
        hot = lambda f: int(np.count_nonzero(
            f[..., 0] > 200))
        self.assertGreater(hot(lit), hot(dim))

    def test_empty_behavior_keeps_v13_constants(self):
        rz = Rasterizer(320, effects=2)
        frame = np.zeros((320, 320, 4), dtype=np.uint8)
        snap = self._snap()                       # no behavior/somatic
        for _ in range(60):                       # 1 s of frames
            rz.render(frame, snap, (0.0, 0.0), dt=1 / 60)
        self.assertAlmostEqual(rz._breath_phase, 2.2, places=2)
        self.assertAlmostEqual(rz._flow_phase, 1.0, places=2)

    def test_arousal_speeds_phases(self):
        rz = Rasterizer(320, effects=2)
        frame = np.zeros((320, 320, 4), dtype=np.uint8)
        snap = self._snap(behavior={
            "energy": 1.0, "arousal": 1.0, "engagement": 0.5})
        for _ in range(60):
            rz.render(frame, snap, (0.0, 0.0), dt=1 / 60)
        # breath 1.1 + 1.8 + 0.7 = 3.6 rad/s; flow .55+.95 = 1.50
        self.assertAlmostEqual(rz._breath_phase, 3.6, places=2)
        self.assertAlmostEqual(rz._flow_phase, 1.5, places=2)

    def test_tactile_rim_lights_cursor_side(self):
        base, _ = self._render(self._snap())
        touched, _ = self._render(self._snap(somatic={
            "breath_rate": 1.9, "tactile": 1.0, "perched": False,
            "cursor_pos": np.array([230.0, 160.0])}))
        # right rim (cursor side, cx=160 -> cursor at x=230) brightens
        diff = touched[..., :3].astype(int) - base[..., :3].astype(int)
        right = diff[120:200, 185:215].mean()
        left = diff[120:200, 105:135].mean()
        self.assertGreater(right, left)

    def test_premultiplied_alpha_bounds(self):
        frame, _ = self._render(self._snap(
            behavior={"energy": 1.0, "arousal": 1.0, "engagement": 1.0},
            somatic={"breath_rate": 3.6, "tactile": 1.0, "perched": True,
                     "cursor_pos": np.array([200.0, 160.0])}))
        a = frame[..., 3].astype(int)
        for ch in range(3):
            self.assertTrue(np.all(frame[..., ch].astype(int) <= a),
                            f"channel {ch} exceeds alpha")


if __name__ == "__main__":
    unittest.main()
