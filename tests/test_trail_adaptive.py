"""Adaptive tail — the creature dresses its wake to fit the moment.

Covers the mood scorer (situation -> tail + felt wave rate), the
wardrobe's dwell/grace hysteresis, the felt-frequency glide, config
validation, and the engine integration (adaptive_wave_hz reaching the
modulation and worn presets restoring on disable).
"""
import os
import sys
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from diffy.trails.adaptive import (
    AdaptiveTail, MOODS, DWELL_S, USER_GRACE_S)
from diffy.trails.engine import TrailEngine
from diffy.trails.reactive import ReactiveModulation
from diffy.trails.schema import (
    default_trails_config, validate_trails_config)


def _snap(state='WANDER', speed=200.0, maneuver=None, ctx=None,
          regard=None, duet=None, shared=None, space=None, intent=None):
    return {
        'state': state,
        'speed': speed,
        'vel': np.array([[speed, 0.0]]),
        'center': np.array([500.0, 400.0]),
        't': 1.0,
        'maneuver': maneuver,
        'intent': intent if intent else (
            {'phase': 'flight'} if state == 'PERFORM' else {}),
        'behavior': ctx or {},
        'regard': regard or {},
        'duet': duet or {'phase': 'idle'},
        'shared_attention': shared or {'phase': 'idle'},
        'space': space or {'active': False, 'seconds': 0.0},
    }


def _engine(adaptive=True):
    cfg = validate_trails_config({})
    cfg['adaptive'] = adaptive
    return TrailEngine(cfg, preset_store=None, seed=7)


def _drive(at, engine, snap, frames=1, norm_speed=0.4):
    hz = None
    mod = ReactiveModulation(norm_speed=norm_speed)
    for _ in range(frames):
        hz = at.update(1 / 60, snap, mod, engine)
    return hz


class TestMoodScoring(unittest.TestCase):
    """Each situation picks its tail — the wardrobe's first duty."""

    def setUp(self):
        self.engine = _engine()
        self.at = self.engine.adaptive
        self.at._mood_since = -1e9

    def _mood_after(self, snap, frames=3):
        for _ in range(frames):
            _drive(self.at, self.engine, snap)
        return self.at.mood, self.engine.active_preset.get('id')

    def test_startle_wears_the_storm(self):
        mood, pid = self._mood_after(_snap(state='STARTLE', speed=600))
        self.assertEqual(mood, 'alarm')
        self.assertEqual(pid, MOODS['alarm'][0])

    def test_rest_wears_the_mist(self):
        mood, pid = self._mood_after(
            _snap(state='REST', ctx={'energy': 0.1}))
        self.assertEqual(mood, 'rest')
        self.assertEqual(pid, MOODS['rest'][0])

    def test_curious_wears_the_dust(self):
        mood, pid = self._mood_after(_snap(state='CURIOUS'))
        self.assertEqual(mood, 'curious')
        self.assertEqual(pid, MOODS['curious'][0])

    def test_dive_wears_the_jet(self):
        mood, pid = self._mood_after(
            _snap(state='PERFORM', maneuver='dive', speed=700))
        self.assertEqual(mood, 'dart')
        self.assertEqual(pid, MOODS['dart'][0])

    def test_swoop_wears_the_swirl(self):
        mood, pid = self._mood_after(
            _snap(state='PERFORM', maneuver='swoop', speed=500,
                  ctx={'arousal': 0.9}))
        self.assertEqual(mood, 'play')
        self.assertEqual(pid, MOODS['play'][0])

    def test_space_boundary_wears_the_ink(self):
        mood, pid = self._mood_after(
            _snap(space={'active': True, 'seconds': 30.0}))
        self.assertEqual(mood, 'space')
        self.assertEqual(pid, MOODS['space'][0])

    def test_shared_mark_wears_the_veil(self):
        mood, pid = self._mood_after(
            _snap(shared={'phase': 'remembering'}))
        self.assertEqual(mood, 'sharing')
        self.assertEqual(pid, MOODS['sharing'][0])

    def test_plain_wander_keeps_the_home_tail(self):
        mood, pid = self._mood_after(_snap())
        self.assertEqual(mood, 'home')
        self.assertEqual(pid, 'nebula_silk')


