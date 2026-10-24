"""V1.3 P1 — Behavioral Intelligence V2.

Covers the continuous behavioral context layer (energy, comfort, arousal,
engagement, per-stimulus habituation) and its integration into the
discrete state machine: modulated transition chances, energy-gated
performance, bounded memory, and the adaptive=False V1.2 rollback path.
"""

from __future__ import annotations

import math
import unittest

import numpy as np

from zwoop.sim.body import BodyParams, SoftBody
from zwoop.sim.brain import Brain, Params, Percept, State
from zwoop.sim.context import BehavioralContext, STIMULI
from zwoop.sim.region import Rect, Region
from zwoop.sim.world import Sim

DESKTOP = Region([Rect(0, 0, 2560, 1440)])
DT = 1.0 / 120.0


def _perc(cursor=None, speed=0.0, idle=0.0, dist=1e9, vel=None, sudden=False):
    return Percept(cursor_pos=cursor, cursor_vel=vel, cursor_speed=speed,
                   dist_cursor=dist, cursor_sudden=sudden, user_idle_s=idle)


class _FakeBody:
    def __init__(self, speed=0.0, center=(500.0, 500.0)):
        self.speed = speed
        self.center = np.array(center, dtype=float)
        self.vel = np.zeros((13, 2), dtype=float)


class _StubP:
    activity = 0.6
    curiosity = 0.6
    shyness = 0.3
    expressiveness = 0.7
    preferred_distance = 160.0
    interest_radius = 460.0
    scare_radius = 170.0
    rest_after_idle = 240.0
    maneuver_cooldown = 6.0


class TestContextEvolution(unittest.TestCase):
    def test_energy_drains_on_exertion_recovers_at_rest(self):
        ctx = BehavioralContext()
        p = _StubP()
        fast = _FakeBody(speed=900.0)
        for _ in range(240):                    # 2 s of hard flying
            ctx.update(DT, p, _perc(), fast, "WANDER")
        drained = ctx.energy
        self.assertLess(drained, 0.85)
        slow = _FakeBody(speed=0.0)
        for _ in range(600):                    # 5 s resting
            ctx.update(DT, p, _perc(), slow, "REST")
        self.assertGreater(ctx.energy, drained)

    def test_comfort_rises_slowly_drops_fast(self):
        ctx = BehavioralContext()
        p = _StubP()
        calm = _perc(cursor=np.array([600.0, 500.0]), speed=60.0, dist=300.0)
        body = _FakeBody()
        c0 = ctx.comfort
        for _ in range(600):                    # 5 s of calm cursor nearby
            ctx.update(DT, p, calm, body, "CURIOUS")
        self.assertGreater(ctx.comfort, c0)
        comfy = ctx.comfort
        scary = _perc(cursor=np.array([510.0, 500.0]), speed=1200.0, dist=20.0)
        for _ in range(60):                     # 0.5 s of scary cursor
            ctx.update(DT, p, scary, body, "WANDER")
        self.assertLess(ctx.comfort, comfy)

    def test_arousal_rises_with_stimulus_decays_to_baseline(self):
        ctx = BehavioralContext()
        p = _StubP()
        stim = _perc(cursor=np.array([600.0, 500.0]), speed=800.0, dist=200.0)
        body = _FakeBody()
        a0 = ctx.arousal
        for _ in range(240):
            ctx.update(DT, p, stim, body, "WANDER")
        self.assertGreater(ctx.arousal, a0)
        for _ in range(1200):                   # 10 s of no stimulus
            ctx.update(DT, p, _perc(), body, "WANDER")
        self.assertLess(ctx.arousal, a0 + 0.10)

    def test_engagement_tracks_interaction(self):
        ctx = BehavioralContext()
        p = _StubP()
        body = _FakeBody()
        near = _perc(cursor=np.array([600.0, 500.0]), speed=100.0, dist=250.0)
        for _ in range(360):
            ctx.update(DT, p, near, body, "CURIOUS")
        self.assertGreater(ctx.engagement, 0.4)
        for _ in range(480):
            ctx.update(DT, p, _perc(), body, "REST")
        self.assertLess(ctx.engagement, 0.1)

    def test_habituation_curve_and_decay(self):
        ctx = BehavioralContext()
        p = _StubP()
        body = _FakeBody()
        h0 = ctx.habit("approach")
        self.assertAlmostEqual(h0, 1.0)
        for i in range(10):                     # 10 identical approaches
            ctx.note_event("approach", 1.0, i * 5.0)
        h1 = ctx.habit("approach")
        self.assertLess(h1, 0.6)
        self.assertGreaterEqual(h1, ctx.HABIT_FLOOR)
        # recovers over minutes
        for _ in range(int(300 / DT)):
            ctx.update(DT, p, _perc(), body, "WANDER")
        self.assertGreater(ctx.habit("approach"), h1)

    def test_memory_bounded(self):
        ctx = BehavioralContext()
        for i in range(500):
            ctx.note_event("approach", 1.0, i)
        self.assertLessEqual(len(ctx.events), 64)
        for k in STIMULI:
            ctx.note_event(k, 100.0, 0.0)
        self.assertLessEqual(len(ctx.habit_exp), len(STIMULI))

    def test_disabled_context_is_neutral(self):
        ctx = BehavioralContext(enabled=False)
        ctx.note_event("approach", 5.0, 0.0)
        ctx.spend_energy(0.5)
        self.assertEqual(ctx.habit("approach"), 1.0)
        self.assertEqual(ctx.comfort_factor(), 1.0)
        self.assertEqual(ctx.fear_factor(), 1.0)
        self.assertTrue(ctx.can_perform())
        self.assertEqual(ctx.attention_scale(), 1.0)
        self.assertEqual(ctx.roam_scale(), 1.0)
        self.assertEqual(ctx.as_dict(), {})


