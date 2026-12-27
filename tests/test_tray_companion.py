"""The Windows tray is a way into the Nest and out of presentation mode."""

import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

if sys.platform == "win32":
    from diffy import app as application
    from diffy.platform_win import tray


@unittest.skipUnless(sys.platform == "win32", "Windows tray")
class TrayTests(unittest.TestCase):
    def test_species_and_states_legible_at_shell_sizes(self):
        for px in (16, 20, 24, 32):
            variants = set()
            for species in (None, "que", "piv", "glim"):
                for state in ((False, False), (True, False), (False, True)):
                    pixels = tray._companion_pixels(px, species, *state)
                    self.assertEqual(pixels.shape, (px, px, 4))
                    self.assertEqual(pixels.dtype, np.uint8)
                    alpha = pixels[..., 3]
                    self.assertEqual(alpha[0, 0], 0)
                    self.assertTrue(np.any((alpha > 0) & (alpha < 255)))
                    self.assertTrue(np.all(pixels[..., :3] <= alpha[..., None]))
                    self.assertTrue(np.any(np.all(pixels == 255, axis=2)))
                    variants.add(pixels.tobytes())
            self.assertEqual(len(variants), 12)

    def test_native_icon_lifecycle_and_explorer_recovery(self):
        # Real HWND, GDI and HICON. Never touch the user's notification area.
        with patch.object(tray.shell32, "Shell_NotifyIconW", return_value=True) as notify:
            for _ in range(2):
                icon = tray.TrayIcon()
                try:
                    icon.create("DiffyTrayLifecycleTest")
                    self.assertTrue(icon.hicon)
                    icon.update("Piv", "piv", False, False)
                    self.assertTrue(icon.hicon)
                    icon.update("Piv", "piv", False, False)
                    icon._wnd_proc(icon.hwnd, icon._taskbar_created, 0, 0)
                finally:
                    icon.destroy()
                    icon.destroy()
                self.assertEqual([call.args[0] for call in notify.call_args_list],
                                 [tray.NIM_ADD, tray.NIM_MODIFY, tray.NIM_ADD,
                                  tray.NIM_DELETE])
                notify.reset_mock()

    def test_single_click_waits_and_double_or_right_click_cancels(self):
        actions = []
        icon = tray.TrayIcon(on_click=lambda xy: actions.append("nest"),
                             on_double=lambda: actions.append("studio"),
                             on_menu=lambda: actions.append("menu"))

        def click(*events):
            for event in events:
                icon._wnd_proc(None, tray.WM_TRAY, 1, event)

        def timeout():
            icon._wnd_proc(None, tray.WM_TIMER, tray._CLICK_TIMER, 0)

        single = (tray.WM_LBUTTONDOWN, tray.WM_LBUTTONUP)
        with patch.object(tray.user32, "SetTimer", return_value=1), \
                patch.object(tray.user32, "KillTimer"):
            click(*single)
            self.assertEqual(actions, [])
            timeout()
            click(*single, tray.WM_LBUTTONDBLCLK, tray.WM_LBUTTONUP)
            timeout()
            click(*single, tray.WM_RBUTTONUP)
            timeout()
            self.assertEqual(actions, ["nest", "studio", "menu"])

    def test_tooltip_and_presentation_escape(self):
        app = application.DiffyApp.__new__(application.DiffyApp)
        app.creature = SimpleNamespace(species="piv", name="private name")
        app.paused = app.hidden = app._nest_broken = False
        app.tray = tray.TrayIcon()
        app.tray.show_menu = Mock()
        app.studio = Mock()
        app.open_nest = Mock()
        app.cfg = {"nest.quick_mode": "focus"}
        app._bump()
        self.assertIn("Piv", app.tray.tooltip)
        self.assertIn("Focus", app.tray.tooltip)
        self.assertNotIn(app.creature.name, app.tray.tooltip)
        app.set_paused(True)
        self.assertIn("Paused", app.tray.tooltip)
        app.cfg["presentation.enabled"] = True
        app._bump()
        self.assertNotIn("Piv", app.tray.tooltip)
        self.assertNotIn("Studio", app.tray.tooltip)
        app.open_trail_studio()
        app._on_menu_request((80, 100))
        app.studio.open_window.assert_not_called()
        app.open_nest.assert_not_called()
        menu = app.tray.show_menu.call_args.args[0]
        self.assertEqual(menu[0][1], application.CMD_PRESENTATION)
        self.assertIn(application.CMD_EXIT, [item[1] for item in menu])
        app.cfg["presentation.enabled"] = False
        app._on_menu_request((80, 100))
        app.open_nest.assert_called_once_with((80, 100))
        app.open_trail_studio()
        app.studio.open_window.assert_called_once_with(None)
