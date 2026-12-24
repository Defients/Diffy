"""PROJECT HOME — the HomeMap place memory, five phases.

Core (P2): quantization and kind-prefixed cells, fond decay, bounds,
persistence (atomic, dirty-gated, sanitize-on-load), the privacy
contract (nothing raw ever lands in the map or the file), the no-rng
invariant, and the regard→home write seam.
Reads (P3): monitor-relative reprojection, best_anchor, the merged
place draw (session haunts + home anchors), the missing-spot glance,
and the opt-in familiar-window greeting.
Attachment (P4): return/pet/duet bond feeds through _home_note, and
home_warmth lifting the comfort baseline.
Visibility (P5): describe()/home_data inspectability and the bridge
pass-throughs behind the Nest Home Map page.
"""

import json
import math
import os
import shutil
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffy.sim.home import (
    DEFAULT_HOME, HomeMap, normalize_home)
from diffy.sim.region import Rect, Region
from diffy.sim.regard import Regard
from diffy.sim.world import Sim
from diffy.sim.brain import Params, State
from diffy.sim.spatial import SpatialModel, SpatialSnapshot


def _clock(t0=1_700_000_000.0):
    """A manual clock — injectable so decay/gaps are deterministic."""
    state = {"t": t0}
    def clock():
        return state["t"]
    return clock, state


def _map(clock=None):
    return HomeMap(clock=clock)


