"""V3.0 expansion — the wider move set, the four new tails, the voice
shimmer feed, dream constellations on the glass, the broader learning
vocabulary, and the multi-game registry.

Covers:
  - bounce / spiral / weave: registry presence, deterministic factories,
    finite bounded trajectories, anticipation profiles, phase tags,
    adaptive-wardrobe classification, reactive spiral coil
  - constellation_weave / voice_harmonic / dream_aurora / kinetic_bounce:
    bundled, categorized, valid
  - Voice.voice_state: render-facing envelope, no rng, hush clears
  - Glass.press_constellation: deterministic layout, session mark,
    luminance patch, bloom emission
  - Learning vocabulary: gesture_place + heard_* kinds, runtime summaries
  - Games: registry hit/miss, generic session milestones
"""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffy.sim.region import Rect, Region
from diffy.sim import steering as st
from diffy.sim.intent import PROFILES

DT = 1.0 / 120.0
DESKTOP = Region([Rect(0, 0, 2560, 1440)])
NEW_MANEUVERS = ("bounce", "spiral", "weave")


class TestNewManeuvers(unittest.TestCase):

    def _make(self, name, pos=(900.0, 500.0), seed=7, **kw):
        return st.REGISTRY[name](np.asarray(pos, dtype=float),
                                 np.random.default_rng(seed), DESKTOP, **kw)

    def test_registry_contains_new_kinds(self):
        for name in NEW_MANEUVERS:
            self.assertIn(name, st.REGISTRY)

    def test_factories_are_deterministic(self):
        for name in NEW_MANEUVERS:
            a = self._make(name)
            b = self._make(name)
            self.assertEqual(a.duration, b.duration, name)
            for t in (0.0, 0.25, 0.5, 0.75, 1.0):
                np.testing.assert_allclose(a.target(t), b.target(t),
                                           err_msg=f"{name} t={t}")

    def test_trajectories_finite_and_bounded(self):
        for name in NEW_MANEUVERS:
            for seed in (1, 7, 42):
                m = self._make(name, seed=seed)
                self.assertGreater(m.duration, 0.4)
                self.assertGreaterEqual(m.windup, 0.0)
                self.assertLess(m.windup, m.duration)
                pts = np.array([m.target(t / 40.0) for t in range(41)])
                self.assertTrue(np.isfinite(pts).all(), name)
                # a show that wandered far past the desktop is a bug —
                # region margin is generous, not infinite
                self.assertTrue(
                    DESKTOP.contains(pts[:, 0].mean(),
                                     pts[:, 1].mean(), -700.0), name)

    def test_profiles_present_for_new_kinds(self):
        for name in NEW_MANEUVERS:
            p = PROFILES[name]
            self.assertGreaterEqual(p.orient_s, 0.0)
            self.assertGreaterEqual(p.anticipate_s, 0.0)
            self.assertGreater(p.follow_s, 0.0)
            self.assertTrue(0.0 <= p.urgency <= 1.0)

    def test_phase_tags_emit_for_each_kind(self):
        """Trails parse 'name:phase' — every new kind must emit them."""
        from diffy.sim.body import BodyParams  # noqa: F401  (import check)
        from diffy.sim.brain import Params, State
        from diffy.sim.world import Sim
        for name in NEW_MANEUVERS:
            sim = Sim(DESKTOP, Params(), seed=11)
            for _ in range(120):
                sim.step(DT)
            sim.brain._intent_seq.clear()
            m = st.REGISTRY[name](sim.body.center, sim.brain.rng,
                                  sim.region, scale=sim.p.size_scale)
            sim.brain._enter(State.PERFORM, maneuver=m)
            tags = set()
            for _ in range(int(3.5 / DT)):
                sim.step(DT)
                if sim.last_out.maneuver:
                    tags.add(sim.last_out.maneuver)
                if sim.brain.state != State.PERFORM:
                    break
            for want in (f"{name}:orient", f"{name}:windup", name,
                         f"{name}:follow"):
                self.assertIn(want, tags, f"{name} missing {want}: {tags}")
            self.assertTrue(np.isfinite(sim.body.pos).all())


