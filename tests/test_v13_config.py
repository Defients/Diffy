"""M9: V1.3 config migration, tray sense toggles, Studio modes, preset."""

import json
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from zwoop.config import Config, DEFAULTS
from zwoop.app import (
    ZwoopApp, CMD_ADAPTIVE, CMD_PERS, CMD_SPATIAL, CMD_SPATIAL_AVOID)
from zwoop.platform_win.spatial import SpatialObserver
from zwoop.sim.region import Rect, Region
from zwoop.sim.spatial import SpatialSnapshot
from zwoop.sim.world import Sim
from zwoop.trails.presets import BUNDLED_PRESETS, PresetStore
from zwoop.trails.schema import validate_trails_config, validate_preset_dict
from zwoop.ui.trail_studio import TrailStudio


class TestConfigV13(unittest.TestCase):
    def _cfg(self, data: dict | None = None) -> Config:
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data if data is not None else {}, f)
            return Config(path)
        finally:
            os.unlink(path)

    def test_version_stamps_current(self):
        import zwoop
        cfg = self._cfg({"version": "1.2.0"})
        self.assertEqual(cfg.get("version"), zwoop.__version__)

    def test_spatial_defaults_materialize(self):
        # a V1.2 file has no spatial block -> defaults appear on load
        cfg = self._cfg({"version": "1.2.0", "personality": "chill"})
        self.assertTrue(cfg.get("spatial.enabled"))
        self.assertTrue(cfg.get("spatial.avoid_windows"))
        self.assertAlmostEqual(cfg.get("spatial.poll_interval"), 0.5)

    def test_spatial_poll_clamped(self):
        cfg = self._cfg({"spatial": {"poll_interval": 0.01}})
        self.assertAlmostEqual(cfg.get("spatial.poll_interval"), 0.2)
        cfg2 = self._cfg({"spatial": {"poll_interval": "bogus"}})
        self.assertAlmostEqual(cfg2.get("spatial.poll_interval"), 0.5)
        cfg3 = self._cfg({"spatial": {"poll_interval": 99.0}})
        self.assertAlmostEqual(cfg3.get("spatial.poll_interval"), 5.0)

    def test_adaptive_and_flags_coerced(self):
        cfg = self._cfg({"behavior": {"adaptive": 0},
                         "spatial": {"enabled": 0, "avoid_windows": 0}})
        self.assertFalse(cfg.get("behavior.adaptive"))
        self.assertFalse(cfg.get("spatial.enabled"))
        self.assertFalse(cfg.get("spatial.avoid_windows"))

    def test_expert_mode_roundtrip(self):
        self.assertTrue(self._cfg(None).get("studio.expert_mode"))
        cfg = self._cfg({"studio": {"expert_mode": False}})
        self.assertFalse(cfg.get("studio.expert_mode"))
        # save + reload persists the preference
        cfg.set("studio.expert_mode", False)
        cfg.save()
        cfg2 = Config(cfg.path)
        self.assertFalse(cfg2.get("studio.expert_mode"))
        os.unlink(cfg2.path)

    def test_personality_switch_preserves_non_knob_flags(self):
        """A personality preset only rewrites the knobs it defines —
        feature flags and tunables it doesn't own must survive."""
        cfg = self._cfg({"behavior": {"adaptive": False,
                                      "interest_radius": 500.0}})
        cfg.apply_personality("hyper")
        self.assertEqual(cfg.get("personality"), "hyper")
        self.assertAlmostEqual(cfg.get("behavior.activity"), 0.9)   # preset knob
        self.assertFalse(cfg.get("behavior.adaptive"))              # user flag survives
        self.assertAlmostEqual(cfg.get("behavior.interest_radius"), 500.0)

    def test_non_dict_sections_coerced_to_defaults(self):
        """Corrupt file: a section replaced by a scalar must not crash
        load — it resets to that section's defaults."""
        cfg = self._cfg({"creature": 5, "behavior": "oops",
                         "spatial": None, "studio": [1, 2]})
        self.assertAlmostEqual(cfg.get("creature.size"), 1.0)
        self.assertTrue(cfg.get("behavior.adaptive"))
        self.assertTrue(cfg.get("spatial.enabled"))
        self.assertTrue(cfg.get("studio.expert_mode"))

    def test_package_version_matches_schema_version(self):
        import zwoop
        self.assertEqual(zwoop.__version__, DEFAULTS["version"])


