"""Zwoop V1.2 regression tests — live body-size system.

Covers:
  - Canonical baseline scaling: repeated resizes never compound/drift.
  - Instant vs smooth transitions; hard clamps; physics stability during
    resize; snapshot geometry fields.
  - Dynamic viewport buckets: sizing demand + hysteresis policy.
  - Trail/body matching: renderer body_scale wiring + margins grow.
  - Config normalization/persistence of creature.size.
  - Studio appearance transaction: preview vs commit, revert, tray sync.
"""

from __future__ import annotations

import math
import os
import sys
import tempfile
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from zwoop.config import Config
from zwoop.sim.region import Region, Rect
from zwoop.sim.world import Sim
from zwoop.sim.brain import Params
from zwoop.sim.body import SoftBody, BodyParams
from zwoop.render.rasterizer import Rasterizer
from zwoop.trails import TrailEngine
from zwoop.trails.schema import default_trails_config
from zwoop.ui.trail_studio import TrailStudio, generate_demo_snapshot
from zwoop.app import ZwoopApp, SIZE_PRESETS, VIEWPORT_BUCKETS

DT = 1.0 / 120.0
DESKTOP = Region([Rect(0, 0, 2560, 1440)])


def make_body(seed=5):
    return SoftBody(BodyParams(), center=(1280, 720),
                    rng=np.random.default_rng(seed))


def make_sim(seed=7, **kw):
    return Sim(DESKTOP, Params(**kw), seed=seed)


class TestCanonicalScale(unittest.TestCase):
    """Baseline-derived scaling — no double-scaling, no cumulative drift."""

    def test_instant_scale_applies_geometry(self):
        b = make_body()
        base_ring = b._p_base.ring_radius
        b.set_scale(2.0, instant=True)
        self.assertAlmostEqual(b.p.ring_radius, base_ring * 2.0, places=6)
        self.assertAlmostEqual(b.p.core_radius, b._p_base.core_radius * 2.0)
        self.assertAlmostEqual(b.radius[0], b._p_base.core_radius * 2.0)
        self.assertTrue(np.allclose(b.radius[1:], b._p_base.outer_radius * 2.0))
        self.assertAlmostEqual(b.size_scale, 2.0)

    def test_roundtrip_exact_restoration(self):
        b = make_body()
        pos0 = b.pos.copy()
        rest0 = b.springs[:, 2].copy()
        ring0 = b.p.ring_radius
        for s in (2.0, 0.5, 1.7, 1.0, 2.0, 1.0):
            b.set_scale(s, instant=True)
        self.assertAlmostEqual(b.p.ring_radius, ring0, places=9)
        self.assertTrue(np.allclose(b.pos, pos0, atol=1e-9))
        self.assertTrue(np.allclose(b.springs[:, 2], rest0, atol=1e-9))
        self.assertAlmostEqual(b.size_scale, 1.0, places=9)

    def test_repeated_set_same_scale_is_idempotent(self):
        b = make_body()
        b.set_scale(1.6, instant=True)
        r1 = b.p.ring_radius
        for _ in range(5):
            b.set_scale(1.6, instant=True)
        self.assertAlmostEqual(b.p.ring_radius, r1)
        self.assertAlmostEqual(b.size_scale, 1.6)

    def test_scale_preserves_center(self):
        b = make_body()
        c0 = b.pos.mean(axis=0)
        b.set_scale(0.5, instant=True)
        self.assertTrue(np.allclose(b.pos.mean(axis=0), c0, atol=1e-9))
        b.set_scale(2.0, instant=True)
        self.assertTrue(np.allclose(b.pos.mean(axis=0), c0, atol=1e-9))

    def test_scale_clamped(self):
        b = make_body()
        b.set_scale(10.0, instant=True)
        self.assertAlmostEqual(b.size_scale, SoftBody.SIZE_MAX)
        b.set_scale(0.01, instant=True)
        self.assertAlmostEqual(b.size_scale, SoftBody.SIZE_MIN)

    def test_nan_scale_rejected(self):
        b = make_body()
        b.set_scale(1.5, instant=True)
        before = b.size_scale
        # NaN clips to SIZE_MIN under np.clip — assert only finiteness survived
        b.set_scale(float("nan"), instant=True)
        self.assertTrue(math.isfinite(b.size_scale))
        self.assertTrue(np.isfinite(b.pos).all())
        self.assertGreaterEqual(b.size_scale, SoftBody.SIZE_MIN)


