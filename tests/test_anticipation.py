"""V1.5: Motion Anticipation — the intent-to-motion pipeline.

Covers:
  - MotionIntent owns the action (single authoritative owner)
  - Phase lifecycle: ORIENT -> ANTICIPATE -> FLIGHT -> FOLLOW -> RECOVER
  - Directional somatics: leading reach, trailing gather, flight
    elongation, decaying follow wobble — all transient, zero rng
  - Per-kind profiles differ (dive crouches, peek reaches, reflex is fast)
  - Expressiveness: minimal ~no theatre, theatrical ~long/deep prepare
  - Interruption: reflex/poke abort during prepare; flight protected
  - Physics invariants: finite, bounded, scale-stable
"""

import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from zwoop.sim.body import BodyParams, SoftBody, SomaticState
from zwoop.sim.brain import Brain, Params, Percept, State
from zwoop.sim.intent import (AnticipationProfile, IntentArbiter,
                              MotionIntent, PROFILES, launch_direction)
from zwoop.sim.region import Rect, Region
from zwoop.sim.world import Sim
from zwoop.sim import steering as st

DT = 1.0 / 120.0
DESKTOP = Region([Rect(0, 0, 1920, 1080)])


def _sim(seed=11, settle=120, **kw):
    sim = Sim(DESKTOP, Params(**kw), seed=seed)
    for _ in range(settle):
        sim.step(DT)
    sim.brain._intent_seq.clear()
    return sim


def _force_perform(sim, name, **mk):
    pos = sim.body.center
    m = st.REGISTRY[name](pos, sim.brain.rng, sim.region,
                          scale=sim.p.size_scale, **mk)
    sim.brain._enter(State.PERFORM, maneuver=m)
    return sim.brain.intent_arb.active


def _phases(sim, seconds=3.0):
    """Run until PERFORM ends; return phase->step-count + max somatics."""
    seen = {}
    it = sim.brain.intent_arb.active
    for _ in range(int(seconds / DT)):
        sim.step(DT)
        ph = sim.brain.intent_arb.active.phase \
            if sim.brain.intent_arb.active is it else "done"
        rec = seen.setdefault(ph, [0, 0.0, 0.0, 0.0])
        som = sim.last_out.somatic
        rec[0] += 1
        if som is not None:
            rec[1] = max(rec[1], abs(som.anticipate))
            rec[2] = max(rec[2], abs(som.gather))
            rec[3] = max(rec[3], abs(som.elongate))
        if sim.brain.state != State.PERFORM:
            break
    return seen


class TestIntentOwnership(unittest.TestCase):
    def test_intent_owns_perform(self):
        sim = _sim()
        it = _force_perform(sim, "swoop")
        self.assertIs(sim.brain.intent_arb.active, it)
        self.assertIs(sim.brain.maneuver, it.maneuver)
        self.assertEqual(it.phase, "orient")
        n = float(np.linalg.norm(it.direction))
        self.assertAlmostEqual(n, 1.0, places=5)

    def test_arbiter_priority(self):
        arb = IntentArbiter()
        m = st.REGISTRY["dart"](np.array([500., 500.]),
                                np.random.default_rng(1), DESKTOP)
        prof = PROFILES["dart"]
        d = np.array([1.0, 0.0])
        a = arb.request("dart", "spontaneous", IntentArbiter.MANEUVER,
                        m, prof, d, 0.0)
        self.assertIsNotNone(a)
        # equal/lower priority can't steal ownership
        b = arb.request("swoop", "sequence", IntentArbiter.SEQUENCE,
                        m, prof, d, 0.1)
        self.assertIsNone(b)
        # reflex priority can, while interruptible
        c = arb.request("recoil", "reflex", IntentArbiter.REFLEX,
                        m, prof, d, 0.2)
        self.assertIsNotNone(c)


class TestPhaseLifecycle(unittest.TestCase):
    def test_swoop_runs_all_phases(self):
        sim = _sim()
        _force_perform(sim, "swoop")
        seen = _phases(sim)
        for ph in ("orient", "anticipate", "flight", "follow"):
            self.assertIn(ph, seen, f"missing phase {ph}: {seen}")
        # order sanity: each prepare phase ran a while, flight longest
        self.assertGreater(seen["flight"][0], seen["anticipate"][0])
        self.assertGreaterEqual(sim.brain.state.name, "RECOVER")

    def test_windup_string_compat(self):
        """Trails parse 'name:phase' — windup/orient/follow must appear."""
        sim = _sim()
        _force_perform(sim, "dive")
        tags = set()
        for _ in range(int(3.0 / DT)):
            sim.step(DT)
            if sim.last_out.maneuver:
                tags.add(sim.last_out.maneuver)
            if sim.brain.state != State.PERFORM:
                break
        self.assertIn("dive:orient", tags)
        self.assertIn("dive:windup", tags)
        self.assertIn("dive", tags)
        self.assertIn("dive:follow", tags)


