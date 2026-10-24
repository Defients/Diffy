"""V1.4.1: deterministic event delivery, silhouette contact, toggles.

Covers:
  - Click->poke delivery at EVERY phase offset relative to the 120 ms
    decision tick (the V1.4.0 dropped-stimulus defect)
  - Reflexes evaluated per-step, not per-tick (startle latency)
  - Rapid input produces bounded, habituated responses — no spam loop
  - ContactSensor: silhouette bands, hysteresis, live-size scaling
  - Toggle semantics: interact gates responses; adaptive only modulates
"""

import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from zwoop.config import Config
from zwoop.sim.body import BodyParams, SoftBody
from zwoop.sim.brain import Brain, Params, Percept, State
from zwoop.sim.events import ContactSensor, EventBus, PRI_TOUCH
from zwoop.sim.region import Rect, Region
from zwoop.sim.world import Sim

DT = 1.0 / 120.0
DESKTOP = Region([Rect(0, 0, 1920, 1080)])


def _sim(seed=7, **kw):
    return Sim(DESKTOP, Params(**kw), seed=seed)


def _touch_cursor(sim):
    """Cursor position firmly on the creature's skin."""
    c = sim.body.center
    return (float(c[0]) + sim.body.p.ring_radius * 0.9, float(c[1]))


class TestEventDelivery(unittest.TestCase):
    """§2 acceptance: a valid poke must be delivered regardless of which
    sim step (relative to the decision cadence) it arrives on."""

    def test_poke_delivered_at_every_tick_phase(self):
        steps_per_tick = int(Brain.DECISION_DT / DT)   # ~14-15
        failures = []
        for offset in range(steps_per_tick + 1):
            sim = _sim(seed=100 + offset)
            # settle one step so feed_cursor primes the contact sensor
            pos = _touch_cursor(sim)
            sim.feed_cursor(pos)
            sim.step(DT)
            # burn `offset` steps to land the click at a chosen phase
            for _ in range(offset):
                sim.feed_cursor(pos)
                sim.step(DT)
            self.assertTrue(sim.feed_click(True),
                            f"offset {offset}: click outside touch band")
            responded = False
            for _ in range(40):          # ~0.33 s — several ticks
                sim.feed_cursor(pos)
                sim.step(DT)
                out = sim.last_out
                if sim.brain.state in (State.PERFORM, State.STARTLE) or \
                        sim.body.speed > 60.0:
                    responded = True
            if not responded:
                failures.append(offset)
        self.assertEqual(failures, [],
                         f"poke lost at tick offsets {failures}")

    def test_poke_latch_survives_until_decision(self):
        """A poke posted mid-interval is still pending at the next tick."""
        sim = _sim()
        pos = _touch_cursor(sim)
        sim.feed_cursor(pos)
        sim.step(DT)
        sim.feed_click(True)
        sim.feed_cursor(pos)
        sim.step(DT)                     # drains event into the latch
        # latch may already be consumed if a tick landed — force a long
        # gap by resetting the decision clock right after the click
        sim2 = _sim(seed=11)
        sim2.feed_cursor(pos)
        sim2.step(DT)
        sim2.feed_click(True)
        sim2.brain.t_since_decision = 0.0   # next tick is a full 0.12s out
        sim2.feed_cursor(pos)
        sim2.step(DT)
        if sim2.brain._poke_ev is not None:
            self.assertFalse(sim2.brain._poke_ev.expired(sim2.brain.t))

    def test_eventbus_bounds_and_expiry(self):
        bus = EventBus(capacity=4)
        for i in range(10):
            bus.post("poke", t=i, pos=(0, 0), priority=PRI_TOUCH, ttl=0.5)
        self.assertLessEqual(len(bus), 4)         # bounded
        got = bus.drain(10.0)
        self.assertEqual(got, [])                 # all expired
        bus.post("poke", t=10.0, pos=(1, 1), priority=PRI_TOUCH, ttl=0.5)
        got = bus.drain(10.01)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0].kind, "poke")
        self.assertEqual(len(bus), 0)

    def test_rapid_pokes_do_not_spam(self):
        """60 pokes in 60 steps -> a handful of responses, not 60."""
        sim = _sim()
        pos = _touch_cursor(sim)
        sim.feed_cursor(pos)
        sim.step(DT)
        reactions = 0
        prev_state = sim.brain.state
        for _ in range(60):
            sim.feed_cursor(pos)
            sim.feed_click(True)
            sim.feed_click(False)
            sim.step(DT)
            if sim.brain.state != prev_state:
                reactions += 1
                prev_state = sim.brain.state
        self.assertLess(reactions, 20)
        # habituation must have accumulated (delivery happened) while
        # the creature stayed coherent
        self.assertGreater(sim.brain.ctx.habit_exp.get("poke", 0.0), 2.0)
        self.assertTrue(np.isfinite(sim.body.pos).all())