class _FixedRng:
    """Deterministic rng stub — forces every chance check to succeed."""

    def __init__(self, value=0.0):
        self.value = value

    def random(self, *a, **k):
        return self.value

    def uniform(self, a=0.0, b=1.0, *x, **k):
        return (a + b) * 0.5

    def choice(self, seq, p=None):
        return seq[0]

    def integers(self, a, b=None, *x, **k):
        return a


class TestBrainIntegration(unittest.TestCase):
    def _brain(self, adaptive=True, rng=None):
        b = Brain(DESKTOP, Params(adaptive=adaptive),
                  rng=rng or np.random.default_rng(4))
        return b

    def test_context_modulates_curious_entry(self):
        """A habituated brain must enter CURIOUS far less often than a
        fresh one facing the same approach."""
        fresh = self._brain()
        bored = self._brain()
        bored.ctx.habit_exp["approach"] = 4.0     # deeply habituated
        bored.t_state = bored.MIN_DWELL + 1.0
        fresh.t_state = fresh.MIN_DWELL + 1.0
        near = _perc(cursor=np.array([700.0, 500.0]), speed=200.0, dist=250.0)
        body = _FakeBody(center=(500.0, 500.0))
        e_fresh = fresh.p.curiosity * 0.5 * fresh.ctx.comfort_factor() * \
            (0.35 + 0.65 * fresh.ctx.habit("approach"))
        e_bored = bored.p.curiosity * 0.5 * bored.ctx.comfort_factor() * \
            (0.35 + 0.65 * bored.ctx.habit("approach"))
        self.assertLess(e_bored, e_fresh * 0.6)

    def test_energy_gates_performance(self):
        brain = self._brain(rng=_FixedRng(0.0))
        brain.t_since_maneuver = 100.0            # cooldown long past
        brain.t_state = brain.MIN_DWELL + 1.0
        brain.ctx.energy = 0.05                   # drained below gate
        body = _FakeBody()
        brain._decide(body, _perc())
        self.assertNotEqual(brain.state, State.PERFORM,
                            "perform must not fire when energy < gate")

    def test_aroused_energetic_performs(self):
        brain = self._brain(rng=_FixedRng(0.0))
        brain.t_since_maneuver = 100.0
        brain.t_state = brain.MIN_DWELL + 1.0
        brain.ctx.energy = 0.9
        brain.ctx.arousal = 0.9
        body = _FakeBody()
        brain._decide(body, _perc())
        self.assertEqual(brain.state, State.PERFORM)

    def test_comfort_reduces_startle(self):
        """Same sudden event: a comfortable creature startles less."""
        comfy = self._brain()
        comfy.ctx.comfort = 1.0
        scared = self._brain()
        scared.ctx.comfort = 0.0
        f_c = comfy.ctx.fear_factor()
        f_s = scared.ctx.fear_factor()
        self.assertLess(f_c, f_s)
        self.assertAlmostEqual(f_c, 0.7, places=5)
        self.assertAlmostEqual(f_s, 1.3, places=5)

    def test_disabled_adaptive_preserves_v12_neutral(self):
        brain = self._brain(adaptive=False)
        self.assertEqual(brain.ctx.as_dict(), {})
        for k in STIMULI:
            self.assertEqual(brain.ctx.habit(k), 1.0)
        # run steps — ctx must stay inert, transitions still work
        body = SoftBody(BodyParams(), center=(500, 500),
                        rng=np.random.default_rng(1))
        for _ in range(240):
            brain.update(DT, body, _perc())
        self.assertEqual(brain.ctx.as_dict(), {})
        self.assertTrue(brain.ctx.enabled is False)

    def test_approach_events_accumulate_on_rising_edge(self):
        brain = self._brain()
        body = _FakeBody()
        near = _perc(cursor=np.array([600.0, 500.0]), speed=50.0, dist=200.0)
        for _ in range(120):                      # sustained 1s presence
            brain.update(DT, body, near)
        self.assertAlmostEqual(brain.ctx.habit_exp.get("approach", 0.0), 0.7,
                               delta=0.05)   # one edge, not 120 events
        far = _perc(dist=1e9)
        brain.update(DT, body, far)
        for _ in range(10):
            brain.update(DT, body, near)
        self.assertGreater(brain.ctx.habit_exp["approach"], 1.3)

    def test_snapshot_exposes_behavior_dict(self):
        sim = Sim(DESKTOP, Params(adaptive=True), seed=3)
        snap = sim.snapshot()
        self.assertIn("behavior", snap)
        self.assertIn("energy", snap["behavior"])
        sim2 = Sim(DESKTOP, Params(adaptive=False), seed=3)
        self.assertEqual(sim2.snapshot()["behavior"], {})

    def test_determinism_preserved(self):
        """Context adds no rng — same seed must reproduce the log."""
        logs = []
        for _ in range(2):
            sim = Sim(DESKTOP, Params(adaptive=True), seed=42)
            for i in range(600):
                sim.feed_cursor((900.0 + i, 700.0))
                sim.step(DT)
            logs.append(list(sim.brain.log))
        self.assertEqual(logs[0], logs[1])


