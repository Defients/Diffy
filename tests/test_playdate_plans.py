"""Private calendar boundaries and consent for returning friends."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from diffy.den import plans
from diffy.den.friends import FriendBook, Friend

START = plans.parse_time("2027-01-12 20:00 UTC")


class Times(unittest.TestCase):
    def test_clock_roundtrip(self):
        self.assertEqual(plans.share_time(START), "2027-01-12 20:00 UTC")
        self.assertEqual(plans.parse_time(plans.local_text(START)), START)
        for bad in ("2027-02-29 19:30", "2027-01-12 24:00", "20:00", "den2-123",
                    "2027-01-12 20:00 UTC private", "2027-1-1 01:10"):
            self.assertRaises(ValueError, plans.parse_time, bad)

    def test_no_migration_guess_or_hidden_fields(self):
        row = dict(form="que", name="Que", visits=1, zi_visits=0,
                   recent=[dict(moves=["wave"], zi=False)])
        self.assertIsNone(Friend.parse("que", row).plan)
        for bad in (42, {}, {"minute": True, "zi": False}, {"minute": 99999999999, "zi": True},
                    {"minute": START, "zi": 1}, {"minute": START, "zi": False, "memo": "secret"}):
            self.assertRaises(ValueError, Friend.parse, "que", dict(row, plan=bad))


@unittest.skipUnless(sys.platform == "win32", "Windows protected book")
class Meetings(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        timer = patch("diffy.den.plans.now_minute", return_value=START)
        self.now = timer.start()
        self.addCleanup(timer.stop)
        self.path = Path(temp.name)/"friends.json"
        self.book = self.open()
        self.book.meet("glim", True).complete("loop")
        self.book.meet("que", False).complete("bow")
        self.plan = plans.Plan(START+60, True)
        self.assertTrue(self.book.schedule("Glim", self.plan))

    def open(self):
        return FriendBook(self.path, "test")

    def test_future_due_missed_cancel_and_reschedule(self):
        for offset, label in ((0, "Planned"), (45, "Starting soon"), (60, "Time to play"),
                              (119, "Time to play"), (120, "Passed")):
            self.now.return_value = START+offset
            meeting, = self.open().meetings()
            self.assertEqual(meeting.status, label)
            self.assertTrue(meeting.plan.zi)
            self.assertIn("orbit", meeting.activity)
        self.assertTrue(self.book.schedule("Glim", plans.Plan(START+130, False)))
        self.assertFalse(self.open().meetings()[0].plan.zi)
        self.assertTrue(self.book.schedule("Glim", None))
        self.assertFalse(self.open().meetings())
        self.assertEqual(len(self.open().describe()), 2)

    def test_completed_move_only_for_the_right_friend_after_time(self):
        self.book.meet("glim", True).complete("loop")
        self.now.return_value += 60
        self.book.meet("glim", True)
        self.book.meet("que", False).complete("wave")
        self.book.meet("glim", False, pair=bytes(32)).complete("star")
        self.assertEqual(self.open().meetings()[0].plan, self.plan)
        v = self.book.meet("glim", True)
        v.complete("wave")
        v.complete("star")
        self.assertFalse(self.open().meetings())

    def test_reject_past_collision_wrong_friend_and_failed_writes(self):
        self.assertFalse(self.book.schedule("Que", self.plan))
        self.assertFalse(self.book.schedule("Que", plans.Plan(START, False)))
        self.assertFalse(self.book.schedule("Unknown", self.plan))
        with patch("diffy.den.friends.atomic_json", side_effect=OSError):
            self.assertFalse(self.book.schedule("Glim", None))
            self.now.return_value += 60
            self.book.meet("glim", True).complete("loop")
        self.assertEqual(self.open().meetings()[0].plan, self.plan)
        self.assertEqual(self.book.meetings(), self.open().meetings())

    def test_sealed_and_suppresses_wish_without_touching_others(self):
        with patch("diffy.den.friends.current_hour", return_value=9999999):
            self.assertIsNone(self.book.wish(True, name="glim"))
            self.assertEqual(self.book.wish(True).name, "Que")
        self.assertNotIn("minute", self.path.read_text())
        self.assertNotIn("minute", json.dumps(self.book.describe()))
        self.assertFalse(FriendBook(self.path, "wrong").meetings())
        self.assertTrue(self.book.forget("Glim"))
        self.assertFalse(self.open().meetings())

    def test_chat_and_remote_provider(self):
        from diffy.config import Config
        from diffy.mind.controller import DiffyMindController
        cfg = Config(str(self.path.parent/"config.json"))
        cfg.set("mind.endpoint", "https://example.invalid/v1")
        cfg.set("mind.persist", True)
        provider = Mock()
        mind = DiffyMindController(cfg, provider=provider)
        self.addCleanup(mind.shutdown)
        mind.plan_provider = self.book.meetings
        for question in ("When's our next playdate?", "When is Zi’s next playdate?",
                         "When do we play with Glim again?", "Is it time for our playdate?",
                         "Show me our planned playdates"):
            self.assertTrue(mind.send(question))
            self.assertIn("Glim", mind.friend_turn[1])
        self.assertTrue(mind.send("When is our playdate with Que?"))
        self.assertNotIn("Glim", mind.friend_turn[1])
        provider.stream.assert_not_called()
        self.assertFalse(mind.store.history())
        self.assertNotIn("Glim", json.dumps(mind._context("Hi", True)))