class TestHomeCore(unittest.TestCase):
    def test_quantization_monitor_relative(self):
        m = _map()
        m.set_monitors([Rect(0, 0, 1920, 1080), Rect(1920, 0, 3840, 1080)])
        m.note("perch", 100.0, 100.0, 0.5)
        m.note("perch", 2000.0, 100.0, 0.5)
        keys = sorted(m.anchors)
        # monitor 0 cell (1,1), monitor 1 cell (0,1)
        self.assertEqual(keys, ["p:m0:1:1", "p:m1:0:1"])

    def test_quantization_fallback_global(self):
        m = _map()                      # no monitors registered
        m.note("haunt", 250.0, 350.0, 0.5)
        self.assertEqual(sorted(m.anchors), ["h:g:2:3"])

    def test_quantization_nearest_monitor_outside(self):
        m = _map()
        m.set_monitors([Rect(0, 0, 1920, 1080)])
        m.note("perch", -500.0, 100.0, 0.5)   # off-monitor → nearest
        self.assertEqual(sorted(m.anchors), ["p:m0:-6:1"])

    def test_kinds_share_a_cell(self):
        m = _map()
        for kind in ("perch", "haunt", "window"):
            m.note(kind, 100.0, 100.0, 0.5)
        self.assertEqual(sorted(m.anchors),
                         ["h:g:1:1", "p:g:1:1", "w:g:1:1"])

    def test_note_sanitizes_garbage(self):
        m = _map()
        for bad in (("perch", "x", 1.0, 0.5), ("perch", 1.0, "y", 0.5),
                    ("perch", float("nan"), 1.0, 0.5),
                    ("perch", float("inf"), 1.0, 0.5),
                    ("bogus", 1.0, 1.0, 0.5)):
            m.note(*bad)                    # must not raise
        self.assertEqual(m.anchors, {})
        # a weird weight coerces to zero — the cell itself still lands
        m.note("perch", 1.0, 1.0, "zzz")
        self.assertEqual(list(m.anchors), ["p:g:0:0"])

    def test_visit_episodes_and_fond(self):
        clock, st = _clock()
        m = _map(clock)
        m.note("perch", 100.0, 100.0, 0.5)
        row = m.anchors["p:g:1:1"]
        self.assertEqual(row["visits"], 1)
        f1 = row["fond"]
        st["t"] += 30.0                   # inside the episode gap
        m.note("perch", 100.0, 100.0, 0.5)
        self.assertEqual(m.anchors["p:g:1:1"]["visits"], 1)
        st["t"] += 7200.0                 # past the perch return gap
        m.note("perch", 100.0, 100.0, 0.5)
        row = m.anchors["p:g:1:1"]
        self.assertEqual(row["visits"], 2)
        self.assertGreater(row["fond"], f1)

    def test_fond_decays_and_evicts(self):
        clock, st = _clock()
        m = _map(clock)
        m.note("haunt", 100.0, 100.0, 0.4)
        st["t"] += 20.0 * 86400.0         # ~5 half-lives: gone
        m.sweep()
        self.assertEqual(m.anchors, {})

    def test_familiarity_reads_decayed(self):
        clock, st = _clock()
        m = _map(clock)
        m.note("perch", 100.0, 100.0, 0.5)
        fresh = m.familiarity(100.0, 100.0)
        self.assertGreater(fresh, 0.0)
        st["t"] += m.FOND_HALF_LIFE       # one half-life
        stale = m.familiarity(100.0, 100.0)
        self.assertAlmostEqual(stale, fresh * 0.5, places=4)

    def test_familiarity_kind_filter(self):
        m = _map()
        m.note("window", 100.0, 100.0, 1.0)
        self.assertEqual(m.familiarity(100.0, 100.0, kinds=("perch",)), 0.0)
        self.assertGreater(m.familiarity(100.0, 100.0), 0.0)

    def test_anchor_cap_evicts_weakest(self):
        m = _map()
        m.set_monitors([Rect(0, 0, 1920, 1080)])
        for i in range(m.MAX_ANCHORS):
            m.note("perch", (i % 20) * 96 + 10, (i // 20) * 96 + 10,
                   0.001 * (i + 1))       # increasing fond
        self.assertEqual(len(m.anchors), m.MAX_ANCHORS)
        m.note("perch", 1900.0, 1070.0, 900.0)  # a new strong favorite
        self.assertEqual(len(m.anchors), m.MAX_ANCHORS)
        # the weakest cell (fond ~0.004) is gone; the new one lives
        self.assertNotIn("p:m0:0:0", m.anchors)
        self.assertIn("p:m0:19:11", m.anchors)

    def test_disabled_and_paused(self):
        m = _map()
        m.enabled = False
        m.note("perch", 100.0, 100.0, 0.5)
        m.tick(1.0)
        m.note_rest()
        m.note_bond(0.3)
        self.assertEqual(m.anchors, {})
        self.assertEqual(m.days, {})
        self.assertEqual(m.bond, 0.0)
        self.assertEqual(m.familiarity(100.0, 100.0), 0.0)
        m.enabled = True
        m.paused = True
        m.note("perch", 100.0, 100.0, 0.5)
        m.tick(1.0)
        self.assertEqual(m.anchors, {})
        self.assertEqual(m.days, {})
        self.assertIsNone(m.familiar_anchor(100.0, 100.0))
        m.paused = False
        m.note("perch", 100.0, 100.0, 0.5)
        self.assertEqual(len(m.anchors), 1)

    def test_note_window_center_cell_only(self):
        m = _map()
        m.set_monitors([Rect(0, 0, 1920, 1080)])
        win = SimpleNamespace(left=600.0, top=200.0,
                              right=1000.0, bottom=600.0)
        m.note_window(win)                # center (800,400) → cell 8,4
        self.assertEqual(sorted(m.anchors), ["w:m0:8:4"])
        self.assertEqual(m.anchors["w:m0:8:4"]["k"], "window")

    def test_note_window_bad_rects(self):
        m = _map()
        for bad in (None, 5, "rect", object(), SimpleNamespace(),
                    (0.0, 0.0, 1.0)):
            m.note_window(bad)            # must not raise
        self.assertEqual(m.anchors, {})

    def test_day_log_and_rests(self):
        m = _map()
        m.tick(2.5)
        m.tick(1.5)
        m.note_rest()
        m.note_rest()
        day = m._today()
        self.assertIn(day, m.days)
        row = m.days[day]
        self.assertAlmostEqual(row["active_s"], 4.0)
        self.assertEqual(row["rests"], 2)
        self.assertEqual(row["duets"], 0)   # Phase 4 fields exist, zero

    def test_day_log_trim(self):
        m = _map()
        for i in range(m.MAX_DAYS + 5):
            m.days["y%04d" % i] = {"active_s": 1.0, "rests": 0,
                                   "duets": 0, "pets": 0}
        m._trim_days()
        self.assertLessEqual(len(m.days), m.MAX_DAYS)

    def test_bond_accrued_decays(self):
        clock, st = _clock()
        m = _map(clock)
        m.note_bond(0.6)
        self.assertAlmostEqual(m.bond_score(), 0.6, places=4)
        st["t"] += m.BOND_HALF_LIFE
        self.assertAlmostEqual(m.bond_score(), 0.3, places=4)
        m.fondness = False
        m.note_bond(0.5)
        self.assertAlmostEqual(m.bond_score(), 0.3, places=4)

    def test_no_rng_consumption(self):
        """Attaching a map and noting places must not touch sim rng."""
        region = Region([Rect(0, 0, 1920, 1080)])
        sim_a = Sim(region, seed=7)
        sim_b = Sim(Region([Rect(0, 0, 1920, 1080)]), seed=7)
        sim_a.home = HomeMap()
        for i in range(240):
            p = np.array([400.0 + i, 300.0])
            sim_a.brain.regard.settled_at(p, 0.5)
            sim_b.brain.regard.settled_at(p, 0.5)
        self.assertEqual(sim_a.rng.bit_generator.state,
                         sim_b.rng.bit_generator.state)
        self.assertGreater(len(sim_a.home.anchors), 0)
        self.assertGreater(len(sim_a.brain.regard.haunts), 0)


class TestHomePersistence(unittest.TestCase):
    def _tmp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(d, ignore_errors=True))
        return os.path.join(d, "home.json")

    def test_round_trip(self):
        path = self._tmp()
        m = HomeMap(path)
        m.set_monitors([Rect(0, 0, 1920, 1080)])
        m.note("perch", 400.0, 300.0, 0.6)
        m.note("haunt", 900.0, 500.0, 0.3)
        m.tick(3.0)
        m.note_rest()
        m.note_bond(0.4)
        m.flush()
        self.assertTrue(os.path.exists(path))
        m2 = HomeMap(path)
        m2.set_monitors([Rect(0, 0, 1920, 1080)])
        self.assertEqual(sorted(m2.anchors), sorted(m.anchors))
        a, b = m2.anchors["p:m0:4:3"], m.anchors["p:m0:4:3"]
        self.assertEqual(a["k"], "perch")
        self.assertAlmostEqual(a["fond"], b["fond"], places=3)
        self.assertEqual(a["visits"], b["visits"])
        self.assertEqual(m2.days[m2._today()]["rests"], 1)
        self.assertAlmostEqual(m2.bond_score(), m.bond_score(), places=2)

    def test_flush_dirty_gate(self):
        path = self._tmp()
        m = HomeMap(path)
        m.flush()                          # not dirty → no file
        self.assertFalse(os.path.exists(path))
        m.note("perch", 100.0, 100.0, 0.5)
        m.flush()
        self.assertTrue(os.path.exists(path))
        self.assertFalse(m.dirty)

    def test_persist_off_never_writes(self):
        path = self._tmp()
        m = HomeMap(path)
        m.persist = False
        m.note("perch", 100.0, 100.0, 0.5)
        m.flush()                          # memory works, disk silent
        self.assertTrue(m.dirty)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(len(m.anchors), 1)

    def test_forget_purges_file_and_state(self):
        path = self._tmp()
        m = HomeMap(path)
        m.note("perch", 100.0, 100.0, 0.5)
        m.tick(1.0)
        m.note_bond(0.5)
        m.flush()
        self.assertTrue(os.path.exists(path))
        m.forget()
        self.assertEqual(m.anchors, {})
        self.assertEqual(m.days, {})
        self.assertEqual(m.bond, 0.0)
        self.assertFalse(os.path.exists(path))

    def test_malformed_load_sanitizes(self):
        path = self._tmp()
        good = {"k": "perch", "fond": 0.5, "visits": 3,
                "last": 1.0, "born": 0.5}
        payload = {
            "schema": 1,
            "anchors": {
                "p:m0:1:1": good,
                "x" * 200: good,                    # key too long
                "p:m0:2:2": {"k": "nosuch", "fond": 0.5},   # bad kind
                "p:m0:3:3": {"k": "perch", "fond": "NaN x"},
                "p:m0:4:4": 42,                     # row not a dict
                "p:m0:5:5": {"k": "perch", "fond": 99.0,
                             "visits": 1e9, "last": "0", "born": 0.0},
            },
            "days": {
                "2024-01-01": {"active_s": 99.0, "rests": 2,
                               "duets": "x", "pets": 1e9},
                "bad-day-": {"active_s": 1.0},
                "2024-01-02": "junk",
            },
            "bond": 7.5,
            "bond_last": "not a number",
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        m = HomeMap(path)
        self.assertEqual(sorted(m.anchors), ["p:m0:1:1", "p:m0:5:5"])
        self.assertLessEqual(m.anchors["p:m0:5:5"]["fond"], 1.0)
        self.assertLessEqual(m.anchors["p:m0:5:5"]["visits"], 9999)
        self.assertIn("2024-01-01", m.days)
        self.assertNotIn("2024-01-02", m.days)
        self.assertEqual(m.days["2024-01-01"]["duets"], 0)
        self.assertLessEqual(m.days["2024-01-01"]["pets"], 9999)
        # bond + bond_last are an atomic pair — a corrupt timestamp
        # makes the stored bond undecayable, so both are dropped
        self.assertEqual(m.bond, 0.0)
        self.assertEqual(m._bond_last, 0.0)

    def test_corrupt_json_quarantined(self):
        path = self._tmp()
        with open(path, "w", encoding="utf-8") as f:
            f.write("{not json at all")
        m = HomeMap(path)
        self.assertEqual(m.anchors, {})      # degraded, not crashed
        self.assertFalse(m.dirty)
        # _load quarantines unreadable JSON by renaming it aside
        self.assertTrue(os.path.exists(path + ".unreadable"))

    def test_privacy_scan(self):
        """Persisted state contains only quantized keys, kinds,
        counts, and timestamps — no raw coords, titles, or text."""
        path = self._tmp()
        m = HomeMap(path)
        m.set_monitors([Rect(0, 0, 1920, 1080)])
        m.note("perch", 1234.7, 678.9, 0.8)
        m.note("haunt", 321.1, 987.6, 0.4)
        m.note_window(SimpleNamespace(left=600.0, top=200.0,
                                      right=1000.0, bottom=600.0))
        m.tick(1.0)
        m.flush()
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
        data = json.loads(raw)
        # every anchor key is a kind-prefixed abstract cell
        import re
        for key in data["anchors"]:
            self.assertRegex(key, r"^[phw]:[mg]-?\d+:-?\d+:-?\d+$")
        # no cell index is anywhere near raw pixel scale (≤ ~22 for a
        # 2160 px-tall monitor at 96 px cells; hard bound for sanity)
        for key, row in data["anchors"].items():
            self.assertIn(row["k"], ("perch", "haunt", "window"))
            # schema has no coordinate fields at all — cell indices in
            # the key, counts and times in the row; nothing else
            self.assertEqual(set(row), {"k", "fond", "visits",
                                        "last", "born"})
            self.assertLessEqual(row["fond"], 1.0)
            for tok in key.split(":")[1:]:
                tok = tok.lstrip("mg")
                if tok:
                    self.assertLessEqual(abs(int(tok)), 1000)
        # day rows hold counters only
        for row in data["days"].values():
            self.assertEqual(set(row), {"active_s", "rests",
                                        "duets", "pets"})


class TestHomeConfig(unittest.TestCase):
    def test_defaults_and_normalize(self):
        self.assertTrue(DEFAULT_HOME["enabled"])
        self.assertFalse(DEFAULT_HOME["windows_opt_in"])
        n = normalize_home({"enabled": False, "persist": "yes",
                            "windows_opt_in": 1, "extra": 5})
        self.assertEqual(n, {"enabled": False, "persist": True,
                             "windows_opt_in": False, "fondness": True})

    def test_config_merges_section(self):
        from diffy.config import Config
        cfg = Config(path=os.path.join(tempfile.mkdtemp(), "config.json"))
        self.assertIn("home", cfg.data)
        self.assertEqual(cfg.get("home.enabled"), True)
        self.assertEqual(cfg.get("home.windows_opt_in"), False)
        self.assertEqual(cfg.get("diffy.home"), True)


class TestHomeRegardSeam(unittest.TestCase):
    def test_settled_at_feeds_perch(self):
        r = Regard()
        r.home = _map()
        r.settled_at((400.0, 300.0), 0.55)
        self.assertIn("p:g:4:3", r.home.anchors)      # 400//96, 300//96

    def test_remember_rest_feeds_home(self):
        r = Regard()
        r.home = _map()
        r._remember(np.array([500.0, 500.0]), np.zeros(2),
                    "REST", 0.8, perched=True, rest_age=5.0, dt=0.5)
        self.assertIn("p:g:5:5", r.home.anchors)
        r._remember(np.array([600.0, 500.0]), np.zeros(2),
                    "REST", 0.8, perched=False, rest_age=5.0, dt=0.5)
        self.assertIn("h:g:6:5", r.home.anchors)

    def test_no_home_keeps_legacy(self):
        r = Regard()
        r.settled_at((400.0, 300.0), 0.55)   # home=None — no crash
        self.assertEqual(list(r.haunts), [(2, 1)])

    def test_home_fault_never_breaks_sim(self):
        class _Bad:
            def note(self, *a):
                raise RuntimeError("broken home")
        r = Regard()
        r.home = _Bad()
        r.settled_at((400.0, 300.0), 0.55)   # swallow the fault
        self.assertEqual(list(r.haunts), [(2, 1)])


class TestHomeApp(unittest.TestCase):
    """App-level controls on a stubbed DiffyApp (no Win32 needed)."""

    def _app(self):
        from diffy.app import DiffyApp
        app = DiffyApp.__new__(DiffyApp)
        app.home = HomeMap()
        app.sim = SimpleNamespace(
            brain=SimpleNamespace(
                regard=Regard(), state=SimpleNamespace(name="WANDER")))
        app.cfg = SimpleNamespace(data={"home": dict(DEFAULT_HOME)},
                                  get=lambda d, default=None:
                                      DEFAULT_HOME.get(d.split(".")[-1],
                                                       default),
                                  set=lambda *a: None,
                                  save=lambda: None)
        app._bump = lambda: None
        return app

    def test_set_home_rejects_unknown(self):
        app = self._app()
        self.assertFalse(app.set_home("bogus", True))

    def test_pause_and_forget(self):
        app = self._app()
        app.home.note("perch", 100.0, 100.0, 0.5)
        app.sim.brain.regard.haunts[(1, 2)] = 0.5
        self.assertTrue(app.pause_home(True))
        self.assertTrue(app.home.paused)
        app.home.note("perch", 200.0, 200.0, 0.5)
        self.assertEqual(len(app.home.anchors), 1)   # paused: no write
        self.assertTrue(app.forget_home())
        self.assertEqual(app.home.anchors, {})
        self.assertEqual(app.sim.brain.regard.haunts, {})


def _seed(home, key, kind, fond, visits=3):
    """Directly seat an anchor — tests the read/behavior path without
    simulating days of notes."""
    home.anchors[key] = {"k": kind, "fond": fond, "visits": visits,
                         "last": home.clock(), "born": 0.0}


REGION = Region([Rect(0, 0, 2560, 1440)])
WINDOWS = (Rect(420, 300, 1380, 920), Rect(1680, 220, 2380, 720))
WORK = (Rect(0, 0, 2560, 1400),)


class TestHomeAnchorPoints(unittest.TestCase):
    def test_anchor_point_reprojection(self):
        m = _map()
        m.set_monitors([Rect(0, 0, 1920, 1080), Rect(1920, 0, 3840, 1080)])
        self.assertEqual(m.anchor_point("p:m0:1:1"), (144.0, 144.0))
        self.assertEqual(m.anchor_point("h:m1:0:4"), (1968.0, 432.0))
        self.assertEqual(m.anchor_point("g:2:3"), (240.0, 336.0))
        # orphaned monitor index → unreachable, never a wrong point
        self.assertIsNone(m.anchor_point("p:m7:1:1"))
        self.assertIsNone(m.anchor_point("junk"))
        self.assertIsNone(m.anchor_point(42))

    def test_best_anchor_range_and_kind(self):
        m = _map()
        _seed(m, "p:g:1:1", "perch", 0.4)      # center (144,144)
        _seed(m, "h:g:2:2", "haunt", 0.9)      # center (240,240)
        _seed(m, "w:g:2:2", "window", 1.0)     # same cell, wrong kind
        _seed(m, "p:g:20:20", "perch", 1.0)    # far away
        hit = m.best_anchor(140.0, 140.0, 400.0, ("perch", "haunt"))
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], "h:g:2:2")    # strongest fond in range
        self.assertAlmostEqual(hit[1][0], 240.0)
        self.assertAlmostEqual(hit[2], 0.9)
        # windows never compete for a body pick
        hit = m.best_anchor(140.0, 140.0, 400.0, ("perch",))
        self.assertEqual(hit[0], "p:g:1:1")
        self.assertIsNone(m.best_anchor(140.0, 140.0, 4.0))  # 5.7 px away
        # a window-kind query reaches the greeting's own anchors
        hit = m.best_anchor(140.0, 140.0, 400.0, ("window",))
        self.assertEqual(hit[0], "w:g:2:2")