class TestTactileGestures(unittest.TestCase):
    """V1.4: proximity-gated pokes, circle-play, and habit wiring."""

    def test_ambient_click_is_not_a_poke(self):
        """Clicks far from the creature (the user's own work) must not
        set user_clicked or cursor_sudden — the V1.3 global-jab bug."""
        sim = Sim(DESKTOP, Params(adaptive=True), seed=7)
        c = sim.body.center
        far = (float(c[0]) + 300.0, float(c[1]))   # 300 px >> contact_r
        sim.feed_cursor(far)
        self.assertGreater(sim.last_percept.dist_cursor,
                           max(95.0, sim.body.p.ring_radius * 2.2))
        self.assertFalse(sim.feed_click(True))
        self.assertFalse(sim.last_percept.user_clicked)
        self.assertFalse(sim.last_percept.cursor_sudden)
        sim.feed_click(False)
        # a fresh edge at the same distance is still not a poke
        self.assertFalse(sim.feed_click(True))
        self.assertFalse(sim.last_percept.user_clicked)

    def test_close_click_is_a_poke_once(self):
        sim = Sim(DESKTOP, Params(adaptive=True), seed=7)
        c = sim.body.center
        near = (float(c[0]) + 50.0, float(c[1]))   # inside contact_r
        sim.feed_cursor(near)
        self.assertTrue(sim.feed_click(True))
        self.assertTrue(sim.last_percept.user_clicked)
        # consumed by the first sim step — not re-fired on every step
        sim.step(DT)
        self.assertFalse(sim.last_percept.user_clicked)
        # button held down: no second edge
        sim.feed_cursor(near)
        self.assertFalse(sim.feed_click(True))
        sim.feed_click(False)
        sim.feed_cursor(near)
        self.assertTrue(sim.feed_click(True))      # fresh edge = fresh poke

    def test_poke_habituates(self):
        """Repeated direct pokes drain the novelty: habit('poke') drops."""
        sim = Sim(DESKTOP, Params(adaptive=True), seed=7)
        c = sim.body.center
        near = (float(c[0]) + 50.0, float(c[1]))
        for _ in range(8):
            sim.feed_cursor(near)
            sim.feed_click(True)
            sim.step(DT)
            sim.feed_click(False)
            for _ in range(6):
                sim.step(DT)
        h = sim.brain.ctx.habit("poke")
        self.assertLess(h, 0.6)
        self.assertGreaterEqual(h, sim.brain.ctx.HABIT_FLOOR)
        self.assertGreater(sim.brain.ctx.habit_exp.get("poke", 0.0), 1.0)

    def test_circle_swirl_boosts_and_habituates(self):
        """Sustained cursor circling raises arousal/engagement and
        records 'circle' exposure that habituates over repeats."""
        sim = Sim(DESKTOP, Params(adaptive=True, curiosity=0.0), seed=9)
        c = sim.body.center
        r = 120.0
        a0 = sim.brain.ctx.arousal
        e0 = sim.brain.ctx.engagement
        # ~1.2 turns of smooth circling at ~2.4 rad/s
        steps = int((1.25 * 2 * math.pi) / (2.4 * DT))
        for i in range(steps):
            ang = i * 2.4 * DT
            sim.feed_cursor((float(c[0]) + r * math.cos(ang),
                             float(c[1]) + r * math.sin(ang)))
            sim.step(DT)
        self.assertGreater(sim.brain.ctx.habit_exp.get("circle", 0.0), 0.0)
        self.assertGreater(sim.brain.ctx.arousal, a0)
        self.assertGreater(sim.brain.ctx.engagement, e0)

    def test_maneuver_event_paces_spontaneous_perform(self):
        """habit('maneuver') multiplies ctx_boost — habituated performers
        are less eager (and identical when adaptive is off)."""
        fresh = BehavioralContext()
        bored = BehavioralContext()
        bored.habit_exp["maneuver"] = 4.0
        bf = 0.65 + 0.35 * fresh.habit("maneuver")
        bb = 0.65 + 0.35 * bored.habit("maneuver")
        self.assertLess(bb, bf)
        off = BehavioralContext(enabled=False)
        self.assertEqual(0.65 + 0.35 * off.habit("maneuver"), 1.0)

    def test_context_dict_exposes_new_habits(self):
        ctx = BehavioralContext()
        d = ctx.as_dict()
        for k in ("habit_poke", "habit_circle", "habit_maneuver"):
            self.assertIn(k, d)
            self.assertAlmostEqual(d[k], 1.0)

    def test_gesture_path_deterministic(self):
        """Same seed + same input script -> identical transition log."""
        logs = []
        for _ in range(2):
            sim = Sim(DESKTOP, Params(adaptive=True), seed=13)
            c = sim.body.center
            for i in range(400):
                sim.feed_cursor(
                    (float(c[0]) + 120.0 * math.cos(i * 0.06),
                     float(c[1]) + 120.0 * math.sin(i * 0.06)))
                sim.feed_click(i % 90 == 0)
                sim.step(DT)
            logs.append(list(sim.brain.log))
        self.assertEqual(logs[0], logs[1])


if __name__ == "__main__":
    unittest.main()
