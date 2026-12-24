"""The music ear — a chosen line, a shared groove.

Covers:
  - adaptive floor + onset detection: silence hears nothing; a kick-hat
    groove emits "music", "beat", and a sane tempo estimate
  - musicality gating: steady broadband noise never reads as a song
  - big-moment detection: energy returning after a lull is a "dance"
  - Brain.hear: "music"/"beat" felt-state shifts, heard_* bus events,
    the bob gated by interact like every other invitation
  - the facade: honest status with no capture, device spec forms
  - config: the music ear defaults off and clamps like the mic line
"""

import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffy.config import Config
from diffy.mind.contracts import AnimationIntent
from diffy.mind.music import MusicAnalyzer, MusicListener, SR

from zwoop.sim.brain import Params
from zwoop.sim.region import Rect, Region
from zwoop.sim.world import Sim

DT = 1.0 / 120.0
DESKTOP = Region([Rect(0, 0, 1920, 1080)])


def _noise(dur, amp=0.05, seed=4):
    n = int(dur * SR)
    x = np.random.default_rng(seed).standard_normal(n).astype(np.float32)
    return (x * amp).astype(np.float32)


def _silence(dur, amp=0.0003, seed=1):
    return _noise(dur, amp=amp, seed=seed)


def _sine(freq, dur, amp=0.05):
    t = np.arange(int(dur * SR)) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def _add(x, seg, i0):
    i1 = min(x.size, i0 + seg.size)
    if i1 > i0:
        x[i0:i1] += seg[:i1 - i0]
    return x


def _kick(amp=0.55):
    t = np.arange(int(0.07 * SR)) / SR
    f = 60.0 + 90.0 * np.exp(-t * 30.0)
    return (amp * np.exp(-t * 40.0)
            * np.sin(2 * np.pi * np.cumsum(f) / SR)).astype(np.float32)


def _hat(amp=0.12, seed=9):
    n = int(0.02 * SR)
    x = np.random.default_rng(seed).standard_normal(n)
    return (amp * x * np.exp(-np.arange(n) / (0.004 * SR))).astype(np.float32)


