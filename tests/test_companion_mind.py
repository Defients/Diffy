"""Capture the actual final messages at the provider boundary, entirely offline."""
from __future__ import annotations

from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from diffy.config import Config
from diffy.mind.contracts import ChatResponseChunk
from diffy.mind.controller import DiffyMindController
from diffy.platform_win.screen_context import ScreenContext


class RecordingProvider:
    def __init__(self):
        self.calls = Queue()

    def stream(self, request, cancel):
        self.calls.put(request.messages)
        yield ChatResponseChunk('{"text":"Here.","mood":"neutral","action":"RETURN_TO_IDLE"}', True)


class CompanionChat(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Config(str(Path(tmp.name) / "config.json"))
        for key, value in {"enabled": True, "model": "fixture", "persist": True,
                           "provider": "openai", "endpoint": "http://127.0.0.1:11434/v1",
                           "quiet": False, "proactive": True, "screen_awareness": True}.items():
            self.cfg.set("mind." + key, value)
        self.recorder = RecordingProvider()
        self.reader = Mock()
        self.reader.read.return_value = ScreenContext("FIXTURE_TITLE", "FIXTURE_WORDS", "ok")
        self.open()
        self.addCleanup(lambda: self.mind.shutdown())

    def open(self):
        self.mind = mind = DiffyMindController(self.cfg, self.recorder, self.reader)
        mind.sync_companion("Defster", "piv")
        mind.companion_provider = lambda: dict(
            name="Defster", species="Piv", form="Pyrel", shared={"duet": 4},
            tendencies={"expressiveness": 1.11}, days_together=5,
            first_creation={"object": "weather machine", "helper": "Zi"})
        mind.observation_provider = lambda: "FIXTURE_JOURNAL"
        mind.learning = SimpleNamespace(prompt_block=lambda _: "FIXTURE_LESSON")
        mind.hearing_note = "FIXTURE_SOUND"

    def remote(self, shared=False):
        self.mind.configure(endpoint="https://example.invalid/v1", allow_remote=True)
        self.cfg.set("diffy.share_observations_remote", shared)

    def settle(self):
        deadline = time.monotonic() + 6
        while self.mind.busy and time.monotonic() < deadline:
            self.mind.tick()
            time.sleep(.005)
        self.assertFalse(self.mind.busy, self.mind.notice)

    def payload(self):
        messages = self.recorder.calls.get(timeout=5)
        self.settle()
        return str(messages)

    def test_same_companion_in_local_chat_and_initiative_only(self):
        self.assertTrue(self.mind.send("Tell me a story"))
        chat = self.payload()
        self.assertTrue(self.mind.initiate())
        initiative = self.payload()
        for payload in (chat, initiative):
            for value in ("Defster", "Piv", "Pyrel", "weather machine", "Zi",
                          "expressiveness", "FIXTURE_JOURNAL", "FIXTURE_LESSON"):
                self.assertIn(value, payload)
            self.assertNotIn("You are Dïffy,", payload)
        self.assertNotIn("FIXTURE_WORDS", chat)
        self.assertIn("FIXTURE_WORDS", initiative)
        self.assertIn("FIXTURE_TITLE", initiative)
        self.reader.read.assert_called_once()

    def test_remote_cannot_inherit_private_chat_screen_or_learning(self):
        self.mind.store.set_state("character_note", {"text": "STYLE_SECRET"})
        self.mind.store.set_state("summary", "RECAP_SECRET")
        self.mind.store.remember("my flower is a bluebell")
        self.mind.store.add_message("user", "HISTORY_SECRET")
        self.mind._recent_initiatives.append("REMARK_SECRET")
        self.assertTrue(self.mind.send("Who are you?"))
        for shared in (False, True):
            self.remote(shared)
            self.assertTrue(self.mind.initiate())
            initiative = self.payload()
            self.assertTrue(self.mind.send("Which flower?"))
            chat = self.payload()
            for payload in (initiative, chat):
                for value in ("Defster", "Pyrel", "FIXTURE_WORDS", "FIXTURE_TITLE",
                              "FIXTURE_LESSON", "FIXTURE_SOUND", "STYLE_SECRET",
                              "RECAP_SECRET", "my flower is a bluebell", "HISTORY_SECRET", "REMARK_SECRET"):
                    self.assertNotIn(value, payload)
                self.assertEqual("FIXTURE_JOURNAL" in payload, shared)
        self.reader.read.assert_not_called()

    def test_queued_screen_read_is_cancelled_on_revocation(self):
        for key in ("mind.screen_awareness", "diffy.permissions.app_activity",
                    "diffy.share_observations_remote", "experience.enabled", "den.enabled",
                    "learning.sources.interaction", "presentation.enabled"):
            entered, release = Event(), Event()

            def delayed(*args, **kwargs):
                entered.set()
                release.wait(4)
                return ScreenContext("DELAYED", key, "ok")

            self.reader.read.side_effect = delayed
            self.cfg.set(key, key != "presentation.enabled")
            self.assertTrue(self.mind.initiate(), key)
            self.assertTrue(entered.wait(4))
            self.cfg.set(key, key == "presentation.enabled")
            release.set()
            self.settle()
            self.assertTrue(self.recorder.calls.empty(), key)
            self.assertIsNone(self.mind.take_initiative())
            self.cfg.set(key, key != "presentation.enabled")

    def test_real_settings_change_cancels_inflight_work(self):
        entered, release = Event(), Event()

        def delayed(*args, **kwargs):
            entered.set()
            release.wait(4)
            return ScreenContext("PRIVATE", "WORDS", "ok")

        self.reader.read.side_effect = delayed
        self.assertTrue(self.mind.initiate())
        self.assertTrue(entered.wait(4))
        self.remote()
        release.set()
        self.assertTrue(self.mind.send("Still here?"))
        payload = self.payload()
        self.assertIn("Still here?", payload)
        self.assertNotIn("WORDS", payload)
        self.assertTrue(self.recorder.calls.empty())

    def test_offline_answers_approved_edits_forgetting_and_restart(self):
        self.mind.configure(enabled=False, model="")
        for question, expected in (("Who are you?", "Pyrel"), ("What do you remember about us?", "duets"),
                                   ("What did you build first?", "Zi"),
                                   ("What do you remember about me?", "don’t have any")):
            self.assertTrue(self.mind.send(question))
            self.assertIn(expected, self.mind.store.history(1)[0]["content"])
        self.assertTrue(self.mind.send("Remember that my flower is a daisy"))
        self.assertFalse(self.mind.store.memories())
        self.mind.approve_memory()
        self.mind.shutdown()
        self.open()
        self.assertTrue(self.mind.send("What do you remember about me?"))
        self.assertIn("daisy", self.mind.store.history(1)[0]["content"])
        self.mind.store.add_message("assistant", "The old daisy")
        self.mind.store.set_state("summary", "The old daisy")
        ident = self.mind.store.memories()[0].id
        self.assertTrue(self.mind.edit_memory(ident, "my flower is a snowdrop"))
        self.assertTrue(self.mind.store.history())
        self.mind.shutdown()
        self.open()
        payload = str(self.mind._context("flower", False))
        self.assertIn("snowdrop", payload)
        self.assertNotIn("daisy", payload)
        self.assertTrue(self.mind.forget_memory(ident))
        self.assertNotIn("snowdrop", str(self.mind._context("flower", False)))
        self.assertFalse(self.mind.store.history())
        self.assertTrue(self.recorder.calls.empty())

    def test_permission_withdrawal_retains_transcript_without_automatic_recall(self):
        self.mind.store.remember("tea with lemon")
        self.mind.store.add_message("assistant", "Previously quoted a private detail")
        self.mind.forget_context(separate=True)
        self.mind.store.add_message("user", "Newly typed")
        self.assertEqual(len(self.mind.store.history()), 2)
        context = str(self.mind._context("tea", False))
        self.assertIn("Newly typed", context)
        self.assertIn("tea with lemon", context)
        self.assertNotIn("Previously quoted", context)
        self.cfg.set("presentation.enabled", True)
        self.assertFalse(self.mind.initiate())
        self.assertFalse(self.mind.send("Who are you?"))
        self.assertTrue(self.recorder.calls.empty())

