"""Apprenticeship — the acceptance suite for the little one.

The directive's bar, as executable tests:

  1. the mentorship scenario replays deterministically headless — the
     owner watches Dïffy teach, controlling NEITHER creature;
  2. the per-actor budget holds (mind cost bounded far under the
     companion's; absent costs approximately zero);
  3. the den survives him: absent, corrupt, departed — the room and
     the companion go on;
  4. assistance is honest — `assisted_by` is written only for pieces
     a small body truly carried, and never when he wasn't there.
"""

import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from diffy.den.runtime import DenRuntime
from diffy.den.store import DenStore
from diffy.sim.world import Sim
from diffy.sim.region import Region
from diffy.sim.brain import Params

PLAN = {"blueprint": "chime_column", "materials": {"ember": 2, "shard": 1},
        "motif": {"type": "arc", "key": None}, "params": {},
        "created": {"species": "que"}}


def _world_with_machine():
    return {"meet_done": True,
            "toy": {"pieces": [], "next_group": 1, "inventions": [{
                "iid": "inv_1", "blueprint": "weather_machine",
                "x": 480, "y": 300, "rot": 0.0,
                "materials": {"shard": 3},
                "motif": {"type": "arc", "key": None},
                "params": {"warmth": 0.35, "pale": 0.4, "temper": 1.0},
                "created": {}}], "keepsakes": [], "tools": [],
                "outcrops": []}}


def _open_runtime(tmp, seed=5, ready_apprentice=True):
    store = DenStore(Path(tmp) / "den.json")
    rt = DenRuntime(store, seed=seed)
    rt.enabled = True
    sim = Sim(Region(), Params(), center=(1280, 720), seed=11)
    union = Region()
    rt.world.update(_world_with_machine())
    rt.set_species_provider(lambda: "que")
    rt.set_form_provider(lambda: None)
    rt.set_creation_provider(lambda toy: dict(PLAN))
    rt.set_restock_provider(lambda n: ["shard", "ember", "ember"])
    rt.open(sim, union, [])
    rt._arrive_at = 2.0
    return rt, sim


def _run_session(rt, sim, seconds=90.0, force_ready=False):
    """Drive a full den session. The hand never steers: cursor input
    only, exactly what an idle owner watching produces."""
    events = []
    now = 1000.0
    steps = int(seconds * 60)
    for _ in range(steps):
        now += 1 / 60.0
        sim.feed_cursor((1400, 700))
        sim.step(1 / 120.0)
        sim.step(1 / 120.0)
        rt.tick(now, 1 / 60.0, sim)
        events.extend(rt.events)
        rt.events.clear()
        if force_ready and rt.builder is not None and \
                rt.apprentice is not None and rt.apprentice.mind.stage < 2:
            rt.apprentice.development["observations"]["making"] = 50.0
            rt.apprentice.development["imitations"] = 1
            rt.apprentice.sync_stage()
    return events


