"""Stardust engine tests: profiles, pool bounds, trails, bursts,
residue, constellations, self-curiosity, rendering invariants."""

from __future__ import annotations

import math
import unittest

import numpy as np

from diffy.stardust import PROFILES, SHAPE_IDS, StardustEngine
from diffy.stardust.engine import (KIND_RESIDUE, KIND_SELF, KIND_TRAIL,
                                   emotion_id)


def cfg(**over):
    c = dict(enabled=True, quality="balanced", density=.6, size=1.0,
             lifetime=1.0, glow=.6, trail=.6, bursts=.7,
             color_mapping=True, residue=True, constellations=True,
             self_curiosity=True, suppress_focus=True, palettes={})
    c.update(over)
    return c


def snap(cx, cy, vx, vy, t, speed=None):
    return {"center": np.array([cx, cy], np.float32),
            "vel": np.tile(np.array([vx, vy], np.float32), (13, 1)),
            "speed": float(speed if speed is not None
                           else math.hypot(vx, vy)),
            "state": "PERFORM", "t": float(t)}


class TestProfiles(unittest.TestCase):
    def test_all_eight_emotions(self):
        for e in ("wonder", "discovery", "investigation", "excitement",
                  "anticipation", "satisfaction", "confusion", "rest"):
            self.assertIn(e, PROFILES)
            p = PROFILES[e]
            self.assertTrue(p.shapes)
            self.assertTrue(p.palette)
            self.assertGreater(p.life[1], 0)
            self.assertGreater(p.size[1], 0)

    def test_distinct_motion_signatures(self):
        sigs = {}
        for e, p in PROFILES.items():
            sig = (tuple(sorted(p.shapes)), round(p.radial, 1),
                   round(p.swirl, 1), round(p.speed, 1),
                   round(p.rhythm_hz, 2), round(p.density, 2))
            sigs[e] = sig
        # no two profiles share the full shape/motion/rhythm signature
        self.assertEqual(len(set(sigs.values())), len(sigs))
        # named behavioral requirements
        self.assertLess(PROFILES["anticipation"].radial, 0)   # inward
        self.assertGreater(PROFILES["satisfaction"].radial, 0)  # expand
        self.assertGreater(PROFILES["excitement"].speed,
                           PROFILES["rest"].speed * 5)
        self.assertGreater(PROFILES["confusion"].turbulence,
                           PROFILES["rest"].turbulence * 5)
        self.assertGreater(PROFILES["investigation"].swirl,
                           PROFILES["rest"].swirl * 5)


class TestPoolBounds(unittest.TestCase):
    def test_burst_storm_stays_bounded(self):
        eng = StardustEngine(cfg(), seed=3)
        t = 0.0
        # 5 simulated minutes of heavy bursts
        for i in range(300):
            t += 1.0
            eng.burst("excitement", (100 + i, 200), 1.0, 1.0)
            eng.step(0.05, snap(100, 200, 0, 0, t))
        self.assertLessEqual(eng.stats()["live"], eng.stats()["cap"])
        self.assertLessEqual(len(eng._free) + int(eng._live.sum()),
                             eng.stats()["cap"])

    def test_overflow_never_kills_residue(self):
        eng = StardustEngine(cfg(quality="low"), seed=1)
        eng.residue((10, 10, 60, 60), "rest", 0.8)
        res_slots = list(eng._residues[0]["slots"])
        for i in range(400):
            eng.burst("excitement", (300, 300), 1.0, 1.0)
        self.assertEqual(len(eng._residues), 1)
        alive = [s for s in res_slots
                 if eng._live[s] and eng._kind[s] == KIND_RESIDUE]
        self.assertTrue(alive)


