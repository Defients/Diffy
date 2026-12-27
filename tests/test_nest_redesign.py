"""Exercise the redesigned Nest through real controls and isolated settings."""
from __future__ import annotations

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np


class ArtworkTests(unittest.TestCase):
    def test_portraits_are_distinct_deterministic_and_rng_free(self):
        from diffy.ui import portraits, nest_theme as T
        before = np.random.get_state()
        skies = [portraits.scene(k, 150, 120, T.C_BG)
                 for k in (None, "que", "piv", "glim")]
        self.assertEqual(len({sky.tobytes() for sky in skies}), 4)
        small = portraits.scene.__wrapped__("que", 150, 120, T.C_BG)
        np.testing.assert_array_equal(skies[1], small)
        np.testing.assert_array_equal(small[0, 0], T.hex_to_rgb255(T.C_BG))
        np.testing.assert_equal(before, np.random.get_state())


@unittest.skipUnless(sys.platform == "win32", "Windows Tk required")
class NestUITests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from diffy.app import DiffyApp
        from diffy.config import Config
        from diffy.creature.identity import CreatureIdentity
        from diffy.render.rasterizer import Rasterizer
        from diffy.sim.region import Region, Rect
        from diffy.sim.world import Sim
        from diffy.ui.control_nest import ControlNest
        from diffy.ui.settings_bridge import SettingsBridge

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = app = DiffyApp(Config(str(Path(tmp.name)/"config.json")), use_tray=False)
        self.addCleanup(app.ui_host.shutdown)
        app.region = Region([Rect(0, 0, 1280, 720)])
        app.creature = CreatureIdentity()
        app.sim = Sim(app.region, app._build_params(), seed=784)
        app.raster = Rasterizer(256, trail=False)
        app.bridge = SettingsBridge(app)
        self.nest = app.nest = ControlNest(app.bridge, app.ui_host)
        app.ui_host.register(app.nest)
        try:
            self.root = app.ui_host.acquire_root()
        except tk.TclError as e:
            self.skipTest(str(e))
        self.errors = []
        self.root.report_callback_exception = lambda _t, value, _tb: self.errors.append(value)
        self.addCleanup(self.assertEqual, self.errors, [])

    def open(self, dpi=96, work=(0, 0, 1280, 720)):
        from diffy.platform_win import nest_window as nw
        with patch.object(nw, "dpi_for_point", return_value=dpi), \
             patch.object(nw, "monitor_work_area", return_value=(work, work)):
            self.nest.open_window((work[2]-10, work[3]-10))
            self.root.update()
        return self.nest

    def test_playdate_art_released_on_ui_thread(self):
        import weakref

        nest = self.open()
        with patch.object(self.app, "_visit_hold", return_value=""):
            nest.show_den_story("Playdates")
            self.root.update()
            visits = nest._w["playdates"]
            button = visits.buttons["host"]
            image = weakref.ref(button._plate)
            self.assertIsNotNone(image())
            button.invoke()
            self.assertIsNone(image())
            self.app.ui_host.shutdown()
            self.assertFalse(getattr(self.root, "_nest_sliders", {}))

    def test_friend_book_is_reachable_at_150_percent_and_confirmation_cancels(self):
        from diffy.experience.store import ExperienceBook

        app = self.app
        app.creature.adopt("piv")
        app.cfg.set("den.enabled", True)
        app.experience = ExperienceBook()
        self.assertTrue(app.manage_friends("remember", True))
        for i in range(12):
            app._friend_book().meet("glim.crown", True, pair=bytes([i])*32).complete("hop")
        nest = self.open(144, (0, 0, 1152, 720))
        with patch.object(app, "_visit_hold", return_value=""):
            nest.show_den_story("Playdates")
            card = nest._w["playdates"]
            card.buttons["friends"].invoke()
            self.root.update()
            self.assertEqual(len([k for k in card.buttons if k.startswith("see_")]), 12)
            self.assertLess(nest._canvas.yview()[1], 1.)
            last = app.friend_rows()[-1]["name"]
            nest._canvas.yview_moveto(.65)
            card.buttons["see_"+last].invoke()
            self.root.update()
            self.assertLess(abs(card.frame.winfo_rooty()-nest._canvas.winfo_rooty()), nest._u(75))
            self.assertTrue(card.buttons["forget"].winfo_viewable())
            with patch("tkinter.messagebox.askyesno", return_value=False):
                card.buttons["forget"].invoke()
            self.assertEqual(len(app.friend_rows()), 12)
            self.assertNotIn(last, repr(self.app.bridge.snapshot()))

    def test_different_favorites_offer_independent_replays_at_150_percent(self):
        from types import SimpleNamespace
        from diffy.den.pairing import Player
        from diffy.den.playroom import Playroom
        from diffy.experience.store import ExperienceBook

        app = self.app
        app.creature.adopt("piv")
        app.cfg.set("den.enabled", True)
        app.experience = ExperienceBook()
        self.assertTrue(app.manage_friends("remember", True))
        for move in ("loop", "loop", "star", "star", "star"):
            app._friend_book().meet("que", move == "loop").complete(move)
        nest = self.open(144, (0, 0, 1152, 720))
        with patch.object(app, "_visit_hold", return_value=""):
            nest.show_den_story("Playdates")
            card = nest._w["playdates"]
            card.buttons["friends"].invoke()
            card.buttons["see_Que"].invoke()
            self.root.update()
            self.assertTrue(card.buttons["forget"].winfo_viewable())
            room = Playroom((320, 240), (Player("piv", True), Player("que")), local=True)
            app.den = SimpleNamespace(playroom=room, world={})
            try:
                app._meet_friend()
                app._visit_phase = "playing"
                card.sync()
                self.root.update()
                self.assertIn("Pass the star", card.buttons["again"].text)
                self.assertIn("Little orbit", card.buttons["zi_again"].text)
                self.assertIsNone(room.pending)
                card.buttons["zi_again"].invoke()
                self.assertEqual(room.pending, "loop")
                self.assertFalse(app._friend_visit.moves)
            finally:
                app.den = None
                app.end_playdate()

    def test_private_request_controls_and_snooze_at_150_percent(self):
        from diffy.experience.store import ExperienceBook
        from diffy.room import ExpressionRoom
        from tkinter import font

        app = self.app
        app.creature.adopt("piv")
        app.cfg.set("den.enabled", True)
        app.experience = ExperienceBook()
        app._room = ExpressionRoom(app, {"locked": False})
        self.assertTrue(app.manage_friends("remember", True))
        with patch("diffy.den.friends.current_hour", return_value=10000) as hour, \
                patch.object(app, "_visit_hold", return_value=""):
            app._friend_book().meet("glim", False).complete("hop")
            hour.return_value += 48
            nest = self.open(144, (0, 0, 1152, 720))
            prompt = nest._w["request"]
            self.assertTrue(prompt.winfo_viewable())
            self.assertNotIn("Glim", prompt.text)
            prompt.invoke()
            self.root.update()
            card = nest._w["playdates"]
            for key in ("plan", "later", "skip"):
                button = card.buttons[key]
                self.assertTrue(button.winfo_viewable())
                self.assertLess(font.Font(font=button._font).measure(button.text), button.winfo_width())
            card.buttons["later"].invoke()
            self.assertNotIn("plan", card.buttons)
            hour.return_value += 24
            card.sync()
            self.assertFalse(card.response)
            self.assertIn("plan", card.buttons)
            card.buttons["requests"].invoke()
            self.assertNotIn("plan", card.buttons)
            self.assertTrue(app.friend_rows())

    def test_pick_change_and_cancel_local_plan_at_150_percent(self):
        from diffy.experience.store import ExperienceBook
        from diffy.room import ExpressionRoom
        app = self.app
        app.creature.adopt("piv")
        app.cfg.set("den.enabled", True)
        app.experience = ExperienceBook()
        app._room = ExpressionRoom(app, {"locked": False})
        self.assertTrue(app.manage_friends("remember", True))
        app._friend_book().meet("glim", False).complete("hop")
        with (patch.object(app, "_visit_hold", return_value=""),
              patch("diffy.den.plans.now_minute", return_value=30000000) as clock,
              patch("socket.socket") as socket):
            nest = self.open(144, (0, 0, 1152, 720))
            nest.show_den_story("Playdates")
            card = nest._w["playdates"]
            def press(key):
                card.buttons[key].invoke()
                self.root.update()
            press("friends")
            press("see_Glim")
            press("schedule")
            with patch.object(card.when, "clipboard_get", return_value="den2-private"):
                card.when.event_generate("<<Paste>>")
            self.assertEqual(card.when.get(), "")
            press("save_time")
            self.assertFalse(app.playdate_plans())
            press("plus60")
            press("save_time")
            self.assertEqual(app.playdate_plans()[0].plan.minute, clock.return_value+60)
            press("change_Glim")
            press("plus15")
            press("save_time")
            clock.return_value += 15
            card.sync()
            self.root.update()
            self.assertTrue(card.buttons["meet"].winfo_viewable())
            self.assertEqual(app.playdate_plans()[0].status, "Time to play")
            for key, value in (("presentation.enabled", True), ("den.remember_friends", False),
                               ("experience.persist", False), ("den.enabled", False)):
                app.cfg.set(key, value)
                self.assertFalse(app.playdate_plans())
                app.cfg.set(key, not value)
            self.assertNotIn("30000015", repr(app.bridge.snapshot()))
            with patch("tkinter.messagebox.askyesno", return_value=False):
                press("cancel_Glim")
            self.assertTrue(app.playdate_plans())
            with patch("tkinter.messagebox.askyesno", return_value=True):
                press("cancel_Glim")
            self.assertFalse(app.playdate_plans())
            socket.assert_not_called()

    def test_rail_live_home_and_footer(self):
        self.app.cfg.set("nest.reduce_motion", "off")
        nest = self.open()
        nest._tick_preview()
        self.assertIsNotNone(nest._pv_photo)
        geo = nest.win.geometry()
        chat = nest._w["btn_chat"]
        nest._w["qa"]["pause"].invoke()
        nest._sync_if_stale()
        self.assertTrue(self.app.paused)
        self.assertEqual(nest._w["qa"]["pause"].text, "Resume")
        nest._w["modes"]["focus"].invoke()
        self.assertEqual(self.app.cfg.get("nest.quick_mode"), "focus")
        nest._w["btn_pin"].invoke()
        self.assertTrue(self.app.cfg.get("nest.pinned"))
        nest._nav["trust"].invoke()
        nest._jump_to("Streaming")
        self.root.update()
        self.assertGreater(nest._canvas.yview()[0], .25)
        self.assertEqual(nest.win.geometry(), geo)
        self.assertIs(chat, nest._w["btn_chat"])
        self.assertTrue(chat.winfo_viewable())
        with patch.object(self.app.bridge, "open_conversation") as start:
            chat.invoke()
            start.assert_called_once_with()
            self.assertFalse(nest.is_open)

    def test_browse_preview_clear_and_adopted_profile(self):
        app = self.app
        nest = self.open()
        with patch.object(app, "_ensure_den"), patch.object(app, "adopt_species") as adopt:
            nest._w["meet"].invoke()
            self.assertFalse(app.cfg.get("den.enabled"))
            self.assertIsNone(app.cfg.get("den.form"))
            nest._w["enable_preview"].invoke()
            for species in ("piv", "glim", "que"):
                nest._w["forms"][species].invoke()
                self.assertEqual(app.cfg.get("den.form"), species)
            nest._w["forms"]["que"].invoke()
            self.assertIsNone(app.cfg.get("den.form"))
            self.assertFalse(app.creature.adopted)
            with patch.object(app.bridge, "set_den_open", return_value=False):
                nest._w["open_meeting"].invoke()
            self.assertTrue(nest.is_open)
            self.assertIn("couldn’t start", nest._w["preview_note"]["text"])
            adopt.assert_not_called()
        app.creature.adopt("piv")
        app._bump()
        nest._sync_if_stale()
        self.assertNotIn("forms", nest._w)
        self.assertNotIn("open_meeting", nest._w)
        self.assertEqual(nest._w["identity"], "piv")

    def test_side_by_side_calls_cancel_and_never_resume_in_background(self):
        from unittest.mock import Mock
        from diffy.voice import Voice

        app = self.app
        app.cfg.set("nest.reduce_motion", "off")
        out = Mock(alive=True)
        app.voice = Voice(out=out, clock=lambda: 1.)
        nest = self.open()
        nest.show_companions()
        demo = nest._audition
        with patch.object(type(app._room), "_quiet_hours", return_value=False), \
                patch.object(type(app._room), "_locked", return_value=False):
            demo.hear["piv"].invoke()
            self.assertIn("Enable", demo.note["text"])
            out.play.assert_not_called()
            demo.voice.invoke()
            self.assertTrue(app.cfg.get("voice.enabled"))
            demo.all.invoke()
            self.assertEqual(demo.playing, "que")
            self.assertEqual(len(demo.queue), 2)
            app.cfg.set("mind.quiet", True)
            demo.tick(demo.last+.1)
            self.assertFalse(demo.queue or demo.playing)
            self.assertIn("quiet", demo.note["text"])
            out.stop.assert_called_once()
            app.cfg.set("mind.quiet", False)
            demo.sync()
            out.play.assert_called_once()
            demo.buttons["wave"].invoke()
            self.assertEqual(len(demo.queue), 3)
            nest._show("home")
            self.assertFalse(demo.queue)
            self.assertIsNone(nest._audition)
            nest.show_companions()
            demo = nest._audition
            demo.all.invoke()
            nest.close_window()
            self.assertFalse(demo.queue)
            self.assertIsNone(nest._audition)
            self.assertEqual(out.stop.call_count, 2)
            self.assertFalse(app.creature.adopted)

    def test_short_work_area_keeps_navigation_and_exit_reachable(self):
        self.app.cfg.set("nest.reduce_motion", "on")
        nest = self.open(144, (0, 0, 1152, 720))
        nest._tick_preview()
        self.assertIsNone(nest._pv_photo)
        self.assertLessEqual(nest.win.winfo_height(), 720)
        self.assertLessEqual(nest.win.winfo_width(), 1152)
        self.assertTrue(all(b.winfo_ismapped() for b in nest._nav.values()))
        self.assertLess(nest._canvas.yview()[1], 1)
        exit_button = nest._w["btn_exit"]
        with patch.object(self.app.bridge, "request_exit") as quit_app:
            exit_button.invoke()
            quit_app.assert_not_called()
            nest._nav["body"].invoke()
            self.root.update()
            self.assertTrue(exit_button.winfo_viewable())
            exit_button.invoke()
            quit_app.assert_not_called()
            exit_button.invoke()
            quit_app.assert_called_once_with()

    def test_disabled_room_and_slider_input(self):
        nest = self.open()
        nest._nav["den"].invoke()
        switch = nest._w["tog_den_open"]
        with patch.object(self.app.bridge, "set_den_open") as show:
            switch.event_generate("<Button-1>")
            show.assert_not_called()
        with patch.object(self.app.bridge, "preview_size") as preview, \
             patch.object(self.app.bridge, "commit_size") as commit:
            nest._nav["body"].invoke()
            scale = nest._w["size_scale"]
            scale.focus_force()
            self.root.update()
            scale.event_generate("<KeyPress-Right>")
            self.root.update()
            preview.assert_called_once()
            commit.assert_not_called()
            self.assertAlmostEqual(scale.get(), 1.015)
            scale.event_generate("<KeyRelease-Right>")
            self.root.update()
            commit.assert_called_once_with(scale.get())
            preview.reset_mock()
            commit.reset_mock()
            x, y = scale.coords()
            scale.event_generate("<ButtonPress-1>", x=x, y=y)
            scale.event_generate("<B1-Motion>", x=x+55, y=y)
            self.root.update()
            self.assertGreater(scale.get(), 1.1)
            self.assertEqual(nest._w["size_pct"]["text"], f"{scale.get():.0%}")
            preview.assert_called_with(scale.get())
            commit.assert_not_called()
            scale.event_generate("<ButtonRelease-1>", x=x+55, y=y)
            self.root.update()
            commit.assert_called_once_with(scale.get())