class TestDirectionalSomatics(unittest.TestCase):
    def test_reach_biases_ring_toward_intent(self):
        """At full anticipation the leading side extends further than
        the trailing side — readable directional skew."""
        body = SoftBody(BodyParams(), center=(500.0, 500.0),
                        rng=np.random.default_rng(2))
        for _ in range(90):
            body.step(DT)
        base = np.linalg.norm(body.pos[1:] - body.pos[0], axis=1).mean()
        d = np.array([1.0, 0.0])
        som = SomaticState(anticipate_dir=d, anticipate=1.0, gather=0.7)
        for _ in range(90):
            body.step(DT, somatic=som)
        rel = body.pos[1:] - body.pos[0]
        axial = rel @ d
        # edge asymmetry: leading-most vs trailing-most axial extent
        skew = float(axial.max()) + float(axial.min())
        self.assertGreater(skew, 2.5,
                           "no directional skew produced")
        self.assertTrue(np.isfinite(body.pos).all())

    def test_elongate_stretches_on_axis(self):
        body = SoftBody(BodyParams(), center=(500.0, 500.0),
                        rng=np.random.default_rng(3))
        for _ in range(90):
            body.step(DT)
        d = np.array([0.0, 1.0])
        base_lead = ((body.pos[1:] - body.pos[0]) @ d).max()
        som = SomaticState(anticipate_dir=d, elongate=0.8)
        for _ in range(90):
            body.step(DT, somatic=som)
        rel = body.pos[1:] - body.pos[0]
        ax = rel @ d
        # leading edge stretched past baseline, trailing edge pulled in
        self.assertGreater(ax.max(), base_lead + 3.0,
                           "no axial stretch produced")
        self.assertLess(ax.min(), -30.0,
                        "trailing edge failed to contract")

    def test_somatic_still_drift_free(self):
        body = SoftBody(BodyParams(), center=(500.0, 500.0),
                        rng=np.random.default_rng(4))
        canonical = body._spring_rest_base.copy()
        som = SomaticState(anticipate_dir=np.array([1.0, 1.0]),
                           anticipate=1.0, gather=1.0, elongate=0.9)
        for _ in range(60):
            body.step(DT, somatic=som)
        np.testing.assert_allclose(body._spring_rest_base, canonical,
                                   atol=0.0)

    def test_anticipation_visible_in_flight_prep(self):
        """Integrated check: during swoop's anticipate the body skews
        measurably along the intent direction."""
        sim = _sim(anticipation=1.0)
        it = _force_perform(sim, "swoop")
        d = it.direction
        skew = 0.0
        while sim.brain.state == State.PERFORM and it.phase != "flight":
            sim.step(DT)
            rel = sim.body.pos[1:] - sim.body.pos[0]
            ax = rel @ d
            lead = ax[ax > 0].mean() if (ax > 0).any() else 0.0
            trail = -ax[ax < 0].mean() if (ax < 0).any() else 0.0
            skew = max(skew, lead - trail)
        self.assertGreater(skew, 1.5,
                           "preparation produced no directional skew")


