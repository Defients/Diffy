"""Trail Studio navigation, selection, and preview state on an isolated host."""
from __future__ import annotations

import sys
import tempfile
import unittest

from diffy.trails.presets import BUNDLED_PRESETS, PresetStore
from diffy.trails.schema import default_trails_config
from diffy.ui.trail_studio import TrailStudio


class StudioStateTests(unittest.TestCase):
    def test_preset_selection_preserves_pending_appearance_and_motion(self):
        with tempfile.TemporaryDirectory() as directory:
            motions = []
            studio = TrailStudio(default_trails_config(), PresetStore(directory),
                                 on_motion_apply=motions.append)
            studio.set_body_theme("arctic")
            studio.set_motion_style("minimal")
            studio.select_preset("solar_flare")
            self.assertTrue(studio.unsaved_changes)
            studio._restore_committed_to_desktop()
            self.assertEqual(studio.theme_name, studio.committed_body["theme"])
            self.assertEqual(studio.working_motion, studio.committed_motion)
            self.assertEqual(motions[-1], studio.committed_motion)
            self.assertEqual(studio.working_preset["id"], "solar_flare")
            self.assertFalse(studio.unsaved_changes)


@unittest.skipUnless(sys.platform == "win32", "requires native Windows Tk")
class StudioUITests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from diffy.ui.ui_host import UIHost

        self.host = UIHost()
        self.addCleanup(self.host.shutdown)
        try:
            self.root = self.host.acquire_root()
        except tk.TclError as exc:
            self.skipTest(f"No Tk display available ({exc})")
        self.errors = []
        self.root.report_callback_exception = lambda _, exc, tb: self.errors.append(exc)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.studio = TrailStudio(default_trails_config(), PresetStore(directory.name),
                                  host=self.host)
        self.addCleanup(self.studio.close_window, interact=False)
        self.studio.open_window()
        self.studio.win.attributes("-alpha", 0)
        self.root.update()

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def test_preview_controls_and_appearance_undo(self):
        s = self.studio
        self.assertTrue(s._theme_buttons["lagoon"].winfo_viewable())
        s._theme_buttons["lagoon"].invoke()
        self.assertEqual(s.theme_name, "lagoon")
        self.assertIn("Unapplied", s.lbl_status["text"])
        s.btn_undo.invoke()
        self.assertEqual(s.theme_name, "cosmos")
        self.assertFalse(s.unsaved_changes)
        s.btn_pause_prev.invoke()
        self.assertIn("Paused", s.lbl_dock_title["text"])
        s.cb_dock_path.set("Gentle Drift")
        s.cb_dock_path.event_generate("<<ComboboxSelected>>")
        self.assertEqual(s.preview_path, "gentle_drift")
        self.assertTrue(s._preview_dirty)

    def test_gallery_is_lazy_filterable_and_reflows(self):
        s = self.studio
        self.assertFalse(s._thumb_cache)
        s._focus_named_tab("presets")
        self.root.update()
        self.assertEqual(len(s._gallery_labels), len(BUNDLED_PRESETS))
        s._load_visible_thumbnail()
        self.assertEqual(len(s._thumb_cache), 1)
        s.win.minsize(980, 610)
        s.win.geometry("980x610")
        self.root.update()
        self.assertEqual(s._gallery_cols, 1)
        s.var_search.set("no-such-preset-123")
        self.root.update()
        self.assertFalse(s._gallery_labels)
        s._clear_filters()
        self.root.update()
        self.assertEqual(len(s._gallery_labels), len(BUNDLED_PRESETS))

    def test_short_window_keeps_settings_and_expert_pages_reachable(self):
        s = self.studio
        s.win.geometry("980x610")
        s._focus_named_tab("basic")
        self.root.update()
        canvas, = [c for c, _ in s._pages if c.master.master == s.tab_basic]
        self.assertLess(canvas.yview()[1], 1)
        canvas.yview_moveto(1)
        self.assertAlmostEqual(canvas.yview()[1], 1)
        original = s.notebook.tabs()
        s.set_mode(False)
        self.assertNotIn(str(s.tab_advanced), s.notebook.tabs())
        s.set_mode(True)
        self.assertEqual(s.notebook.tabs(), original)