class TestTrails(unittest.TestCase):
    def _path_count(self, fps):
        eng = StardustEngine(cfg(trail=1.0, density=1.0), seed=7)
        dt = 1.0 / fps
        t = 0.0
        for i in range(int(fps)):
            t += dt
            cx = 100.0 + 400.0 * t
            cy = 200.0 + 100.0 * math.sin(t * 3.0)
            vx, vy = 400.0, 300.0 * math.cos(t * 3.0)
            eng.step(dt, snap(cx, cy, vx, vy, t))
        return eng._emitted_n

    def test_frame_rate_independence(self):
        n30 = self._path_count(30)
        n120 = self._path_count(120)
        self.assertGreater(n30, 0)
        self.assertLess(abs(n120 - n30) / max(n30, 1), 0.15)

    def test_stop_scatter(self):
        eng = StardustEngine(cfg(trail=0.8), seed=2)
        t = 0.0
        for i in range(30):
            t += 1 / 60
            eng.step(1 / 60, snap(100 + i * 20, 200, 1200, 0, t))
        before = eng._emitted_n
        t += 1 / 60
        eng.step(1 / 60, snap(100 + 30 * 20, 200, 0, 0, t))
        extra = eng._emitted_n - before
        self.assertLessEqual(extra, 10)

    def test_pause_breaks_continuity(self):
        eng = StardustEngine(cfg(trail=1.0), seed=2)
        eng.step(1 / 60, snap(0, 0, 500, 0, 0.0))
        eng.step(1 / 60, snap(50, 0, 500, 0, 1 / 60))
        n = eng._emitted_n
        # 1 s pause: no streak emission across the gap
        eng.step(1 / 60, snap(550, 0, 500, 0, 1 / 60 + 1.0))
        self.assertEqual(eng._emitted_n, n)


class TestBursts(unittest.TestCase):
    def test_count_formula(self):
        eng = StardustEngine(cfg(bursts=1.0), seed=1)
        n = eng.burst("wonder", (500, 500), 1.0, 1.0)
        self.assertEqual(n, 44)              # 6 + 38*1*1
        self.assertLessEqual(n, 48)

    def test_low_confidence_small(self):
        eng = StardustEngine(cfg(bursts=1.0), seed=1)
        n = eng.burst("wonder", (500, 500), 0.1, 0.1)
        self.assertLess(n, 8)

    def test_reduced_motion_single_glow(self):
        eng = StardustEngine(cfg(bursts=1.0), seed=1)
        eng.step(0.01, snap(0, 0, 0, 0, 0.0), reduced_motion=True)
        n = eng.burst("excitement", (500, 500), 1.0, 1.0)
        self.assertEqual(n, 1)
        s = int(np.flatnonzero(eng._live)[0])
        self.assertEqual(int(eng._shape[s]), SHAPE_IDS["mote"])

    def test_suppress_scales_bursts(self):
        eng = StardustEngine(cfg(bursts=1.0), seed=1)
        eng.step(0.01, snap(0, 0, 0, 0, 0.0), suppress=True)
        n = eng.burst("wonder", (500, 500), 1.0, 1.0)
        self.assertLessEqual(n, math.ceil(44 * 0.35))
        self.assertIsNone(eng.residue((0, 0, 50, 50), "rest", 1.0))
        self.assertFalse(eng.constellation([(0, 0), (100, 100)]))