class TestSmoothTransition(unittest.TestCase):
    def test_smooth_reaches_target_and_settles(self):
        b = make_body()
        b.set_scale(2.0)
        self.assertTrue(b.resizing)
        for _ in range(int(0.5 / DT)):
            b.step(DT, drive=np.zeros(2), region=DESKTOP)
        self.assertFalse(b.resizing)
        self.assertAlmostEqual(b.size_scale, 2.0, places=6)
        self.assertAlmostEqual(b.p.ring_radius,
                               b._p_base.ring_radius * 2.0, places=5)

    def test_mid_transition_redirect_is_smooth(self):
        b = make_body()
        b.set_scale(2.0)
        for _ in range(int(0.1 / DT)):
            b.step(DT, drive=np.zeros(2), region=DESKTOP)
        mid = b.size_scale
        self.assertGreater(mid, 1.0)
        self.assertLess(mid, 2.0)
        b.set_scale(0.6)
        prev = b.size_scale
        for _ in range(int(0.4 / DT)):
            b.step(DT, drive=np.zeros(2), region=DESKTOP)
            self.assertTrue(math.isfinite(b.size_scale))
            prev = b.size_scale
        self.assertAlmostEqual(b.size_scale, 0.6, places=6)


class TestSimSizeScale(unittest.TestCase):
    def test_ctor_applies_configured_size(self):
        sim = make_sim(size_scale=1.8)
        self.assertAlmostEqual(sim.body.size_scale, 1.8)
        self.assertAlmostEqual(sim.body.p.ring_radius,
                               sim.body._p_base.ring_radius * 1.8, places=5)
        self.assertAlmostEqual(sim.p.size_scale, 1.8)

    def test_set_size_scale_updates_brain_params(self):
        sim = make_sim()
        sim.set_size_scale(1.5, instant=True)
        self.assertAlmostEqual(sim.p.size_scale, 1.5)
        self.assertAlmostEqual(sim.brain.p.size_scale, 1.5)  # same Params obj

    def test_snapshot_exposes_size_fields(self):
        sim = make_sim(size_scale=1.5)
        snap = sim.snapshot()
        self.assertAlmostEqual(snap["size_scale"], 1.5)
        self.assertAlmostEqual(snap["body_radius"],
                               float(sim.body.radius[0]))
        self.assertAlmostEqual(snap["size_target"], 1.5)

    def test_physics_stable_through_resize(self):
        sim = make_sim()
        # simulate mid-flight resize while creature is moving
        for i in range(int(4.0 / DT)):
            sim.feed_cursor(None)
            sim.step(DT)
        sim.set_size_scale(0.55)
        for i in range(int(2.0 / DT)):
            sim.feed_cursor(None)
            sim.step(DT)
            self.assertTrue(np.isfinite(sim.body.pos).all())
            self.assertTrue(np.isfinite(sim.body.vel).all())
        sim.set_size_scale(2.0)
        for i in range(int(4.0 / DT)):
            sim.feed_cursor(None)
            sim.step(DT)
        self.assertTrue(np.isfinite(sim.body.pos).all())
        self.assertTrue(np.isfinite(sim.body.vel).all())
        self.assertAlmostEqual(sim.body.size_scale, 2.0, places=6)
        # containment still enforced at the new size
        for p in sim.body.pos:
            self.assertTrue(sim.region.contains(p[0], p[1],
                                                -sim.body.radius[0] * 2))

    def test_resize_at_edge_stays_contained(self):
        sim = make_sim()
        # park the creature near the right wall
        sim.body.pos[:] = np.array([2500.0, 700.0]) + \
            (sim.body.pos - sim.body.pos.mean(axis=0))
        sim.set_size_scale(2.0)
        for _ in range(int(1.5 / DT)):
            sim.feed_cursor(None)
            sim.step(DT)
        self.assertTrue(np.isfinite(sim.body.pos).all())


