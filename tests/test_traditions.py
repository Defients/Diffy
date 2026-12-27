"""Private playdate patterns from completed visits, including the return after restart."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from diffy.den.friends import Friend, FriendBook, RECENT
from diffy.den.pairing import Cue, MOVES, Player
from diffy.den.playroom import Playroom
from diffy.den.traditions import Favorite, TRADITIONS, favorites, question, recall


class Patterns(unittest.TestCase):
    def test_one_vote_per_visit_and_never_count_the_automatic_greeting(self):
        row = {"recent": [(("wave", "loop", "loop"), True), (("wave",), True)]}
        self.assertFalse(favorites(row))
        row["recent"].insert(0, (("wave", "loop"), False))
        self.assertEqual(favorites(row), (Favorite("loop", 2),))
        self.assertFalse(favorites(row, zi=True))

    def test_frequent_then_recent_then_order_of_first_play(self):
        row = {"recent": [(("wave", "bow", "loop"), True), (("hop", "star"), False),
                          (("loop", "star", "bow", "hop"), True), (("star",), False)]}
        self.assertEqual(favorites(row), (Favorite("star", 3), Favorite("loop", 2),
                                        Favorite("bow", 2), Favorite("hop", 2)))
        self.assertEqual(favorites(row, zi=True), (Favorite("loop", 2), Favorite("bow", 2)))

    def test_prior_book_needs_no_migration_or_new_personal_data(self):
        row = dict(name="Que", form="que", visits=2, zi_visits=2,
                   recent=[dict(moves=["wave", "hop"], zi=True)]*2)
        friend = Friend.parse("que", row).describe()
        self.assertEqual(favorites(friend, zi=True), (Favorite("hop", 2),))
        self.assertNotIn("tradition", json.dumps(friend))
        self.assertIn("Twin springs", recall([friend], name="que"))
        self.assertNotIn("Que", recall([friend], name="piv"))

    def test_distinct_hellos_do_not_start_or_complete_games(self):
        frames = set()
        poses = set()
        for move in TRADITIONS:
            room = Playroom((320, 240), (Player("piv", True), Player("que")), local=True)
            room.welcome = room.zi_welcome = True
            room.tradition = room.zi_tradition = move
            for _ in range(7):
                room.advance(.25)
            frame = np.empty((240, 320, 4), np.uint8)
            room.render_into(frame, 1/60)
            frames.add(frame[:75].tobytes())
            poses.add(tuple(np.round(room.dots[2].body.center, 2)))
            self.assertEqual(room.turn, Cue(0, "wave"))
            self.assertIsNone(room.completed)
            self.assertIsNone(room.pending)
            for _ in range(11):
                room.advance(.25)
            self.assertEqual(room.completed, (0, "wave"))
            self.assertIsNone(room.finished_design)
            self.assertEqual(room._greeting(), 0)
            room.advance(.25)
            self.assertEqual(room.turn, Cue(1, "star"))
            self.assertEqual(room.making.design.motif, "wave")
        self.assertEqual(len(frames), 4)
        self.assertEqual(len(poses), 4)

    def test_questions_do_not_replace_other_kinds_of_recall(self):
        for query in ("what did we make with bee", "what did zi play", "what do you like",
                      "what are your favorite things", "what does zi remember", "what is a tradition"):
            self.assertIsNone(question(query))
        self.assertEqual(question("what do we like to do together"), "")
        self.assertEqual(question("what's zi's favourite game with bee"), "bee")


@unittest.skipUnless(sys.platform == "win32", "Windows protected friend book")
class Return(unittest.TestCase):
    def setUp(self):
        from diffy.app import DiffyApp
        from diffy.config import Config
        from diffy.creature.identity import CreatureIdentity
        from diffy.experience.store import ExperienceBook

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        cfg = Config(str(Path(folder.name)/"config.json"))
        cfg.set("den.enabled", True)
        cfg.set("den.remember_friends", True)
        self.app = app = DiffyApp(cfg, use_tray=False)
        app.creature = CreatureIdentity()
        app.creature.adopt("piv")
        app.experience = ExperienceBook()
        self.book = app._friend_book()

    def make(self, move, zi=True, pair=None):
        visit = self.book.meet("que", zi, pair=pair)
        visit.complete("wave")
        visit.complete(move)
        return visit

    def join(self, pair=None, zi=True, *, local=True):
        app = self.app
        room = Playroom((320, 240), (Player("piv", zi), Player("que", not zi)), local=local)
        app.den = SimpleNamespace(playroom=room, world={})
        link = None if local else Mock(hosting=True, friend=pair)
        app._meet_friend(link)
        if link:
            link.suggest.assert_not_called()
        return room

    def test_restart_per_friend_and_zi_has_an_independent_hello(self):
        for _ in range(2):
            self.make("loop")
            self.make("hop", pair=bytes(32))
        for _ in range(3):
            self.make("bow", False)
        self.app._release_friends()
        room = self.join()
        self.assertEqual((room.tradition, room.zi_tradition), ("bow", "loop"))
        self.assertEqual(self.join(bytes(32), local=False).tradition, "hop")
        self.assertIsNone(self.join(bytes([1])*32, local=False).tradition)
        self.assertIsNone(self.join(zi=False).zi_tradition)
        self.assertIsNone(self.join(local=False).tradition)

    def test_rotating_recent_window_and_favorite_change_survive_restart(self):
        for _ in range(2):
            self.make("hop")
        for _ in range(RECENT):
            self.make("loop", False)
        reopened = FriendBook(self.book.path, self.app.creature.cid)
        row = reopened.describe()[0]
        self.assertEqual(favorites(row), (Favorite("loop", RECENT),))
        self.assertFalse(favorites(row, zi=True))
        self.assertEqual(row["zi_visits"], 2)

    def test_failed_or_interrupted_second_turn_never_unlocks_a_hello(self):
        self.make("loop")
        room = self.join()
        self.assertTrue(room.suggest("loop"))
        for _ in range(28):
            room.advance(.25)
        self.assertEqual(room.completed, (0, "wave"))
        self.app._friend_visit.complete("wave")
        self.assertFalse(favorites(self.app.friend_rows()[0]))
        with patch("diffy.den.friends.atomic_json", side_effect=OSError):
            self.app._friend_visit.complete("loop")
            self.assertTrue(self.app._friend_visit.failed)
        self.app._release_friends()
        self.assertIsNone(self.join().tradition)

    def test_no_leak_to_peer_or_general_status_and_no_hidden_replay(self):
        pair = bytes(32)
        for _ in range(2):
            self.make("hop", False, pair)
        room = self.join(pair, zi=False, local=False)
        self.assertEqual(room.tradition, "hop")
        self.assertIsNone(room.zi_tradition)
        for _ in range(20):
            room.advance(.25)
        self.assertEqual(room.turn, Cue(0, "wave"))
        self.assertIsNone(room.pending)
        self.assertEqual(room.completed, (0, "wave"))
        self.assertEqual(MOVES, ("wave", "star", "hop", "loop", "bow"))
        self.app._visit_phase = "playing"
        state = json.dumps(self.app.playdate_state())
        for token in ("hop", "Twin springs", "tradition", self.app.friend_rows()[0]["name"]):
            self.assertNotIn(token, state)
        self.assertIsNone(self.join(None, local=False).tradition)

    def test_owner_gates_and_erasure(self):
        for _ in range(2):
            self.make("hop")
        for key, value in (("den.enabled", False), ("experience.persist", False),
                           ("den.remember_friends", False), ("experience.enabled", False),
                           ("presentation.enabled", True)):
            self.app.cfg.set(key, value)
            self.assertIsNone(self.join().tradition)
            self.assertFalse(self.app.friend_state()["rows"])
            self.app.cfg.set(key, not value)
        self.assertEqual(self.join().tradition, "hop")
        self.assertTrue(self.app.manage_friends("forget", "Que"))
        self.assertIsNone(self.join().tradition)
        self.assertFalse(self.book.path.exists())

    def test_question_and_reply_are_ephemeral_even_with_remote_model(self):
        from diffy.mind.controller import DiffyMindController
        app = self.app
        for _ in range(2):
            self.make("loop")
        app.cfg.set("mind.endpoint", "https://example.invalid/v1")
        app.cfg.set("mind.persist", True)
        app.cfg.set("mind.enabled", True)
        provider = Mock()
        app.mind = mind = DiffyMindController(app.cfg, provider=provider)
        self.addCleanup(mind.shutdown)
        mind.friend_provider = app.friend_rows
        for query in ("What’s our tradition with Que?", "What does Zi like to do with Que?",
                      "What’s Zi’s favorite game with Que?", "What do we like to do together?",
                      "What are our playdate favorites?", "Do we have any traditions?"):
            self.assertTrue(mind.send(query))
            self.assertIn("Moon dance", mind.friend_turn[1])
            self.assertFalse(mind.store.history())
        self.assertNotIn("Moon dance", json.dumps(mind._context("Hello", True)))
        provider.stream.assert_not_called()
        self.assertTrue(app.manage_friends("remember", False))
        self.assertIsNone(mind.friend_turn)
        self.assertTrue(mind.send("What's our tradition with Que?"))
        self.assertNotIn("Moon dance", mind.friend_turn[1])
        self.assertFalse(mind.store.history())


if __name__ == "__main__":
    unittest.main()