class TestResidue(unittest.TestCase):
    def test_anchor_follows_moved_window(self):
        eng = StardustEngine(cfg(), seed=1)
        eng.residue((100, 100, 300, 200), "rest", 0.9,
                    anchor=(100, 100, 300, 200))
        cl = eng._residues[0]
        s = cl["slots"][0]
        before = eng._pos[s].copy()
        eng.update_anchors([(140, 130, 340, 230)])
        self.assertEqual(cl["anchor"], (140.0, 130.0, 340.0, 230.0))
        self.assertEqual(cl["fade_t"], 1.0)
        # particles translated by the window move (40, 30)
        self.assertTrue(np.allclose(eng._pos[s] - before,
                                    (40.0, 30.0), atol=1e-3))

    def test_fades_when_window_disappears(self):
        eng = StardustEngine(cfg(), seed=1)
        eng.residue((100, 100, 300, 200), "rest", 0.9,
                    anchor=(100, 100, 300, 200))
        eng.update_anchors([])               # window gone
        cl = eng._residues[0]
        self.assertEqual(cl["fade_t"], 0.0)
        for i in range(40):
            eng.step(0.05, snap(0, 0, 0, 0, i * 0.05))
        self.assertEqual(len(eng._residues), 0)

    def test_max_four_clusters(self):
        eng = StardustEngine(cfg(), seed=1)
        for i in range(6):
            eng.residue((i * 100, 0, i * 100 + 50, 50), "rest", 0.5)
        self.assertEqual(len(eng._residues), 4)

    def test_clear_in(self):
        eng = StardustEngine(cfg(), seed=1)
        eng.residue((100, 100, 300, 200), "rest", 0.9)
        eng.residue((800, 800, 900, 900), "rest", 0.9)
        eng.clear_in([(90, 90, 310, 210)])
        self.assertEqual(len(eng._residues), 1)
        self.assertEqual(eng._residues[0]["rect"], (800.0, 800.0,
                                                   900.0, 900.0))


class TestConstellations(unittest.TestCase):
    def test_consecutive_only_and_700px_skip(self):
        eng = StardustEngine(cfg(), seed=1)
        pts = [(0, 0), (100, 0), (900, 0), (1000, 0)]
        eng.constellation(pts)
        co = eng._constels[0]
        # links only (0,1) and (2,3); the 800 px gap 1->2 is skipped
        self.assertEqual(set(co["links"]), {(0, 1), (2, 3)})
        for i, j in co["links"]:
            self.assertEqual(j, i + 1)

    def test_max_two_alive(self):
        eng = StardustEngine(cfg(), seed=1)
        for i in range(4):
            eng.constellation([(0, 0), (100 + i * 10, 100)])
        self.assertEqual(len(eng._constels), 2)


class TestSelfCuriosity(unittest.TestCase):
    def test_recursion_guard_10min(self):
        eng = StardustEngine(cfg(), seed=5)
        creature = (500.0, 400.0)
        eng.residue((200, 200, 400, 300), "discovery", 0.8,
                    anchor=(200, 200, 400, 300))
        targets = 0
        t = 0.0
        for i in range(600):                 # 10 min at 1 s steps
            t += 1.0
            pt = eng.self_target(t, creature)
            if pt is not None:
                targets += 1
                eng.burst("discovery", pt, 0.15, 1.0, kind="self")
            eng.step(0.5, snap(0, 0, 0, 0, t))
        self.assertLessEqual(targets, math.ceil(600 / 45) + 1)
        self.assertLessEqual(eng.stats()["live"], eng.stats()["cap"])
        # self bursts never spawn residue or constellations
        self.assertEqual(len(eng._residues), 1)
        self.assertEqual(len(eng._constels), 0)
        self.assertFalse(
            (eng._kind[eng._live] == KIND_SELF).any() and
            any(cl is None for cl in eng._residues))
        # kind self particles exist but were never residue anchors
        if (eng._kind == KIND_SELF).any():
            self.assertFalse(
                (eng._anchor[eng._kind == KIND_SELF] >= 0).any())

    def test_no_eligible_points(self):
        eng = StardustEngine(cfg(), seed=1)
        self.assertIsNone(eng.self_target(100.0, (500, 500)))
        eng.residue((500, 500, 560, 560), "rest", 0.8)  # too close
        self.assertIsNone(eng.self_target(100.0, (500, 500)))


