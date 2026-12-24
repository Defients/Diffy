"""V1.3 P0 — appearance transaction correctness & unified undo/redo.

Covers two confirmed V1.2 defects:
  1. Theme revert compared preview theme against *saved config* instead of
     the rasterizer's live theme — after previewing theme B, reverting to
     committed theme A left the renderer stuck on B.
  2. Undo/Redo snapshots excluded appearance (body) state, so size/theme/
     opacity edits were invisible to undo and undos could desync the
     desktop creature from the editor.
"""

from __future__ import annotations

import os
import tempfile
import time
import unittest
import unittest.mock
from types import SimpleNamespace

from zwoop.app import ZwoopApp
from zwoop.config import Config
from zwoop.render.rasterizer import Rasterizer
from zwoop.render.theme import normalize_hex_palette, random_palette
from zwoop.sim.brain import Params
from zwoop.sim.region import Rect, Region
from zwoop.sim.world import Sim
from zwoop.trails import PresetStore, TrailEngine, validate_trails_config
from zwoop.trails.schema import default_trails_config
from zwoop.ui.trail_studio import TrailStudio


def _bare_app(tmp: str, theme: str = "cosmos") -> ZwoopApp:
    app = ZwoopApp.__new__(ZwoopApp)
    app.cfg = Config(os.path.join(tmp, "cfg.json"))
    app.cfg.data["render"]["theme"] = theme
    app.raster = Rasterizer(64, theme=theme)
    app.trail_engine = TrailEngine(validate_trails_config({}), seed=1)
    app.sim = Sim(Region([Rect(0, 0, 1600, 1000)]), Params(), seed=2)
    return app


class TestLiveThemeTracking(unittest.TestCase):
    def test_rasterizer_records_resolved_theme(self):
        r = Rasterizer(64, theme="lagoon")
        self.assertEqual(r.theme_name, "lagoon")
        r.set_theme("ember")
        self.assertEqual(r.theme_name, "ember")
        r.set_theme("not_a_theme")          # unknown falls back, recorded
        self.assertEqual(r.theme_name, "cosmos")

    def test_theme_preview_then_revert_restores_live_theme(self):
        """Regression: revert to committed theme must re-apply even though
        the saved config never changed during preview."""
        with tempfile.TemporaryDirectory() as tmp:
            app = _bare_app(tmp, theme="cosmos")
            body = {"size": 1.0, "opacity": 0.9, "match_trails": True}

            # Preview ember (no commit — cfg still says cosmos)
            app._on_body_apply({**body, "theme": "ember"})
            self.assertEqual(app.raster.theme_name, "ember")

            # Revert to the committed theme — must actually switch back
            app._on_body_apply({**body, "theme": "cosmos"})
            self.assertEqual(app.raster.theme_name, "cosmos")

            # Chain of previews followed by revert
            for th in ("orchid", "lagoon", "ember"):
                app._on_body_apply({**body, "theme": th})
            app._on_body_apply({**body, "theme": "cosmos"})
            self.assertEqual(app.raster.theme_name, "cosmos")

    def test_body_apply_defaults_to_live_theme_not_config(self):
        """A body dict without a theme key must not reset the renderer."""
        with tempfile.TemporaryDirectory() as tmp:
            app = _bare_app(tmp, theme="cosmos")
            app._on_body_apply({"theme": "lagoon"})
            app._on_body_apply({"size": 1.2, "opacity": 0.9})
            self.assertEqual(app.raster.theme_name, "lagoon")