class TestHomePlaceMerge(unittest.TestCase):
    def test_place_target_session_only(self):
        r = Regard()
        r.settled_at((400.0, 300.0), 0.8)
        place = r.place_target((450.0, 300.0))
        self.assertIsNotNone(place)
        self.assertEqual(place[2], "session")
        self.assertAlmostEqual(place[1], 0.8, places=2)

    def test_place_target_home_draws(self):
        r = Regard()
        r.home = _map()
        _seed(r.home, "p:g:4:3", "perch", 0.4)   # (432,336), fond .4 → aff .8
        place = r.place_target((430.0, 330.0))
        self.assertIsNotNone(place)
        self.assertEqual(place[2], "home")
        self.assertAlmostEqual(place[1], 0.8, places=2)

    def test_place_target_fond_floor(self):
        r = Regard()
        r.home = _map()
        _seed(r.home, "p:g:4:3", "perch", 0.05)  # one visit — not yet a place
        self.assertIsNone(r.place_target((430.0, 330.0)))

    def test_place_target_stronger_wins(self):
        r = Regard()
        r.home = _map()
        r.settled_at((400.0, 300.0), 0.6)        # session aff .6
        _seed(r.home, "p:g:4:5", "perch", 0.4)   # aff .8 — wins
        place = r.place_target((410.0, 310.0))
        self.assertEqual(place[2], "home")
        _seed(r.home, "p:g:4:5", "perch", 0.2)   # aff .4 — session wins
        place = r.place_target((410.0, 310.0))
        self.assertEqual(place[2], "session")

    def test_haunt_target_still_a_pair(self):
        r = Regard()
        r.home = _map()
        _seed(r.home, "p:g:4:3", "perch", 0.4)
        pt, aff = r.haunt_target((430.0, 330.0))
        self.assertEqual((pt[0], pt[1]), (432.0, 336.0))
        self.assertAlmostEqual(aff, 0.8, places=2)

    def test_home_fault_falls_back_to_session(self):
        class _Bad:
            def best_anchor(self, *a):
                raise RuntimeError("broken")
        r = Regard()
        r.home = _Bad()
        r.settled_at((400.0, 300.0), 0.8)
        place = r.place_target((450.0, 300.0))
        self.assertEqual(place[2], "session")