class TestTraySenseToggles(unittest.TestCase):
    def _app(self) -> ZwoopApp:
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        self.addCleanup(lambda: os.path.exists(path) and os.unlink(path))
        app = ZwoopApp.__new__(ZwoopApp)
        with open(path, "w", encoding="utf-8") as f:
            f.write("{}")
        app.cfg = Config(path)
        app.sim = Sim(Region([Rect(0, 0, 1920, 1080)]), seed=3)
        app.spatial = SpatialObserver(enabled=True, interval=0.2)
        app.sim.spatial.enabled = True
        return app

    def test_spatial_toggle_flips_observer_and_model(self):
        app = self._app()
        app.sim.spatial.update(SpatialSnapshot(
            t=1.0, windows=(Rect(0, 0, 100, 100),)))
        app._on_command(CMD_SPATIAL)
        self.assertFalse(app.cfg.get("spatial.enabled"))
        self.assertFalse(app.spatial.enabled)
        self.assertFalse(app.sim.spatial.enabled)
        self.assertEqual(app.sim.spatial.windows, ())   # cleared on disable
        app._on_command(CMD_SPATIAL)
        self.assertTrue(app.cfg.get("spatial.enabled"))
        self.assertTrue(app.spatial.enabled)
        self.assertTrue(app.sim.spatial.enabled)

    def test_avoid_windows_toggle_flips_param(self):
        app = self._app()
        app._on_command(CMD_SPATIAL_AVOID)
        self.assertFalse(app.cfg.get("spatial.avoid_windows"))
        self.assertFalse(app.sim.p.spatial_avoid)
        app._on_command(CMD_SPATIAL_AVOID)
        self.assertTrue(app.sim.p.spatial_avoid)

    def test_adaptive_toggle_flips_context(self):
        app = self._app()
        self.assertTrue(app.sim.brain.ctx.enabled)
        app._on_command(CMD_ADAPTIVE)
        self.assertFalse(app.cfg.get("behavior.adaptive"))
        self.assertFalse(app.sim.p.adaptive)
        self.assertFalse(app.sim.brain.ctx.enabled)
        app._on_command(CMD_ADAPTIVE)
        self.assertTrue(app.sim.brain.ctx.enabled)

    def test_toggle_persists_to_disk(self):
        app = self._app()
        app._on_command(CMD_SPATIAL_AVOID)
        cfg2 = Config(app.cfg.path)
        self.assertFalse(cfg2.get("spatial.avoid_windows"))

    def test_personality_switch_keeps_param_identity_and_flags(self):
        """Regression: the old handler rebound brain.p to a NEW Params,
        silently orphaning sim.p (set_size_scale, spatial_avoid,
        adaptive writes landed on a dead object). It also re-enabled
        ctx because the rebuilt Params always default adaptive=True."""
        app = self._app()
        app._on_command(CMD_ADAPTIVE)               # user disables adaptive
        self.assertFalse(app.sim.brain.ctx.enabled)
        app._on_command(CMD_PERS + 2)               # -> "hyper"
        self.assertIs(app.sim.p, app.sim.brain.p)   # still one object
        self.assertEqual(app.cfg.get("personality"), "hyper")
        self.assertAlmostEqual(app.sim.brain.p.activity, 0.9)
        # the user's adaptive-off choice survived the switch end-to-end
        self.assertFalse(app.cfg.get("behavior.adaptive"))
        self.assertFalse(app.sim.brain.p.adaptive)
        self.assertFalse(app.sim.brain.ctx.enabled)
        # a later sim.p write still reaches the brain
        app._on_command(CMD_SPATIAL_AVOID)
        self.assertFalse(app.sim.brain.p.spatial_avoid)


class TestStudioModes(unittest.TestCase):
    def test_expert_flag_and_callback(self):
        seen = []
        studio = TrailStudio(
            validate_trails_config({}),
            preset_store=PresetStore(
                user_dir=tempfile.mkdtemp()),
            expert_mode=False,
            on_mode_change=lambda v: seen.append(v),
        )
        self.assertFalse(studio.expert_mode)
        # headless: notebook not built, flag still flips + callback fires
        studio.set_mode(True)
        self.assertTrue(studio.expert_mode)
        self.assertEqual(seen, [True])
        # same value -> no callback
        studio.set_mode(True)
        self.assertEqual(seen, [True])
        studio.set_mode(False)
        self.assertEqual(seen, [True, False])
        self.assertFalse(studio.expert_mode)

    def test_default_mode_is_expert(self):
        studio = TrailStudio(validate_trails_config({}),
                             preset_store=PresetStore(
                                 user_dir=tempfile.mkdtemp()))
        self.assertTrue(studio.expert_mode)


class TestVitalPulsePreset(unittest.TestCase):
    def test_preset_registered_and_valid(self):
        self.assertIn("vital_pulse", BUNDLED_PRESETS)
        p = BUNDLED_PRESETS["vital_pulse"]
        self.assertEqual(p["name"], "Vital Pulse")
        self.assertEqual(len(p["layers"]), 2)
        # strict re-validation must round-trip cleanly
        p2 = validate_preset_dict(p, strict=True)
        self.assertEqual(p2["id"], "vital_pulse")

    def test_context_link_overrides(self):
        beh = BUNDLED_PRESETS["vital_pulse"]["behavior"]
        self.assertAlmostEqual(beh["arousal_to_glow"], 1.4)
        self.assertAlmostEqual(beh["energy_to_dim"], 0.85)
        self.assertAlmostEqual(beh["engagement_to_swell"], 1.1)
        self.assertAlmostEqual(beh["habituation_to_fade"], 0.6)

    def test_store_resolves_it(self):
        store = PresetStore(user_dir=tempfile.mkdtemp())
        p = store.get("vital_pulse")
        self.assertIsNotNone(p)
        self.assertTrue(store.is_builtin("vital_pulse"))


if __name__ == "__main__":
    unittest.main()
