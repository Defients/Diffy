"""App wiring for DCE curiosity (SPEC §13): event routing, setters,
journal drain — all with fake brain/stardust objects, no windows."""

from __future__ import annotations

from collections import deque
import os
from types import SimpleNamespace
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from diffy.app import DiffyApp
from diffy.curiosity.events import (CuriosityEvent, BURST,
                                    CONSTELLATION, EMOTION, IMPULSE,
                                    RESIDUE, SELECTED)


class _Cfg:
    """Dot-key config stand-in — same shape as test_exchange's."""

    def __init__(self, data=None):
        self.data = dict(data or {})
        self.saved = 0

    def get(self, dotted, default=None):
        node = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted, value):
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value

    def save(self):
        self.saved += 1


class _Brain:
    def __init__(self):
        self.attends = []
        self.curiosity_done = deque(maxlen=8)
        self.state = SimpleNamespace(name="WANDER")
        self.ctx = SimpleNamespace(energy=1.0)

    def attend(self, point, salience, mode, kind="", cid=""):
        self.attends.append((tuple(point), salience, mode, kind, cid))
        return True

    def busy_embodied(self):
        return False

    def exchange_open(self):
        return False


class _Body:
    center = np.array([800.0, 500.0])
    speed = 0.0


class _Sim:
    def __init__(self):
        self.brain = _Brain()
        self.body = _Body()
        self.last_percept = SimpleNamespace(
            cursor_pos=None, cursor_vel=None, user_idle_s=0.0)


class _SD:
    """Fake StardustEngine — records every expression call."""

    def __init__(self):
        self.calls = []
        self.activity_strength = 0.3

    def burst(self, *a, **k):
        self.calls.append(("burst", a, k))

    def residue(self, *a, **k):
        self.calls.append(("residue", a, k))

    def constellation(self, *a, **k):
        self.calls.append(("constellation", a, k))

    def set_activity(self, *a, **k):
        self.calls.append(("set_activity", a, k))

    def clear(self):
        self.calls.append(("clear", (), {}))

    def _settings(self):
        return {}


class _R:
    """Rect-shaped enough for routing (left/top/right/bottom attrs)."""

    def __init__(self, l, t, r, b):
        self.left, self.top, self.right, self.bottom = l, t, r, b


def _app(cfg=None, sim=True, sd=True, spatial=None):
    app = DiffyApp.__new__(DiffyApp)
    app.cfg = cfg if cfg is not None else _Cfg()
    app.sim = _Sim() if sim else None
    app.stardust = _SD() if sd else None
    app.curiosity = None
    app.difference = None
    app.spatial = None
    app.games = None
    app.paused = False
    app.hidden = False
    app.awareness = None
    app.overlay = None
    app.trail_overlay = None
    app.ui_host = SimpleNamespace(owned_hwnds=lambda: ())
    app.settings_version = 0
    app._sd_error_count = 0
    app._sd_suppress = False
    app._sd_reduced = False
    app._sd_flags_next = 0.0
    app._sd_decay_emotion = "investigation"
    app._cur_spatial = spatial
    app._excl_sig = None
    return app


