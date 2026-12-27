"""Privacy, continuity and causal links between the journal, book and Den."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from diffy.config import Config
from diffy.creature.create import plan_creation
from diffy.creature.identity import CreatureIdentity
from diffy.creature.motivation import making_context
from diffy.creature.profile import local_answer
from diffy.den.craft import clean_invention
from diffy.den.objects import ToyWorld
from diffy.den.store import DenStore, normalize_world
from diffy.experience.store import ExperienceBook
from diffy.learning.runtime import LearningRuntime
from tests.test_glasshouse import settle


class Weaving(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cfg = Config(str(Path(folder.name) / "config.json"))
        for key in ("enabled", "dreams", "persist"):
            self.cfg.set("learning." + key, True)
        self.cfg.set("learning.animations", False)
        self.learning = l = LearningRuntime(self.cfg)
        self.addCleanup(l.close)
        for k in ("crimson", "azure"):
            self.assertTrue(l.submit("teach", subject=k, content=f"I draw {k} kites."))
        settle(l, lambda s: len(s["records"]) == 2)

    def weave(self):
        self.assertTrue(self.learning.submit("dream"))
        return settle(self.learning, lambda s: len(s["records"]) == 3)["records"]

    def test_weave_survives_animation_discard_and_snapshot_replacement(self):
        l = self.learning
        rows = self.weave()
        l.submit("dream")
        self.assertIsNone(l.take_event(blocked=True))
        for k in range(6):
            l.submit("teach", content=f"Extra lesson {k}")
        settle(l, lambda s: len(s["records"]) == 9)
        dream, = [r for r in rows if r["category"] == "dream"]
        self.cfg.set("learning.animations", True)
        self.assertEqual(l.take_dreams(), [dream["created"]])
        self.assertFalse(l.take_dreams())
        self.assertNotIn("imagined", l.prompt_block())
        l.close()
        restored = LearningRuntime(self.cfg)
        self.addCleanup(restored.close)
        settle(restored, lambda s: len(s["records"]) == 9)
        self.assertFalse(restored.take_dreams())

    def test_queued_dream_cannot_cross_forget_or_revocation(self):
        self.weave()
        self.learning.separate_book()
        self.assertFalse(self.learning.take_dreams())
        self.cfg.set("learning.dreams", False)
        self.assertFalse(any(r["category"] == "dream" for r in self.learning.snapshot()["records"]))

    def test_pause_immediately_after_forget_cannot_resurrect_a_lesson(self):
        l = self.learning
        rows = self.weave()
        ident = next(r["id"] for r in rows if r["subject"] == "azure")
        self.assertTrue(l.submit("forget", ident=ident))
        self.cfg.set("learning.paused", True)
        l.sync_policy()
        l.close()
        self.cfg.set("learning.paused", False)
        reopened = LearningRuntime(self.cfg)
        self.addCleanup(reopened.close)
        records = settle(reopened, lambda s: bool(s["records"]))["records"]
        self.assertEqual([r["subject"] for r in records], ["crimson"])
        self.assertNotIn("azure", reopened.prompt_block())

    def test_disabled_book_does_not_backfill_an_earlier_weave(self):
        self.cfg.set("experience.enabled", False)
        self.weave()
        self.cfg.set("experience.enabled", True)
        self.assertEqual(self.learning.take_dreams(), [])

    def test_correction_forget_and_rejection_withdraw_derivatives(self):
        l = self.learning
        changed = l.on_recall_changed = Mock()
        rows = self.weave()
        ident = next(r["id"] for r in rows if r["subject"] == "azure")
        l.submit("feedback", ident=ident, action="correct", content="I draw gold kites.")
        self.assertNotIn("azure", repr(l.lessons()))
        self.assertFalse(any(r["category"] == "dream" for r in l.snapshot()["records"]))
        settle(l, lambda s: len(s["records"]) == 2 and "gold" in l.prompt_block())
        self.weave()
        l.submit("feedback", ident=ident, action="reject")
        settle(l, lambda s: len(s["records"]) == 2 and any(
            r["status"] == "rejected" for r in s["records"]))
        self.assertNotIn("gold", l.prompt_block())
        l.submit("forget", ident=ident)
        settle(l, lambda s: len(s["records"]) == 1)
        self.assertEqual(changed.call_count, 3)


class Designs(unittest.TestCase):
    def test_dream_bias_respects_available_pieces_history_and_traded_line(self):
        def plan(n, **kw):
            return plan_creation("que", bench_kinds=["shard"]*n,
                                 influences={"dream_woven": 1}, **kw)
        self.assertEqual(plan(4)["blueprint"], "constellation_vessel")
        self.assertNotEqual(plan(3)["blueprint"], "constellation_vessel")
        self.assertEqual(plan(3)["motif"]["type"], "lattice")
        self.assertNotEqual(plan(4, history={"constellation_vessel"})["blueprint"],
                            "constellation_vessel")
        self.assertEqual(plan(4, treasury_keys=["shape"])["motif"]["type"], "traded")

    def test_recent_inspiration_ignores_old_and_revoked_kinds(self):
        cfg = {"experience.enabled": True, "learning.enabled": True, "learning.dreams": True}
        book = ExperienceBook()
        book.set_permissions({"learning.enabled": True})
        for _ in range(5):
            book.note("dream_woven")
        for _ in range(6):
            book.note("duet")
        recent = {"created": {"t": 900., "inspiration": {"dream_woven": 5, "duet": 2}}}
        older = {"created": {"t": 200., "inspiration": {"dream_woven": 2}}}
        for on in (True, False):
            cfg["learning.dreams"] = on
            counts, changes, stamp = making_context(book, cfg, [recent, older])
            self.assertEqual(changes, {"duet": 4})
            self.assertEqual("dream_woven" in counts, on)
            self.assertEqual(stamp, 900.)
        cfg["learning.dreams"] = True
        later = {"created": {"t": 1100., "inspiration": {"duet": 6}}}
        self.assertEqual(making_context(book, cfg, [recent, later])[1], {})

    def test_corrupt_fields_and_unknown_sources_do_not_survive(self):
        world = normalize_world({"toy": {"last_expedition": float("inf"),
                                         "unseen": ["secret", [], "keep_1", "keep_1", "inv_3"]}})
        self.assertNotIn("last_expedition", world["toy"])
        self.assertEqual(world["toy"]["unseen"], ["keep_1", "inv_3"])
        obj = ToyWorld(560, 420).assemble("weather_machine",
                    created={"influences": {"dream_woven": 1, "lesson": "secret", "pet": []}})
        created = clean_invention(obj.to_dict(), 560, 420)["created"]
        self.assertEqual(created["influences"], {"dream_woven": 1})


@unittest.skipUnless(sys.platform == "win32", "Windows app")
class ReturnJourney(unittest.TestCase):
    def setUp(self):
        from diffy.app import DiffyApp
        from diffy.sim.region import Rect, Region
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = Config(str(self.root / "config.json"))
        self.cfg.set("den.enabled", True)
        self.cfg.set("den.expeditions", True)
        self.app = app = DiffyApp(self.cfg, use_tray=False)
        app.region = Region([Rect(0, 0, 1920, 1080)])
        app.creature = CreatureIdentity(str(self.root / "creature.json"))
        app.creature.adopt("piv")
        app.experience = ExperienceBook(str(self.root / "experience.json"))
        self.load_room()

    def load_room(self):
        from diffy.den.runtime import DenRuntime
        self.rt = self.app.den = DenRuntime(DenStore(str(self.root / "den.json")))
        self.rt.enabled = True
        self.rt.set_species_provider(lambda: "piv")
        self.app._expedition_eval_next = self.app._expedition_last = 0.
        self.app._invite_check = 0.

    def test_erase_detaches_old_objects_without_claiming_new_entry_numbers(self):
        rt = self.rt
        rt.toy = ToyWorld(560, 420)
        rt.toy.assemble("weather_machine", motif={"type": "traded", "key": "old"},
                        created={"species": "piv", "t": time.time()-9000,
                                 "inspiration": {"duet": 8}, "influences": {"duet": 8}})
        rt.toy.press_keepsake({"id": 1, "kind": "duet"}, {}, 1.)
        rt.world["keepsake_released"] = [2]
        rt.unseen = ["keep_1"]
        rt.shutdown(None)
        self.app.den = None  # the book can be erased with the room unloaded
        self.app.forget_experience()
        self.load_room()
        toy = self.rt.stored_toy()
        self.assertFalse(self.rt.unseen)
        self.assertFalse(self.rt.world["keepsake_released"])
        self.assertEqual(toy.keepsakes[0].origin, {"entry_id": 0})
        self.assertIsNone(toy.inventions[0].motif["key"])
        for _ in range(4):
            self.app.experience.note("duet")
        _, new, _ = making_context(self.app.experience, self.cfg, toy.inventions)
        self.assertEqual(new, {"duet": 4})
        self.assertFalse(self.app.den_state()["inventions"][0]["sources"])
        self.assertIsNone(self.app.den_state()["keepsakes"][0]["kind"])

    def test_live_and_reloaded_empty_and_stocked_benches_require_four(self):
        with patch("diffy.app.idle_seconds", return_value=1200):
            for stock in (0, 2, 3):
                for reload in (False, True):
                    with self.subTest(stock=stock, reload=reload):
                        self.load_room()
                        xp = self.app.experience = ExperienceBook()
                        for _ in range(5):
                            xp.note("duet")
                        toy = self.rt.toy = ToyWorld(560, 420)
                        toy.assemble("weather_machine", created={"species": "piv", "t": time.time()-9000,
                                                               "inspiration": {"duet": 5}})
                        if stock:
                            from diffy.den.objects import Piece
                            toy.pieces = [Piece(f"drift_{toy._next_group * 10 + i}", "shard", 140., 210.)
                                          for i in range(stock)]
                        self.rt.last_expedition = 0.
                        self.rt.shutdown(None)
                        if reload:
                            self.load_room()
                        for extra in range(5):
                            if extra:
                                xp.note("duet")
                            self.app._maybe_expedition(10+10*extra, self.rt)
                            self.assertEqual(self.rt.state, "recall" if extra == 4 else "closed")
                        self.assertGreaterEqual(len(self.rt.toy.pieces), 3)
                        self.assertEqual(self.app._creation_plan(self.rt.toy)["created"]["influences"],
                                         {"duet": 4})

    def test_disabling_book_separates_completed_but_undrained_weave(self):
        for key in ("enabled", "dreams"):
            self.cfg.set("learning."+key, True)
        self.app.learning = l = LearningRuntime(self.cfg)
        self.addCleanup(l.close)
        l.submit("teach", content="Blue skies.")
        l.submit("teach", content="Soft clouds.")
        l.submit("dream")
        settle(l, lambda s: len(s["records"]) == 3)
        self.app.set_experience("enabled", False)
        self.app.set_experience("enabled", True)
        self.app._record_dreams()
        self.assertFalse(self.app.experience.count("dream_woven"))

    def test_trip_paces_after_restart_even_without_a_snap(self):
        app = self.app
        app.experience.note("duet")
        with patch("diffy.app.idle_seconds", return_value=1200):
            app._maybe_expedition(10, self.rt)
            self.assertEqual(self.rt.state, "recall")
            self.assertGreaterEqual(len(self.rt.toy.pieces), 3)
            self.load_room()
            self.assertGreater(self.rt.last_expedition, 0.)
            app._maybe_expedition(100, self.rt)
            self.assertEqual(self.rt.state, "closed")
            self.rt.last_expedition -= 5401
            self.assertFalse(app.set_den_expeditions(False))
            self.assertFalse(Config(self.cfg.path).get("den.expeditions"))
            app._maybe_expedition(110, self.rt)
            self.assertEqual(self.rt.state, "closed")
            self.assertTrue(app.set_den_expeditions(True))
            self.assertTrue(Config(self.cfg.path).get("den.expeditions"))
            app._maybe_expedition(120, self.rt)
            self.assertEqual(self.rt.state, "recall")

    def test_once_on_return_after_failed_display_and_held_availability(self):
        app, rt = self.app, self.rt
        rt.toy = ToyWorld(560, 420)
        obj = rt.toy.assemble("weather_machine",
                              created={"species": "piv", "assisted_by": "zi", "t": time.time()})
        app.experience.note("invention")
        rt.set_presence_provider(lambda: True)
        rt._made_away(obj.iid)
        self.assertFalse(rt.unseen)
        rt.set_presence_provider(lambda: False)
        rt._made_away(obj.iid)
        rt.shutdown(None)
        self.load_room()
        app.chat = Mock(is_open=False, _toast=None)
        app.chat.show_aside.side_effect = [False, True]
        app._room = Mock()
        app._room.desk_hold.return_value = ""
        app._room.proactive.return_value = True
        with patch("diffy.app.idle_seconds", return_value=0):
            app._creation_invitation(10, self.rt)
            app._room.proactive.return_value = False
            self.cfg.set("presentation.enabled", True)
            app._creation_invitation(20, self.rt)
            self.cfg.set("presentation.enabled", False)
            app.chat.show_aside.assert_not_called()
            app._creation_invitation(30, self.rt)
            self.assertEqual(self.rt.unseen, [obj.iid])
            app._creation_invitation(40, self.rt)
            self.assertIn("Zi helped", app.chat.show_aside.call_args.args[0])
            self.assertFalse(self.rt.unseen)
            self.load_room()
            self.assertFalse(self.rt.unseen)
            self.assertEqual(app.chat.show_aside.call_count, 2)

    def test_graceful_exit_drains_accepted_dream_without_animation(self):
        app = self.app
        for key in ("enabled", "dreams", "persist"):
            self.cfg.set("learning."+key, True)
        self.cfg.set("learning.animations", False)
        app.learning = l = LearningRuntime(self.cfg)
        l.submit("teach", content="I like lilac.")
        l.submit("teach", content="I like plum.")
        l.submit("dream")
        app.shutdown()
        reread = ExperienceBook(str(self.root/"experience.json"))
        self.assertEqual(reread.count("dream_woven"), 1)
        self.assertEqual(reread.entries[0]["refs"], {"first": True})
        saved = json.dumps(reread.to_dict())
        for forbidden in ("plum", "lilac", "teaching"):
            self.assertNotIn(forbidden, saved)
        app.experience = reread
        answer = local_answer("What did you dream?", app.companion_profile())
        self.assertIn("imagined", answer)
        self.cfg.set("learning.paused", True)
        self.assertNotIn("imagined", local_answer("What did you dream?", app.companion_profile()))

