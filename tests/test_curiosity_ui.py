"""UI tests for the Curiosity/Stardust Nest views + Curiosity Inspector.

Tk is exercised for real when a display session exists (the app's own
platform); everything skips cleanly elsewhere. The fake bridge records
every mutation so the tests can assert the views only ever speak the
SettingsBridge contract — and that no screen text or raw OCR numbers
ever reach a widget.
"""
from __future__ import annotations

import sys
import time
import unittest
from unittest.mock import patch

from diffy.curiosity.settings import normalize_curiosity
from diffy.stardust.settings import normalize_stardust
from diffy.ui.control_nest import NAV_GROUPS, ControlNest
from diffy.ui.curiosity_inspector import CuriosityInspector, _imp_line
from diffy.ui.ui_host import UIHost
from diffy.ui import nest_theme as T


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

INSPECTOR_DATA = {
    "enabled": True, "state": "investigate", "mode": "investigate",
    "emotion": "wonder", "now": 100.0,
    "status": "Curious about magnitude (investigate).",
    "target": {
        "cid": "magnitude:number-slot-3", "category": "magnitude",
        "score": 0.72, "confidence": 0.81,
        "components": {"novelty": 0.4, "magnitude": 0.9, "context": 0.5,
                       "predicted": 0.0, "cursor": 0.1},
        "weights": {"novelty": 0.25, "magnitude": 0.25, "context": 0.2,
                    "predicted": 0.2, "cursor": 0.1},
        "eligible": True, "reason": "",
    },
    "gates": {"watch": True, "excluded_regions": 2, "excluded_apps": 1},
    "impressions": [
        {"t": 88.0, "category": "magnitude", "kind": "jump",
         "emotion": "wonder", "score": 0.7, "confidence": 0.8,
         "mode": "investigate", "outcome": "arrived", "prediction": "",
         "ratio": 2.4, "cid": "magnitude:number-slot-3",
         "rect": (500, 300, 700, 340),
         "raw_text": "1234567"},      # private: must never reach a widget
        {"t": 60.0, "category": "novelty", "kind": "novelty",
         "emotion": "investigation", "score": 0.5, "confidence": 0.6,
         "mode": "glance", "outcome": "done", "prediction": "",
         "ratio": 0.0, "cid": "novelty:win-9", "rect": (0, 0, 300, 200)},
        {"t": 40.0, "category": "prediction", "kind": "prediction",
         "emotion": "anticipation", "score": 0.4, "confidence": 0.5,
         "mode": "glance", "outcome": "missed", "prediction": "a guess",
         "ratio": 0.0, "cid": "prediction:cursor", "rect": None},
    ],
    "affinities": [
        {"key": "cat:magnitude", "value": 0.42, "evidence": 7,
         "updated": 90.0, "label": "magnitude"},
        {"key": "cat:cursor", "value": -0.3, "evidence": 3,
         "updated": 80.0, "label": "cursor"},
    ],
    "habituated": [
        {"cid": "novelty:win-9", "factor": 0.6},
        {"cid": "motion:clock", "factor": 0.4},
    ],
    "predictor": {"hits": 3, "misses": 5},
    "perception": {"watch": True, "cells": 1200, "frames": 40,
                   "ocr_observes": 9, "status": "ok"},
    "number_slots": 3, "candidates": 7, "persist": False,
    "sampler": {"fps": 1.4, "capture_ms_avg": 42.0, "duty": 0.021,
                "status": "ok"},
    "ocr": {"status": "ok", "queued": 0, "in_flight": False,
            "latency_ms": 39.5, "reads_min": 6},
    "stardust": {"live": 120, "cap": 320, "residue": 2,
                 "constellations": 1, "render_ms_avg": 1.8,
                 "emitted_per_s": 30.0},
}