class TestMentorshipReplay(unittest.TestCase):
    """The directive's scenario: the owner watches Dïffy teach,
    controlling neither creature — replayed deterministically."""

    def test_the_little_one_learns_by_watching(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt, sim = _open_runtime(tmp)
            events = _run_session(rt, sim, seconds=60.0)
            ap = rt.apprentice
            self.assertIsNotNone(ap)
            self.assertIn("apprentice_arrived", events)
            obs = ap.development["observations"]
            # sixty seconds of companion life in the room is sixty
            # seconds of material to study — some of it must land
            self.assertTrue(any(v > 0.5 for v in obs.values()),
                            "he never truly watched anything: %s" % obs)
            # the first-watch event fired — memory of first noticing
            self.assertTrue(any(e.startswith("apprentice_watches")
                                for e in events))

    def test_replay_is_deterministic(self):
        """Two identical runs produce identical development — teaching
        is a system, not weather. (Positions chaotic over minutes, so
        the invariant is the learning record, not the exact path.)"""
        devs = []
        for _ in range(2):
            with tempfile.TemporaryDirectory() as tmp:
                rt, sim = _open_runtime(tmp)
                _run_session(rt, sim, seconds=20.0)
                ap = rt.apprentice
                devs.append((ap.key, sorted(
                    (k, round(v, 6)) for k, v in
                    ap.development["observations"].items()),
                    ap.development["harvests"]))
        self.assertEqual(devs[0], devs[1])

    def test_imitation_emerges_naturally(self):
        """The middle stage of the progression is not decorative: having
        watched enough, in a quiet room he walks to the invention and
        tries what the master does — and the trying is counted, and the
        counting moves him along. This loop was dead code once; this
        test is the insurance it never silently dies again."""
        with tempfile.TemporaryDirectory() as tmp:
            rt, sim = _open_runtime(tmp)
            rt._arrive_at = 2.0
            events = []
            now = 1000.0
            ripened = False
            for i in range(60 * 150):
                now += 1 / 60.0
                sim.feed_cursor((1400, 700))
                sim.step(1 / 120.0)
                sim.step(1 / 120.0)
                rt.tick(now, 1 / 60.0, sim)
                events.extend(rt.events)
                rt.events.clear()
                ap = rt.apprentice
                if ap is not None and not ripened:
                    # he has watched enough to want to try — seeded as
                    # observation mass, honestly, the way watching accrues
                    ap.development["observations"]["making"] = 25.0
                    ap.sync_stage()
                    rt.mentorship._imitate_next = 0.0
                    ripened = True
                if "apprentice_tries_it" in events:
                    break
            self.assertIn("apprentice_tries_it", events)
            ap = rt.apprentice
            self.assertGreaterEqual(ap.development["imitations"], 1)
            self.assertGreaterEqual(ap.mind.stage, 2)

    def test_collaborative_construction_is_honest(self):
        """A mature apprentice joins the build: pieces he carried are
        real, the invention remembers him, the milestone flows."""
        with tempfile.TemporaryDirectory() as tmp:
            rt, sim = _open_runtime(tmp)
            events = _run_session(rt, sim, seconds=110.0, force_ready=True)
            self.assertIn("apprentice_joins_the_build", events)
            self.assertIn("build_assisted:zi", events)
            self.assertIn("apprentice_carried_one", events)
            self.assertIn("apprentice_delivered", events)
            made = [i for i in rt.toy.inventions if i.bp == "chime_column"]
            self.assertTrue(made, "the build never completed")
            self.assertEqual(made[0].created.get("assisted_by"), "zi")
            # and his development recorded the work
            self.assertGreaterEqual(rt.apprentice.development["assists"], 1)

    def test_no_assistance_without_the_little_one(self):
        """The negative space: without him, the same build completes
        silently — `assisted_by` is never decorative."""
        with tempfile.TemporaryDirectory() as tmp:
            rt, sim = _open_runtime(tmp)
            rt._arrive_at = 1e12     # he never comes this session
            events = _run_session(rt, sim, seconds=110.0)
            self.assertIsNone(rt.apprentice)
            self.assertNotIn("build_assisted", str(events))
            made = [i for i in rt.toy.inventions if i.bp == "chime_column"]
            if made:
                self.assertNotIn("assisted_by", made[0].created)

    def test_development_persists_across_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt, sim = _open_runtime(tmp)
            _run_session(rt, sim, seconds=30.0)
            rt.apprentice.development["harvests"] = 2
            rt.apprentice.development["observations"]["line-work"] = 4.2
            rt.close(sim)
            # reopen — the same little one, his learning intact
            rt2, sim2 = _open_runtime(tmp)
            ap2 = rt2.apprentice
            self.assertIsNotNone(ap2, "he vanished between sessions")
            self.assertEqual(ap2.development["harvests"], 2)
            self.assertAlmostEqual(
                ap2.development["observations"].get("line-work", 0), 4.2)


class TestResilience(unittest.TestCase):
    """The room survives him: absent, corrupt, departing — the den
    and the companion go on exactly as before."""

    def test_absent_apprentice_costs_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt, sim = _open_runtime(tmp)
            rt._arrive_at = 1e12
            _run_session(rt, sim, seconds=5.0)
            self.assertIsNone(rt.apprentice)
            # the block must be a no-op, not a slow noop
            now = 2000.0
            t0 = time.perf_counter()
            for i in range(600):
                now += 1 / 60.0
                rt._tick_apprentice(now, 1 / 60.0, sim)
            dt = (time.perf_counter() - t0) / 600 * 1e6
            self.assertLess(dt, 20.0,   # microseconds per tick
                            "absent apprentice costs %.1f µs/tick" % dt)

    def test_corrupt_record_degrades_to_absence(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt, sim = _open_runtime(tmp)
            rt.close(sim)
            # vandalize the record: hand-edited junk
            import json
            data = json.loads((Path(tmp) / "den.json").read_text())
            data["apprentice"] = {"key": 42, "x": "junk"}
            (Path(tmp) / "den.json").write_text(json.dumps(data))
            rt2 = DenRuntime(DenStore(Path(tmp) / "den.json"), seed=5)
            rt2.enabled = True
            sim2 = Sim(Region(), Params(), center=(1280, 720), seed=11)
            rt2.open(sim2, Region(), [])
            # the room opens, the companion is fine, no crash
            for i in range(120):
                rt2.tick(3000.0 + i / 60.0, 1 / 60.0, sim2)
            self.assertIsNone(rt2.apprentice)

    def test_mind_cost_is_bounded_far_under_companion(self):
        """The directive's budget: an apprentice costs no more than
        roughly a quarter of the companion. Measured the way production
        pays it — per second: he steps at 60 Hz (small motions need
        half the temporal resolution), the companion at 120 Hz."""
        from diffy.den.actors import Apprentice
        zi = Apprentice("zi", center=(280, 300), rng_seed=1)
        view = {"rect": (0, 0, 560, 420), "region": Region(),
                "pieces": {}, "companion": {"pos": (200, 200),
                                            "speed": 100.0},
                "teachable": {"kind": "making", "focus": (200, 200)},
                "outcrop": None}
        # warm
        for _ in range(120):
            zi.step(1 / 60.0, view)
        t0 = time.perf_counter()
        for _ in range(2000):
            zi.step(1 / 60.0, view)
        ap_step = (time.perf_counter() - t0) / 2000 * 1e6
        # companion full-step comparison on the same machine
        sim = Sim(Region(), Params(), center=(1280, 720), seed=11)
        for _ in range(120):
            sim.step(1 / 120.0)
        t0 = time.perf_counter()
        for _ in range(2000):
            sim.step(1 / 120.0)
        sim_step = (time.perf_counter() - t0) / 2000 * 1e6
        ap_per_s = ap_step * 60.0
        sim_per_s = sim_step * 120.0
        ratio = ap_per_s / sim_per_s
        self.assertLess(ratio, 0.30,
                        "apprentice %.0f µs/s vs companion %.0f µs/s "
                        "— ratio %.2f" % (ap_per_s, sim_per_s, ratio))


if __name__ == "__main__":
    unittest.main()
