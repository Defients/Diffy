"""Zwoop V1.1.1 regression tests.

Covers the stabilization milestone:
  - Window/tray lifecycle: WM_DESTROY must not post WM_QUIT; --no-tray must
    not create a tray; destroy() must be idempotent.
  - Trail upsample: non-contiguous (strided) DIB targets must produce output
    identical to the contiguous block-broadcast path.
  - Config transactions: live preview applies must not touch disk;
    Apply/Revert/preset-select/favorites persist exactly once.
  - Bounded diagnostics: brain transition log capped.
  - Geometry-derived trail bounds: drift/offset/spiral/glow extents covered.
"""

from __future__ import annotations

import copy
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from zwoop.trails import (
    BUNDLED_PRESETS,
    PresetStore,
    TrailEngine,
    validate_trails_config,
)
from zwoop.ui.trail_studio import TrailStudio, generate_demo_snapshot


def _demo_snap(t: float, x: float = 400.0, y: float = 300.0) -> dict:
    # Demo path lives inside w x h — match the rendered frame extents.
    return generate_demo_snapshot("swoop", t, w=240, h=180, body_radius=20.0)


def _warm_engine(eng: TrailEngine, steps: int = 36) -> dict:
    snap = _demo_snap(0.0)
    for i in range(steps):
        t = i / 30.0
        snap = _demo_snap(t)
        eng.step(1 / 30.0, snap)
    return snap


class TestLifecycleNoQuit(unittest.TestCase):
    """Section 2 — tray/overlay destruction must not terminate the pump."""

    @unittest.skipUnless(sys.platform == "win32", "Win32-only lifecycle")
    def test_wm_destroy_posts_no_quit_anywhere(self):
        from zwoop.platform_win import defs, overlay, tray

        quit_calls: list[int] = []
        orig = defs.user32.PostQuitMessage
        defs.user32.PostQuitMessage = lambda code: quit_calls.append(code)
        try:
            # Tray: WM_DESTROY during teardown must not post WM_QUIT
            t = tray.TrayIcon(
                "Zwoop",
                on_command=lambda cid: None,
                on_double=lambda: None,
                get_spec=lambda: [],
            )
            t._wnd_proc(None, defs.WM_DESTROY, 0, 0)
            t.destroy()  # never created -> no-op
            t.destroy()  # idempotent

            # Creature overlay: same guarantee
            ow = overlay.OverlayWindow(64)
            ow._wnd_proc(None, defs.WM_DESTROY, 0, 0)
            ow.destroy()
            ow.destroy()

            # Trail overlay
            tw = overlay.TrailOverlayWindow(256, 256)
            tw._wnd_proc(None, defs.WM_DESTROY, 0, 0)
            tw.destroy()
            tw.destroy()
        finally:
            defs.user32.PostQuitMessage = orig
        self.assertEqual(quit_calls, [], "window teardown posted WM_QUIT")

    def test_no_tray_constructor_flag(self):
        """--no-tray must never create the tray (not create-then-destroy)."""
        from zwoop.app import ZwoopApp
        from zwoop.config import Config

        with tempfile.TemporaryDirectory() as tmp:
            app = ZwoopApp(Config(os.path.join(tmp, "cfg.json")),
                           use_tray=False)
            self.assertFalse(app.use_tray)
            self.assertIsNone(app.tray)
            app2 = ZwoopApp(Config(os.path.join(tmp, "c2.json")))
            self.assertTrue(app2.use_tray)


class TestStrideAwareUpsample(unittest.TestCase):
    """Section 3 — strided DIB path must match contiguous output exactly."""

    def test_noncontiguous_matches_contiguous(self):
        h, w = 180, 240
        eng = TrailEngine(seed=7)
        eng.load_preset("nebula_silk", clear_existing=True)
        snap = _warm_engine(eng)

        contig = np.zeros((h, w, 4), dtype=np.uint8)
        drew_a = eng.render_into(contig, (0.0, 0.0), snap, res_scale_override=3)

        dib = np.zeros((h + 40, w + 96, 4), dtype=np.uint8)
        strided = dib[:h, :w]
        self.assertFalse(strided.flags.c_contiguous)
        drew_b = eng.render_into(strided, (0.0, 0.0), snap, res_scale_override=3)

        self.assertTrue(drew_a and drew_b)
        np.testing.assert_array_equal(contig, strided)
        # Only the subframe region was written — neighbours stay zero
        self.assertTrue(np.all(dib[:, w:] == 0))
        self.assertTrue(np.all(dib[h:, :w] == 0))

    def test_premultiplied_alpha_invariant_on_strided(self):
        h, w = 96, 96
        eng = TrailEngine(seed=3)
        eng.load_preset("stardust", clear_existing=True)
        snap = _warm_engine(eng, steps=50)
        dib = np.zeros((h + 10, w + 33, 4), dtype=np.uint8)
        sub = dib[:h, :w]
        eng.render_into(sub, (0.0, 0.0), snap, res_scale_override=2)
        rgb = sub[..., :3].astype(np.int32)
        alpha = sub[..., 3].astype(np.int32)[..., None]
        self.assertTrue(np.all(rgb <= alpha), "RGB exceeded alpha (premul violation)")