class TestHomeTiredPick(unittest.TestCase):
    def _tired_sim(self, pos=(1450.0, 950.0)):
        sim = Sim(Region([Rect(0, 0, 2560, 1440)]), Params(),
                  center=pos, seed=5)
        sim.spatial.enabled = True
        sim.spatial.update(SpatialSnapshot(
            t=time.perf_counter(), windows=WINDOWS, work_areas=WORK))
        sim.brain._enter(State.REST)
        sim.brain.ctx.energy = 0.30
        return sim

    def test_home_anchor_eligible(self):
        sim = self._tired_sim()
        sim.home = HomeMap()
        _seed(sim.home, "p:g:15:11", "perch", 0.4)   # (1488,1104)
        pick = sim.brain._tired_haunt(sim.body.center)
        self.assertIsNotNone(pick)
        self.assertAlmostEqual(float(pick[0][0]), 1488.0)
        self.assertAlmostEqual(float(pick[0][1]), 1104.0)
        self.assertAlmostEqual(pick[1], 0.8)

    def test_home_covered_anchor_missing_glance(self):
        sim = self._tired_sim((700.0, 500.0))
        sim.home = HomeMap()
        # anchor cell center (816,528) sits inside window A — covered
        _seed(sim.home, "p:g:8:5", "perch", 0.6)
        pick = sim.brain._tired_haunt(sim.body.center)
        self.assertIsNone(pick)
        # the missing-spot glance fired at the anchor point
        self.assertIsNotNone(sim.brain.regard._notice_point)
        self.assertAlmostEqual(
            float(sim.brain.regard._notice_point[0]), 816.0)
        self.assertAlmostEqual(
            float(sim.brain.regard._notice_point[1]), 528.0)
        until = sim.brain._missing_home_until
        self.assertGreater(until, sim.brain.t)
        # second call inside the cooldown: no new glance (stamp holds)
        sim.brain._tired_haunt(sim.body.center)
        self.assertEqual(sim.brain._missing_home_until, until)

    def test_session_covered_has_no_glance(self):
        """A covered SESSION haunt fails quietly — the missing-spot
        glance belongs to familiar (persistent) places only."""
        sim = self._tired_sim((700.0, 500.0))
        sim.brain.regard.settled_at((800.0, 520.0), 0.9)
        pick = sim.brain._tired_haunt(sim.body.center)
        self.assertIsNone(pick)
        self.assertIsNone(sim.brain.regard._notice_point)

    def test_no_home_legacy_pick(self):
        sim = self._tired_sim((1450.0, 950.0))
        sim.brain.regard.settled_at((1500.0, 1100.0), 0.9)
        pick = sim.brain._tired_haunt(sim.body.center)
        self.assertIsNotNone(pick)
        self.assertAlmostEqual(float(pick[0][0]), 1500.0)   # session cell
        self.assertAlmostEqual(float(pick[0][1]), 1100.0)

    def test_rest_pick_home_beats_far_perch(self):
        """End-to-end: familiar anchor closer than the nearest ledge
        wins the rest waypoint, like scenario B's session haunt."""
        sim = Sim(Region([Rect(0, 0, 2560, 1440)]), Params(),
                  center=(1450.0, 950.0), seed=5)
        sim.spatial.enabled = True
        sim.home = HomeMap()
        _seed(sim.home, "p:g:15:11", "perch", 0.4)
        sim.brain.ctx.energy = 0.30          # tired — haunts may pull
        sim.set_user_idle(400.0)
        for i in range(1200):
            if i % 200 == 0:
                sim.spatial.update(SpatialSnapshot(
                    t=time.perf_counter(), windows=WINDOWS,
                    work_areas=WORK))
            sim.feed_cursor(None)
            sim.step(1.0 / 120.0)
        self.assertEqual(sim.brain.state, State.REST)
        wp = sim.brain.waypoint
        self.assertIsNotNone(wp)
        self.assertAlmostEqual(float(wp[0]), 1488.0, delta=1.0)
        self.assertAlmostEqual(float(wp[1]), 1104.0, delta=1.0)
        self.assertIsNone(sim.brain._perch_y)   # a place, not a ledge