class FakeBridge:
    """Every method the new views read, recording every call."""

    can_revert_surprise = False        # property on the real bridge

    def __init__(self, snap=None, inspector_data=None):
        self.snap = snap or {}
        self.inspector_data = inspector_data or {}
        self.calls = []
        self._ver = 1

    # ------------------------------------------------------ plumbing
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

    # ------------------------------------------------------ curiosity
    def set_curiosity(self, key, value):
        self.calls.append(("set_curiosity", key, value))
        self._write("curiosity", key, value)
        return value

    def preview_curiosity(self, key, value):
        self.calls.append(("preview_curiosity", key, value))
        return value

    def commit_curiosity(self, key, value):
        self.calls.append(("commit_curiosity", key, value))
        self._write("curiosity", key, value)
        return value

    def apply_curiosity_preset(self, name):
        self.calls.append(("apply_curiosity_preset", name))
        self._write("curiosity", "preset", name)
        return True

    def curiosity_feedback(self, action, cid=None):
        self.calls.append(("curiosity_feedback", action, cid))
        return True

    def add_curiosity_exclusion_app(self, app_id=None):
        self.calls.append(("add_curiosity_exclusion_app", app_id))
        return True

    def remove_curiosity_exclusion(self, kind, index):
        self.calls.append(("remove_curiosity_exclusion", kind, index))
        return True

    def open_curiosity_inspector(self):
        self.calls.append(("open_curiosity_inspector",))
        return None

    def curiosity_inspector(self):
        self.calls.append(("curiosity_inspector",))
        return dict(self.inspector_data)

    # ---------------------------------------------------------- home
    def set_home(self, key, value):
        self.calls.append(("set_home", key, value))
        self._write("home", key, value)
        return value

    def pause_home(self, paused=True):
        self.calls.append(("pause_home", paused))
        self._write("home", "paused", bool(paused))
        return bool(paused)

    def forget_home(self):
        self.calls.append(("forget_home",))
        self.snap["home"] = {}
        return True

    def home_data(self):
        self.calls.append(("home_data",))
        return dict(self.inspector_data)

    def open_home_map(self):
        self.calls.append(("open_home_map",))
        return None

    # ------------------------------------------------------ stardust
    def set_stardust(self, key, value):
        self.calls.append(("set_stardust", key, value))
        self._write("stardust", key, value)
        return value

    def preview_stardust(self, key, value):
        self.calls.append(("preview_stardust", key, value))
        return value

    def commit_stardust(self, key, value):
        self.calls.append(("commit_stardust", key, value))
        self._write("stardust", key, value)
        return value

    def stardust_preview(self, kind):
        self.calls.append(("stardust_preview", kind))
        return True


def _snap(**kw):
    cur = normalize_curiosity({})
    sd = normalize_stardust({})
    base = {"curiosity": cur, "stardust": sd,
            "journal_enabled": True, "reduce_motion": "auto"}
    base.update(kw)
    cur.setdefault("status", "Curious about window changes.")
    sd.setdefault("stats", {"live": 5, "cap": 320, "residue": 1,
                            "constellations": 0, "render_ms_avg": 0.9})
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


def _find_text(widget, text):
    found = []
    for w in widget.winfo_children():
        try:
            if w.cget("text") == text:
                found.append(w)
        except Exception:
            pass
        found.extend(_find_text(w, text))
    return found