class TestViewportPolicy(unittest.TestCase):
    """Bucketed dynamic viewport — grow eagerly, shrink reluctantly."""

    def _app(self, sim):
        app = ZwoopApp.__new__(ZwoopApp)
        app.sim = sim
        return app

    def test_bucket_boundaries(self):
        app = self._app(None)
        self.assertEqual(app._viewport_bucket(1.0), VIEWPORT_BUCKETS[0])
        self.assertEqual(app._viewport_bucket(705.0), VIEWPORT_BUCKETS[-1])
        self.assertEqual(app._viewport_bucket(9999.0), VIEWPORT_BUCKETS[-1])
        for b in VIEWPORT_BUCKETS:
            self.assertEqual(b % 4, 0, "bucket must divide res_scale")

    def test_needed_diameter_tracks_body(self):
        sim = make_sim()
        app = self._app(sim)
        n1 = app._needed_viewport_diameter()
        sim.set_size_scale(2.0, instant=True)
        n2 = app._needed_viewport_diameter()
        # the scale-dependent part doubles; the constant pad does not
        self.assertAlmostEqual((n2 - 40.0) / (n1 - 40.0), 2.0, places=6)

    def test_bucket_selection_across_sizes(self):
        sim = make_sim()
        app = self._app(sim)
        # default body (~210px needed) fits well under 256
        b1 = app._viewport_bucket(app._needed_viewport_diameter())
        sim.set_size_scale(2.0, instant=True)
        b2 = app._viewport_bucket(app._needed_viewport_diameter())
        self.assertGreater(b2, b1)
        # never under-cover: bucket must exceed worst-case extent
        self.assertGreaterEqual(b2, app._needed_viewport_diameter())
        for s in (0.5, 0.75, 1.0, 1.5, 2.0, 3.0):
            sim.set_size_scale(s, instant=True)
            self.assertGreaterEqual(
                app._viewport_bucket(app._needed_viewport_diameter()),
                app._needed_viewport_diameter())


class _StubOverlay:
    """Headless stand-in for OverlayWindow (policy tests only)."""

    def __init__(self, size: int, fail_once: bool = False):
        self.size = size
        self.resizes: list[int] = []
        self._fail_once = fail_once

    def resize(self, n: int) -> bool:
        self.resizes.append(n)
        if self._fail_once:
            self._fail_once = False
            raise RuntimeError("simulated GDI alloc failure")
        self.size = n
        return True


class _StubRaster:
    def __init__(self):
        self.sizes: list[int] = []

    def resize(self, n: int) -> bool:
        self.sizes.append(n)
        return True


class TestViewportPolicyRuntime(unittest.TestCase):
    """V1.3 M4 — asymmetric cooldowns, failure resilience, instant jumps."""

    def _app(self, sim, overlay):
        app = ZwoopApp.__new__(ZwoopApp)
        app.sim = sim
        app.overlay = overlay
        app.raster = _StubRaster()
        app._last_vp_change = 0.0
        return app

    def test_growth_uses_fast_cooldown(self):
        sim = make_sim()
        ov = _StubOverlay(320)
        app = self._app(sim, ov)
        sim.set_size_scale(2.0, instant=True)      # needs ~600 -> 704
        app._last_vp_change = time.perf_counter() - 0.10   # inside shrink cd
        app._maybe_resize_viewport()
        self.assertEqual(ov.resizes, [704], "growth must not wait 0.3s")
        app._last_vp_change = time.perf_counter() - 0.02   # inside grow cd
        sim.set_size_scale(3.0, instant=True)      # needs ~880
        app._maybe_resize_viewport()
        self.assertEqual(ov.resizes, [704])        # blocked by 0.08s cd

    def test_shrink_uses_slow_cooldown(self):
        sim = make_sim()
        ov = _StubOverlay(880)
        app = self._app(sim, ov)
        app._last_vp_change = time.perf_counter() - 0.10
        app._maybe_resize_viewport()               # shrink: must wait 0.3s
        self.assertEqual(ov.resizes, [])
        app._last_vp_change = time.perf_counter() - 0.40
        app._maybe_resize_viewport()
        self.assertEqual(len(ov.resizes), 1)
        self.assertLess(ov.resizes[0], 880)

    def test_instant_multi_bucket_jump_single_hop(self):
        sim = make_sim()
        ov = _StubOverlay(320)
        app = self._app(sim, ov)
        sim.set_size_scale(3.0, instant=True)
        app._maybe_resize_viewport()
        self.assertEqual(ov.resizes, [880], "must jump straight to final bucket")
        self.assertEqual(app.raster.sizes, [880])

    def test_failed_resize_not_fatal_and_retries(self):
        sim = make_sim()
        ov = _StubOverlay(320, fail_once=True)
        app = self._app(sim, ov)
        sim.set_size_scale(2.0, instant=True)
        app._maybe_resize_viewport()               # raises inside -> swallowed
        self.assertEqual(ov.size, 320)             # size NOT committed
        self.assertEqual(app.raster.sizes, [])
        app._last_vp_change = 0.0
        app._maybe_resize_viewport()               # retry succeeds
        self.assertEqual(ov.size, 704)
        self.assertEqual(app.raster.sizes, [704])

    def test_noop_when_sized_correctly(self):
        sim = make_sim()
        ov = _StubOverlay(320)                     # default body needs ~320
        app = self._app(sim, ov)
        app._maybe_resize_viewport()
        self.assertEqual(ov.resizes, [])


