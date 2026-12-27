"""Return requests are private projections, not network events or journal entries."""
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from diffy.den.friends import Friend, FriendBook
from diffy.den.settings import normalize_den


class Records(unittest.TestCase):
    def test_undated_visits_and_invalid_deadlines(self):
        row = dict(name="Que", form="que", visits=1, zi_visits=0,
                   recent=[dict(moves=["bow"], zi=False)])
        self.assertEqual(Friend.parse("que", row).ask_hour, 0)
        for bad in (True, -1, 1.5, "private", None, 2**40):
            with self.assertRaises(ValueError):
                Friend.parse("que", dict(row, ask_hour=bad))
        self.assertFalse(normalize_den({"playdate_requests": False})["playdate_requests"])


@unittest.skipUnless(sys.platform == "win32", "Windows protected friend book")
class Requests(unittest.TestCase):
    def setUp(self):
        from diffy.app import DiffyApp
        from diffy.config import Config
        from diffy.creature.identity import CreatureIdentity
        from diffy.experience.store import ExperienceBook
        from diffy.room import ExpressionRoom
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Config(str(Path(tmp.name)/"config.json"))
        cfg.set("den.enabled", True)
        cfg.set("den.remember_friends", True)
        self.app = app = DiffyApp(cfg, use_tray=False)
        app.creature = CreatureIdentity()
        app.creature.adopt("piv")
        app.experience = ExperienceBook()
        app.den = SimpleNamespace(world={"apprentice": {"key": "zi"}}, playroom=None, enabled=False)
        app._room = ExpressionRoom(app, {"locked": False})
        timer = patch("diffy.den.friends.current_hour", return_value=500000)
        self.clock = timer.start()
        self.addCleanup(timer.stop)
        self.book = app._friend_book()

    def reopen(self):
        return FriendBook(self.book.path, self.app.creature.cid)

    def test_only_completed_moves_and_coarse_time(self):
        v = self.book.meet("que", True)
        self.assertFalse(self.book.path.exists())
        v.complete("hop")
        self.clock.return_value += 47
        self.assertIsNone(self.reopen().wish(True))
        self.clock.return_value += 1
        self.assertIn("double hop", self.reopen().wish(True).message)
        self.book.meet("que", False)
        self.assertTrue(self.reopen().wish(True))
        self.book.meet("que", False).complete("wave")
        self.assertFalse(self.reopen().wish(True))

    def test_zi_only_recalls_games_he_played(self):
        self.book.meet("que", True).complete("hop")
        for _ in range(3):
            self.book.meet("que", False).complete("loop")
        self.clock.return_value += 49
        self.assertIn("Zi and I miss Que", self.app.playdate_wish().message)
        self.assertIn("hop", self.app.playdate_wish().message)
        self.app.den.world.clear()
        self.assertIsNone(self.app.playdate_wish(zi_only=True))
        self.assertIn("orbit", self.app.playdate_wish().message)
        self.assertFalse(self.app.playdate_wish().zi)

    def test_skip_snooze_and_reunion_are_persistent(self):
        self.book.meet("que", False).complete("loop")
        self.book.meet("glim", True).complete("star")
        self.clock.return_value += 48
        self.assertFalse(self.book.respond("Glim", "skip"))
        self.assertTrue(self.book.respond("Que", "later"))
        self.clock.return_value += 23
        self.assertIsNone(self.reopen().wish(True))
        self.clock.return_value += 1
        self.assertTrue(self.book.respond("Que", "skip"))
        self.assertIsNone(self.reopen().wish(True))
        self.clock.return_value += 24
        self.assertEqual(self.reopen().wish(True).name, "Glim")
        self.assertIsNone(self.reopen().wish(True, name="que"))
        self.book.meet("que", True).complete("loop")
        self.clock.return_value += 48
        self.assertTrue(self.reopen().wish(True, name="que"))

    def test_failure_does_not_discard_the_question(self):
        self.book.meet("que", False).complete("loop")
        self.clock.return_value += 48
        old = self.book.wish(False)
        with patch("diffy.den.friends.atomic_json", side_effect=OSError):
            self.assertFalse(self.book.respond("Que", "later"))
            visit = self.book.meet("que", True)
            visit.complete("hop")
            self.assertTrue(visit.failed)
        self.assertEqual(self.reopen().wish(True), old)
        self.assertEqual(self.book.wish(True), old)

    def test_no_automatic_contact_no_identifiers_in_status(self):
        self.book.meet("que", False, pair=bytes(32)).complete("star")
        self.clock.return_value += 48
        with patch("socket.socket") as socket:
            wish = self.app.friend_state()["wish"]
            self.assertIsNone(wish.local_form)
            self.assertFalse(wish.zi)
            self.assertIsNone(self.app.playdate_wish(zi_only=True))
            self.assertNotIn(wish.name, json.dumps(self.app.playdate_state()))
            self.assertNotIn("ask_hour", json.dumps(self.app.friend_rows()))
            self.assertNotIn("ask_hour", self.book.path.read_text())
            socket.assert_not_called()
        self.assertTrue(self.app.manage_friends("forget", wish.name))
        self.assertFalse(self.app.playdate_wish())

    def test_quiet_and_privacy_gates(self):
        app = self.app
        self.book.meet("que", True).complete("loop")
        self.clock.return_value += 48
        for key, value in (("presentation.enabled", True), ("experience.persist", False),
                           ("experience.enabled", False), ("den.remember_friends", False),
                           ("den.enabled", False)):
            app.cfg.set(key, value)
            self.assertIsNone(app.playdate_wish())
            app.cfg.set(key, not value)
        for attr, value in (("paused", True), ("hidden", True), ("stage", object()),
                            ("_visit_phase", "playing")):
            with patch.object(app, attr, value):
                self.assertIsNone(app.playdate_wish())
        with patch.object(type(app._room), "_locked", return_value=None):
            self.assertIsNone(app.playdate_wish())
        self.assertTrue(app.manage_friends("requests", False))
        self.assertFalse(app.playdate_wish())
        self.assertTrue(app.friend_rows())
        self.assertTrue(app.manage_friends("requests", True))
        self.assertTrue(app.playdate_wish())

    def test_chat_does_not_call_model_or_write_transcript(self):
        from diffy.mind.controller import DiffyMindController
        app = self.app
        app.cfg.set("mind.persist", True)
        app.cfg.set("mind.endpoint", "https://example.invalid/v1")
        provider = Mock()
        app.mind = mind = DiffyMindController(app.cfg, provider=provider)
        self.addCleanup(mind.shutdown)
        mind.wish_provider = app.playdate_wish
        self.book.meet("que", True).complete("hop")
        self.clock.return_value += 48
        self.assertFalse(mind._try_friend_reply("Do you miss me?"))
        for query in ("Who do you and Zi miss?", "Who does Zi want to play with again?",
                      "Who do you miss?", "Who does Zi miss?", "Do you miss Que?",
                      "Who should we invite for a playdate?", "Do you want another playdate?"):
            self.assertTrue(mind.send(query))
            self.assertIn("miss Que", mind.friend_turn[1])
        self.assertTrue(app.manage_friends("later", "Que"))
        self.assertIsNone(mind.friend_turn)
        self.assertTrue(mind.send("Who do you miss?"))
        self.assertNotIn("Que", mind.friend_turn[1])
        self.assertNotIn("miss Que", json.dumps(mind._context("hello", True)))
        self.assertFalse(mind.store.history())
        provider.stream.assert_not_called()
