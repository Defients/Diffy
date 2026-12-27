"""Public craft, protected shelf, attribution, deletion and permission boundaries."""
from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

from diffy.den.charms import Design, MOTIFS, jewel
from diffy.den.friends import Friend, FriendBook, Keepsake, SLOTS, remember_charms
from diffy.den.pairing import Cue, FORMS, MOVES, Player, CONTACTS
from diffy.den.playroom import Playroom


def design(motif="wave", trio=True):
    return Design(motif, "piv", "que", trio)


class CraftTests(unittest.TestCase):
    def test_every_shape_and_cast_has_its_own_art(self):
        rendered = set()
        for motif in MOTIFS:
            for trio in (False, True):
                image = jewel(design(motif, trio), 96)
                self.assertTrue(np.all(image[..., :3] <= image[..., 3:]))
                self.assertGreater(np.count_nonzero(image[..., 3]), 1500)
                rendered.add(image.tobytes())
        self.assertEqual(len(rendered), 8)
        self.assertRaises(ValueError, Design, "private", "que", "piv", False)

    def test_only_public_forms_cast_and_current_moves_shape_the_result(self):
        rooms = []
        for local, zi_left in ((True, True), (False, False)):
            room = Playroom((320, 240), (Player("piv", zi_left), Player("que", not zi_left)), local=local)
            room.begin(Cue(0, "loop"))
            room.begin(Cue(1, "star"))
            for _ in range(17):
                room.advance(.25)
            self.assertIsNone(room.finished_design)
            room.advance(.1)
            self.assertEqual(room.completed, (2, "star"))
            self.assertEqual(room.finished_design, design("loop"))
            frame = np.empty((240, 320, 4), np.uint8)
            room.render_into(frame, .02)
            rooms.append(frame)
        np.testing.assert_array_equal(*rooms)
        self.assertEqual(MOVES, ("wave", "star", "hop", "loop", "bow"))

    def test_interrupted_turn_does_not_become_a_keepsake(self):
        room = Playroom((320, 240), (Player("piv"), Player("que")), local=True)
        room.begin(Cue(1, "star"))
        for _ in range(16):
            room.advance(.25)
        room.begin(Cue(1, "bow"))
        for _ in range(18):
            room.advance(.25)
        self.assertIsNone(room.finished_design)
        self.assertIsNone(room.making)
        room.begin(Cue(0, "star"))
        for _ in range(18):
            room.advance(.25)
        self.assertEqual(room.finished_design, design("bow", False))

    def test_old_records_load_without_fabricated_charms(self):
        old = dict(form="que", name="Que", visits=1, zi_visits=1,
                   recent=[dict(moves=["wave", "star"], zi=True)])
        self.assertFalse(Friend.parse("que", old).keepsakes)
        valid = asdict(Keepsake(design(), 1, True))
        for bad in (dict(valid, visit=0), dict(valid, zi=False), dict(valid, visit=2),
                    dict(valid, design={"motif": "private"}), dict(valid, text="private")):
            with self.assertRaises((ValueError, TypeError)):
                Friend.parse("que", dict(old, keepsakes=[bad]))


