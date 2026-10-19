"""M8: behavior-linked trail reactivity.

Context links (V1.3): the continuous BehavioralContext dims/boosts
trails; user-global `behavior_modifiers` overrides merge over preset
behavior values; Motion Composer keys validate through the schema.
"""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from zwoop.trails.reactive import ReactiveController
from zwoop.trails.schema import (
    default_behavior_modifiers,
    validate_preset_dict,
    validate_trails_config,
)
from zwoop.trails.engine import TrailEngine
from zwoop.trails.presets import PresetStore
import tempfile


def _snap(ctx=None, speed=250.0, state="WANDER"):
    s = {"state": state, "speed": speed,
         "vel": np.array([[speed, 0.0]]), "center": np.array([500.0, 400.0]),
         "t": 1.0}
    if ctx is not None:
        s["behavior"] = ctx
    return s


def _run(rc, ctx, frames=240, **snap_kw):
    """Drive a controller to steady state and return final modulation."""
    mod = None
    for _ in range(frames):
        mod = rc.update(1 / 60.0, _snap(ctx, **snap_kw),
                        default_behavior_modifiers())
    return mod


class TestContextLinks(unittest.TestCase):
    def test_low_energy_dims_intensity(self):
        full = _run(ReactiveController(), {"energy": 1.0, "arousal": 0.5,
                                           "engagement": 0.5,
                                           "comfort": 0.5,
                                           "habit_approach": 1.0})
        drained = _run(ReactiveController(), {"energy": 0.0, "arousal": 0.5,
                                              "engagement": 0.5,
                                              "comfort": 0.5,
                                              "habit_approach": 1.0})
        self.assertLess(drained.intensity_mult, full.intensity_mult)
        self.assertLess(drained.particle_rate_mult, full.particle_rate_mult)

    def test_arousal_boosts_glow(self):
        calm = _run(ReactiveController(), {"energy": 1.0, "arousal": 0.0,
                                           "engagement": 0.5,
                                           "habit_approach": 1.0})
        hot = _run(ReactiveController(), {"energy": 1.0, "arousal": 1.0,
                                          "engagement": 0.5,
                                          "habit_approach": 1.0})
        self.assertGreater(hot.glow_mult, calm.glow_mult)

    def test_engagement_swells(self):
        cold = _run(ReactiveController(), {"energy": 1.0, "arousal": 0.5,
                                           "engagement": 0.0,
                                           "habit_approach": 1.0})
        warm = _run(ReactiveController(), {"energy": 1.0, "arousal": 0.5,
                                           "engagement": 1.0,
                                           "habit_approach": 1.0})
        self.assertGreater(warm.width_mult, cold.width_mult)
        self.assertGreater(warm.length_mult, cold.length_mult)

    def test_familiarity_fades_intensity(self):
        novel = _run(ReactiveController(), {"energy": 1.0, "arousal": 0.5,
                                            "engagement": 0.5,
                                            "habit_approach": 1.0})
        bored = _run(ReactiveController(), {"energy": 1.0, "arousal": 0.5,
                                            "engagement": 0.5,
                                            "habit_approach": 0.0})
        self.assertLess(bored.intensity_mult, novel.intensity_mult)

    def test_no_context_is_v12_identical(self):
        """Empty/absent context == pure V1.2 modulation path."""
        a = _run(ReactiveController(), None)
        b = _run(ReactiveController(), {})
        c = _run(ReactiveController(), {"energy": 1.0, "arousal": 0.5,
                                        "engagement": 0.5,
                                        "habit_approach": 1.0},
                 )  # all-neutral context -> link terms ~= 0
        for m in (a, b, c):
            self.assertAlmostEqual(m.intensity_mult, a.intensity_mult, places=3)
            self.assertAlmostEqual(m.glow_mult, a.glow_mult, places=3)

    def test_zeroed_links_neutralize_context(self):
        beh = default_behavior_modifiers()
        for k in ("arousal_to_glow", "energy_to_dim",
                  "engagement_to_swell", "habituation_to_fade"):
            beh[k] = 0.0
        rc1, rc2 = ReactiveController(), ReactiveController()
        m1 = m2 = None
        for _ in range(240):
            m1 = rc1.update(1 / 60.0, _snap({"energy": 0.0, "arousal": 1.0,
                                             "engagement": 1.0,
                                             "habit_approach": 0.0}), beh)
            m2 = rc2.update(1 / 60.0, _snap({"energy": 1.0, "arousal": 0.0,
                                             "engagement": 0.0,
                                             "habit_approach": 1.0}), beh)
        self.assertAlmostEqual(m1.intensity_mult, m2.intensity_mult, places=3)
        self.assertAlmostEqual(m1.glow_mult, m2.glow_mult, places=3)

    def test_bounds_hold_at_extremes(self):
        mod = _run(ReactiveController(), {"energy": 0.0, "arousal": 1.0,
                                          "engagement": 1.0,
                                          "habit_approach": 0.0})
        self.assertGreaterEqual(mod.intensity_mult, 0.04)
        self.assertLessEqual(mod.intensity_mult, 1.9)
        self.assertGreaterEqual(mod.glow_mult, 0.30)
        self.assertLessEqual(mod.glow_mult, 1.95)
        self.assertGreaterEqual(mod.width_mult, 0.4)
        self.assertLessEqual(mod.length_mult, 1.9)

    def test_modulation_carries_context(self):
        ctx = {"energy": 0.7, "arousal": 0.8}
        mod = ReactiveController().update(1 / 60.0, _snap(ctx),
                                          default_behavior_modifiers())
        self.assertEqual(mod.context, ctx)


