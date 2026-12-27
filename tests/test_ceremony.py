"""The adoption ceremony's two-step confirm — no accidental tap may
write a life. Tk for real where a session exists, skips elsewhere."""
from __future__ import annotations

import sys
import unittest

from diffy.ui.ui_host import UIHost


def _tk_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import tkinter as tk
        r = tk.Tk()
        r.withdraw()
        r.destroy()
        return True
    except Exception:
        return False


TK = _tk_available()


class FakeBridge:
    class _App:
        den = None
    app = _App()

    def __init__(self):
        self.adopted = []
        self.costumed = []

    def meeting_token(self):
        return self

    def den_meeting_pending(self):
        return not self.adopted

    def creature_data(self):
        return {"name": "Defster"}

    def den_forms(self):
        return [
            {"id": "que", "name": "Que", "hex": "#E5484D",
             "blurb": "decisive", "theme": "crimson"},
            {"id": "piv", "name": "Piv", "hex": "#4E9FE5",
             "blurb": "curious", "theme": "arctic"},
            {"id": "glim", "name": "Glim", "hex": "#46A758",
             "blurb": "theatrical", "theme": "verdant"},
        ]

    def adopt_species(self, key):
        self.adopted.append(key)
        return True

    def set_den_form(self, key):
        self.costumed.append(key)
        return True


@unittest.skipUnless(TK, "needs a Tk-capable Windows session")
class CeremonyTests(unittest.TestCase):
    def setUp(self):
        from diffy.ui.den_chooser import DenChooser
        self.host = UIHost()
        self.bridge = FakeBridge()
        self.chooser = DenChooser(self.host, self.bridge, anchor=None)
        self.chooser.show()

    def tearDown(self):
        self.chooser.close_window()
        self.host.shutdown()

    def _arm_click(self, key="piv"):
        # find the species' choose button and click the card once
        self.chooser._arm_or_choose(key, _FakeBtn(), None,
                                    {"hex": "#4E9FE5"})

    def test_single_click_never_adopts(self):
        self._arm_click("piv")
        self.assertEqual(self.bridge.adopted, [])
        self.assertEqual(self.chooser._armed, "piv")

    def test_second_click_adopts_through_ceremony_path(self):
        self._arm_click("piv")
        self.chooser._armed = "piv"
        # the second click — the one that means it
        self.chooser._arm_or_choose("piv", _FakeBtn(), None,
                                    {"hex": "#4E9FE5"})
        self.assertEqual(self.bridge.adopted, ["piv"])
        # and NEVER through the costume path
        self.assertEqual(self.bridge.costumed, [])

    def test_armed_state_does_not_leak_across_close(self):
        self._arm_click("que")
        self.chooser.close_window()
        self.assertIsNone(self.chooser._armed)

    def test_switching_species_rearms_not_adopts(self):
        self._arm_click("que")
        self.chooser._arm_or_choose("piv", _FakeBtn(), None,
                                    {"hex": "#4E9FE5"})
        # hesitating between two of them is allowed — nothing written
        self.assertEqual(self.bridge.adopted, [])
        self.assertEqual(self.chooser._armed, "piv")


class _FakeBtn:
    def __init__(self):
        self.text = "choose"

    def configure(self, **kw):
        if "text" in kw:
            self.text = kw["text"]


if __name__ == "__main__":
    unittest.main()
