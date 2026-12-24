"""Ears — ambient hearing: prosody -> heard events -> felt state.

Covers:
  - adaptive noise floor + VAD: silence yields nothing; utterances open
    and close on their own margins
  - vocal gestures needing no STT: whistle, clap, shush, hum, laughter
  - speech mood hints from honest prosody (bright/lively -> excited,
    rising close -> curious, low/flat -> sleepy or thoughtful)
  - the bounded word-cue vocabulary maps onto real heard-kinds
  - Brain.hear: felt-state shifts, heard_* bus events, gesture gating
    and habituation
  - config: the ears section defaults safely and clamps
"""

import math
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffy.config import Config
from diffy.mind.ears import (DiffyEars, HeardEvent, ProsodyAnalyzer,
                             KeywordSpotter, WORD_CUES, SR, FRAME)
from diffy.render.mood_glow import (MoodGlow, MOOD_PALETTES,
                                    CHANNEL_PALETTES, WORD_TINT)
from diffy.render.rasterizer import Rasterizer
from diffy.render.theme import THEMES, THEME_KEYS
from diffy.sim.brain import HEARD_KINDS

from zwoop.sim.brain import Brain, Params, State
from zwoop.sim.region import Rect, Region
from zwoop.sim.world import Sim

DT = 1.0 / 120.0
DESKTOP = Region([Rect(0, 0, 1920, 1080)])


def _sine(freq, dur, amp=0.05):
    t = np.arange(int(dur * SR)) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def _voiced(f0, dur, amp=0.15):
    """A three-partial voiced tone — speech-like, not a pure whistle."""
    t = np.arange(int(dur * SR)) / SR
    x = amp * (np.sin(2 * np.pi * f0 * t)
               + 0.45 * np.sin(4 * np.pi * f0 * t)
               + 0.22 * np.sin(6 * np.pi * f0 * t))
    return x.astype(np.float32)


def _syllables(seq, gap=0.12):
    """A burst train of voiced syllables: [(f0, dur, amp), ...]."""
    out = [_voiced(f0, dur, amp) for f0, dur, amp in seq]
    g = np.zeros(int(gap * SR), dtype=np.float32)
    joined = []
    for i, s in enumerate(out):
        joined.append(s)
        if i + 1 < len(seq):
            joined.append(g)
    return np.concatenate(joined)


def _noise(dur, amp=0.05, lo_hz=0.0, seed=4):
    n = int(dur * SR)
    x = np.random.default_rng(seed).standard_normal(n).astype(np.float32)
    if lo_hz > 0.0:
        # high-shelf tilt, not a brick wall: a real shush keeps a little
        # low energy — zeroed bins would murder the spectral-flatness
        spec = np.fft.rfft(x)
        spec[:int(lo_hz * n / SR)] *= 0.2
        x = np.fft.irfft(spec, n).astype(np.float32)
        x *= amp / (np.sqrt(np.mean(x * x)) + 1e-12)
        return x
    return (x * amp).astype(np.float32)


def _silence(dur, amp=0.0003, seed=1):
    return _noise(dur, amp=amp, seed=seed)