def _bass(freq, dur, amp=0.18):
    t = np.arange(int(dur * SR)) / SR
    env = np.minimum(1.0, t * 40.0) * np.minimum(1.0, (dur - t) * 40.0)
    return (amp * env * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def _groove(bpm=120.0, bars=8, seed=3):
    """Kick on quarters, hats on eighths, a low root every bar — the
    smallest honest song."""
    spb = 60.0 / bpm
    dur = bars * 4 * spb
    x = _noise(dur, amp=0.0006, seed=seed)
    for b in range(bars * 4):
        t0 = int(b * spb * SR)
        _add(x, _kick(), t0)
        _add(x, _hat(), t0 + int(0.5 * spb * SR))
        if b % 4 == 0:
            _add(x, _bass(55.0, spb * 3.8), t0)
    return x


def _analyzer(**kw):
    an = MusicAnalyzer(**kw)
    an.floor = 0.001          # deterministic room, post-warmup
    return an


def _feed(an, *chunks, t0=0.0):
    out, t = [], t0
    for ch in chunks:
        out.extend(an.feed(ch, t))
        t += len(ch) / SR
    return out, t


class TestAnalyzer(unittest.TestCase):

    def test_silence_hears_nothing(self):
        an = _analyzer()
        out, _ = _feed(an, _silence(3.0))
        self.assertEqual(out, [])
        self.assertFalse(an.playing)
        self.assertEqual(an.describe(), "quiet")

    def test_groove_is_music_with_a_beat(self):
        an = _analyzer()
        out, _ = _feed(an, _silence(0.5), _groove(bpm=120.0, bars=8))
        kinds = [e.kind for e in out]
        self.assertIn("music", kinds)
        self.assertTrue(an.playing)
        beats = [e for e in out if e.kind == "beat"]
        self.assertGreaterEqual(len(beats), 16)
        self.assertTrue(all(0.15 <= b.intensity <= 1.0 for b in beats))
        # the tempo estimate should find the 120 BPM lattice
        self.assertTrue(100.0 <= an.bpm <= 140.0, an.bpm)

    def test_music_event_carries_a_mood(self):
        an = _analyzer()
        out, _ = _feed(an, _silence(0.5), _groove(bars=6))
        music = [e for e in out if e.kind == "music"]
        self.assertTrue(music)
        self.assertIn(music[0].mood, ("playful", "happy", "thoughtful"))
        self.assertGreater(music[0].intensity, 0.2)

    def test_steady_noise_is_not_a_song(self):
        an = _analyzer()
        out, _ = _feed(an, _silence(0.5), _noise(6.0, amp=0.06))
        self.assertNotIn("music", [e.kind for e in out])
        self.assertFalse(an.playing)

    def test_music_event_repeats_while_playing(self):
        an = _analyzer()
        out, _ = _feed(an, _silence(0.5), _groove(bars=14))
        pings = [e for e in out if e.kind == "music"]
        # ~28 s of song -> one start plus keep-alives every ~5 s
        self.assertGreaterEqual(len(pings), 3)

    def test_energy_return_invites_a_dance(self):
        an = _analyzer()
        groove = _groove(bars=6)
        lull = _noise(5.0, amp=0.002, seed=5)
        ret = _groove(bars=4, seed=6) * 1.6
        out, _ = _feed(an, _silence(0.5), groove, lull, ret)
        kinds = [e.kind for e in out]
        self.assertIn("dance", kinds)
        ev = next(e for e in out if e.kind == "dance")
        self.assertEqual(ev.intent, AnimationIntent.BOUNCE)

    def test_song_ends_on_real_quiet(self):
        an = _analyzer()
        _feed(an, _silence(0.5), _groove(bars=4))
        self.assertTrue(an.playing)
        out, _ = _feed(an, _silence(4.0), t0=20.0)
        self.assertFalse(an.playing)
        self.assertEqual(an.describe(), "quiet")

    def test_reset_clears_the_room(self):
        an = _analyzer()
        _feed(an, _silence(0.5), _groove(bars=4))
        an.reset()
        self.assertFalse(an.playing)
        self.assertEqual(an.bpm, 0.0)
        out, _ = _feed(an, _silence(2.0), t0=30.0)
        self.assertEqual(out, [])


class TestListenerFacade(unittest.TestCase):

    def test_disabled_poll_is_quiet_and_honest(self):
        ear = MusicListener()
        self.assertEqual(ear.poll(0.0), [])
        self.assertIn("off", ear.status_text)

    def test_enable_without_capture_stays_honest(self):
        ear = MusicListener()
        ear.set_enabled(True)
        ear.set_held(False)
        self.assertEqual(ear.poll(1.0), [])
        self.assertTrue(ear.status_text)
        ear.close()

    def test_queued_blocks_flow_through_the_analyzer(self):
        ear = MusicListener()
        ear.enabled, ear._held = True, False
        ear._stream, ear._dev_name = object(), "Test Line"
        for chunk in (_silence(0.5), _groove(bars=6)):
            ear._q.append(chunk.astype(np.float32))
        out = ear.poll(1.0)
        self.assertIn("music", [e.kind for e in out])
        self.assertIn("Listening", ear.status_text)

    def test_status_describes_the_song(self):
        ear = MusicListener()
        ear.enabled, ear._held = True, False
        ear._stream, ear._dev_name = object(), "Test Line"
        ear._q.append(_silence(0.5))
        ear.poll(0.5)
        ear._q.append(_groove(bars=6))
        ear.poll(16.0)
        self.assertIn("groove", ear.status_text)
        self.assertIn("BPM", ear.status_text)

    def test_note_is_empty_before_anything_heard(self):
        ear = MusicListener()
        self.assertEqual(ear.note(5.0), "")

    def test_note_reports_the_groove_not_the_song(self):
        ear = MusicListener()
        ear._q.append(_silence(0.4))
        ear.poll(0.4)
        ear._q.append(_groove(bars=5))
        ear.poll(16.0)
        note = ear.note(18.5)
        self.assertIn("nothing is recorded", note)
        self.assertIn("groove", note)

    def test_device_spec_forms(self):
        ear = MusicListener()
        ear.set_device(-1)
        self.assertIsNone(ear._device)
        ear.set_device("")
        self.assertIsNone(ear._device)
        ear.set_device(None)
        self.assertIsNone(ear._device)
        ear.set_device(2)
        self.assertEqual(ear._device, 2)
        ear.set_device("Stereo Mix")
        self.assertEqual(ear._device, "Stereo Mix")

    def test_missing_device_falls_back_and_says_so(self):
        ear = MusicListener(device="Gone Line")
        ear._sd = object()
        ear.list_devices = lambda: [(0, "Stereo Mix")]
        self.assertIsNone(ear._resolve_device())
        self.assertIn("not found", ear._warn)

    def test_resample_lands_on_analysis_rate(self):
        ear = MusicListener()
        ear._sr = 48000
        x = _sine(440, 0.1, amp=0.2)
        y = ear._resample(x)
        self.assertAlmostEqual(len(y), len(x) / 3.0, delta=2)
        # endpoints are preserved so block seams don't drift
        self.assertAlmostEqual(y[0], x[0], places=5)
        self.assertAlmostEqual(y[-1], x[-1], places=5)


class TestBrainListening(unittest.TestCase):
    """heard_music / heard_beat through the sim: felt state, bus, gating."""

    def _sim(self, seed=7, **kw):
        return Sim(DESKTOP, Params(**kw), seed=seed)

    def _step(self, sim, n, cursor=(960.0, 540.0)):
        for _ in range(n):
            sim.feed_cursor(cursor)
            sim.step(DT)

    def test_music_posts_event_and_shifts_state(self):
        sim = self._sim()
        c0 = sim.brain.ctx.comfort
        e0 = sim.brain.ctx.engagement
        self.assertTrue(sim.brain.hear("music", 0.8))
        self.assertGreater(sim.brain.ctx.comfort, c0)
        self.assertGreater(sim.brain.ctx.engagement, e0)
        evs = [e for e in sim.brain.events.drain(sim.brain.t)]
        self.assertIn("heard_music", [e.kind for e in evs])

    def test_beat_posts_event(self):
        sim = self._sim()
        self.assertTrue(sim.brain.hear("beat", 0.9))
        evs = [e for e in sim.brain.events.drain(sim.brain.t)]
        self.assertIn("heard_beat", [e.kind for e in evs])

    def test_beat_moves_the_body(self):
        sim = self._sim()
        self._step(sim, 30)
        sim.brain.hear("beat", 0.9)
        peak = 0.0
        for _ in range(24):
            sim.feed_cursor(None)
            sim.step(DT)
            peak = max(peak, float(sim.body.speed))
        self.assertGreater(peak, 30.0)

    def test_interact_off_mutes_the_groove_not_the_feeling(self):
        sim_off = self._sim(interact=False)
        sim_ctl = self._sim(interact=False)
        a0 = sim_off.brain.ctx.arousal
        sim_off.brain.hear("beat", 0.9)
        self.assertGreater(sim_off.brain.ctx.arousal, a0)
        peak_off = peak_ctl = 0.0
        for _ in range(36):
            for s in (sim_off, sim_ctl):
                s.feed_cursor(None)
                s.step(DT)
            peak_off = max(peak_off, float(sim_off.body.speed))
            peak_ctl = max(peak_ctl, float(sim_ctl.body.speed))
        self.assertLess(peak_off, peak_ctl + 30.0)

    def test_beats_habituate_the_groove(self):
        sim = self._sim()
        for _ in range(6):
            sim.brain.hear("beat", 0.9)
            self._step(sim, 24)
        h = sim.brain.ctx.habit("sound")
        # the groove settles but never dies — the habit floor holds
        self.assertGreater(h, 0.29)
        self.assertLess(h, 0.8)


class TestMusicConfig(unittest.TestCase):

    def _cfg(self, overrides=None):
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        try:
            os.remove(path)
        except OSError:
            pass
        return Config(path=path, overrides=overrides)

    def test_defaults_are_off(self):
        cfg = self._cfg()
        self.assertFalse(cfg.get("ears.music"))
        self.assertEqual(cfg.get("ears.music_device"), -1)

    def test_hand_edits_are_clamped(self):
        cfg = self._cfg({"ears": {"music": 1, "music_device": "nope"}})
        self.assertTrue(cfg.get("ears.music"))
        self.assertEqual(cfg.get("ears.music_device"), "nope")

    def test_device_normalization(self):
        cfg = self._cfg({"ears": {"music_device": "Stereo Mix"}})
        self.assertEqual(cfg.get("ears.music_device"), "Stereo Mix")
        cfg = self._cfg({"ears": {"music_device": "4"}})
        self.assertEqual(cfg.get("ears.music_device"), 4)
        cfg = self._cfg({"ears": {"music_device": "   "}})
        self.assertEqual(cfg.get("ears.music_device"), -1)
        cfg = self._cfg({"ears": {"music_device": {"x": 1}}})
        self.assertEqual(cfg.get("ears.music_device"), -1)


if __name__ == "__main__":
    unittest.main()