class TestRouting(unittest.TestCase):
    def test_impulse_calls_attend_with_mode(self):
        app = _app()
        ev = CuriosityEvent(topic=IMPULSE, t=0.0, pos=(300.0, 220.0),
                            category="novelty", salience=0.7,
                            confidence=0.9, cid="c1",
                            detail={"mode": "study"})
        app._route_curiosity_events([ev], 0.0)
        self.assertEqual(len(app.sim.brain.attends), 1)
        pt, sal, mode, kind, cid = app.sim.brain.attends[0]
        self.assertEqual(pt, (300.0, 220.0))
        self.assertEqual(mode, "study")
        self.assertEqual(kind, "novelty")
        self.assertEqual(cid, "c1")

    def test_selected_perk_burst_at_creature(self):
        app = _app()
        ev = CuriosityEvent(topic=SELECTED, t=0.0, pos=(1200, 900),
                            emotion="wonder", salience=0.8,
                            confidence=0.5, cid="c2")
        app._route_curiosity_events([ev], 0.0)
        burst = [c for c in app.stardust.calls if c[0] == "burst"]
        self.assertEqual(len(burst), 1)
        _name, a, _k = burst[0]
        self.assertEqual(a[0], "wonder")
        self.assertEqual(a[1], (800.0, 500.0))       # the creature
        self.assertAlmostEqual(a[2], 0.3 * 0.8)      # 0.3 * salience
        self.assertAlmostEqual(a[3], 0.5)

    def test_far_burst_relocates_near_creature(self):
        app = _app()
        ev = CuriosityEvent(topic=BURST, t=0.0, pos=(2400.0, 500.0),
                            emotion="wonder", salience=0.9,
                            confidence=0.9)
        app._route_curiosity_events([ev], 0.0)
        burst = app.stardust.calls[0]
        pos = burst[1][1]
        d = np.hypot(pos[0] - 800.0, pos[1] - 500.0)
        self.assertAlmostEqual(d, 90.0, places=3)
        self.assertGreater(pos[0], 800.0)            # toward the target

    def test_near_burst_stays_at_target(self):
        app = _app()
        ev = CuriosityEvent(topic=BURST, t=0.0, pos=(900.0, 520.0),
                            emotion="wonder", salience=0.9,
                            confidence=0.9)
        app._route_curiosity_events([ev], 0.0)
        pos = app.stardust.calls[0][1][1]
        self.assertEqual(pos, (900.0, 520.0))

    def test_residue_anchors_to_containing_window(self):
        win = (100.0, 100.0, 900.0, 700.0)
        snap = SimpleNamespace(windows=[_R(*win)], focused=None)
        app = _app(spatial=snap)
        ev = CuriosityEvent(topic=RESIDUE, t=0.0,
                            rect=(200.0, 300.0, 420.0, 380.0),
                            emotion="satisfaction", salience=0.7)
        app._route_curiosity_events([ev], 0.0)
        res = app.stardust.calls[0]
        self.assertEqual(res[0], "residue")
        self.assertEqual(res[2]["anchor"], win)

    def test_constellation_and_emotion(self):
        app = _app()
        pts = [(100.0, 100.0), (200.0, 150.0), (300.0, 120.0)]
        app._route_curiosity_events([
            CuriosityEvent(topic=CONSTELLATION, t=0.0,
                           detail={"points": pts,
                                   "strengths": [1.0, 0.8, 0.5]}),
            CuriosityEvent(topic=EMOTION, t=0.0, emotion="rest"),
        ], 0.0)
        kinds = [c[0] for c in app.stardust.calls]
        self.assertIn("constellation", kinds)
        self.assertIn("set_activity", kinds)
        con = [c for c in app.stardust.calls
               if c[0] == "constellation"][0]
        self.assertEqual(list(con[1][0]), pts)
        self.assertEqual(con[1][1], [1.0, 0.8, 0.5])
        act = [c for c in app.stardust.calls
               if c[0] == "set_activity"][0]
        self.assertEqual(act[1], ("rest", 1.0))

    def test_preview_events_never_reach_brain(self):
        app = _app()
        events = [
            CuriosityEvent(topic=IMPULSE, t=0.0, pos=(1, 2),
                           salience=0.9, preview=True,
                           detail={"mode": "investigate"}),
            CuriosityEvent(topic=BURST, t=0.0, pos=(100, 100),
                           salience=0.9, preview=True),
            CuriosityEvent(topic=SELECTED, t=0.0, preview=True),
        ]
        app._route_curiosity_events(events, 0.0)
        self.assertEqual(app.sim.brain.attends, [])
        kinds = [c[0] for c in app.stardust.calls]
        self.assertEqual(kinds.count("burst"), 2)

    def test_no_brain_no_crash(self):
        app = _app(sim=False)
        ev = CuriosityEvent(topic=IMPULSE, t=0.0, pos=(1, 2),
                            salience=0.5, detail={"mode": "glance"})
        app._route_curiosity_events([ev], 0.0)      # must not raise