class TestConfigTransactions(unittest.TestCase):
    """Section 4 — preview vs commit separation; no per-slider disk writes."""

    def _studio(self, tmp):
        applied: list[tuple[dict, dict]] = []
        committed: list[tuple[dict, dict]] = []
        s = TrailStudio(
            validate_trails_config({}),
            preset_store=PresetStore(user_dir=tmp),
            on_apply=lambda c, p: applied.append((c, p)),
            on_commit=lambda c, p: committed.append((c, p)),
        )
        return s, applied, committed

    def test_slider_storm_never_commits(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, applied, committed = self._studio(tmp)
            for i in range(60):
                s.set_layer_param("width_px", 5.0 + i * 0.5)
            self.assertGreater(len(applied), 0)
            self.assertEqual(committed, [], "live preview triggered a commit")
            s.apply_changes()
            self.assertEqual(len(committed), 1)
            self.assertFalse(s.unsaved_changes)

    def test_revert_restores_committed_desktop(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, applied, committed = self._studio(tmp)
            s.select_preset("nebula_silk")
            committed.clear()
            s.set_layer_param("width_px", 77.0)
            s.revert_changes()
            self.assertEqual(len(committed), 1)
            cfg_c, pre_c = committed[-1]
            self.assertNotEqual(
                float(pre_c["layers"][0].get("width_px", 0)), 77.0)
            self.assertFalse(s.unsaved_changes)

    def test_select_preset_and_favorite_commit_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, applied, committed = self._studio(tmp)
            s.select_preset("stardust")
            self.assertEqual(len(committed), 1)
            s.toggle_favorite("event_horizon")  # not a default favorite
            self.assertEqual(len(committed), 2)
            self.assertIn("event_horizon", s.committed_cfg.get("favorites", []))

    def test_close_discards_unsaved_to_desktop(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, applied, committed = self._studio(tmp)
            s.select_preset("nebula_silk")
            committed_name = s.committed_preset["name"]
            s.set_layer_param("width_px", 88.0)
            self.assertTrue(s.unsaved_changes)
            s._is_open = True  # close_window guards on this flag
            s.close_window(interact=False)  # app-shutdown path: no dialog
            self.assertFalse(s.unsaved_changes)
            # last desktop apply must be the committed (unmodified) preset
            self.assertEqual(applied[-1][1]["name"], committed_name)
            self.assertNotEqual(
                float(applied[-1][1]["layers"][0].get("width_px", 0)), 88.0)

    def test_sync_from_app_preserves_working_edits(self):
        """Tray scalar change while editing keeps in-flight preset edits."""
        with tempfile.TemporaryDirectory() as tmp:
            s, applied, committed = self._studio(tmp)
            s.select_preset("nebula_silk")
            s.set_layer_param("width_px", 66.0)      # uncommitted edit
            ext = copy.deepcopy(s.working_cfg)
            ext["quality"]["preset"] = "eco"          # tray: quality -> eco
            s.sync_from_app(ext)
            self.assertEqual(s.working_cfg["quality"]["preset"], "eco")
            self.assertEqual(s.committed_cfg["quality"]["preset"], "eco")
            # preset edits still in-flight on working state
            self.assertTrue(s.unsaved_changes)
            self.assertEqual(float(s.working_preset["layers"][0]["width_px"]), 66.0)
            self.assertNotEqual(
                float(s.committed_preset["layers"][0]["width_px"]), 66.0)

    def test_sync_from_app_preset_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, applied, committed = self._studio(tmp)
            s.set_layer_param("width_px", 55.0)
            eng = TrailEngine(validate_trails_config({}), s.store, seed=1)
            p = eng.load_preset("laser_thread", clear_existing=True)
            s.sync_from_app(eng.cfg, preset=p)
            self.assertFalse(s.unsaved_changes)
            self.assertEqual(s.committed_preset["id"], "laser_thread")
            self.assertEqual(s.committed_cfg["active_preset"], "laser_thread")

    def test_app_apply_does_not_save_commit_does(self):
        """The app-side contract: preview = engine only, commit = persist."""
        from zwoop.app import ZwoopApp
        from zwoop.config import Config

        with tempfile.TemporaryDirectory() as tmp:
            app = ZwoopApp.__new__(ZwoopApp)
            app.cfg = Config(os.path.join(tmp, "cfg.json"))
            saves: list[int] = []
            orig_save = app.cfg.save
            app.cfg.save = lambda: (saves.append(1), orig_save())[1]
            app.trail_engine = TrailEngine(validate_trails_config({}), seed=5)
            app.trail_overlay = None
            app.raster = None
            tc = validate_trails_config({})
            preset = copy.deepcopy(BUNDLED_PRESETS["nebula_silk"])

            for _ in range(30):  # slider storm
                app._on_studio_apply(tc, preset)
            self.assertEqual(saves, [])
            app._on_studio_commit(tc, preset)
            self.assertEqual(len(saves), 1)


class TestBoundedDiagnostics(unittest.TestCase):
    """Section 5 — diagnostic retention must be bounded."""

    def test_brain_log_bounded(self):
        from zwoop.sim.brain import Brain, Params, State
        from zwoop.sim.region import Rect, Region

        brain = Brain(Region([Rect(0, 0, 2560, 1440)]), Params(),
                      rng=np.random.default_rng(1))
        for i in range(600):
            brain._enter(State.CURIOUS if i % 2 else State.WANDER)
            brain.t = float(i)
        self.assertLessEqual(len(brain.log), 400)
        self.assertGreater(len(brain.log), 0)

    def test_studio_undo_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = TrailStudio(validate_trails_config({}),
                            preset_store=PresetStore(user_dir=tmp))
            for i in range(60):
                s._record_undo()
            self.assertLessEqual(len(s.undo_stack), 40)


class TestGeometryDerivedBounds(unittest.TestCase):
    """Section 6 — bounds must cover configured drift/width/glow extents."""

    def test_drift_margin_covers_lifetime_displacement(self):
        eng = TrailEngine(seed=3)
        p = copy.deepcopy(BUNDLED_PRESETS["laser_thread"])
        lyr = p["layers"][0]
        lyr["motion"]["drift_x"] = 120.0
        lyr["motion"]["drift_y"] = 0.0
        lyr["lifetime_s"] = 8.0
        eng.load_preset(p, clear_existing=True)
        pad_x, pad_y = eng._effect_margin()
        # 120 px/s * effective lifetime (quality-capped) must be inside the pad
        self.assertGreaterEqual(pad_x, 120.0 * eng.max_configured_lifetime() * 0.9)
        # y has no drift — margin is only geometry + floor
        self.assertLess(pad_y, pad_x)

    def test_default_preset_margin_is_modest(self):
        eng = TrailEngine(seed=3)
        eng.load_preset("nebula_silk", clear_existing=True)
        pad_x, pad_y = eng._effect_margin()
        self.assertLess(pad_x, 260.0)
        self.assertLess(pad_y, 260.0)
        self.assertGreater(pad_x, 20.0)

    def test_bounds_quantized_and_clamped(self):
        eng = TrailEngine(seed=3)
        eng.load_preset("nebula_silk", clear_existing=True)
        snap = _warm_engine(eng)
        bbox = eng.compute_active_bounds(snap, max_w=640, max_h=480)
        self.assertIsNotNone(bbox)
        x0, y0, w, h = bbox
        self.assertEqual(x0 % 16, 0)
        self.assertEqual(y0 % 16, 0)
        self.assertLessEqual(w, 640)
        self.assertLessEqual(h, 480)
        self.assertGreaterEqual(w, 64)
        self.assertGreaterEqual(h, 64)

    def test_bounds_none_when_disabled_or_empty(self):
        eng = TrailEngine(seed=3)
        eng.set_enabled(False)
        self.assertIsNone(eng.compute_active_bounds(_demo_snap(0.0)))
        eng.set_enabled(True)
        # fresh engine, no history -> nothing to bound
        self.assertIsNone(eng.compute_active_bounds(_demo_snap(0.0)))


if __name__ == "__main__":
    unittest.main()