@unittest.skipUnless(TK, "needs a Tk-capable Windows session")
class NestCuriosityUITests(unittest.TestCase):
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

    def test_curiosity_view_builds_and_syncs(self):
        self.nest._show("curiosity")
        self._resync()
        w = self.nest._w
        for key in ("seg_cur_preset", "tog_cur_enabled", "cur_status",
                    "tog_cur_watch", "tog_cur_numbers", "tog_cur_games",
                    "tog_cur_learning", "tog_cur_persist",
                    "tog_cur_journal", "tog_cur_investigate",
                    "scale_cur_intensity", "scale_cur_balance",
                    "scale_cur_frequency", "scale_cur_cooldown"):
            self.assertIsNotNone(w.get(key), key)
        for k in ("novelty", "magnitude", "context", "predicted",
                  "cursor"):
            self.assertIsNotNone(w.get(f"scale_cur_w_{k}"), k)
        for k in ("numbers", "novelty", "prediction"):
            self.assertIsNotNone(w.get(f"scale_cur_s_{k}"), k)

    def test_curiosity_sync_custom_preset_and_exclusions(self):
        snap = _snap()
        snap["curiosity"]["preset"] = "custom"
        snap["curiosity"]["exclusions"] = {
            "apps": ["code.exe", "slack.exe"],
            "regions": [[100, 100, 740, 300]]}
        self.bridge.snap = snap
        self.nest._show("curiosity")
        self._resync()
        desc = self.nest._w["cur_preset_desc"].cget("text")
        self.assertIn("Hand-tuned", desc)
        texts = " ".join(_all_texts(self.nest._shell))
        self.assertIn("code.exe", texts)
        self.assertIn("640×200 at (100, 100)", texts)
        # remove × routes to the bridge — scoped to the exclusions wrap
        # (the window chrome has its own ✕ close button)
        xs = _find_text(self.nest._excl_wrap, "✕")
        self.assertTrue(xs)
        xs[0].event_generate("<Button-1>")
        self.assertIn(("remove_curiosity_exclusion", "apps", 0),
                      self.bridge.calls)

    def test_curiosity_watch_off_dims_numbers_row(self):
        self.nest._show("curiosity")
        self._resync()
        title_lbl, _ = self.nest._w["labels_cur_numbers"]
        self.assertEqual(title_lbl.cget("fg"), T.C_MUTED)
        self.bridge.snap["curiosity"]["screen"]["watch"] = True
        self.bridge.snap["curiosity"]["screen"]["numbers"] = True
        self._resync()
        self.assertEqual(title_lbl.cget("fg"), T.C_TEXT)

    def test_curiosity_master_toggle_and_sliders(self):
        self.nest._show("curiosity")
        self._resync()
        self.nest._w["tog_cur_enabled"].event_generate("<Button-1>")
        self.assertIn(("set_curiosity", "enabled", False),
                      self.bridge.calls)
        # slider preview fires on move, commit only on release
        sl = self.nest._w["scale_cur_intensity"]
        sl._var.set(0.9)
        sl._moved(0)
        self.assertIn(("preview_curiosity", "intensity", 0.9),
                      self.bridge.calls)
        self.assertNotIn(("commit_curiosity", "intensity", 0.9),
                         self.bridge.calls)
        sl._release(None)
        self.assertIn(("commit_curiosity", "intensity", 0.9),
                      self.bridge.calls)
        # Seg pick applies a preset through the bridge
        seg = self.nest._w["seg_cur_preset"]
        seg._pick("observer")
        self.assertIn(("apply_curiosity_preset", "observer"),
                      self.bridge.calls)

    def test_stardust_view_builds_and_syncs(self):
        self.nest._show("stardust")
        self._resync()
        w = self.nest._w
        self.assertIsNotNone(w.get("tog_sd_enabled"))
        self.assertIsNotNone(w.get("seg_sd_quality"))
        for k in ("density", "size", "lifetime", "glow", "trail",
                  "bursts"):
            self.assertIsNotNone(w.get(f"scale_sd_{k}"), k)
        line = w["sd_stats"].cget("text")
        self.assertIn("5/320 particles", line)
        # playground buttons fire previews through the bridge
        btns = _find_text(self.nest._shell, "Wonder")
        self.assertTrue(btns)
        btns[0].event_generate("<Button-1>")
        self.assertIn(("stardust_preview", "wonder"),
                      self.bridge.calls)

    def test_five_entry_seg_fits_panel(self):
        self.nest._show("stardust")
        self.nest.win.update_idletasks()
        from diffy.ui.cosmotech import Seg
        segs = []
        stack = [self.nest._shell]
        while stack:
            w = stack.pop()
            if isinstance(w, Seg):
                segs.append(w)
            stack.extend(w.winfo_children())
        self.assertTrue(segs)
        budget = self.nest._u(384 - 28)
        for s in segs:
            self.assertLessEqual(s.winfo_reqwidth(), budget)


