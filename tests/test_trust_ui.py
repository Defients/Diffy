"""UI tests for the Trust Ledger Nest page.

Same harness as the curiosity UI tests: Tk for real when a session
exists, skips cleanly elsewhere. The assertions that matter: the page
builds and syncs, every toggle routes through the SettingsBridge
contract, private payload keys never reach a widget, and the file
audit renders honest rows.
"""
from __future__ import annotations

import sys
import unittest

from diffy.curiosity.settings import normalize_curiosity
from diffy.experience.settings import normalize_experience
from diffy.ui.control_nest import ControlNest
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


def _snap(**kw):
    cur = normalize_curiosity({})
    xp = normalize_experience({})
    base = {"curiosity": cur, "experience": xp,
            "creature": {"available": True, "adopted": False,
                         "species": None, "name": "Dïffy", "age": 0.0},
            "journal_enabled": True, "reduce_motion": "auto"}
    xp["stats"] = {"entries": 4, "milestones": 1, "motifs": 2}
    base.update(kw)
    return base


def _all_texts(widget):
    out = []
    for w in widget.winfo_children():
        try:
            txt = w.cget("text")
            if txt:
                out.append(txt)
        except Exception:
            pass
        out.extend(_all_texts(w))
    return out


class FakeBridge:
    can_revert_surprise = False

    def __init__(self, snap=None):
        self.snap = snap or {}
        self.calls = []
        self._ver = 1
        self.xp_entries = []

    def get(self, dotted, default=None):
        node = self.snap
        for p in str(dotted).split("."):
            if not isinstance(node, dict):
                return default
            node = node.get(p)
        return default if node is None else node

    def version(self):
        return self._ver

    def snapshot(self):
        return dict(self.snap)

    def _write(self, section, dotkey, value):
        node = self.snap.setdefault(section, {})
        parts = str(dotkey).split(".")
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = value
        self._ver += 1

    # ------------------------------------------------------ experience
    def set_experience(self, key, value):
        self.calls.append(("set_experience", key, value))
        self._write("experience", key, value)
        return value

    def forget_experience(self):
        self.calls.append(("forget_experience",))
        return True

    def experience_data(self):
        self.calls.append(("experience_data",))
        return {"available": True, "entries": list(self.xp_entries),
                "stats": {"entries": len(self.xp_entries),
                          "milestones": 0, "motifs": 0},
                "treasury": [], "milestones": []}

    def creature_data(self):
        self.calls.append(("creature_data",))
        return dict(self.snap.get("creature") or {})

    def data_files(self):
        self.calls.append(("data_files",))
        return [
            {"name": "config.json", "present": True, "size": 2048,
             "blurb": "Your settings."},
            {"name": "experience.json", "present": True, "size": 512,
             "blurb": "Its autobiographical memory."},
            {"name": "home.json", "present": False, "size": 0,
             "blurb": "never written"},
        ]

    # ------------------------------------------------------ awareness
    def toggle_permission(self, name):
        self.calls.append(("toggle_permission", name))
        key = f"{name}"
        self.snap[key] = not self.snap.get(key, False)
        self._ver += 1
        return True

    def toggle_spatial(self):
        self.calls.append(("toggle_spatial",))
        self.snap["spatial"] = not self.snap.get("spatial", True)
        self._ver += 1
        return True

    def toggle_ears(self):
        self.calls.append(("toggle_ears",))
        self.snap["ears"] = not self.snap.get("ears", False)
        self._ver += 1
        return True

    def toggle_ears_music(self):
        self.calls.append(("toggle_ears_music",))
        self.snap["ears_music"] = not self.snap.get("ears_music", False)
        self._ver += 1
        return True

    def toggle_games(self):
        self.calls.append(("toggle_games",))
    def toggle_presentation(self):
        self.calls.append(("toggle_presentation",))
        return False
    def toggle_capture(self):
        self.calls.append(("toggle_capture",))
        return False
    def toggle_events(self):
        self.calls.append(("toggle_events",))
        return False
    def events_token(self):
        return ""
    def set_capture_spec(self, **kw):
        self.calls.append(("set_capture_spec", kw))
        self.snap["games"] = not self.snap.get("games", False)
        self._ver += 1
        return True

    def set_curiosity(self, key, value):
        self.calls.append(("set_curiosity", key, value))
        self._write("curiosity", key, value)
        return value

    def open_config_folder(self):
        self.calls.append(("open_config_folder",))
        return None