class TestRendering(unittest.TestCase):
    def _rendered(self, eng, size=(600, 800)):
        eng.step(0.05, snap(400, 300, 0, 0, 1.0))  # age past fade-in
        b = eng.bounds((400, 300), size[1], size[0])
        frame = np.zeros((size[0], size[1], 4), np.uint8)
        origin = (b[0], b[1]) if b else (0, 0)
        wrote = eng.render_into(frame, origin)
        return frame, wrote, b

    def test_bounds_accepts_array_center(self):
        """Regression: the snapshot's center is an ndarray — a plain
        truthiness check on it raised ValueError in the live app."""
        eng = StardustEngine(cfg(), seed=1)
        eng.burst("wonder", (400, 300), 1.0, 1.0)
        eng.step(0.05, snap(400, 300, 0, 0, 1.0))
        b = eng.bounds(np.array([400, 300], np.float32), 800, 600)
        self.assertIsNotNone(b)
        self.assertEqual(len(b), 4)

    def test_premultiplied_invariant(self):
        eng = StardustEngine(cfg(glow=1.0), seed=1)
        for e in PROFILES:
            eng.burst(e, (400, 300), 1.0, 1.0)
        eng.constellation([(300, 300), (500, 350)])
        frame, wrote, _ = self._rendered(eng)
        self.assertTrue(wrote)
        rgb = frame[..., :3].astype(np.int32)
        a = frame[..., 3].astype(np.int32)
        self.assertTrue((rgb <= a[..., None]).all())
        self.assertTrue((a >= 0).all() and (a <= 255).all())

    def test_writes_only_within_bounds(self):
        eng = StardustEngine(cfg(), seed=1)
        eng.burst("wonder", (400, 300), 1.0, 1.0)
        frame, wrote, b = self._rendered(eng)
        self.assertTrue(wrote)
        # origin is the bounds top-left, so the allowed region in frame
        # space is [0, b[2]) x [0, b[3])
        mask = np.zeros(frame.shape[:2], bool)
        mask[:b[3], :b[2]] = True
        self.assertTrue((frame[..., 3] == 0)[~mask].all())

    def test_link_alpha_cap(self):
        eng = StardustEngine(cfg(), seed=1)
        eng.constellation([(100, 100), (300, 100)])
        frame = np.zeros((300, 500, 4), np.uint8)
        eng.render_into(frame, (0, 0))
        # link-only pixels (x 140..260 mid row) stay under 0.28 alpha
        band = frame[100, 140:260]
        self.assertLessEqual(int(band[:, 3].max()), int(0.30 * 255) + 2)


