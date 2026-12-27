"""Exercise first-run consent and the actual buttons in the Den meeting."""
from __future__ import annotations

import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(sys.platform == "win32", "requires the Windows UI")
class MeetingTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from diffy.app import DiffyApp
        from diffy.ui.settings_bridge import SettingsBridge
        from diffy.ui.ui_host import UIHost

        self.host = UIHost()
        self.addCleanup(self.host.shutdown)
        try:
            self.root = self.host.acquire_root()
        except tk.TclError as exc:
            self.skipTest(f"no Tk session: {exc}")
        self.errors = []
        self.root.report_callback_exception = lambda _, exc, tb: self.errors.append(exc)
        self.settings = {}
        self.app = SimpleNamespace(
            ui_host=self.host, cfg=Mock(), _bump=Mock(), open_nest=Mock(),
            nest=SimpleNamespace(is_open=True, show_companions=Mock()),
            den=SimpleNamespace(chooser_requested=True, skip_meet=Mock()),
            adopt_species=Mock(return_value=True))
        self.app.cfg.set.side_effect = self.settings.__setitem__
        self.app.apply_onboarding = lambda *args: DiffyApp.apply_onboarding(
            self.app, *args)
        self.app.bridge = SettingsBridge(self.app)

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def welcome(self):
        from diffy.ui.onboarding import Onboarding
        dialog = Onboarding(self.app)
        self.host.register(dialog)
        dialog.open_window()
        self.root.update()
        return dialog

    def meeting(self):
        from diffy.ui.den_chooser import DenChooser
        dialog = DenChooser(self.host, self.app.bridge)
        self.host.register(dialog)
        dialog.show()
        self.root.update()
        return dialog

    def click(self, parent, label):
        from diffy.ui.nest_controls import Action
        def actions(widget):
            for child in widget.winfo_children():
                if isinstance(child, Action) and child.text.startswith(label):
                    yield child
                yield from actions(child)
        button, = actions(parent)
        self.assertTrue(button.winfo_viewable())
        button.event_generate("<Button-1>")
        self.root.update()

    def test_comparing_does_not_adopt_enable_den_or_grant_permissions(self):
        dialog = self.welcome()
        self.click(dialog.win, "Meet the three")
        self.app.open_nest.assert_called_once_with()
        self.app.nest.show_companions.assert_called_once_with()
        self.app.adopt_species.assert_not_called()
        self.assertEqual(self.settings, {"diffy.onboarded": True})
        self.assertFalse(dialog.is_open)

    def test_unavailable_nest_leaves_welcome_usable(self):
        self.app.nest.is_open = False
        dialog = self.welcome()
        self.click(dialog.win, "Meet the three")
        self.app.nest.show_companions.assert_not_called()
        self.assertTrue(dialog._status["text"])
        self.assertFalse(self.settings)
        self.click(dialog.win, "Just wander")
        self.assertEqual(self.settings, {"diffy.onboarded": True})

    def test_back_and_close_discard_unapplied_toggles(self):
        dialog = self.welcome()
        self.click(dialog.win, "Awareness")
        dialog.flags["journal"].event_generate("<Button-1>")
        self.assertTrue(dialog.flags["journal"].get())
        self.click(dialog.win, "‹  Back")
        self.click(dialog.win, "Awareness")
        self.assertFalse(any(sw.get() for sw in dialog.flags.values()))
        dialog.flags["app_activity"].event_generate("<Button-1>")
        dialog._later()
        self.assertEqual(self.settings, {"diffy.onboarded": True})

    def test_approval_grants_only_selected_options(self):
        dialog = self.welcome()
        self.click(dialog.win, "Awareness")
        dialog.flags["idle_state"].event_generate("<Button-1>")
        self.assertFalse(self.settings)
        self.click(dialog.win, "Apply selected")
        self.assertEqual(self.settings, {
            "diffy.onboarded": True,
            "diffy.permissions": {"app_activity": False, "idle_state": True},
            "diffy.journal_enabled": False, "diffy.speech": False,
        })

    def test_conversation_requires_an_explicit_choice(self):
        dialog = self.welcome()
        self.click(dialog.win, "Local conversation")
        self.assertFalse(self.settings)
        self.click(dialog.win, "Enable local")
        self.assertEqual(self.settings, {"diffy.onboarded": True, "mind.enabled": True})

    def test_repeat_click_on_portrait_cannot_confirm(self):
        dialog = self.meeting()
        for key in ("que", "que", "glim"):
            dialog._cards[key][0].event_generate("<Button-1>")
            self.root.update()
        self.app.adopt_species.assert_not_called()
        self.click(dialog.window, "Adopt Glim")
        self.app.adopt_species.assert_called_once_with("glim")
        self.assertFalse(dialog.is_open)

    def test_failed_adoption_is_visible_and_can_be_postponed(self):
        self.app.adopt_species.return_value = False
        dialog = self.meeting()
        dialog._cards["piv"][0].event_generate("<Button-1>")
        self.root.update()
        self.click(dialog.window, "Adopt Piv")
        self.assertIsNone(dialog._armed)
        self.assertIn("Couldn’t", dialog._hint["text"])
        self.click(dialog.window, "Not yet")
        self.app.den.skip_meet.assert_called_once_with()
        self.assertFalse(dialog.is_open)

    def test_closing_den_invalidates_an_armed_choice(self):
        dialog = self.meeting()
        dialog._cards["piv"][0].event_generate("<Button-1>")
        self.app.den.chooser_requested = False
        dialog._confirm.invoke()
        self.app.adopt_species.assert_not_called()
        dialog._ui_tick(1.)
        self.assertFalse(dialog.is_open)

    def test_presentation_bars_both_dialogs_before_construction(self):
        from diffy.app import DiffyApp
        app = SimpleNamespace(_presentation_active=lambda: True)
        DiffyApp._maybe_onboard(app)
        DiffyApp._open_den_chooser(app)
        self.assertFalse(hasattr(app, "onboarding"))
        self.assertFalse(hasattr(app, "den_chooser"))

    def test_narrow_work_area_keeps_actions_visible_at_high_dpi(self):
        from diffy.platform_win import nest_window as nw
        work = (0, 0, 640, 440)
        with patch.object(nw, "monitor_work_area", return_value=(work, work)), \
                patch.object(nw, "dpi_for_point", return_value=192):
            dialog = self.welcome()
            self.assertLessEqual(dialog.win.winfo_width(), work[2])
            self.assertLessEqual(dialog.win.winfo_height(), work[3])
            self.click(dialog.win, "Awareness")
            self.click(dialog.win, "Apply selected")
            chooser = self.meeting()
            self.assertLessEqual(chooser.window.winfo_width(), work[2])
            self.assertLessEqual(chooser.window.winfo_height(), work[3])
            self.click(chooser.window, "Not yet")