@unittest.skipUnless(sys.platform == "win32", "native protected book")
class ShelfTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"friends.json"
        self.book = self.open()

    def open(self):
        return FriendBook(self.path, "fixture")

    def test_snap_saved_before_exit_and_repeated_turns_deduplicated(self):
        v = self.book.meet("que", True)
        v.complete("wave")
        self.assertFalse(self.open().shelf())
        v.complete("star", design())
        self.assertEqual(self.open().shelf(), (("Que", Keepsake(design(), 1, True)),))
        v.complete("star", design())
        v.complete("loop")
        v.complete("star", design("loop"))
        v.complete("bow")
        self.assertEqual(self.open().describe()[0]["visits"], 1)
        self.assertEqual([k.design.title for _, k in self.open().shelf()], ["Little planet", "Wish star"])
        self.assertNotIn("motif", self.path.read_text())
        self.assertNotIn("design", json.dumps(self.open().describe()))

    def test_no_zi_credit_when_other_owner_brought_him(self):
        v = self.book.meet("que", False)
        v.complete("star", design())
        self.assertIn("Wish star", remember_charms(self.open().shelf()))
        self.assertNotIn("Wish star", remember_charms(self.open().shelf(), zi=True))
        self.assertNotIn("Wish star", remember_charms(self.open().shelf(), name="glim"))

    def test_hang_swap_remove_and_forget_are_independent(self):
        self.book.meet("que", True).complete("star", design())
        self.book.meet("piv", True, pair=bytes(32)).complete("star", design("hop"))
        second, first = self.book.shelf()
        self.assertTrue(self.book.edit_keepsake(*first, "hang"))
        self.assertEqual(self.open().hanging(), design())
        self.assertTrue(self.book.edit_keepsake(*second, "hang"))
        self.assertEqual(self.open().hanging(), design("hop"))
        self.assertTrue(self.book.edit_keepsake(*first, "remove"))
        self.assertFalse(self.book.edit_keepsake(*first, "remove"))
        self.assertEqual(len(self.open().describe()), 2)
        self.assertTrue(self.book.forget(second[0]))
        self.assertFalse(self.open().shelf())
        self.assertFalse(self.open().hanging())

    def test_no_auto_eviction_or_backfill_after_removal(self):
        for _ in range(SLOTS):
            self.book.meet("que", True).complete("star", design())
        v = self.book.meet("que", True)
        v.complete("star", design("hop"))
        self.assertTrue(v.full)
        self.assertEqual(len(self.open().shelf()), SLOTS)
        self.assertEqual(self.open().shelf()[-1][1].visit, 1)
        self.book.edit_keepsake(*self.book.shelf()[0], "remove")
        self.assertEqual(len(self.open().shelf()), SLOTS-1)
        self.assertEqual(self.open().describe()[0]["visits"], SLOTS+1)

    def test_failed_write_never_claims_saved_or_removes_old_piece(self):
        v = self.book.meet("que", True)
        v.complete("star", design())
        original = self.open().shelf()
        with patch("diffy.den.friends.atomic_json", side_effect=OSError):
            v.complete("star", design("loop"))
            self.assertTrue(v.failed)
            self.assertFalse(self.book.edit_keepsake(*original[0], "remove"))
        self.assertEqual(original, self.book.shelf())
        self.assertEqual(original, self.open().shelf())

    def test_private_replies_do_not_go_to_model_or_transcript(self):
        from diffy.config import Config
        from diffy.mind.controller import DiffyMindController

        self.book.meet("que", True).complete("star", design("loop"))
        cfg = Config(str(self.path.parent/"config.json"))
        cfg.set("mind.persist", True)
        cfg.set("mind.enabled", True)
        cfg.set("mind.endpoint", "https://example.invalid/v1")
        provider = Mock()
        mind = DiffyMindController(cfg, provider=provider)
        self.addCleanup(mind.shutdown)
        mind.keepsake_provider = self.book.shelf
        for question in ("What did we make with Que?", "What keepsakes did Zi make?",
                         "What did you make with friends?"):
            self.assertTrue(mind.send(question))
            self.assertIn("Little planet", mind.friend_turn[1])
        provider.stream.assert_not_called()
        self.assertFalse(mind.store.history())
        self.assertNotIn("Little planet", json.dumps(mind._context("Hello", True)))
        self.assertTrue(self.book.forget("Que"))
        self.assertTrue(mind.send("What did we make with Que?"))
        self.assertNotIn("Little planet", mind.friend_turn[1])

    def test_private_hanging_does_not_appear_in_shared_render_or_when_paused(self):
        from diffy.app import DiffyApp
        from diffy.config import Config
        from diffy.creature.identity import CreatureIdentity
        from diffy.experience.store import ExperienceBook
        cfg = Config(str(self.path.parent/"config.json"))
        cfg.set("den.enabled", True)
        cfg.set("den.remember_friends", True)
        app = DiffyApp(cfg, use_tray=False)
        app.experience = ExperienceBook()
        app.creature = CreatureIdentity()
        app.creature.adopt("piv")
        book = app._friend_book()
        book.meet("que", True).complete("star", design())
        item = book.shelf()[0]
        self.assertTrue(app.manage_friends("hang", item))
        frame = np.zeros((240, 320, 4), dtype=np.uint8)
        app._draw_friend_charm(frame)
        self.assertTrue(frame.any())
        self.assertFalse(frame[:18].any())
        def shared_frame():
            from types import SimpleNamespace
            room = Playroom((320, 240), (Player("piv", True), Player("que")), local=True)
            app.den = SimpleNamespace(playroom=room, world={}, enabled=True, apprentice=None,
                                      ceremony=None, builder=None, pressing=None, lesson=None, state="closed")
            app._meet_friend()
            self.assertTrue(room.welcome and room.zi_welcome)
            # Compare the same animation instant in separate visits.
            for _ in range(6):
                room.advance(.25)
            result = np.zeros_like(frame)
            room.render_into(result, 1/60)
            self.assertIsNone(room.making)
            self.assertNotIn("shelf", app.playdate_state())
            return result
        public = shared_frame()
        for gate, value in (("presentation.enabled", True), ("experience.enabled", False),
                            ("experience.persist", False), ("den.remember_friends", False)):
            cfg.set(gate, value)
            frame.fill(0)
            app._draw_friend_charm(frame)
            self.assertFalse(frame.any())
            self.assertFalse(app.playdate_shelf())
            cfg.set(gate, not value)
        self.assertTrue(app.manage_friends("remove", app.playdate_shelf()[0]))
        self.assertFalse(app.playdate_shelf())
        self.assertIsNone(app._friend_book().hanging())
        np.testing.assert_array_equal(shared_frame(), public)

    def test_full_book_fits_even_with_maximum_recent_moves(self):
        for i in range(CONTACTS+3):
            form = "glim.crown" if i < CONTACTS else FORMS[i-CONTACTS]
            for j in range(SLOTS):
                v = self.book.meet(form, True, pair=bytes([i])*32 if i < CONTACTS else None)
                for move in MOVES:
                    v.complete(move, Design("hop", form, "piv.lumen", True) if move == "star" else None)
                self.assertFalse(v.failed)
        self.assertEqual(len(self.open().shelf()), (CONTACTS+3)*SLOTS)


if __name__ == "__main__":
    unittest.main()