class TestHomeGreetings(unittest.TestCase):
    def test_appeared_windows(self):
        sp = SpatialModel()
        sp.update(SpatialSnapshot(t=1.0, windows=WINDOWS))
        self.assertEqual(sp.appeared_windows(), ())      # no prev yet
        moved = Rect(430.0, 300.0, 1390.0, 920.0)        # shifted >10 px
        sp.update(SpatialSnapshot(
            t=1.2, windows=WINDOWS + (moved,)))
        self.assertEqual(sp.appeared_windows(), (moved,))
        # a sub-tolerance nudge is not an appearance
        tiny = Rect(431.0, 300.0, 1391.0, 920.0)
        sp.update(SpatialSnapshot(t=1.4, windows=WINDOWS + (tiny,)))
        self.assertEqual(sp.appeared_windows(), ())
        # a model gap never reports everything as new
        sp._prev_obs_t = sp.obs_t - 99.0
        self.assertEqual(sp.appeared_windows(), ())

    def test_env_change_still_finds_best(self):
        sp = SpatialModel()
        sp.update(SpatialSnapshot(t=1.0, windows=WINDOWS))
        new = Rect(1600.0, 900.0, 1900.0, 1200.0)
        sp.update(SpatialSnapshot(t=1.2, windows=WINDOWS + (new,)))
        hit = sp.detect_env_change(1500.0, 1000.0)
        self.assertIsNotNone(hit)
        self.assertIs(hit["rect"], new)

    def test_familiar_window_threshold_and_cooldown(self):
        m = _map()
        _seed(m, "w:g:8:4", "window", 0.3)
        rect = SimpleNamespace(left=800.0, top=400.0,
                               right=850.0, bottom=460.0)
        hit = m.familiar_window(rect)         # center (825,430) → g:8:4
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(hit[2], 0.3)
        self.assertIsNone(m.familiar_window(rect))       # cooldown
        m2 = _map()
        _seed(m2, "w:g:8:4", "window", 0.05)   # below FAMILIAR_WINDOW_MIN
        self.assertIsNone(m2.familiar_window(rect))
        self.assertIsNone(m.familiar_window(
            SimpleNamespace(left=1.0, top=1.0, right=2.0, bottom=2.0)))

    def test_greeting_requires_opt_in_channel(self):
        """Window anchors only exist under the opt-in feed — without it
        there is nothing to greet even if a window keeps appearing."""
        m = _map()
        # notes through the opt-in seam only — a window never recorded
        # can never be greeted
        rect = SimpleNamespace(left=800.0, top=400.0,
                               right=850.0, bottom=460.0)
        self.assertIsNone(m.familiar_window(rect))