class TestCustomPalette(unittest.TestCase):
    """Custom color identity: runtime THEMES['custom'] slot, random
    palettes, and the Studio palette transaction."""

    def _studio(self, tmp: str):
        applied_body: list[dict] = []
        s = TrailStudio(
            default_trails_config(),
            preset_store=PresetStore(user_dir=tmp),
            on_apply=lambda c, p: None,
            body_state={"size": 1.0, "match_trails": True,
                        "theme": "cosmos", "opacity": 0.92,
                        "palette": normalize_hex_palette(None)},
            on_body_apply=lambda b: applied_body.append(dict(b)),
        )
        return s, applied_body

    def test_random_palette_is_structured_and_deterministic(self):
        import random
        from zwoop.render.theme import THEME_KEYS, hex_to_rgb01, THEMES
        p1 = random_palette(random.Random(7))
        p2 = random_palette(random.Random(7))
        self.assertEqual(p1, p2)                       # seeded -> repeatable
        self.assertEqual(set(p1), set(THEME_KEYS))     # all five roles
        for hx in p1.values():
            r, g, b = hex_to_rgb01(hx)
            self.assertTrue(0.0 <= r <= 1.0)
        # deep is always the darkest role, core/rim the lightest —
        # structure mirrors the bundled themes.
        lum = {k: sum(hex_to_rgb01(v)) for k, v in p1.items()}
        self.assertLess(lum["deep"], lum["mid"])
        self.assertGreater(lum["core"], lum["mid"])
        self.assertGreater(lum["rim"], lum["mid"])

    def test_randomize_switches_to_custom_and_undoes(self):
        import random as _r
        from zwoop.render.theme import THEMES
        with tempfile.TemporaryDirectory() as tmp:
            s, ap = self._studio(tmp)
            with unittest.mock.patch(
                    "zwoop.ui.trail_studio.random_palette",
                    wraps=lambda: random_palette(_r.Random(3))):
                s.randomize_body_colors()
            self.assertEqual(s.working_body["theme"], "custom")
            self.assertEqual(s.preview_creature.theme_name, "custom")
            self.assertEqual(ap[-1]["theme"], "custom")
            self.assertTrue(s.unsaved_changes)
            s.undo()
            self.assertEqual(s.working_body["theme"], "cosmos")
            self.assertEqual(ap[-1]["theme"], "cosmos")

    def test_app_apply_and_commit_custom_palette(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = _bare_app(tmp, theme="cosmos")
            pal = {"deep": "#102030", "mid": "#204060",
                   "core": "#80C0FF", "rim": "#C0E0FF", "spark": "#FFE080"}
            app._on_body_apply({"theme": "custom", "palette": pal})
            self.assertEqual(app.raster.theme_name, "custom")
            self.assertAlmostEqual(app.raster.c_deep[0], 0x10 / 255, places=4)
            app._on_body_commit({"theme": "custom", "palette": pal,
                                 "size": 1.0, "opacity": 0.9,
                                 "match_trails": True})
            self.assertEqual(app.cfg.get("render.theme"), "custom")
            self.assertEqual(app.cfg.get("render.custom_theme"), pal)


class TestColorLock(unittest.TestCase):
    """render.lock_colors — Body & Appearance colors override every
    other recoloring, including the mood-glow palette override."""

    def test_lock_persists_and_gates_mood_glow(self):
        from zwoop.render.mood_glow import MoodGlow
        from zwoop.render.theme import THEMES
        with tempfile.TemporaryDirectory() as tmp:
            app = _bare_app(tmp, theme="cosmos")
            app.mood_glow = MoodGlow()
            app.mind = None
            cosmos_mid = tuple(THEMES["cosmos"]["mid"])
            app.cfg.set("render.mood_coloring", True)
            for i in range(60):                       # glow converges
                app._tick_mood_glow(i * 0.016, 0.016)
            self.assertNotEqual(tuple(app.raster.c_mid), cosmos_mid)
            self.assertTrue(app.set_color_lock(True))
            # the lock restores the theme immediately…
            self.assertEqual(tuple(app.raster.c_mid), cosmos_mid)
            app._tick_mood_glow(1.0, 0.016)            # …and keeps it locked
            self.assertEqual(tuple(app.raster.c_mid), cosmos_mid)
            cfg2 = Config(os.path.join(tmp, "cfg.json"))
            self.assertTrue(cfg2.get("render.lock_colors"))
            # unlocking lets the still-enabled glow take the palette back
            self.assertFalse(app.set_color_lock(False))
            app._tick_mood_glow(1.1, 0.016)
            self.assertNotEqual(tuple(app.raster.c_mid), cosmos_mid)


class TestUnifiedUndoRedo(unittest.TestCase):
    def _studio(self, tmp: str):
        applied_body: list[dict] = []
        s = TrailStudio(
            default_trails_config(),
            preset_store=PresetStore(user_dir=tmp),
            on_apply=lambda c, p: None,
            body_state={"size": 1.0, "match_trails": True,
                        "theme": "cosmos", "opacity": 0.92},
            on_body_apply=lambda b: applied_body.append(dict(b)),
        )
        return s, applied_body

    def test_undo_snapshots_include_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, ap = self._studio(tmp)
            s.set_body_size_ui(1.5)                    # gesture -> undo entry
            time.sleep(0.02)
            s._gesture_key = None                       # end coalescing window
            s.set_body_theme("ember")
            self.assertAlmostEqual(s.working_body["size"], 1.5)
            self.assertEqual(s.working_body["theme"], "ember")
            self.assertTrue(s.undo_stack)

            s.undo()                                    # undo theme change
            self.assertEqual(s.working_body["theme"], "cosmos")
            self.assertAlmostEqual(s.working_body["size"], 1.5)
            s.undo()                                    # undo size change
            self.assertAlmostEqual(s.working_body["size"], 1.0)
            # body apply pushed to the desktop on each undo
            self.assertGreaterEqual(len(ap), 2)
            self.assertEqual(ap[-1]["theme"], "cosmos")

    def test_redo_restores_body_and_pushes_desktop(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, ap = self._studio(tmp)
            s.set_body_size_ui(1.8)
            s.undo()
            self.assertAlmostEqual(s.working_body["size"], 1.0)
            s.redo()
            self.assertAlmostEqual(s.working_body["size"], 1.8)
            self.assertAlmostEqual(ap[-1]["size"], 1.8)

    def test_body_gesture_coalesced_into_single_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, _ap = self._studio(tmp)
            for v in (1.1, 1.2, 1.3, 1.4, 1.5):         # simulated drag ticks
                s.set_body_size_ui(v)
            n_entries = len(s.undo_stack)
            self.assertEqual(n_entries, 1, "slider drag should coalesce")
            s.undo()
            self.assertAlmostEqual(s.working_body["size"], 1.0)

    def test_trail_and_body_edits_share_one_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, ap = self._studio(tmp)
            s.select_preset("nebula_silk")
            s.set_body_size_ui(1.4)                      # body edit
            time.sleep(0.02)
            s._gesture_key = None
            s.add_gradient_stop(0.5, "#FFFFFF", 1.0)     # trail edit
            s.undo()                                     # undo trail edit
            s.undo()                                     # undo body edit
            self.assertAlmostEqual(s.working_body["size"], 1.0)
            self.assertEqual(len(s.active_layer["gradient_stops"]), 3)
            self.assertTrue(any(b.get("theme") == "cosmos" for b in ap))

    def test_solo_toggle_is_undoable(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, _ap = self._studio(tmp)
            s.select_preset("nebula_silk")
            n_undo = len(s.undo_stack)
            s.toggle_solo_layer(0)
            self.assertEqual(len(s.undo_stack), n_undo + 1)
            s.undo()
            self.assertFalse(s.working_preset["layers"][0].get("solo", False))

    def test_undo_recomputes_unsaved_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            s, _ap = self._studio(tmp)
            s.set_body_size_ui(1.5)
            self.assertTrue(s.unsaved_changes)
            s.apply_changes()
            s.set_body_size_ui(1.2)
            self.assertTrue(s.unsaved_changes)
            s.undo()                                     # back to committed
            self.assertFalse(s.unsaved_changes)


class _FakeVar:
    """Headless stand-in for a tk variable."""
    def __init__(self, v):
        self._v = v
    def get(self):
        return self._v
    def set(self, v):
        self._v = v


class _FakeLabel:
    def configure(self, **_kw):
        pass


class TestUiMutationUndo(unittest.TestCase):
    """Regression: UI handler mutation paths must record undo — the same
    class of gap M2 fixed for body state. Headless handlers get fake tk
    vars; coalescing keeps one drag = one undo step."""

    def _studio(self, tmp: str):
        applied_body: list[dict] = []
        s = TrailStudio(
            default_trails_config(),
            preset_store=PresetStore(user_dir=tmp),
            on_apply=lambda c, p: None,
            body_state={"size": 1.0, "match_trails": True,
                        "theme": "cosmos", "opacity": 0.92},
            on_body_apply=lambda b: applied_body.append(dict(b)),
        )
        return s

    def test_basic_discrete_handlers_record_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self._studio(tmp)
            s.var_enabled = _FakeVar(False)
            s.var_basic_quality = _FakeVar("high")
            s.var_react_toggle = _FakeVar(False)
            s.var_red_motion = _FakeVar(True)
            s.var_red_flash = _FakeVar(False)
            n0 = len(s.undo_stack)
            s._on_toggle_enabled()
            s._on_basic_quality_changed()
            s._on_basic_toggles_changed()
            self.assertEqual(len(s.undo_stack), n0 + 3)
            for _ in range(3):
                s.undo()
            self.assertTrue(s.working_cfg["enabled"])
            self.assertEqual(s.working_cfg["quality"]["preset"], "balanced")
            self.assertTrue(
                s.working_preset.get("behavior", {}).get("enabled", True))
            self.assertFalse(s.working_cfg["quality"]["reduced_motion"])

    def test_basic_slider_drag_coalesces_to_one_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self._studio(tmp)
            s._basic_vars = {"global_intensity": _FakeVar(1.4)}
            for _ in range(8):                           # simulated drag ticks
                s._on_basic_slider("global_intensity", _FakeLabel())
            self.assertAlmostEqual(s.working_cfg["global_intensity"], 1.4)
            self.assertEqual(len(s.undo_stack), 1, "slider drag should coalesce")
            s.undo()
            self.assertNotAlmostEqual(s.working_cfg["global_intensity"], 1.4)

    def test_advanced_scale_drag_coalesces_not_floods(self):
        """Regression: one Scale sweep pushed an undo entry per tick —
        a 60-tick drag would evict the whole 40-entry undo stack."""
        with tempfile.TemporaryDirectory() as tmp:
            s = self._studio(tmp)
            s._param_vars = {"lifetime_s": _FakeVar(2.2)}
            s._param_val_labels = {}
            for _ in range(60):
                s._on_adv_param_changed("lifetime_s")
            self.assertAlmostEqual(s.active_layer["lifetime_s"], 2.2)
            self.assertEqual(len(s.undo_stack), 1)
            s.undo()
            self.assertNotAlmostEqual(s.active_layer["lifetime_s"], 2.2)

    def test_layer_toggle_and_stop_slider_are_undoable(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self._studio(tmp)
            s.select_preset("nebula_silk")
            n0 = len(s.undo_stack)
            # clicking the already-selected layer toggles its enabled flag
            s._on_select_layer(s.selected_layer_idx)
            self.assertFalse(
                s.working_preset["layers"][0]["enabled"])
            # gradient-stop position/opacity sliders
            s.selected_stop_idx = 0
            s.var_stop_pos = _FakeVar(0.75)
            s.var_stop_op = _FakeVar(0.5)
            s._on_stop_slider_changed()
            stops = s.active_layer["gradient_stops"]
            self.assertAlmostEqual(stops[0]["position"], 0.75)
            self.assertAlmostEqual(stops[0]["opacity"], 0.5)
            self.assertEqual(len(s.undo_stack), n0 + 2)
            s.undo(); s.undo()
            self.assertTrue(s.working_preset["layers"][0]["enabled"])
            self.assertNotAlmostEqual(
                s.active_layer["gradient_stops"][0]["position"], 0.75)

    def test_grad_canvas_drag_coalesces(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self._studio(tmp)
            s.select_preset("nebula_silk")
            s.selected_stop_idx = 0
            s.grad_canvas = SimpleNamespace(winfo_width=lambda: 300)
            s.var_stop_pos = _FakeVar(0.0)
            s._draw_gradient_bar = lambda: None           # canvas-free
            n0 = len(s.undo_stack)
            old_pos = s.active_layer["gradient_stops"][0]["position"]
            for _ in range(5):                           # drag ticks
                s._on_grad_canvas_drag(SimpleNamespace(x=154))
            new_pos = s.active_layer["gradient_stops"][0]["position"]
            self.assertAlmostEqual(new_pos, 150 / 292, places=6)
            self.assertEqual(len(s.undo_stack), n0 + 1)
            s.undo()
            self.assertAlmostEqual(
                s.active_layer["gradient_stops"][0]["position"], old_pos)


if __name__ == "__main__":
    unittest.main()
