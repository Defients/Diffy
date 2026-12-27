"""Chat states on the real Tk surface, with no model or persistent store."""

import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(sys.platform == "win32", "requires the Windows UI")
class ChatOverlayTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from diffy.ui.chat_overlay import DiffyChatOverlay
        from diffy.ui.ui_host import UIHost

        host = UIHost()
        self.addCleanup(host.shutdown)
        try:
            self.root = host.acquire_root()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.errors = []
        self.root.report_callback_exception = lambda _, exc, tb: self.errors.append(exc)
        self.history = []
        self.mind = SimpleNamespace(
            cfg={}, version=0, notice="", status=SimpleNamespace(detail=""),
            behavior=SimpleNamespace(reduced_motion=True),
            store=SimpleNamespace(persistent=False, history=lambda n: self.history[-n:]),
            partial="", pending_memory=None, forget_candidates=[], busy=False,
            send=Mock(return_value=True), cancel=Mock(), approve_memory=Mock(), _touch=Mock())
        self.chat = DiffyChatOverlay(self.mind, host, lambda: ((60, 125), 30), Mock())
        self.chat._focus = lambda: None
        host.register(self.chat)

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def open_chat(self, dpi=96):
        with patch("diffy.ui.chat_overlay.nw.dpi_for_point", return_value=dpi):
            self.chat.open_window()
        self.root.update()

    def test_prefill_is_editable_and_never_sends_or_erases_a_draft(self):
        self.open_chat()
        chat = self.chat
        self.assertTrue(chat._welcome.winfo_viewable())
        chat._prefill()
        self.root.update()
        self.assertFalse(chat.hint.winfo_viewable())
        chat.input.insert("end", " A draft")
        chat._prefill()
        self.mind.send.assert_not_called()
        chat.send_button.invoke()
        self.mind.send.assert_called_once_with("What did you notice? A draft")
        self.root.update()
        self.assertTrue(chat.hint.winfo_viewable())

    def test_memory_review_scrolls_at_compact_high_dpi_without_hiding_actions(self):
        self.open_chat(144)
        chat = self.chat
        chat.win.geometry("492x618+10+10")
        self.mind.pending_memory = ("A line of my memory.\n" * 50)[:1000]
        self.mind.notice = "Review before saving. " * 20
        chat._refresh()
        self.root.update()
        self.assertLess(chat.consent_text.yview()[1], 1)
        self.assertGreater(chat.consent_text.winfo_height(), 35)
        self.assertTrue(chat.input.winfo_viewable())
        self.assertTrue(chat.send_button.winfo_viewable())
        self.mind.approve_memory.assert_not_called()
        actions = [item for child in chat.consent.winfo_children()
                   for item in child.winfo_children() if hasattr(item, "invoke")]
        self.assertEqual([a.text for a in actions], ["Save memory", "Dismiss"])
        self.assertTrue(all(a.winfo_viewable() for a in actions))
        actions[1].invoke()
        self.assertIsNone(self.mind.pending_memory)
        self.mind.approve_memory.assert_not_called()

    def test_stream_preserves_scrollback_and_stop_cancels(self):
        self.open_chat()
        chat = self.chat
        self.history.extend(dict(role="assistant", status="complete", content=f"Turn {i}")
                            for i in range(30))
        self.mind.busy = True
        self.mind.partial = "One"
        chat._refresh()
        self.root.update()
        chat._ui_tick(time.perf_counter())
        self.assertAlmostEqual(chat.transcript.yview()[1], 1)
        chat.transcript.yview_moveto(0)
        self.mind.partial += " more"
        chat._refresh()
        self.root.update()
        self.assertEqual(chat.transcript.yview()[0], 0)
        self.assertIn("One more", chat.transcript.get("1.0", "end"))
        self.assertEqual(chat.send_button.text, "Stop")
        chat.send_button.invoke()
        self.mind.cancel.assert_called_once_with()
        self.mind.send.assert_not_called()
