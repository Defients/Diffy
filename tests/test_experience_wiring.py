"""VITATRIX Phase 0 — experience feed wiring.

The brain's autobiographical side channel under end-to-end test:
real interactions post real moments; the posts consume no simulation
rng; the app drain converts sim-time to wall-time, files motifs in
the treasury, and refreshes permission inheritance every pass.
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffy.experience.store import ExperienceBook
from diffy.sim.brain import Params
from diffy.sim.region import Rect, Region
from diffy.sim.world import Sim


def _sim(seed=5):
    return Sim(Region([Rect(0, 0, 2560, 1440)]), Params(), seed=seed)


def _kinds(brain):
    return [kind for kind, _t, _m in brain.experience_events]


class TestBrainSeams(unittest.TestCase):
    def test_pet_posts_life_event(self):
        """The same 2 s sustained contact that feeds home bond posts
        a pet moment — same seam, same semantics."""
        sim = _sim()
        pos = sim.body.center
        for _ in range(240):
            sim.feed_cursor(np.array(pos, dtype=float))
            sim.step(1.0 / 120.0)
        self.assertIn("pet", _kinds(sim.brain))

    def test_homecoming_posts_life_event(self):
        sim = _sim()
        sim.set_user_idle(400.0)
        sim.feed_cursor(np.array([900.0, 500.0]))
        sim.step(1.0 / 120.0)
        sim.set_user_idle(0.0)
        for _ in range(60):
            sim.feed_cursor(np.array([900.0, 500.0]))
            sim.step(1.0 / 120.0)
        self.assertIn("homecoming", _kinds(sim.brain))

    def test_events_are_bounded(self):
        sim = _sim()
        for _ in range(100):
            sim.brain.experience_events.append(("pet", sim.brain.t, None))
        self.assertLessEqual(len(sim.brain.experience_events), 32)

    def test_posts_consume_no_rng(self):
        """The fingerprint invariant in miniature: identical seeded
        runs with the drain attached mid-stream and never touched
        produce identical rng stream positions."""
        def run(drain):
            sim = _sim()
            pos = sim.body.center
            for i in range(240):
                sim.feed_cursor(np.array(pos, dtype=float))
                sim.step(1.0 / 120.0)
                if drain:
                    sim.brain.experience_events.clear()
            return sim.brain.rng.bit_generator.state["state"]["state"]
        self.assertEqual(run(True), run(False))

    def test_idle_creature_posts_nothing(self):
        """No moments without a life: an undisturbed creature's channel
        stays empty — memory is earned, not accrued by existing."""
        sim = _sim()
        sim.feed_cursor(None)
        for _ in range(2400):           # 20 s of solitude
            sim.step(1.0 / 120.0)
        self.assertEqual(_kinds(sim.brain), [])


class _CfgStub:
    """Just enough Config for the drain — a real one, in fact."""
    def __init__(self, data=None):
        self._data = data or {}

    def get(self, dotted, default=None):
        node = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node


class TestDrain(unittest.TestCase):
    def _app_stub(self, xp, sim, cfg_data=None):
        from diffy.app import DiffyApp
        stub = SimpleNamespace(
            experience=xp, sim=sim, home=None,
            cfg=_CfgStub(cfg_data or {}),
            _xp_bond_peak=0)
        stub._drain_experience = lambda: DiffyApp._drain_experience(stub)
        return stub

    def test_drain_moves_events_into_book(self):
        sim = _sim()
        xp = ExperienceBook()
        sim.brain.experience_events.append(("pet", sim.t, None))
        sim.brain.experience_events.append(("duet", sim.t, None))
        app = self._app_stub(xp, sim)
        app._drain_experience()
        kinds = [r["kind"] for r in xp.entries]
        self.assertEqual(kinds, ["pet", "duet"])
        self.assertEqual(len(sim.brain.experience_events), 0)

    def test_drain_timestamps_are_wallclockish(self):
        import time
        sim = _sim()
        xp = ExperienceBook()
        sim.brain.experience_events.append(("pet", sim.t, None))
        app = self._app_stub(xp, sim)
        before = time.time()
        app._drain_experience()
        after = time.time()
        stamp = xp.entries[0]["t"]
        # sim time is tiny in a fresh sim, so the wall stamp lands now
        self.assertTrue(before - 1.0 <= stamp <= after + 1.0)

    def test_drain_files_motifs_in_treasury(self):
        sim = _sim()
        xp = ExperienceBook()
        contour = np.array([[i * 3.0, 200.0 + i * 2.0] for i in range(49)])
        sim.brain.experience_events.append(("duet", sim.t, contour))
        app = self._app_stub(xp, sim)
        app._drain_experience()
        self.assertEqual(len(xp.motifs), 1)
        entry = xp.entries[0]
        self.assertIn("motif", entry["refs"])
        # the stored shape is normalized — no trace of desktop scale
        pts = list(xp.motifs.values())[0]["pts"]
        xs = [p[0] for p in pts]
        self.assertTrue(all(0.0 <= x <= 1.0 for x in xs))

    def test_drain_refreshes_permission_inheritance(self):
        sim = _sim()
        xp = ExperienceBook()
        cfg = {"curiosity": {"enabled": True},
               "learning": {"enabled": False},
               "games": {"enabled": False},
               "diffy": {"permissions": {"app_activity": False}}}
        app = self._app_stub(xp, sim, cfg)
        sim.brain.experience_events.append(("discovery", sim.t, None))
        sim.brain.experience_events.append(("pet", sim.t, None))
        app._drain_experience()
        kinds = [r["kind"] for r in xp.entries]
        self.assertIn("discovery", kinds)   # curiosity on — inherited
        self.assertIn("pet", kinds)         # own life — needs nothing
        # close the gate mid-session: the very next moment is blocked
        cfg["curiosity"]["enabled"] = False
        sim.brain.experience_events.append(("discovery", sim.t, None))
        app._drain_experience()
        kinds = [r["kind"] for r in xp.entries]
        self.assertEqual(kinds.count("discovery"), 1)

    def test_drain_without_book_or_brain_is_inert(self):
        from diffy.app import DiffyApp
        stub = SimpleNamespace(experience=None, sim=None)
        DiffyApp._drain_experience(stub)    # must not raise

    def test_drain_fault_isolated(self):
        sim = _sim()
        xp = ExperienceBook()
        sim.brain.experience_events.append(("pet", sim.t, None))
        app = self._app_stub(xp, sim)
        xp.note = mock.Mock(side_effect=RuntimeError("book exploded"))
        app._drain_experience()             # must not raise

    def test_bond_threshold_feeds_once_per_level(self):
        import time
        sim = _sim()
        xp = ExperienceBook()
        home = SimpleNamespace(bond_score=lambda: 0.55)
        from diffy.app import DiffyApp
        stub = SimpleNamespace(
            experience=xp, sim=sim, home=home,
            cfg=_CfgStub({}), _xp_bond_peak=0, _bump=lambda: None)
        DiffyApp._drain_experience(stub)
        rows = [r for r in xp.entries if r["kind"] == "bond_deepened"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["refs"]["level"], 2)   # 0.55 -> level 2
        # same bond — no re-feed
        DiffyApp._drain_experience(stub)
        rows = [r for r in xp.entries if r["kind"] == "bond_deepened"]
        self.assertEqual(len(rows), 1)
        # deepened further — the new level feeds
        home.bond_score = lambda: 0.8
        DiffyApp._drain_experience(stub)
        rows = [r for r in xp.entries if r["kind"] == "bond_deepened"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["refs"]["level"], 3)


class TestMotifNormalization(unittest.TestCase):
    def test_position_and_scale_stripped(self):
        from diffy.experience.model import normalize_contour
        base = [[0.0, 0.0]] + [[float(i), float(i % 7)] for i in range(48)]
        big = [[x + 5000.0, y + 3000.0] for x, y in
               [[p[0] * 100.0, p[1] * 100.0] for p in base]]
        a = normalize_contour(base)
        b = normalize_contour(big)
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        # same shape, different place/scale — same normalized contour
        for pa, pb in zip(a, b):
            self.assertAlmostEqual(pa[0], pb[0], places=6)
            self.assertAlmostEqual(pa[1], pb[1], places=6)

    def test_degenerate_contours_rejected(self):
        from diffy.experience.model import normalize_contour
        self.assertIsNone(normalize_contour([[5.0, 5.0]] * 20))  # a point
        self.assertIsNone(normalize_contour(None))
        self.assertIsNone(normalize_contour([[0.0, 0.0]] * 3))


if __name__ == "__main__":
    unittest.main()


class TestControlSurface(unittest.TestCase):
    """The app-facing set/forget/data methods behind the Nest rows."""

    def _stub(self, xp=None, cfg=None):
        from diffy.app import DiffyApp
        cfg = cfg or _CfgStub({"experience": {"enabled": True,
                                              "persist": True}})
        class CfgX(_CfgStub):
            @property
            def data(self):
                return self._data
            def set(self, dotted, value):
                node = self._data
                parts = dotted.split(".")
                for part in parts[:-1]:
                    node = node.setdefault(part, {})
                node[parts[-1]] = value
            def save(self):
                self.saved = True
        cfg2 = CfgX({"experience": {"enabled": True, "persist": True}})
        stub = SimpleNamespace(experience=xp if xp is not None
                               else ExperienceBook(),
                               cfg=cfg2, _xp_bond_peak=0,
                               _bump=lambda: None)
        return stub, DiffyApp

    def test_set_experience_enabled_roundtrip(self):
        stub, DiffyApp = self._stub()
        out = DiffyApp.set_experience(stub, "enabled", False)
        self.assertFalse(out)
        self.assertFalse(stub.experience.enabled)
        self.assertTrue(getattr(stub.cfg, "saved", False))
        # unknown keys refused
        self.assertFalse(DiffyApp.set_experience(stub, "hacked", True))

    def test_set_experience_persist(self):
        stub, DiffyApp = self._stub()
        DiffyApp.set_experience(stub, "persist", False)
        self.assertFalse(stub.experience.persist)

    def test_forget_experience_resets_peak(self):
        xp = ExperienceBook()
        xp.note("pet")
        stub, DiffyApp = self._stub(xp=xp)
        stub._xp_bond_peak = 3
        self.assertTrue(DiffyApp.forget_experience(stub))
        self.assertEqual(stub._xp_bond_peak, 0)
        self.assertEqual(xp.entries, [])

    def test_experience_data_shape(self):
        xp = ExperienceBook()
        xp.note("pet")
        stub, DiffyApp = self._stub(xp=xp)
        data = DiffyApp.experience_data(stub)
        self.assertTrue(data["available"])
        self.assertIn("entries", data)
        self.assertIn("stats", data)
        self.assertEqual(data["stats"]["entries"], 1)

    def test_experience_data_degrades(self):
        stub, DiffyApp = self._stub()
        stub.experience = None
        data = DiffyApp.experience_data(stub)
        self.assertFalse(data["available"])
        self.assertTrue(data["enabled"])   # config truth still shown

    def test_creature_data_degrades(self):
        stub, DiffyApp = self._stub()
        stub.creature = None
        data = DiffyApp.creature_data(stub)
        self.assertFalse(data["available"])
        self.assertFalse(data["adopted"])