class TestWardrobeHysteresis(unittest.TestCase):

    def setUp(self):
        self.engine = _engine()
        self.at = self.engine.adaptive

    def test_dwell_blocks_a_flicker(self):
        self.at._mood_since = time.perf_counter()
        hz = _drive(self.at, self.engine, _snap(state='CURIOUS'))
        self.assertEqual(self.at.mood, 'home')
        self.assertEqual(self.engine.active_preset.get('id'), 'nebula_silk')
        self.assertIsNotNone(hz)

    def test_manual_pick_holds_the_wardrobe(self):
        self.engine.load_preset('plasma_jet')
        self.at._mood_since = -1e9
        _drive(self.at, self.engine, _snap(state='CURIOUS'))
        self.assertEqual(self.at.mood, 'home')
        self.assertEqual(self.engine.active_preset.get('id'), 'plasma_jet')

    def test_grace_expiry_lets_the_moment_dress_it(self):
        self.engine.load_preset('plasma_jet')
        self.at._grace_until = -1e9
        self.at._mood_since = -1e9
        _drive(self.at, self.engine, _snap(state='CURIOUS'))
        self.assertEqual(self.at.mood, 'curious')
        self.assertEqual(self.engine.active_preset.get('id'),
                         MOODS['curious'][0])

    def test_startle_preempts_dwell_but_not_grace(self):
        self.at._mood_since = time.perf_counter()
        _drive(self.at, self.engine, _snap(state='STARTLE', speed=600))
        self.assertEqual(self.at.mood, 'alarm')
        self.engine.load_preset('moon_mist')
        _drive(self.at, self.engine, _snap(state='STARTLE', speed=600))
        self.assertEqual(self.engine.active_preset.get('id'), 'moon_mist')


class TestFeltFrequency(unittest.TestCase):

    def setUp(self):
        self.engine = _engine()
        self.at = self.engine.adaptive

    def test_hz_glides_not_jumps(self):
        self.at._mood_since = -1e9
        h0 = self.at.current_hz
        hz = _drive(self.at, self.engine, _snap('STARTLE', 600))
        self.assertGreater(hz, h0)
        self.assertLess(hz, MOODS['alarm'][1] * 1.4)
        for _ in range(600):
            hz = _drive(self.at, self.engine,
                        _snap('STARTLE', 600), norm_speed=1.0)
        self.assertAlmostEqual(hz, MOODS['alarm'][1] * 1.25, delta=0.3)

    def test_hz_stays_bounded(self):
        self.at._mood_since = -1e9
        for snap in (
                _snap(state='STARTLE', speed=2000, ctx={'arousal': 1.0}),
                _snap(state='REST', ctx={'energy': 0.0, 'arousal': 0.0})):
            self.at._mood_since = -1e9
            for _ in range(900):
                hz = _drive(self.at, self.engine, snap)
                self.assertGreaterEqual(hz, 0.4)
                self.assertLessEqual(hz, 11.5)


class TestEngineIntegration(unittest.TestCase):

    def test_step_injects_the_felt_rate_and_wears(self):
        eng = _engine(adaptive=True)
        eng.adaptive._mood_since = -1e9
        snap = _snap(state='CURIOUS')
        snap['pos'] = np.full((13, 2), 500.0)
        eng.step(1 / 60, snap)
        self.assertIsNotNone(eng.last_modulation.adaptive_wave_hz)
        self.assertEqual(eng.active_preset.get('id'), MOODS['curious'][0])
        self.assertEqual(eng.cfg['active_preset'], 'nebula_silk')

    def test_disable_rewears_the_configured_tail(self):
        eng = _engine(adaptive=True)
        eng.adaptive._mood_since = -1e9
        snap = _snap(state='CURIOUS')
        snap['pos'] = np.full((13, 2), 500.0)
        eng.step(1 / 60, snap)
        self.assertEqual(eng.active_preset.get('id'), MOODS['curious'][0])
        eng.cfg['adaptive'] = False
        eng.step(1 / 60, _snap())
        self.assertEqual(eng.active_preset.get('id'), 'nebula_silk')
        self.assertIsNone(eng.last_modulation.adaptive_wave_hz)

    def test_off_by_default_leaves_everything_alone(self):
        eng = _engine(adaptive=False)
        snap = _snap('STARTLE', 600)
        snap['pos'] = np.full((13, 2), 500.0)
        eng.step(1 / 60, snap)
        self.assertIsNone(eng.last_modulation.adaptive_wave_hz)
        self.assertEqual(eng.active_preset.get('id'), 'nebula_silk')


class TestSchema(unittest.TestCase):

    def test_default_is_off_and_validates(self):
        self.assertFalse(default_trails_config()['adaptive'])
        self.assertTrue(
            validate_trails_config({'adaptive': True})['adaptive'])

    def test_status_line_reads_the_moment(self):
        at = AdaptiveTail()
        self.assertIn('at ease', at.status())


if __name__ == '__main__':
    unittest.main()