def _analyzer(**kw):
    an = ProsodyAnalyzer(**kw)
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
        out, _ = _feed(an, _silence(2.5))
        self.assertEqual(out, [])
        self.assertLess(an.floor, 0.005)

    def test_floor_adapts_to_room(self):
        an = ProsodyAnalyzer()
        _feed(an, _silence(2.0, amp=0.01))
        self.assertGreater(an.floor, 0.002)
        self.assertLess(an.floor, 0.05)

    def test_whistle(self):
        an = _analyzer()
        out, _ = _feed(an, _silence(0.4), _sine(1400, 0.5), _silence(0.7))
        kinds = [e.kind for e in out]
        self.assertIn("whistle", kinds)
        ev = next(e for e in out if e.kind == "whistle")
        self.assertEqual(ev.mood, "curious")
        self.assertEqual(len(kinds), 1)

    def test_whistle_low_voice_is_not_one(self):
        # a sung note below the whistle band must not read as a whistle
        an = _analyzer()
        out, _ = _feed(an, _silence(0.4), _sine(400, 0.5), _silence(0.7))
        self.assertNotIn("whistle", [e.kind for e in out])

    def test_clap_is_a_transient_not_sustained(self):
        an = _analyzer()
        clap = _noise(0.02, amp=0.6)
        out, _ = _feed(an, _silence(0.5), clap, _silence(0.6))
        kinds = [e.kind for e in out]
        self.assertEqual(kinds, ["clap"])
        ev = out[0]
        from diffy.mind.contracts import AnimationIntent
        self.assertEqual(ev.intent, AnimationIntent.STARTLED_REACT)

    def test_sustained_noise_is_not_a_clap(self):
        an = _analyzer()
        out, _ = _feed(an, _silence(0.5), _noise(0.5, amp=0.2),
                       _silence(0.6))
        self.assertNotIn("clap", [e.kind for e in out])

    def test_shh(self):
        an = _analyzer()
        hiss = _noise(0.7, amp=0.03, lo_hz=2800)
        out, _ = _feed(an, _silence(0.5), hiss, _silence(0.7))
        kinds = [e.kind for e in out]
        self.assertIn("shh", kinds)
        self.assertEqual(next(e for e in out if e.kind == "shh").mood,
                         "sleepy")

    def test_laughter(self):
        an = _analyzer()
        # ha-ha-ha-ha: four short voiced bursts, real valleys between
        laugh = _syllables([(240, 0.08, 0.3)] * 4, gap=0.18)
        out, _ = _feed(an, _silence(0.5), laugh, _silence(0.7))
        self.assertIn("laugh", [e.kind for e in out])
        self.assertEqual(next(e for e in out if e.kind == "laugh").mood,
                         "happy")

    def test_hum(self):
        an = _analyzer()
        out, _ = _feed(an, _silence(0.5), _voiced(165, 0.8, amp=0.06),
                       _silence(0.7))
        kinds = [e.kind for e in out]
        self.assertIn("hum", kinds)
        self.assertEqual(next(e for e in out if e.kind == "hum").mood,
                         "thoughtful")

    def test_speech_loud_and_lively_is_excited(self):
        an = _analyzer()
        # big level, wide pitch wander across syllables; short gaps keep
        # the envelope continuous so it can't read as laughter
        speech = _syllables([(150, 0.11, 0.4), (230, 0.11, 0.4),
                             (180, 0.11, 0.4), (310, 0.11, 0.4),
                             (200, 0.11, 0.4)], gap=0.04)
        out, _ = _feed(an, _silence(0.5), speech, _silence(0.7))
        speech_evs = [e for e in out if e.kind == "speech"]
        self.assertTrue(speech_evs)
        self.assertEqual(speech_evs[0].mood, "excited")
        self.assertIsNone(speech_evs[0].intent)  # mood drives the gesture

    def test_speech_rising_close_is_curious(self):
        an = _analyzer()
        an.floor = 0.004
        # moderate level, pitch lifts at the end — a question
        speech = _syllables([(150, 0.14, 0.015), (160, 0.14, 0.015),
                             (165, 0.14, 0.015), (240, 0.14, 0.015)],
                            gap=0.10)
        out, _ = _feed(an, _silence(0.5), speech, _silence(0.7))
        speech_evs = [e for e in out if e.kind == "speech"]
        self.assertTrue(speech_evs)
        self.assertEqual(speech_evs[0].mood, "curious")

    def test_speech_low_and_flat_is_sleepy(self):
        an = _analyzer()
        an.floor = 0.002
        # two quiet, low, monotone syllables — too sparse to laugh,
        # too broken to hum, loud enough to open an utterance
        speech = _syllables([(135, 0.15, 0.006), (135, 0.15, 0.006)],
                            gap=0.30)
        out, _ = _feed(an, _silence(0.5), speech, _silence(0.7))
        speech_evs = [e for e in out if e.kind == "speech"]
        self.assertTrue(speech_evs)
        self.assertEqual(speech_evs[0].mood, "sleepy")

    def test_cooldown_bounds_repeats(self):
        an = _analyzer()
        first, t = _feed(an, _silence(0.4), _sine(1400, 0.5),
                         _silence(0.7))
        second, _ = _feed(an, _sine(1400, 0.5), _silence(0.7), t0=t)
        self.assertIn("whistle", [e.kind for e in first])
        self.assertNotIn("whistle", [e.kind for e in second])

    def test_blip_is_dropped(self):
        an = _analyzer()
        # a 60 ms creak opens an utterance but never reaches minimum
        out, _ = _feed(an, _silence(0.4), _voiced(200, 0.06, amp=0.05),
                       _silence(0.7))
        self.assertEqual(out, [])