class TestAdaptiveAndReactive(unittest.TestCase):

    def _snap(self, maneuver, state="PERFORM", speed=500.0):
        return {
            "state": state,
            "speed": speed,
            "vel": np.array([[speed, 0.0]]),
            "center": np.array([500.0, 400.0]),
            "t": 1.0,
            "maneuver": maneuver,
            "intent": {"phase": "flight"},
            "behavior": {},
            "regard": {},
            "duet": {"phase": "idle"},
            "shared_attention": {"phase": "idle"},
            "space": {"active": False, "seconds": 0.0},
        }

    def test_new_maneuvers_classified_as_play(self):
        from diffy.trails.adaptive import AdaptiveTail, MOODS, _PLAY_MANEUVERS
        from diffy.trails.engine import TrailEngine
        from diffy.trails.reactive import ReactiveModulation
        from diffy.trails.schema import validate_trails_config
        for name in NEW_MANEUVERS:
            self.assertIn(name, _PLAY_MANEUVERS)
        cfg = validate_trails_config({})
        cfg["adaptive"] = True
        eng = TrailEngine(cfg, preset_store=None, seed=7)
        at = eng.adaptive
        at._mood_since = -1e9
        for name in NEW_MANEUVERS:
            at._mood_since = -1e9
            for _ in range(3):
                at.update(1 / 60, self._snap(name),
                          ReactiveModulation(), eng)
            self.assertEqual(at.mood, "play", name)
            self.assertEqual(eng.active_preset.get("id"), MOODS["play"][0])

    def test_spiral_coils_the_wake(self):
        from diffy.trails.reactive import ReactiveController
        ctl = ReactiveController()
        mod = None
        for _ in range(240):  # let smoothing converge on the coil target
            mod = ctl.update(1 / 60, self._snap("spiral"), {})
        self.assertIsNotNone(mod)
        self.assertGreater(mod.spiral_mult, 1.25)

    def test_weave_and_bounce_modulate(self):
        from diffy.trails.reactive import ReactiveController
        for name, attr in (("weave", "intensity_mult"),
                           ("bounce", "width_mult")):
            ctl = ReactiveController()
            mod = None
            for _ in range(240):
                mod = ctl.update(1 / 60, self._snap(name), {})
            self.assertGreater(getattr(mod, attr), 1.0, name)


class TestNewPresets(unittest.TestCase):

    EXPECTED = {
        "constellation_weave": "cosmic",
        "voice_harmonic": "ethereal",
        "dream_aurora": "ethereal",
        "kinetic_bounce": "playful",
    }

    def test_new_presets_bundled_and_categorized(self):
        from diffy.trails.presets import BUNDLED_PRESETS, PresetStore
        for pid, collection in self.EXPECTED.items():
            self.assertIn(pid, BUNDLED_PRESETS)
            self.assertEqual(BUNDLED_PRESETS[pid]["category"],
                             collection, pid)
        self.assertEqual(len(BUNDLED_PRESETS), 30)

    def test_new_presets_validate_and_render_safe(self):
        import tempfile
        from diffy.trails.presets import PresetStore
        with tempfile.TemporaryDirectory() as tmp:
            store = PresetStore(user_dir=tmp)
            for pid in self.EXPECTED:
                p = store.get(pid)
                self.assertEqual(p["id"], pid)
                self.assertGreaterEqual(len(p["layers"]), 1)
                self.assertLessEqual(len(p["layers"]), 6)
                for layer in p["layers"]:
                    self.assertTrue(np.isfinite(
                        float(layer.get("width_px", 0))))


class _StubOut:
    """Stand-in for SoundOut — accepts every call, stays alive."""

    def __init__(self):
        self.alive = True
        self.played = []

    def play(self, wav):
        self.played.append(wav)
        return True

    def stop(self):
        self.played.clear()


class TestVoiceState(unittest.TestCase):

    def _voice(self, clock):
        from diffy.voice import Voice
        return Voice(enabled=True, volume=0.5, out=_StubOut(),
                     rng=np.random.default_rng(3), clock=clock)

    def test_silent_until_a_call_leaves(self):
        now = [1000.0]
        v = self._voice(lambda: now[0])
        self.assertIsNone(v.voice_state())
        self.assertFalse(v.is_playing())

    def test_envelope_tracks_the_call(self):
        now = [1000.0]
        v = self._voice(lambda: now[0])
        self.assertTrue(v.say("chirp"))
        self.assertTrue(v.is_playing())
        st0 = v.voice_state()
        self.assertEqual(st0["kind"], "chirp")
        self.assertTrue(0.0 <= st0["envelope"] <= 1.0)
        self.assertTrue(0.0 <= st0["pitch"] <= 1.0)
        now[0] += 0.2
        st1 = v.voice_state()
        self.assertGreaterEqual(st1["envelope"], st0["envelope"])
        now[0] += 60.0
        self.assertIsNone(v.voice_state())
        self.assertFalse(v.is_playing())

    def test_hush_clears_the_envelope(self):
        now = [1000.0]
        v = self._voice(lambda: now[0])
        self.assertTrue(v.say("chirp"))
        v.hush()
        self.assertIsNone(v.voice_state())
        self.assertFalse(v.is_playing())


