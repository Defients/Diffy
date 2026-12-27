"""Growth, taught motion, independent practice and the physical pickaxe."""
from pathlib import Path
import math
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock

from diffy.config import Config
from diffy.creature.identity import CreatureIdentity
from diffy.den.lessons import GESTURES, STYLES, Lesson, clean_development
from diffy.den.runtime import DenRuntime
from diffy.den.store import DenStore, normalize_world
from diffy.evolution.eligibility import evaluate, growth_hint
from diffy.experience.store import ExperienceBook
from diffy.sim.region import Region, Rect
from diffy.sim.world import Sim
from tests.test_apprenticeship import _open_runtime, Params


class Growth(unittest.TestCase):
    def test_first_gesture_matters_but_cannot_replace_a_shared_life(self):
        counts = {"discovery": 10, "duet": 8, "pet": 13}
        before = evaluate("piv", counts, 1)
        self.assertFalse(before["ripe"])
        self.assertIn("Zi", growth_hint(before))
        counts["taught_zi"] = 1
        self.assertFalse(evaluate("piv", counts, 0)["ripe"])
        self.assertTrue(evaluate("piv", counts, 1)["ripe"])
        for species in ("piv", "glim", "que"):
            self.assertFalse(evaluate(species, {"taught_zi": 1000}, 1)["ripe"])

    def test_development_is_an_allowlist_even_in_a_closed_room(self):
        dev = {"observations": {"gesture": 2.4, "other": 3}, "skills": {"carry": math.inf},
               "harvests": float("nan"), "assists": -8, "imitations": "spam",
               "lessons": {"loop": {"copies": 1, "style": "piv", "text": "secret"},
                           "hop": {"copies": 1, "style": ["que"]},
                           "bow": {"copies": 0, "style": "glim"},
                           "other": {"copies": 1, "style": "glim"}}}
        saved = normalize_world({"apprentice": {"key": "zi", "development": dev}})
        row = saved["apprentice"]["development"]
        self.assertEqual(row, clean_development(row))
        self.assertNotIn("secret", str(row))
        self.assertEqual(row["observations"], {"gesture": 2.4})
        self.assertEqual(set(row["lessons"]), {"loop"})
        self.assertEqual(row["harvests"] + row["assists"] + row["skills"]["carry"], 0)
        self.assertEqual(clean_development(None)["lessons"], {})

    def test_styles_fit_small_rooms_and_motionless_bodies_never_pass(self):
        room = Rect(1100, 200, 1420, 440)
        for style in STYLES:
            for key in GESTURES:
                lesson = Lesson(key, style, room)
                for pupil in (True, False):
                    path = [lesson.point(i/60, pupil) for i in range(61)]
                    self.assertTrue(all(room.left < x < room.right and room.top < y < room.bottom
                                        for x, y in path))
                    self.assertTrue(lesson._enough(path, pupil))
                    self.assertFalse(lesson._enough([path[0]] * 61, pupil))
        self.assertNotEqual(Lesson("loop", "piv", room).duration,
                            Lesson("loop", "piv.lumen", room).duration)

    @unittest.skipUnless(sys.platform == "win32", "Windows app")
    def test_teaching_is_unique_and_permission_gated_after_restart(self):
        from diffy.app import DiffyApp
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "experience.json")
            app = DiffyApp(Config(str(Path(tmp) / "config.json")), use_tray=False)
            app.experience = ExperienceBook(path)
            app._remember_lesson("taught_zi:loop:piv")
            app.experience = ExperienceBook(path)
            app._remember_lesson("taught_zi:loop:piv.lumen")
            app.experience.enabled = False
            app._remember_lesson("taught_zi:hop:piv")
            restored = ExperienceBook(path)
            self.assertEqual(restored.count("taught_zi"), 1)
            self.assertEqual(restored.milestones()[0]["refs"]["form"], "piv")

    @unittest.skipUnless(sys.platform == "win32", "Windows app")
    def test_owner_leaving_before_reform_keeps_approval_for_later(self):
        from diffy.app import DiffyApp
        with tempfile.TemporaryDirectory() as tmp:
            app = DiffyApp(Config(str(Path(tmp) / "config.json")), use_tray=False)
            app.creature = CreatureIdentity(str(Path(tmp) / "creature.json"))
            app.creature.adopt("piv")
            app.creature.commit(lambda cr: cr.set_pending("piv.lumen"))
            app.den = Mock(ceremony=object())
            app._owner_present = lambda: False
            self.assertFalse(app._evolution_reform("piv.lumen"))
            evo = CreatureIdentity(app.creature.path).evolution
            self.assertEqual(evo["pending"], "piv.lumen")
            self.assertFalse(evo["attained"])