class TestCueVocabulary(unittest.TestCase):

    def test_every_word_maps_to_a_heard_kind(self):
        self.assertTrue(WORD_CUES)
        self.assertLessEqual(set(WORD_CUES.values()), set(HEARD_KINDS))

    def test_vocabulary_is_tiny_and_fixed(self):
        self.assertLessEqual(len(WORD_CUES), 64)
        for word in WORD_CUES:
            self.assertTrue(word.isalpha())

    def test_spotter_degrades_without_model(self):
        ks = KeywordSpotter(data_dir=tempfile.mkdtemp())
        self.assertFalse(ks.ready)
        self.assertEqual(ks.feed(b"\x00" * 64, 0.0), [])


class TestBrainHearing(unittest.TestCase):
    """heard_* cues through the sim: felt state, bus, gating, habit."""

    def _sim(self, seed=7, **kw):
        return Sim(DESKTOP, Params(**kw), seed=seed)

    def _step(self, sim, n, cursor=(960.0, 540.0)):
        for _ in range(n):
            sim.feed_cursor(cursor)
            sim.step(DT)

    def test_hear_posts_event_and_shifts_state(self):
        sim = self._sim()
        a0 = sim.brain.ctx.arousal
        e0 = sim.brain.ctx.engagement
        self.assertTrue(sim.brain.hear("laugh", 0.8, pos=(960.0, 540.0)))
        self.assertGreater(sim.brain.ctx.arousal, a0)
        self.assertGreater(sim.brain.ctx.engagement, e0)
        self._step(sim, 12)
        self.assertLess(sim.brain.ctx.habit("sound"), 1.0)

    def test_settling_sound_pulls_arousal_down(self):
        sim = self._sim()
        sim.brain.ctx.arousal = 0.7
        c0 = sim.brain.ctx.comfort
        sim.brain.hear("shh", 0.9, pos=(960.0, 540.0))
        self.assertLess(sim.brain.ctx.arousal, 0.7)
        self.assertGreater(sim.brain.ctx.comfort, c0)

    def test_clap_moves_the_body(self):
        sim = self._sim()
        self._step(sim, 30)     # settle so the response is visible
        sim.brain.hear("clap", 0.9, pos=(960.0, 540.0))
        peak = 0.0
        for _ in range(36):
            sim.feed_cursor(None)
            sim.step(DT)
            peak = max(peak, float(sim.body.speed))
        self.assertGreater(peak, 40.0)

    def test_unknown_kind_is_rejected(self):
        sim = self._sim()
        self.assertFalse(sim.brain.hear("ultrasound", 0.9))
        self.assertFalse(sim.brain.hear("laugh", 0.0))

    def test_interact_off_mutes_the_answer_not_the_feeling(self):
        # paired control: the heard clap must not move the body beyond
        # what the same sim would have done anyway
        sim_off = self._sim(interact=False)
        sim_ctl = self._sim(interact=False)
        a0 = sim_off.brain.ctx.arousal
        sim_off.brain.hear("clap", 0.9, pos=(960.0, 540.0))
        self.assertGreater(sim_off.brain.ctx.arousal, a0)
        peak_off = peak_ctl = 0.0
        for _ in range(48):
            for s, acc in ((sim_off, "off"), (sim_ctl, "ctl")):
                s.feed_cursor(None)
                s.step(DT)
            peak_off = max(peak_off, float(sim_off.body.speed))
            peak_ctl = max(peak_ctl, float(sim_ctl.body.speed))
        self.assertLess(peak_off, peak_ctl + 30.0)
        self.assertNotIn(sim_off.brain.state, (State.PERFORM, State.STARTLE))

    def test_habituation_softens_repeated_calls(self):
        sim = self._sim()
        for _ in range(6):
            sim.brain.hear("call", 0.8, pos=(960.0, 540.0))
            self._step(sim, 24)
        h = sim.brain.ctx.habit("sound")
        self.assertGreater(h, 0.29)
        self.assertLess(h, 0.75)