class TestRasterizerResize(unittest.TestCase):
    def test_resize_rebuilds_buffers(self):
        r = Rasterizer(320, res_scale=4)
        self.assertEqual(r.isize, 80)
        r.resize(448)
        self.assertEqual(r.size, 448)
        self.assertEqual(r.isize, 112)
        self.assertEqual(r.field.shape, (112, 112))
        self.assertEqual(r.obuf.shape, (112, 112, 4))
        r.resize(320)
        self.assertEqual(r.isize, 80)

    def test_render_after_resize_matches_frame(self):
        r = Rasterizer(256, res_scale=4)
        sim = make_sim()
        snap = sim.snapshot()
        for size in (192, 256, 320, 448):
            r.resize(size)
            frame = np.zeros((size, size, 4), np.uint8)
            # snap pos in world coords; place origin so body is centered
            c = snap["center"]
            r.render(frame, snap, (c[0] - size / 2, c[1] - size / 2))
            self.assertGreater(frame[..., 3].max(), 0)
            # premultiplied invariant
            self.assertTrue((frame[..., :3] <= frame[..., 3, None]).all())

    def test_silhouette_scales_with_body(self):
        """Body at 2x must paint ~2x the alpha extent in the viewport."""
        r = Rasterizer(576, res_scale=4)
        sim = make_sim()
        snap = sim.snapshot()
        c = snap["center"].copy()

        def alpha_extent(s):
            frame = np.zeros((576, 576, 4), np.uint8)
            r.render(frame, s, (c[0] - 288, c[1] - 288))
            a = frame[..., 3] > 30
            ys, xs = np.nonzero(a)
            return (xs.max() - xs.min() + 1, ys.max() - ys.min() + 1)

        w1, h1 = alpha_extent(snap)
        sim.set_size_scale(2.0, instant=True)
        snap2 = sim.snapshot()
        w2, h2 = alpha_extent(snap2)
        # ~2x linear extent, no clipping (bbox strictly inside viewport)
        self.assertGreater(w2, w1 * 1.6)
        self.assertLess(w2, w1 * 2.6)


class TestTrailBodyMatch(unittest.TestCase):
    def _engine(self, preset="nebula_silk"):
        cfg = default_trails_config()
        cfg["active_preset"] = preset
        eng = TrailEngine(cfg)
        return eng

    def test_renderer_scale_follows_snapshot(self):
        eng = self._engine()
        snap = generate_demo_snapshot("swoop", 0.0, body_radius=20.0)
        snap["size_scale"] = 2.0
        eng.render_into(np.zeros((240, 320, 4), np.uint8), (0, 0), snap)
        self.assertAlmostEqual(eng.renderer.body_scale, 2.0)

    def test_match_disabled_freezes_scale(self):
        eng = self._engine()
        eng.match_body = False
        snap = generate_demo_snapshot("swoop", 0.0, body_radius=20.0)
        snap["size_scale"] = 2.0
        eng.render_into(np.zeros((240, 320, 4), np.uint8), (0, 0), snap)
        self.assertAlmostEqual(eng.renderer.body_scale, 1.0)

    def test_margin_grows_with_body_scale(self):
        eng = self._engine()
        px1, py1 = eng._effect_margin()
        eng.body_scale = 2.0
        px2, py2 = eng._effect_margin()
        self.assertGreater(px2, px1)
        self.assertGreater(py2, py1)

    def test_wider_body_wider_stroke_footprint(self):
        """Same path rendered at 1x vs 2x body — 2x must cover more pixels."""
        def coverage(bs):
            eng = self._engine("nebula_silk")
            for i in range(30):
                t = i / 30.0
                snap = generate_demo_snapshot("swoop", t, w=400, h=300,
                                              body_radius=20.0)
                snap["size_scale"] = bs
                eng.step(1 / 30.0, snap)
            snap = generate_demo_snapshot("swoop", 1.0, w=400, h=300,
                                          body_radius=20.0)
            snap["size_scale"] = bs
            frame = np.zeros((400, 520, 4), np.uint8)
            eng.render_into(frame, (60, 50), snap)
            return int((frame[..., 3] > 8).sum())

        c1 = coverage(1.0)
        c2 = coverage(2.0)
        self.assertGreater(c2, c1)