class TestColourFidelity(unittest.TestCase):
    """The render pipeline must preserve each particle's colour —
    kernel keys pack a 24-bit RGB, the frame is B,G,R,A."""

    def _emit_palette_particles(self, eng, emotion):
        """One identical mote per palette entry, fully aged-in so each
        footprint samples at kernel peak."""
        prof = PROFILES[emotion]
        slots = []
        for k, col in enumerate(prof.palette):
            s = eng._emit(KIND_TRAIL, SHAPE_IDS["mote"],
                          emotion_id(emotion),
                          np.array([60.0 + 60.0 * k, 200.0],
                                   np.float32),
                          np.zeros(2, np.float32),
                          30.0, 5.0, np.asarray(col, np.float32),
                          1.0)
            slots.append(s)
        for s in slots:
            eng._age[s] = 2.5          # past fade-in, well inside life
        return slots

    def test_palette_entries_render_true(self):
        # glow=0 so kernel centres don't saturate — colour fidelity is
        # then exact at each footprint's peak pixel
        for emo in PROFILES:
            with self.subTest(emotion=emo):
                eng = StardustEngine(cfg(glow=0.0), seed=3)
                slots = self._emit_palette_particles(eng, emo)
                frame = np.zeros((400, 400, 4), np.uint8)
                self.assertTrue(eng.render_into(frame, (0, 0)))
                for s, col in zip(slots, PROFILES[emo].palette):
                    x, y = (int(round(v)) for v in eng._pos[s])
                    patch = frame[y - 3:y + 4, x - 3:x + 4]
                    px = patch[patch[..., 3].argmax()
                               // patch.shape[1],
                               patch[..., 3].argmax()
                               % patch.shape[1]]
                    a = max(int(px[3]), 1)
                    rgb = np.array([px[2], px[1], px[0]],
                                   np.float32) / a
                    self.assertTrue(
                        np.all(np.abs(rgb - np.asarray(col)) <= 0.12),
                        f"{emo} palette {col} rendered {rgb}")

    def test_bgra_byte_order(self):
        # vivid red through the palettes override: the frame's R byte
        # sits at channel 2, B at channel 0
        c = cfg(palettes={"wonder": ["#E02020"]})   # RGB red
        eng = StardustEngine(c, seed=3)
        eng.burst("wonder", (200, 200), 1.0, 1.0)
        for i in range(4):
            eng.step(1 / 60, snap(200, 200, 0, 0, i / 60.0))
        frame = np.zeros((400, 400, 4), np.uint8)
        eng.render_into(frame, (0, 0))
        lit = frame[..., 3] > 40
        px = frame[lit].astype(np.float32)
        self.assertGreater(float(px[:, 2].mean()),
                           float(px[:, 0].mean()) * 2.0)

    def test_palettes_override_colour(self):
        c = cfg(palettes={"wonder": ["#20C0FF"]},   # RGB orange
                glow=0.0)
        eng = StardustEngine(c, seed=3)
        eng.burst("wonder", (200, 200), 1.0, 1.0)
        for i in range(4):
            eng.step(1 / 60, snap(200, 200, 0, 0, i / 60.0))
        frame = np.zeros((400, 400, 4), np.uint8)
        eng.render_into(frame, (0, 0))
        lit = frame[..., 3] > 40
        px = frame[lit].astype(np.float32)
        a = np.maximum(px[:, 3:4], 1)
        rgb = px[:, :3] / a                      # B,G,R
        mean_rgb = rgb[:, ::-1].mean(axis=0)
        self.assertTrue(
            np.all(np.abs(mean_rgb - (0.125, 0.75, 1.0)) <= 0.15),
            f"override colour rendered {mean_rgb}")

    def test_color_mapping_off_uses_theme(self):
        c = cfg(color_mapping=False, palettes={})
        eng = StardustEngine(c, seed=3)
        eng.burst("wonder", (200, 200), 1.0, 1.0)
        live = np.flatnonzero(eng._live)
        cols = np.unique(np.round(eng._color[live].astype(np.float64),
                                  2), axis=0)
        from diffy.render.theme import THEMES
        theme = {tuple(np.round(np.asarray(v, np.float64), 2))
                 for v in (THEMES["cosmos"]["spark"],
                           THEMES["cosmos"]["core"])}
        self.assertTrue(set(map(tuple, cols)) <= theme)

    def test_activity_changes_trail_palette(self):
        eng = StardustEngine(cfg(), seed=3)
        eng.set_activity("wonder", 1.0)
        t = 0.0
        for i in range(30):                     # move, wonder trail
            t += 1 / 60
            eng.step(1 / 60, snap(100 + i * 6, 200, 360, 0, t))
        eng.set_activity("rest", 1.0)
        for i in range(80):                     # > XFADE_S of motion
            t += 1 / 60
            eng.step(1 / 60, snap(280 + i * 2, 200, 120, 0, t))
        live = np.flatnonzero(
            (eng._kind == KIND_TRAIL) & eng._live
            & (eng._age < 0.6))
        self.assertGreater(live.size, 0)
        pal = np.asarray(PROFILES["rest"].palette)
        for col in eng._color[live]:
            self.assertLess(
                float(np.abs(pal - col).sum(axis=1).min()), 0.05)

    def test_satisfaction_rings_dominant(self):
        shapes = PROFILES["satisfaction"].shapes
        self.assertGreater(shapes.count("ring"),
                           len(shapes) - shapes.count("ring"))


class TestDisabled(unittest.TestCase):
    def test_disabled_noop(self):
        c = cfg(enabled=False)
        eng = StardustEngine(c, seed=1)
        eng.burst("wonder", (100, 100), 1.0, 1.0)
        eng.step(0.05, snap(0, 0, 100, 0, 0.0))
        frame = np.zeros((100, 100, 4), np.uint8)
        self.assertFalse(eng.render_into(frame, (0, 0)))
        self.assertEqual(eng.stats()["live"], 0)
        self.assertFalse(frame.any())


if __name__ == "__main__":
    unittest.main()