class TestEarsFacade(unittest.TestCase):

    def test_disabled_poll_is_quiet_and_honest(self):
        ears = DiffyEars()
        self.assertEqual(ears.poll(0.0), [])
        self.assertIn("off", ears.status_text)

    def test_enable_without_capture_stays_honest(self):
        ears = DiffyEars()
        ears.set_enabled(True)
        ears.set_held(False)
        # Whatever this machine offers — a mic, no mic, no package —
        # the status must say something true and poll must not raise.
        self.assertEqual(ears.poll(1.0), [])
        self.assertTrue(ears.status_text)
        ears.close()

    def test_note_is_empty_before_anything_heard(self):
        ears = DiffyEars()
        self.assertEqual(ears.note(5.0), "")

    def test_device_list_is_a_list_whatever_the_box(self):
        ears = DiffyEars()
        devs = ears.list_devices()
        self.assertIsInstance(devs, list)
        for idx, name in devs:
            self.assertIsInstance(idx, int)
            self.assertIsInstance(name, str)

    def test_device_spec_forms(self):
        ears = DiffyEars()
        ears.set_device(-1)
        self.assertIsNone(ears._device)
        ears.set_device("")
        self.assertIsNone(ears._device)
        ears.set_device(None)
        self.assertIsNone(ears._device)
        ears.set_device(2)
        self.assertEqual(ears._device, 2)
        ears.set_device("USB Microphone")
        self.assertEqual(ears._device, "USB Microphone")

    def test_named_device_resolves_to_index(self):
        ears = DiffyEars(device="USB Mic")
        ears._sd = object()                      # pretend the import worked
        ears.list_devices = lambda: [(0, "USB Mic"), (1, "Stereo Mix")]
        self.assertEqual(ears._resolve_device(), 0)

    def test_missing_device_falls_back_and_says_so(self):
        ears = DiffyEars(device="Gone Mic")
        ears._sd = object()
        ears.list_devices = lambda: [(0, "USB Mic")]
        self.assertIsNone(ears._resolve_device())
        self.assertIn("not found", ears.status_text)


class TestEarsConfig(unittest.TestCase):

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
        self.assertFalse(cfg.get("ears.enabled"))
        self.assertAlmostEqual(cfg.get("ears.sensitivity"), 0.5)
        self.assertTrue(cfg.get("ears.keywords"))
        self.assertEqual(cfg.get("ears.device"), -1)

    def test_hand_edits_are_clamped(self):
        cfg = self._cfg({"ears": {"enabled": 1, "sensitivity": 5.0,
                                  "keywords": 0, "device": "nope"}})
        self.assertTrue(cfg.get("ears.enabled"))
        self.assertAlmostEqual(cfg.get("ears.sensitivity"), 1.0)
        self.assertFalse(cfg.get("ears.keywords"))
        self.assertEqual(cfg.get("ears.device"), "nope")

    def test_device_normalization(self):
        cfg = self._cfg({"ears": {"device": "USB Mic"}})
        self.assertEqual(cfg.get("ears.device"), "USB Mic")
        cfg = self._cfg({"ears": {"device": "3"}})
        self.assertEqual(cfg.get("ears.device"), 3)
        cfg = self._cfg({"ears": {"device": "   "}})
        self.assertEqual(cfg.get("ears.device"), -1)
        cfg = self._cfg({"ears": {"device": {"x": 1}}})
        self.assertEqual(cfg.get("ears.device"), -1)


