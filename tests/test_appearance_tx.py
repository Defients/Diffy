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

from zwoop.app import ZwoopApp
from zwoop.config import Config
from zwoop.render.rasterizer import Rasterizer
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
            s._last_body_undo_ts = 0.0                  # end coalescing window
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
            s._last_body_undo_ts = 0.0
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


if __name__ == "__main__":
    unittest.main()