class TestHomeBond(unittest.TestCase):
    def test_note_pet_counter_and_bond(self):
        m = _map()
        m.note_pet()
        m.note_pet()
        day = m.days[m._today()]
        self.assertEqual(day["pets"], 2)
        self.assertAlmostEqual(m.bond, 2 * HomeMap.BOND["pet"], places=4)

    def test_note_duet_counter_and_bond(self):
        m = _map()
        m.note_duet()
        day = m.days[m._today()]
        self.assertEqual(day["duets"], 1)
        self.assertAlmostEqual(m.bond, HomeMap.BOND["duet"], places=4)

    def test_note_return_bond_only(self):
        m = _map()
        m.note_return()
        self.assertAlmostEqual(m.bond, HomeMap.BOND["return"], places=4)
        self.assertEqual(m.days, {})          # no day counter for returns

    def test_bond_channels_gate(self):
        m = _map()
        m.fondness = False                  # counters keep, bond holds
        m.note_pet()
        m.note_duet()
        m.note_return()
        self.assertEqual(m.bond, 0.0)
        self.assertEqual(m.days[m._today()]["pets"], 1)
        self.assertEqual(m.days[m._today()]["duets"], 1)
        m.enabled = False
        m.note_pet()
        self.assertEqual(m.days[m._today()]["pets"], 1)

    def test_home_warmth_lifts_comfort_baseline(self):
        from diffy.sim.context import BehavioralContext
        from diffy.sim.brain import Params, Percept
        import numpy as np
        p = Params()                         # shyness 0.3 default
        warm = BehavioralContext()
        warm.home_warmth = 0.08
        cool = BehavioralContext()
        body_dummy = SimpleNamespace(speed=0.0)
        for _ in range(2400):                # ~20 s of quiet settling
            warm.update(1 / 120, p, Percept(), body_dummy, "WANDER")
            cool.update(1 / 120, p, Percept(), body_dummy, "WANDER")
        self.assertGreater(warm.comfort, cool.comfort + 0.05)

    def test_brain_home_note_boundary(self):
        sim = Sim(Region([Rect(0, 0, 2560, 1440)]), Params(), seed=5)
        sim.brain._home_note("note_pet")     # home=None — silent
        class _Bad:
            def note_pet(self):
                raise RuntimeError("broken")
        sim.brain.home = _Bad()
        sim.brain._home_note("note_pet")     # fault swallowed
        sim.brain.home = HomeMap()
        sim.brain._home_note("note_pet")
        self.assertEqual(
            sim.brain.home.days[sim.brain.home._today()]["pets"], 1)

    def test_pet_feeds_bond_end_to_end(self):
        """A sustained rest on the skin → gesture_pet → note_pet."""
        sim = Sim(Region([Rect(0, 0, 2560, 1440)]), Params(), seed=5)
        sim.home = HomeMap()
        pos = sim.body.center
        for _ in range(240):                 # ~2 s of petting
            sim.feed_cursor(np.array(pos, dtype=float))
            sim.step(1.0 / 120.0)
        day = sim.home.days.get(sim.home._today(), {})
        self.assertGreaterEqual(day.get("pets", 0), 1)
        self.assertGreater(sim.home.bond, 0.0)

    def test_welcome_feeds_bond(self):
        """Idle ≥120 then return → the homecoming latch feeds bond."""
        sim = Sim(Region([Rect(0, 0, 2560, 1440)]), Params(), seed=5)
        sim.home = HomeMap()
        sim.set_user_idle(400.0)
        sim.feed_cursor(np.array([900.0, 500.0]))
        sim.step(1.0 / 120.0)
        sim.set_user_idle(0.0)
        for _ in range(60):                  # 0.5 s back home
            sim.feed_cursor(np.array([900.0, 500.0]))
            sim.step(1.0 / 120.0)
        self.assertGreater(sim.home.bond, 0.0)

    def test_warmth_cadence_follows_bond(self):
        sim = Sim(Region([Rect(0, 0, 2560, 1440)]), Params(), seed=5)
        sim.home = HomeMap()
        sim.home.bond = 1.0
        sim.home._bond_last = sim.home.clock()
        sim.feed_cursor(None)
        sim.step(1.0 / 120.0)
        self.assertAlmostEqual(sim.brain.ctx.home_warmth, 0.08, places=3)
        sim.home.paused = True
        sim.brain._warmth_next = 0.0         # force the next recompute
        sim.step(1.0 / 120.0)
        self.assertEqual(sim.brain.ctx.home_warmth, 0.0)