class Workshop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "den.json"
        self.rt, _ = _open_runtime(tmp.name)
        self.prepare()

    def prepare(self):
        rt = self.rt
        self.sim = Sim(Region(), Params(), center=(rt.rect.left + 280, rt.rect.top + 190), seed=11)
        rt.set_creation_provider(lambda _: None)
        rt.state = "home"
        rt._adopt_region(self.sim)
        rt._play_next = 1e9
        rt.teacher_provider = lambda _: ("que", 0)

    def reopen(self):
        self.rt = DenRuntime(DenStore(self.path))
        self.rt.set_species_provider(lambda: "que")
        self.rt.enabled = True
        self.rt.open(None, Region(), [])
        self.prepare()

    def advance(self, until, seconds=23):
        for _ in range(60 * seconds):
            self.sim.step(1/120)
            self.sim.step(1/120)
            self.rt.tick(self.sim.t, 1/60, self.sim)
            if until():
                return
        self.fail((self.rt.state, self.rt.lesson_result, self.rt.events[-12:]))

    def test_arrival_survives_short_sessions_and_first_invention(self):
        rt = self.rt
        inv = rt.toy.inventions.pop()
        rt._arrive_at = -1
        rt._tick_apprentice(10., .1, self.sim)
        self.assertLess(rt._arrive_at, 0)
        rt.toy.inventions.append(inv)
        rt._tick_apprentice(11., .1, self.sim)
        self.assertGreater(rt._arrive_at, 100.)
        self.assertTrue(rt.invite_apprentice())
        rt._tick_apprentice(12., 1., self.sim)
        rt.close(self.sim)
        self.reopen()
        self.assertAlmostEqual(self.rt._arrive_at, .5)
        self.advance(lambda: self.rt.apprentice is not None, seconds=1)
        self.assertFalse(self.rt.invite_apprentice())
        self.assertEqual(self.rt.events.count("apprentice_arrived"), 1)
        self.assertNotIn("arrival_remaining", self.rt.store.load())

    def test_cancel_during_demonstration_earns_nothing(self):
        rt = self.rt
        rt._spawn_apprentice("zi")
        self.assertFalse(rt.request_lesson("bow", True))
        self.assertFalse(rt.request_lesson("invented"))
        self.assertTrue(rt.request_lesson("bow"))
        self.advance(lambda: rt.lesson and len(rt.lesson.teacher_path) > 8)
        self.assertFalse(rt.request_lesson("hop"))
        self.assertFalse(rt.replay_meet())
        move = rt.lesson.move
        rt.close(self.sim)
        self.assertIsNot(self.sim.brain.maneuver, move)
        self.reopen()
        self.assertFalse(self.rt.apprentice.development["lessons"])
        self.assertFalse(self.rt.lesson)
        self.assertFalse(self.rt.lesson_request)

    def test_real_automatic_lesson_then_practice_from_disk(self):
        rt = self.rt
        rt._spawn_apprentice("zi")
        rt._lesson_wait = 0
        self.advance(lambda: rt.lesson_result)
        self.assertEqual(rt.lesson_result, ("hop", "learned"))
        self.assertIn("taught_zi:hop:que", rt.events)
        self.assertEqual(rt.store.load()["apprentice"]["development"]["lessons"]["hop"]["copies"], 1)
        rt.close(self.sim)
        self.reopen()
        rt = self.rt
        rt._lesson_wait = 0
        rt.teacher_provider = lambda _: ("que.edge", 1)
        self.advance(lambda: rt.lesson_result)
        self.assertEqual(rt.lesson_result, ("hop", "practice"))
        self.assertFalse(any(e.startswith("taught_zi:") for e in rt.events))
        self.assertEqual(rt.apprentice.development["lessons"]["hop"],
                         {"copies": 1, "practice": 1, "style": "que"})

    def test_no_tool_no_strike_then_real_pickup_swing_and_delivery(self):
        rt = self.rt
        rt._spawn_apprentice("zi")
        rt.teacher_provider = None
        ap = rt.apprentice
        ap.development["observations"]["making"] = 24.
        ap.sync_stage()
        vein = rt.toy.outcrops[0]
        tool = rt.toy.tools.pop()
        integrity = vein.integrity
        rt._strike_outcrop(ap, {})
        self.assertEqual(vein.integrity, integrity)
        rt.toy.tools.append(tool)
        rt._strike_outcrop(ap, {})
        self.assertEqual(vein.integrity, integrity)
        self.advance(lambda: tool.carried == "zi")
        initial = tool.rot
        self.advance(lambda: "apprentice_chips" in rt.events)
        self.assertNotEqual(tool.rot, initial)
        self.assertEqual(tool.carried, "zi")
        self.advance(lambda: "outcrop_yielded" in rt.events)
        self.assertIsNone(tool.carried)
        self.assertEqual(ap.development["harvests"], 1)
        self.advance(lambda: "apprentice_carried_one" in rt.events)
        rt.close(self.sim)
        self.reopen()
        self.assertEqual(self.rt.apprentice.development["harvests"], 1)
        self.assertEqual(len(self.rt.toy.tools), 1)
        self.assertIsNone(self.rt.toy.tools[0].carried)