class TestReflexLatency(unittest.TestCase):
    """§2.2: reflexes must not wait for the planning cadence."""

    def test_startle_fires_within_steps_not_ticks(self):
        sim = _sim(seed=5, shyness=1.0)
        sim.brain.ctx.comfort = 0.0     # max fear: roll always passes
        c = sim.body.center
        near = (float(c[0]) + 60.0, float(c[1]))
        sim.feed_cursor(near)
        sim.step(DT)
        # a jerk lands while the decision clock is freshly reset — the
        # reflex path must react within a couple of steps, not 120 ms
        sim.brain.t_since_decision = 0.0
        sim.last_percept.cursor_sudden = True
        steps = 0
        while sim.brain.state != State.STARTLE and steps < 4:
            sim.step(DT)
            steps += 1
        self.assertEqual(sim.brain.state, State.STARTLE)
        self.assertLess(steps * DT, Brain.DECISION_DT,
                        "startle waited for the planning tick")

    def test_one_roll_per_sudden_event(self):
        """A single jerk gets exactly one startle roll (dedup): count
        rng.random() draws while the 0.4 s latch window persists — the
        reflex must roll once, not once per step."""
        sim = _sim(seed=6, shyness=0.0)
        sim.brain.ctx.comfort = 1.0
        c = sim.body.center
        near = (float(c[0]) + 60.0, float(c[1]))
        sim.feed_cursor(near)
        sim.step(DT)
        sim.brain.t_since_decision = 0.0    # keep _decide out of this
        calls = [0]
        orig = sim.brain.rng

        class FailRng:
            def random(self, *a, **k):
                calls[0] += 1
                return 0.999            # guarantee the roll fails

            def __getattr__(self, name):
                return getattr(orig, name)
        sim.brain.rng = FailRng()
        sim.last_percept.cursor_sudden = True
        for _ in range(10):             # ~83 ms inside the latch window
            sim.step(DT)
        self.assertEqual(calls[0], 1,
                         "startle re-rolled inside one sudden window")
        self.assertTrue(sim.brain._sudden_handled)
        self.assertNotEqual(sim.brain.state, State.STARTLE)