class TestSetters(unittest.TestCase):
    def test_set_curiosity_dotted_and_custom(self):
        app = _app()
        out = app.set_curiosity("weights.novelty", 0.9)
        self.assertEqual(out, 0.9)
        cur = app.cfg.data["curiosity"]
        self.assertEqual(cur["weights"]["novelty"], 0.9)
        self.assertEqual(cur["preset"], "custom")
        self.assertEqual(app.cfg.saved, 1)
        self.assertGreaterEqual(app.settings_version, 1)

    def test_set_curiosity_screen_keeps_preset(self):
        app = _app()
        app.set_curiosity("screen.watch", True)
        cur = app.cfg.data["curiosity"]
        self.assertTrue(cur["screen"]["watch"])
        self.assertEqual(cur["preset"], "companion")   # not "custom"

    def test_set_curiosity_rejects_unknown(self):
        app = _app()
        self.assertFalse(app.set_curiosity("bogus.knob", 1))
        self.assertFalse(app.set_curiosity("weights.bogus", 1))
        self.assertFalse(app.set_curiosity("enabled_nope", True))

    def test_apply_curiosity_preset(self):
        app = _app()
        self.assertTrue(app.apply_curiosity_preset("explorer"))
        cur = app.cfg.data["curiosity"]
        self.assertEqual(cur["preset"], "explorer")
        self.assertEqual(cur["intensity"], 0.85)
        self.assertFalse(app.apply_curiosity_preset("bogus"))

    def test_set_stardust_clamps_and_palettes(self):
        app = _app()
        self.assertEqual(app.set_stardust("density", 5.0), 1.0)
        self.assertEqual(app.cfg.data["stardust"]["density"], 1.0)
        out = app.set_stardust("palettes.wonder", ["#ff0000", "#00ff00"])
        self.assertEqual(out, ["#ff0000", "#00ff00"])
        self.assertFalse(app.set_stardust("bogus", 1))

    def test_ignore_region_persists(self):
        app = _app()
        eng = SimpleNamespace(
            last_ignored=(10.0, 20.0, 300.0, 200.0),
            feedback=lambda action, cid=None: None)
        app.curiosity = eng
        app.curiosity_feedback("ignore_region", cid="c9")
        regions = app.cfg.data["curiosity"]["exclusions"]["regions"]
        self.assertIn([10.0, 20.0, 300.0, 200.0],
                      [list(r) for r in regions])

    def test_exclusion_app_add_remove(self):
        app = _app()
        self.assertTrue(app.add_curiosity_exclusion_app(
            "C:\\Tools\\MyEditor.exe"))
        apps = app.cfg.data["curiosity"]["exclusions"]["apps"]
        self.assertEqual(len(apps), 1)
        self.assertTrue(app.remove_curiosity_exclusion("apps", 0))
        self.assertEqual(
            app.cfg.data["curiosity"]["exclusions"]["apps"], [])
        self.assertFalse(app.remove_curiosity_exclusion("apps", 3))
        self.assertFalse(app.remove_curiosity_exclusion("bogus", 0))

    def test_stardust_preview(self):
        app = _app()
        self.assertTrue(app.stardust_preview("wonder"))
        self.assertTrue(app.stardust_preview("residue"))
        self.assertTrue(app.stardust_preview("constellation"))
        self.assertFalse(app.stardust_preview("bogus"))
        kinds = [c[0] for c in app.stardust.calls]
        self.assertEqual(kinds,
                         ["burst", "residue", "constellation"])
        burst = app.stardust.calls[0]
        self.assertTrue(burst[2].get("preview"))
        self.assertEqual(burst[1][1], (800.0, 500.0))


class TestJournalDrain(unittest.TestCase):
    def test_drain_writes_with_retention(self):
        app = _app(cfg=_Cfg({"diffy": {"journal_days": 21}}))
        entries = deque([{"category": "curiosity_novelty",
                          "observation": "it noticed something"}])
        app.curiosity = SimpleNamespace(journal_out=entries)
        added = []
        app.difference = SimpleNamespace(
            journal_store=SimpleNamespace(
                add=lambda e, now, retention_days: added.append(
                    (e, retention_days))))
        app._drain_curiosity_journal()
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0][0]["category"], "curiosity_novelty")
        self.assertEqual(added[0][1], 21)
        self.assertEqual(len(entries), 0)

    def test_drain_noop_without_engine(self):
        app = _app()
        app.curiosity = None
        app._drain_curiosity_journal()             # must not raise

    def test_journal_enabled_reads_cfg(self):
        # the same binding setup() installs on the engine
        app = _app(cfg=_Cfg({"diffy": {"journal_enabled": False}}))
        bound = lambda: bool(app.cfg.get("diffy.journal_enabled"))
        self.assertFalse(bound())
        app.cfg.set("diffy.journal_enabled", True)
        self.assertTrue(bound())


if __name__ == "__main__":
    unittest.main()