class TestSentimentCues(unittest.TestCase):
    """The sentiment word set: vocabulary, brain kinds, felt shifts."""

    def test_every_cue_maps_to_a_real_kind(self):
        for word, kind in WORD_CUES.items():
            self.assertIn(kind, HEARD_KINDS, f"{word!r} -> {kind!r}")

    def test_tint_words_are_all_spottable(self):
        for word in WORD_TINT:
            self.assertIn(word, WORD_CUES, f"{word!r} can't be spotted")

    def test_love_and_hate_are_cues(self):
        self.assertEqual(WORD_CUES["love"], "warmth")
        self.assertEqual(WORD_CUES["hate"], "hostile")

    def test_sentiment_kinds_shift_felt_state(self):
        sim = Sim(DESKTOP, Params(), seed=7)
        c0 = sim.brain.ctx.comfort
        self.assertTrue(sim.brain.hear("warmth", 0.8,
                                       pos=(960.0, 540.0)))
        self.assertGreater(sim.brain.ctx.comfort, c0)
        sim2 = Sim(DESKTOP, Params(), seed=7)
        c1 = sim2.brain.ctx.comfort
        a1 = sim2.brain.ctx.arousal
        self.assertTrue(sim2.brain.hear("hostile", 0.8,
                                        pos=(960.0, 540.0)))
        self.assertLess(sim2.brain.ctx.comfort, c1)
        self.assertGreater(sim2.brain.ctx.arousal, a1)


class TestMoodGlow(unittest.TestCase):
    """Adaptive palette: word pressure, mood mix, decay, override."""

    def _glow(self):
        return MoodGlow()

    def test_palettes_cover_every_mood_and_role(self):
        for name in ("neutral", "curious", "happy", "playful",
                     "mischievous", "sleepy", "confused", "thoughtful",
                     "excited"):
            pal = MOOD_PALETTES[name]
            self.assertEqual(sorted(pal), sorted(THEME_KEYS))
            for rgb in pal.values():
                self.assertEqual(len(rgb), 3)
                for v in rgb:
                    self.assertGreaterEqual(v, 0.0)
                    self.assertLessEqual(v, 1.0)

    def test_one_word_nudges_repeats_saturate(self):
        g = self._glow()
        g.hear_word("love")
        w1 = g.channels["warmth"]
        self.assertGreater(w1, 0.2)
        self.assertLess(w1, 0.5)          # a nudge, not a slam
        g.hear_word("love"); g.hear_word("love")
        self.assertGreater(g.channels["warmth"], 0.9)

    def test_pressure_decays(self):
        g = self._glow()
        g.hear_word("hate")
        w0 = g.channels["hostile"]
        for i in range(int(28 / 0.05)):
            g.tick(i * 0.05, 0.05, "neutral", 0.0)
        self.assertLess(g.channels["hostile"], w0 * 0.6)
        self.assertGreater(g.channels["hostile"], w0 * 0.4)

    def test_mood_bases_the_palette(self):
        g = self._glow()
        for i in range(400):             # chase to steady state
            pal = g.tick(i * 0.05, 0.05, "happy", 0.85)
        hp = MOOD_PALETTES["happy"]
        for k in THEME_KEYS:
            for i in range(3):
                self.assertAlmostEqual(pal[k][i], hp[k][i], places=2)

    def test_unknown_word_is_ignored(self):
        g = self._glow()
        g.hear_word("kumquat")
        self.assertEqual(sum(g.channels.values()), 0.0)

    def test_override_restores_theme(self):
        r = Rasterizer(64, theme="ember")
        ember_deep = tuple(r.c_deep); ember_mid = tuple(r.c_mid)
        g = self._glow()
        r.set_palette_override(
            g.tick(0.0, 0.016, "happy", 0.85))
        self.assertNotEqual(tuple(r.c_mid), ember_mid)
        r.set_palette_override(None)
        self.assertEqual(tuple(r.c_deep), ember_deep)
        self.assertEqual(tuple(r.c_mid), ember_mid)
        self.assertEqual(r.theme_name, "ember")

    def test_theme_change_under_override_keeps_override(self):
        r = Rasterizer(64, theme="cosmos")
        g = self._glow()
        g.hear_word("hate"); g.hear_word("hate"); g.hear_word("hate")
        for i in range(400):
            pal = g.tick(i * 0.05, 0.05, "neutral", 0.0)
        r.set_palette_override(pal)
        self.assertAlmostEqual(float(r.c_mid[0]), pal["mid"][0], places=5)
        r.set_theme("lagoon")            # theme swap mid-override…
        self.assertEqual(r.theme_name, "lagoon")
        self.assertAlmostEqual(float(r.c_mid[0]), pal["mid"][0], places=5)
        r.set_palette_override(None)     # …restores the *new* theme
        lagoon = THEMES["lagoon"]
        self.assertEqual(tuple(r.c_mid), tuple(lagoon["mid"]))