class TestModifierMerge(unittest.TestCase):
    """engine.step: user behavior_modifiers win over preset behavior."""

    def _engine(self, preset_beh, user_mods):
        cfg = validate_trails_config({})
        cfg["behavior_modifiers"].update(user_mods)
        with tempfile.TemporaryDirectory() as tmp:
            store = PresetStore(user_dir=tmp)
            eng = TrailEngine(cfg, preset_store=store)
            preset = validate_preset_dict({
                "id": "ctx_probe", "name": "Probe",
                "layers": [{"id": "l0", "family": "ribbon"}],
                "behavior": preset_beh,
            }, strict=False)
            eng.load_preset(preset, clear_existing=True)
            self._eng = eng
            captured = {}
            orig = eng.reactive.update
            def spy(dt, snap, beh_cfg, **kw):
                captured.update(beh_cfg)
                return orig(dt, snap, beh_cfg, **kw)
            eng.reactive.update = spy
            eng.step(1 / 60.0, _snap({"energy": 1.0}))
            return captured

    def test_user_override_wins(self):
        cfg = self._engine({"wander_intensity": 0.9},
                           {"wander_intensity": 2.0})
        self.assertAlmostEqual(cfg["wander_intensity"], 2.0)

    def test_default_equal_key_does_not_flatten_preset(self):
        # user modifier equals shipped default -> treated as "not set",
        # the preset's own custom value must survive
        cfg = self._engine({"wander_intensity": 0.9},
                           {"wander_intensity": 0.75})
        self.assertAlmostEqual(cfg["wander_intensity"], 0.9)

    def test_enabled_toggle_merges(self):
        cfg = self._engine({}, {"enabled": True})
        self.assertTrue(cfg["enabled"])


class TestSchemaContextLinks(unittest.TestCase):
    def test_defaults_include_context_links(self):
        beh = default_behavior_modifiers()
        for k in ("arousal_to_glow", "energy_to_dim",
                  "engagement_to_swell", "habituation_to_fade"):
            self.assertIn(k, beh)

    def test_preset_behavior_validates_new_keys(self):
        p = validate_preset_dict({
            "id": "v13p", "name": "V13",
            "layers": [{"id": "l0", "family": "ribbon"}],
            "behavior": {"arousal_to_glow": 1.2, "energy_to_dim": 0.9,
                         "engagement_to_swell": 1.1,
                         "habituation_to_fade": 0.8},
        }, strict=True)
        self.assertAlmostEqual(p["behavior"]["arousal_to_glow"], 1.2)
        self.assertAlmostEqual(p["behavior"]["energy_to_dim"], 0.9)
        self.assertAlmostEqual(p["behavior"]["engagement_to_swell"], 1.1)
        self.assertAlmostEqual(p["behavior"]["habituation_to_fade"], 0.8)

    def test_trails_config_behavior_modifiers_validate(self):
        cfg = validate_trails_config({
            "behavior_modifiers": {"arousal_to_glow": 1.5,
                                   "habituation_to_fade": 0.2}})
        self.assertAlmostEqual(
            cfg["behavior_modifiers"]["arousal_to_glow"], 1.5)
        self.assertAlmostEqual(
            cfg["behavior_modifiers"]["habituation_to_fade"], 0.2)


if __name__ == "__main__":
    unittest.main()