@unittest.skipUnless(TK, "needs a Tk-capable Windows session")
class TrustLedgerUITests(unittest.TestCase):
    def setUp(self):
        self.host = UIHost()
        self.bridge = FakeBridge(snap=_snap())
        self.nest = ControlNest(self.bridge, self.host)
        self.nest.open_window(anchor=(960, 540))

    def tearDown(self):
        self.nest.close_window(interact=False)
        self.host.shutdown()

    def _resync(self):
        self.nest._seen_ver = -1
        self.nest._sync_if_stale()

    def test_trust_view_builds_and_syncs(self):
        self.nest._show("trust")
        self._resync()
        w = self.nest._w
        for key in ("tog_xp_enabled", "tog_xp_persist", "xp_stats",
                    "trust_creature", "trust_mind",
                    "tog_app_activity", "tog_idle_state", "tog_spatial",
                    "tog_cur_watch", "tog_cur_numbers", "tog_ears",
                    "tog_ears_music", "tog_games"):
            self.assertIsNotNone(w.get(key), key)

    def test_experience_toggles_route_through_bridge(self):
        self.nest._show("trust")
        self._resync()
        self.nest._w["tog_xp_enabled"].event_generate("<Button-1>")
        self.assertIn(("set_experience", "enabled", False),
                      self.bridge.calls)
        self.nest._w["tog_xp_persist"].event_generate("<Button-1>")
        self.assertIn(("set_experience", "persist", False),
                      self.bridge.calls)

    def test_permission_mirrors_route_through_bridge(self):
        self.nest._show("trust")
        self._resync()
        self.nest._w["tog_app_activity"].event_generate("<Button-1>")
        self.assertIn(("toggle_permission", "app_activity"),
                      self.bridge.calls)
        self.nest._w["tog_cur_watch"].event_generate("<Button-1>")
        self.assertIn(("set_curiosity", "screen.watch", True),
                      self.bridge.calls)

    def test_stats_line_is_honest(self):
        self.nest._show("trust")
        self._resync()
        text = self.nest._w["xp_stats"].cget("text")
        self.assertIn("4 moments", text)
        self.assertIn("1 of them milestones", text)

    def test_file_audit_renders_present_files_only(self):
        self.nest._show("trust")
        self._resync()
        texts = " ".join(_all_texts(self.nest._shell))
        self.assertIn("config.json", texts)
        self.assertIn("experience.json", texts)
        self.assertIn("2.0 KB", texts)
        self.assertNotIn("home.json", texts)   # absent — not invented

    def test_moments_list_shows_kinds_never_payloads(self):
        now = 1700000000.0
        import time as _t
        now = _t.time()
        self.bridge.xp_entries = [
            {"kind": "duet", "tier": "milestone",
             "first": True, "age": 300.0,
             "secret": "PRIVATE-PAYLOAD-MUST-NOT-RENDER"},
            {"kind": "pet", "tier": "episodic",
             "first": False, "age": 60.0},
        ]
        self.nest._show("trust")
        self._resync()
        texts = " ".join(_all_texts(self.nest._shell))
        self.assertIn("traded a line with the hand", texts)
        self.assertIn("the first time", texts)
        self.assertNotIn("PRIVATE-PAYLOAD-MUST-NOT-RENDER", texts)

    def test_creature_line_unadopted(self):
        self.nest._show("trust")
        self._resync()
        text = self.nest._w["trust_creature"].cget("text")
        self.assertIn("not yet anyone", text)

    def test_creature_line_adopted(self):
        snap = _snap()
        snap["creature"] = {"available": True, "adopted": True,
                            "species": "piv", "name": "Momo",
                            "age": 3 * 86400.0}
        self.bridge.snap = snap
        self.nest._show("trust")
        self._resync()
        text = self.nest._w["trust_creature"].cget("text")
        self.assertIn("Momo the Piv", text)
        self.assertIn("3 days", text)

    def test_mind_line_reports_screen_text_state(self):
        self.nest._show("trust")
        self._resync()
        text = self.nest._w["trust_mind"].cget("text")
        self.assertIn("off", text)


if __name__ == "__main__":
    unittest.main()