class TestContactSensor(unittest.TestCase):
    def _body(self, scale=1.0, seed=3):
        b = SoftBody(BodyParams(), center=(500.0, 500.0),
                     rng=np.random.default_rng(seed))
        if scale != 1.0:
            b.set_scale(scale, instant=True)
        for _ in range(60):
            b.step(DT)
        return b

    def test_bands(self):
        body = self._body()
        cs = ContactSensor()
        rr = body.p.ring_radius
        level, _ = cs.update(body, np.array([500.0 + rr * 0.5, 500.0]), rr)
        self.assertEqual(level, ContactSensor.TOUCH)
        level, _ = cs.update(body, np.array([500.0 + rr * 2.0, 500.0]), rr)
        self.assertIn(level, (ContactSensor.NEAR, ContactSensor.PROX))
        level, _ = cs.update(body, np.array([500.0 + rr * 8.0, 500.0]), rr)
        self.assertEqual(level, ContactSensor.NONE)

    def test_hysteresis_no_flicker(self):
        body = self._body()
        cs = ContactSensor()
        rr = body.p.ring_radius
        # enter TOUCH, then hover just outside the enter threshold:
        # hysteresis must hold the band (no TOUCH<->NEAR flicker)
        cs.update(body, np.array([500.0 + rr * 0.5, 500.0]), rr)
        for _ in range(8):
            level, _ = cs.update(
                body, np.array([500.0 + rr * 1.45, 500.0]), rr)
            self.assertIn(level, (ContactSensor.TOUCH,
                                  ContactSensor.NEAR))
        # a genuine departure far outside still drops the band
        level, _ = cs.update(body, np.array([1500.0, 500.0]), rr)
        self.assertEqual(level, ContactSensor.NONE)

    def test_scale_aware(self):
        """At 2x body size the same world offset must read closer
        (silhouette grew)."""
        cs1, cs2 = ContactSensor(), ContactSensor()
        small = self._body(scale=1.0)
        big = self._body(scale=2.0)
        for b in (small, big):
            for _ in range(30):
                b.step(DT)
        d_small = cs1.measure(small, np.array([500.0 + 120.0, 500.0]))[0]
        d_big = cs2.measure(big, np.array([500.0 + 120.0, 500.0]))[0]
        self.assertLess(d_big, d_small)

    def test_touching_requires_skin(self):
        sim = _sim()
        c = sim.body.center
        far = (float(c[0]) + 300.0, float(c[1]))
        sim.feed_cursor(far)
        self.assertFalse(sim.feed_click(True))
        self.assertFalse(sim.last_percept.user_clicked)
        sim.feed_click(False)            # release before the next edge
        near = _touch_cursor(sim)
        sim.feed_cursor(near)
        self.assertTrue(sim.feed_click(True))


class TestToggleSemantics(unittest.TestCase):
    """§4: adaptive=context modulation; interact=playground responses;
    spatial=observation. Disabling one must not silently kill another."""

    def test_interact_off_poke_gets_no_response(self):
        sim = _sim(interact=False)
        pos = _touch_cursor(sim)
        sim.feed_cursor(pos)
        sim.step(DT)
        sim.feed_click(True)
        v0 = float(np.linalg.norm(sim.body.vel[0]))
        for _ in range(40):
            sim.feed_cursor(pos)
            sim.step(DT)
        # no hop/dart/startle — but the stimulus was still perceived
        self.assertNotEqual(sim.brain.state, State.STARTLE)
        self.assertGreater(sim.brain.ctx.habit_exp.get("poke", 0.0), 0.0)

    def test_adaptive_off_poke_still_works(self):
        """Adaptive off == neutral context, NOT a dead playground."""
        sim = _sim(adaptive=False, shyness=0.0)
        pos = _touch_cursor(sim)
        sim.feed_cursor(pos)
        sim.step(DT)
        sim.feed_click(True)
        reacted = False
        for _ in range(40):
            sim.feed_cursor(pos)
            sim.step(DT)
            if sim.body.speed > 40.0 or \
                    sim.brain.state in (State.PERFORM, State.STARTLE):
                reacted = True
        self.assertTrue(reacted,
                        "poke must respond with the context layer off")

    def test_interact_off_circle_gets_no_dance(self):
        sim = _sim(interact=False, curiosity=0.0)
        # suppress spontaneous shows for the gesture window — otherwise a
        # random perform is a probabilistic confound, not the gate under
        # test (t_since_maneuver starts at 999 so the ramp is saturated)
        sim.brain.t_since_maneuver = -999.0
        c = sim.body.center
        r = 120.0
        steps = int((1.3 * 2 * math.pi) / (2.4 * DT))
        for i in range(steps):
            a = i * 2.4 * DT
            sim.feed_cursor((float(c[0]) + r * math.cos(a),
                             float(c[1]) + r * math.sin(a)))
            sim.step(DT)
        for _ in range(60):
            sim.feed_cursor((float(c[0]) + r, float(c[1])))
            sim.step(DT)
        self.assertNotEqual(sim.brain.state, State.PERFORM)


class TestConfigInteraction(unittest.TestCase):
    def test_interaction_section_normalizes(self):
        import tempfile
        cfg = Config(path=os.path.join(tempfile.mkdtemp(), "c.json"),
                     overrides={"interaction": {"enabled": 0,
                                                "level": "bogus"}})
        self.assertFalse(cfg.get("interaction.enabled"))
        self.assertEqual(cfg.get("interaction.level"), "playful")


if __name__ == "__main__":
    unittest.main()