@unittest.skipUnless(TK, "needs a Tk-capable Windows session")
class InspectorUITests(unittest.TestCase):
    def setUp(self):
        self.host = UIHost()
        self.bridge = FakeBridge(
            snap=_snap(), inspector_data=dict(INSPECTOR_DATA))
        self.insp = CuriosityInspector(self.host, self.bridge)
        self.host.register(self.insp)
        self.insp.open()
        self.host.pump(time.perf_counter())
        self.host.pump(time.perf_counter() + 0.01)

    def tearDown(self):
        self.insp.close_window()
        self.host.shutdown()

    def test_refresh_twice_populates_sections(self):
        self.insp.refresh()
        self.insp.refresh()          # second pass must rebuild cleanly
        texts = " ".join(_all_texts(self.insp._body))
        for needle in ("RIGHT NOW", "RECENT DISCOVERIES",
                       "WHAT IT LIKES", "GETTING USED TO",
                       "NEXT-GLANCE", "PERCEPTION", "STARDUST",
                       "magnitude", "wonder", "about 2.4×"):
            self.assertIn(needle, texts)

    def _pump(self):
        self.host.pump(time.perf_counter())
        self.host.pump(time.perf_counter() + 0.01)

    def test_buttons_route_feedback_with_cid(self):
        self.insp.refresh()
        self._pump()               # map the rebuilt rows for events
        more = _find_text(self.insp._body, "More")
        less = _find_text(self.insp._body, "Less")
        ignore = _find_text(self.insp._body, "Ignore")
        self.assertTrue(more and less and ignore)
        more[0].event_generate("<Button-1>")
        less[0].event_generate("<Button-1>")
        ignore[0].event_generate("<Button-1>")
        acts = [c for c in self.bridge.calls
                if c[0] == "curiosity_feedback"]
        self.assertIn(("curiosity_feedback", "more",
                       "magnitude:number-slot-3"), acts)
        self.assertIn(("curiosity_feedback", "less",
                       "magnitude:number-slot-3"), acts)
        self.assertIn(("curiosity_feedback", "ignore_region",
                       "magnitude:number-slot-3"), acts)
        forget = _find_text(self.insp._body, "Forget")
        self.assertTrue(forget)
        forget[0].event_generate("<Button-1>")
        self.assertIn(("curiosity_feedback", "forget",
                       "cat:magnitude"), self.bridge.calls)

    def test_reset_learning_confirms_then_fires(self):
        self.insp.refresh()
        with patch("diffy.ui.curiosity_inspector.messagebox"
                   ".askyesno", return_value=True) as ask:
            self.insp._reset_learning()
        self.assertTrue(ask.called)
        self.assertIn(("curiosity_feedback", "reset", None),
                      self.bridge.calls)
        self.bridge.calls.clear()
        with patch("diffy.ui.curiosity_inspector.messagebox"
                   ".askyesno", return_value=False):
            self.insp._reset_learning()
        self.assertNotIn(("curiosity_feedback", "reset", None),
                         self.bridge.calls)

    def test_no_raw_values_reach_widgets(self):
        self.insp.refresh()
        joined = " ".join(_all_texts(self.insp._body))
        self.assertNotIn("1234567", joined)
        self.assertNotIn("raw_text", joined)

    def test_imp_line_never_leaks_private_fields(self):
        line = _imp_line(INSPECTOR_DATA["impressions"][0], 100.0)
        self.assertIn("about 2.4×", line)
        self.assertNotIn("1234567", line)


class NavStructureTests(unittest.TestCase):
    """Pure-constant checks — no Tk needed anywhere."""

    def test_new_tabs_in_right_hubs(self):
        groups = {g[0]: g[4] for g in NAV_GROUPS}
        creature = groups["creature"]
        senses = groups["senses"]
        self.assertEqual(creature[2][0], "stardust")   # after Trails
        self.assertEqual(creature[1][0], "trails")
        self.assertEqual(senses[-1][0], "curiosity")   # after Noticing
        self.assertEqual(senses[-2][0], "awareness")


if __name__ == "__main__":
    unittest.main()