class TestProfiles(unittest.TestCase):
    def test_profiles_differ(self):
        dive, peek, recoil = (PROFILES["dive"], PROFILES["peek"],
                              PROFILES["recoil"])
        self.assertGreater(dive.gather_gain, peek.gather_gain)
        self.assertGreater(peek.anticipate_s, dive.anticipate_s)
        self.assertGreater(dive.elongate, peek.elongate)
        self.assertGreater(recoil.urgency, dive.urgency)
        self.assertLess(recoil.anticipate_s, 0.10)

    def test_recoil_barely_prepares(self):
        sim = _sim()
        _force_perform(sim, "recoil")
        seen = _phases(sim, seconds=1.0)
        prep_steps = seen.get("orient", [0])[0] + \
            seen.get("anticipate", [0])[0]
        self.assertLess(prep_steps * DT, 0.12,
                        "reflex wasted time on theatre")

    def test_expressiveness_scales_theatre(self):
        seen = {}
        for style, kw in (("max", dict(anticipation=1.0,
                                     anticipation_time=1.4)),
                          ("min", dict(anticipation=0.0,
                                       anticipation_time=0.6))):
            sim = _sim(**kw)
            _force_perform(sim, "dive")
            seen[style] = _phases(sim)
        # deeper crouch at max expressiveness
        self.assertGreater(
            seen["max"].get("anticipate", [0, 0, 0])[2] +
            seen["max"].get("anticipate", [0, 0, 0])[1],
            seen["min"].get("anticipate", [0, 0, 0])[2] +
            seen["min"].get("anticipate", [0, 0, 0])[1] + 0.05)
        # longer prep at max time scale
        self.assertGreater(
            seen["max"].get("orient", [0])[0] +
            seen["max"].get("anticipate", [0])[0],
            seen["min"].get("orient", [0])[0] +
            seen["min"].get("anticipate", [0])[0])


class TestInterruption(unittest.TestCase):
    def test_poke_aborts_prepare(self):
        sim = _sim()
        _force_perform(sim, "dive")
        # run a few steps into orient, then a skin-level poke lands
        for _ in range(6):
            sim.step(DT)
        c = sim.body.center
        sim.brain._poke_ev = __import__(
            "zwoop.sim.events", fromlist=["StimEvent"]).StimEvent(
            eid=1, kind="poke", t=sim.brain.t,
            pos=np.array([c[0] + 30.0, c[1]]), priority=1, ttl=0.8)
        sim.last_percept = Percept(
            cursor_pos=np.array([c[0] + 30.0, c[1]]), dist_cursor=30.0)
        sim.brain.t_since_decision = sim.brain.DECISION_DT
        sim.step(DT)
        self.assertNotEqual(sim.brain.state, State.PERFORM)
        self.assertTrue(sim.brain.intent_arb.active is None or
                        sim.brain.intent_arb.active.aborted)

    def test_flight_protected_from_poke(self):
        sim = _sim()
        it = _force_perform(sim, "dive")
        while sim.brain.state == State.PERFORM and it.phase != "flight":
            sim.step(DT)
        self.assertEqual(it.phase, "flight")
        c = sim.body.center
        sim.brain._poke_ev = __import__(
            "zwoop.sim.events", fromlist=["StimEvent"]).StimEvent(
            eid=1, kind="poke", t=sim.brain.t,
            pos=np.array([c[0] + 30.0, c[1]]), priority=1, ttl=0.8)
        sim.last_percept = Percept(
            cursor_pos=np.array([c[0] + 30.0, c[1]]), dist_cursor=30.0)
        sim.brain.t_since_decision = sim.brain.DECISION_DT
        sim.step(DT)
        self.assertEqual(sim.brain.state, State.PERFORM,
                         "a poke must not break committed flight")


class TestInvariants(unittest.TestCase):
    def test_bounded_and_finite_across_sizes(self):
        for scale in (0.35, 1.0, 3.0):
            sim = _sim(anticipation=1.0, follow_through=1.0,
                       elasticity=1.0, size_scale=scale)
            _force_perform(sim, "dive")
            for _ in range(int(4.0 / DT)):
                sim.step(DT)
                self.assertTrue(np.isfinite(sim.body.pos).all())
                self.assertTrue(np.isfinite(sim.body.vel).all())
            self.assertLess(sim.body.deformation(),
                            sim.body.p.max_stretch)
            self.assertTrue(sim.region.contains(*sim.body.center, -50))

    def test_determinism_with_anticipation(self):
        logs = []
        for _ in range(2):
            sim = _sim(seed=42)
            _force_perform(sim, "swoop")
            for _ in range(360):
                sim.step(DT)
            logs.append(list(sim.brain.log))
        self.assertEqual(logs[0], logs[1])

    def test_snapshot_intent_block(self):
        sim = _sim()
        _force_perform(sim, "arc")
        sim.step(DT)
        snap = sim.snapshot()
        self.assertIn("intent", snap)
        self.assertEqual(snap["intent"]["kind"], "arc")
        self.assertIn(snap["intent"]["phase"],
                      ("orient", "anticipate", "flight", "follow"))
        self.assertEqual(len(snap["intent"]["dir"]), 2)


if __name__ == "__main__":
    unittest.main()