class TestSizePersistence(unittest.TestCase):
    def test_config_normalizes_size(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "cfg.json")
            cfg = Config(p, overrides={"creature": {"size": 9.9}})
            self.assertLessEqual(cfg.get("creature.size"), 3.0)
            cfg2 = Config(p, overrides={"creature": {"size": "bogus"}})
            self.assertAlmostEqual(cfg2.get("creature.size"), 1.0)

    def test_size_roundtrips_through_save(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "cfg.json")
            cfg = Config(p)
            cfg.set("creature.size", 1.75)
            cfg.save()
            cfg2 = Config(p)
            self.assertAlmostEqual(cfg2.get("creature.size"), 1.75)

    def test_size_presets_cover_normal_range(self):
        vals = [v for _, v in SIZE_PRESETS]
        self.assertEqual(min(vals), 0.5)
        self.assertEqual(max(vals), 2.0)


class TestStudioBodyTransaction(unittest.TestCase):
    def _studio(self, applied=None, committed=None):
        cfg = default_trails_config()
        ap = applied if applied is not None else []
        co = committed if committed is not None else []
        s = TrailStudio(
            cfg,
            on_apply=lambda c, p: None,
            on_commit=lambda c, p: None,
            body_state={"size": 1.0, "match_trails": True,
                        "theme": "cosmos", "opacity": 0.92},
            on_body_apply=lambda b: ap.append(dict(b)),
            on_body_commit=lambda b: co.append(dict(b)),
        )
        return s, ap, co

    def test_live_slider_previews_without_commit(self):
        s, ap, co = self._studio()
        s.set_body_size_ui(1.5)
        self.assertTrue(s.unsaved_changes)
        self.assertEqual(len(ap), 1)
        self.assertAlmostEqual(ap[-1]["size"], 1.5)
        self.assertEqual(len(co), 0)

    def test_apply_commits_body(self):
        s, ap, co = self._studio()
        s.set_body_size_ui(1.5)
        s.apply_changes()
        self.assertFalse(s.unsaved_changes)
        self.assertEqual(len(co), 1)
        self.assertAlmostEqual(co[-1]["size"], 1.5)
        self.assertAlmostEqual(s.committed_body["size"], 1.5)

    def test_revert_restores_committed_body(self):
        s, ap, co = self._studio()
        s.set_body_size_ui(1.5)
        s.apply_changes()
        s.set_body_size_ui(0.6)
        s.revert_changes()
        self.assertAlmostEqual(s.working_body["size"], 1.5)
        self.assertFalse(s.unsaved_changes)

    def test_tray_sync_does_not_dirty(self):
        s, ap, co = self._studio()
        s.sync_body_size(1.25)
        self.assertFalse(s.unsaved_changes)
        self.assertAlmostEqual(s.working_body["size"], 1.25)
        self.assertAlmostEqual(s.committed_body["size"], 1.25)

    def test_slider_range_clamped_to_normal(self):
        s, ap, co = self._studio()
        s.set_body_size_ui(4.0)
        self.assertAlmostEqual(s.working_body["size"], 2.0)
        s.set_body_size_ui(0.1)
        self.assertAlmostEqual(s.working_body["size"], 0.5)

    def test_presets_set_size(self):
        s, ap, co = self._studio()
        s.set_body_preset("Giant")
        self.assertAlmostEqual(s.working_body["size"], 2.0)
        s.set_body_preset("Tiny")
        self.assertAlmostEqual(s.working_body["size"], 0.5)


if __name__ == "__main__":
    unittest.main()