class TestDreamConstellations(unittest.TestCase):

    def test_press_is_deterministic(self):
        from diffy.impressions import Glass
        a, b = Glass(), Glass()
        pos = np.array([640.0, 360.0])
        self.assertTrue(a.press_constellation(pos, 10.0, fact="a dream"))
        self.assertTrue(b.press_constellation(pos, 10.0, fact="a dream"))
        pa, pb = a.items[-1].points, b.items[-1].points
        self.assertIsNotNone(pa)
        np.testing.assert_allclose(pa, pb)
        self.assertGreaterEqual(len(pa), 3)
        self.assertLessEqual(len(pa), 5)
        self.assertTrue(np.isfinite(pa).all())

    def test_mark_is_session_only_and_named(self):
        from diffy.impressions import Glass
        g = Glass()
        self.assertTrue(g.press_constellation(
            np.array([100.0, 100.0]), 5.0,
            fact="an imagined constellation"))
        item = g.items[-1]
        self.assertEqual(item.kind, "learning_dream")
        self.assertEqual(item.form, "constellation")
        self.assertIn("imagined", item.fact)

    def test_patch_is_finite_luminance(self):
        from diffy.impressions import Glass, _render_constellation
        g = Glass()
        g.press_constellation(np.array([0.0, 0.0]), 5.0)
        pts = g.items[-1].points
        patch = _render_constellation(pts, 60.0)
        self.assertEqual(patch.ndim, 2)
        self.assertTrue(np.isfinite(patch).all())
        self.assertGreater(patch.max(), 0.0)
        self.assertLessEqual(patch.max(), 1.0 + 1e-6)

    def test_blooms_carry_the_asterism(self):
        from diffy.impressions import Glass
        g = Glass()
        g.press_constellation(np.array([200.0, 200.0]), 5.0)
        g.now = 6.0   # let the mark breathe before compositing
        blooms = g.snapshot()["blooms"]
        kinds = {b.get("form") for b in blooms}
        self.assertIn("constellation", kinds)
        bloom = next(b for b in blooms
                     if b.get("form") == "constellation")
        self.assertIn("points", bloom)
        self.assertIn("tube", bloom)


class TestLearningVocabulary(unittest.TestCase):

    def test_new_kinds_in_interactions(self):
        from diffy.learning.model import INTERACTIONS
        self.assertIn("gesture_place", INTERACTIONS)
        for k in ("heard_laugh", "heard_whistle", "heard_clap",
                  "heard_call", "heard_dance", "heard_praise",
                  "heard_shh", "heard_hum"):
            self.assertIn(k, INTERACTIONS)

    def test_runtime_summaries(self):
        from diffy.learning.runtime import LearningRuntime
        rt = LearningRuntime.__new__(LearningRuntime)
        rt._session = "s"
        seen = []
        rt.submit = lambda name, **kw: (seen.append(
            kw.get("observation")), True)[1]
        self.assertTrue(rt.interaction("gesture_place", "e1", 1.0))
        self.assertIn("ledge", seen[-1].summary)
        self.assertEqual(seen[-1].scope, "interaction")
        self.assertTrue(rt.interaction("heard_dance", "e2", 1.0))
        self.assertIn("audible cue", seen[-1].summary)
        self.assertIn("dance", seen[-1].summary)


class _Cfg:
    """Minimal cfg stand-in — only the games block is consulted."""

    def __init__(self, games):
        self._games = dict(games)

    def get(self, key, default=None):
        if key == "games":
            return self._games
        return default


class TestGameRegistry(unittest.TestCase):

    def test_registry_hits_and_misses(self):
        from diffy.games.registry import game_for_app, is_game_app
        for exe, gid in (("valorant.exe", "valorant"),
                         ("cs2.exe", "counter_strike_2"),
                         ("dota2.exe", "dota_2"),
                         ("overwatch.exe", "overwatch_2"),
                         ("javaw.exe", "minecraft"),
                         ("bg3.exe", "baldurs_gate_3")):
            hit = game_for_app(exe)
            self.assertIsNotNone(hit, exe)
            spec, role = hit
            self.assertEqual(spec.id, gid, exe)
            self.assertEqual(role, "match")
        spec, role = game_for_app("leagueclientux.exe")
        self.assertEqual(spec.id, "league_of_legends")
        self.assertEqual(role, "client")
        self.assertFalse(is_game_app("notepad.exe"))

    def test_generic_milestone_for_feedless_games(self):
        from diffy.games.commentator import GameCommentator
        com = GameCommentator(_Cfg({"enabled": True, "live_data": False,
                                    "chatty": "normal"}))
        t0 = 5000.0
        first = com.tick(t0, "valorant.exe")
        self.assertIsNotNone(first)
        self.assertIn("session is live", first.text)
        self.assertEqual(com.phase, "match")
        line = com.tick(t0 + 1250.0, "valorant.exe")
        self.assertIsNotNone(line)
        self.assertIn("VALORANT", line.text)
        self.assertIn("Twenty minutes", line.text)


if __name__ == "__main__":
    unittest.main()