class TestHomeVisibility(unittest.TestCase):
    """Phase 5 — the map rendered inspectably (describe/home_data)."""

    def test_describe_shape_and_sort(self):
        m = _map()
        m.note("haunt", 100.0, 200.0, 0.9)
        m.note("perch", 1500.0, 1100.0, 0.2)
        d = m.describe()
        self.assertTrue(d["enabled"])
        self.assertIn("now", d)
        rows = d["places"]
        self.assertEqual(len(rows), 2)
        self.assertGreaterEqual(rows[0]["fond"], rows[1]["fond"])
        for r in rows:
            self.assertEqual(set(r), {"key", "kind", "monitor", "cell",
                                      "fond", "visits", "last_age",
                                      "born_age", "live"})
            self.assertRegex(r["key"], r"^[phw]:(m\d+|g):\d+:\d+$")
            self.assertNotIn("x", r)
            self.assertNotIn("pos", r)
            self.assertNotIn("rect", r)

    def test_describe_days_capped_and_live_flag(self):
        clock, st = _clock()
        m = _map(clock)
        m.set_monitors([Rect(0, 0, 1920, 1080),
                        Rect(1920, 0, 3840, 1080)])
        m.note("perch", 2000.0, 500.0, 0.5)   # on monitor 1
        for _ in range(20):                   # 20 days of history
            st["t"] += 86400.0
            m.note_rest()
        self.assertLessEqual(len(m.describe()["days"]), 14)
        # monitor 1 goes away → the anchor is unreachable, not wrong
        m.set_monitors([Rect(0, 0, 1920, 1080)])
        row = next(r for r in m.describe()["places"]
                   if r["key"].startswith("p:m"))
        self.assertFalse(row["live"])

    def test_app_home_data_merges(self):
        from diffy.app import DiffyApp
        app = DiffyApp.__new__(DiffyApp)
        m = _map()
        m.note("haunt", 100.0, 200.0, 0.9)
        app.home = m
        app.cfg = SimpleNamespace(
            get=lambda k, d=None: {"home.windows_opt_in": True}
            .get(k, d))
        app.sim = SimpleNamespace(brain=SimpleNamespace(
            ctx=SimpleNamespace(home_warmth=0.05)))
        d = app.home_data()
        self.assertTrue(d["windows_opt_in"])
        self.assertEqual(d["warmth"], 0.05)
        self.assertEqual(len(d["places"]), 1)
        app.home = None                     # degrade path
        d = app.home_data()
        self.assertEqual(d.get("places", []), [])

    def test_bridge_pass_throughs(self):
        from diffy.ui.settings_bridge import SettingsBridge
        calls = []
        app = SimpleNamespace(
            set_home=lambda k, v: calls.append(("set", k, v)) or True,
            pause_home=lambda p: calls.append(("pause", p)) or True,
            forget_home=lambda: calls.append("forget") or True,
            home_data=lambda: {"enabled": True},
            open_home_map=lambda: calls.append("open"))
        b = SettingsBridge(app)
        self.assertTrue(b.set_home("persist", False))
        self.assertTrue(b.pause_home(True))
        self.assertTrue(b.forget_home())
        self.assertEqual(b.home_data(), {"enabled": True})
        b.open_home_map()
        self.assertIn(("set", "persist", False), calls)
        self.assertIn(("pause", True), calls)
        self.assertIn("forget", calls)
        self.assertIn("open", calls)

    def test_bridge_survives_stub_app(self):
        from diffy.ui.settings_bridge import SettingsBridge
        b = SettingsBridge(SimpleNamespace())
        self.assertFalse(b.forget_home())
        self.assertEqual(b.home_data(), {})
        b.open_home_map()                   # must not raise


if __name__ == "__main__":
    unittest.main()