class TestColorLock(unittest.TestCase):
    """render.lock_colors — the Body & Appearance palette wins over
    every other recoloring path (mood glow override, glass stains)."""

    def _snap(self):
        pos = np.zeros((13, 2), dtype=np.float32)
        pos[0] = (160.0, 160.0)
        for i in range(1, 13):
            a = (i - 1) * 2 * math.pi / 12
            pos[i] = (160.0 + 50 * math.cos(a), 160.0 + 50 * math.sin(a))
        rad = np.full(13, 22.0, dtype=np.float32)
        rad[0] = 30.0
        return {
            "pos": pos, "radius": rad,
            "vel": np.zeros((13, 2), dtype=np.float32),
            "center": np.array([160.0, 160.0], np.float32),
            "speed": 0.0, "deform": 0.0, "energy": 0.0,
            "state": "WANDER", "maneuver": None, "waypoint": None,
            "edge_hit": None, "t": 1.0, "size_scale": 1.0,
        }

    def test_lock_suppresses_palette_override(self):
        r = Rasterizer(64, theme="ember")
        ember_mid = tuple(r.c_mid)
        r.set_palette_override({k: (0.1, 0.9, 0.1) for k in THEME_KEYS})
        self.assertNotEqual(tuple(r.c_mid), ember_mid)
        r.set_color_lock(True)                        # theme wins…
        self.assertEqual(tuple(r.c_mid), ember_mid)
        r.set_color_lock(False)                       # …override still stored
        self.assertNotEqual(tuple(r.c_mid), ember_mid)

    def test_lock_suppresses_glass_stain(self):
        snap = self._snap()
        snap["glass"] = {"stain": (1.0, 0.05, 0.05), "weight": 0.4}
        rz = Rasterizer(320, effects=2)
        f_stained = np.zeros((320, 320, 4), np.uint8)
        rz.render(f_stained, snap, (0.0, 0.0), dt=0.0)   # dt=0: deterministic
        rz.set_color_lock(True)
        f_locked = np.zeros((320, 320, 4), np.uint8)
        rz.render(f_locked, snap, (0.0, 0.0), dt=0.0)
        rz.set_color_lock(False)
        snap["glass"]["weight"] = 0.0
        f_clean = np.zeros((320, 320, 4), np.uint8)
        rz.render(f_clean, snap, (0.0, 0.0), dt=0.0)
        self.assertFalse(np.array_equal(f_locked, f_stained))
        self.assertTrue(np.array_equal(f_locked, f_clean))


class TestMoodGlowConfig(unittest.TestCase):

    def _cfg(self, overrides=None):
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        try:
            os.remove(path)
        except OSError:
            pass
        return Config(path=path, overrides=overrides)

    def test_default_is_off(self):
        self.assertFalse(self._cfg().get("render.mood_coloring"))

    def test_normalization(self):
        cfg = self._cfg({"render": {"mood_coloring": 1}})
        self.assertTrue(cfg.get("render.mood_coloring"))
        cfg = self._cfg({"render": {"mood_coloring": "yes"}})
        self.assertTrue(cfg.get("render.mood_coloring"))

    def test_lock_colors_default_off(self):
        self.assertFalse(self._cfg().get("render.lock_colors"))

    def test_lock_colors_normalization(self):
        cfg = self._cfg({"render": {"lock_colors": 1}})
        self.assertTrue(cfg.get("render.lock_colors"))
        cfg = self._cfg({"render": {"lock_colors": "yes"}})
        self.assertTrue(cfg.get("render.lock_colors"))


if __name__ == "__main__":
    unittest.main()
