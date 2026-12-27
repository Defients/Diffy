"""Signal, sound and motion contracts shared by the demo and the resident."""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from diffy.creature.species import SPECIES, active_species, channels
from diffy.curiosity.model import Candidate, signal_kind
from diffy.den.audition import CLUES, CUES, DURATION, Response, favorite
from diffy.den.cast import FORMS
from diffy.evolution.forms import BRANCHES
from diffy.voice import MAX_CALL_S, SR, SoundOut, Voice, build_call, render
from tests.test_curiosity import make_engine, make_settings, tick


class DemoTests(unittest.TestCase):
    def test_shared_cues_and_delay(self):
        before = np.random.get_state()
        for cue in CUES:
            rows = [Response(k, cue) for k in SPECIES]
            if cue != "explore":
                self.assertEqual(len({tuple(r.target) for r in rows}), 1)
            for r in rows:
                self.assertEqual(r.delay, FORMS[r.key]["reaction_s"])
                self.assertEqual(r.sim.body.p.n_outer, SPECIES[r.key]["silhouette"]["n_outer"])
                r.advance(r.delay)
                self.assertEqual(r.steps, 0)
                r.advance(r.delay+.1)
                self.assertEqual(r.steps, 12)
        np.testing.assert_equal(np.random.get_state(), before)

    def test_same_invitation_three_different_flights_and_replay(self):
        paths = []
        for key, action in zip(SPECIES, ("dart", "peek", "swoop")):
            a = Response(key, "invite", (405, 143))
            b = Response(key, "invite", (405, 143))
            self.assertEqual(a.action, action)
            start = a.sim.body.center.copy()
            for t in (.25, .5, .75, 1.):
                a.advance(a.delay+t)
            b.advance(b.delay+1.)
            np.testing.assert_array_equal(a.sim.body.pos, b.sim.body.pos)
            self.assertGreater(np.linalg.norm(a.sim.body.center-start), 5)
            paths.append(tuple(a.sim.body.center.round()))
        self.assertEqual(len(set(paths)), 3)

    def test_clamped_click_and_finite_clock(self):
        r = Response("piv", "invite", (-30, 600))
        self.assertEqual(tuple(r.target), (60, 320))
        r.advance(DURATION)
        pos = r.sim.body.pos.copy()
        r.advance(3600)
        np.testing.assert_array_equal(pos, r.sim.body.pos)
        with self.assertRaises(ValueError):
            Response("que", "unknown")


class PreferenceTests(unittest.TestCase):
    def contest(self, key, **settings):
        s = make_settings(enabled=True, intensity=.6, frequency=1., screen={"watch": True})
        s.update(settings)
        e = make_engine(s)
        e.taste = channels(key)[1]
        for kind, (x, y) in CLUES.items():
            e.map.upsert(Candidate(kind, kind, (x-8, y-8, x+8, y+8), "pixels",
                                   0., 0., 10., novelty=.72, confidence=1.))
        return e, s

    def test_identical_inputs_to_actual_director_match_demo(self):
        for key, kind in zip(SPECIES, ("motion", "novelty", "pattern")):
            e, _ = self.contest(key)
            tick(e, 1.)
            self.assertEqual(e.director.target.category, kind)
            self.assertEqual(favorite(key), kind)
            target = e.inspector()["target"]
            self.assertGreater(target["preference"], 1.)
            self.assertEqual(target["signal"], signal_kind(e.director.target))
            self.assertEqual(e.inspector()["perception"]["frames"], 0)

    def test_preference_never_unlocks_pixels_or_excluded_sources(self):
        for key in SPECIES:
            for setting in ("disabled", "no_screen", "own", "excluded", "covered"):
                with self.subTest(key=key, setting=setting):
                    e, s = self.contest(key)
                    s["enabled"] = setting != "disabled"
                    s["screen"]["watch"] = setting != "no_screen"
                    excluded = [(0, 0, 510, 380)]
                    if setting == "excluded":
                        s["exclusions"]["regions"] = excluded
                    tick(e, 1., own_rects=excluded if setting == "own" else (),
                         covered=setting == "covered")
                    self.assertIsNone(e.director.target)

    def test_turning_numbers_off_releases_existing_target(self):
        s = make_settings(enabled=True, intensity=1., frequency=1.,
                          screen={"watch": True, "numbers": True})
        e = make_engine(s)
        e.taste = channels("piv")[1]
        c = Candidate("n", "magnitude", (10, 10, 70, 50), "ocr",
                      0., 0., 6., magnitude=.72, confidence=1.)
        e.map.upsert(c)
        tick(e, 1.)
        self.assertEqual(e.inspector()["target"]["signal"], "numbers")
        s["screen"]["numbers"] = False
        tick(e, 1.1)
        self.assertFalse(c.eligible)
        self.assertIsNone(e.director.target)
        self.assertEqual(c.reason, "numbers off")

    def test_user_weight_zero_and_stronger_evidence_win(self):
        e, s = self.contest("piv")
        s["weights"]["novelty"] = 0.
        tick(e, 1.)
        self.assertIsNone(e.director.target)
        self.assertTrue(all(c.score == 0. for c in e.map.top(3)))
        e, _ = self.contest("piv")
        e.map.get("motion").novelty = 1.
        e.map.get("novelty").novelty = .1
        e.map.get("pattern").novelty = .1
        tick(e, 1.)
        self.assertEqual(e.director.target.cid, "motion")

    def test_signal_categories(self):
        for source, category, expected in (
                ("ocr", "progress", "numbers"), ("window", "novelty", "window"),
                ("focus", "context", "window"), ("cursor", "cursor", "cursor"),
                ("predict", "prediction", "pattern"), ("other", "unknown", "")):
            self.assertEqual(signal_kind(SimpleNamespace(source=source, category=category)), expected)

    def test_chosen_identity_wins_and_only_compatible_forms_compose(self):
        cfg = {"den.enabled": True, "den.form": "que"}
        self.assertEqual(active_species(cfg, None), "que")
        cfg["den.enabled"] = False
        self.assertIsNone(active_species(cfg, None))
        self.assertEqual(active_species(cfg, SimpleNamespace(species="piv")), "piv")
        self.assertEqual(channels(None), ({}, {}))
        before = deepcopy(SPECIES)
        for branch, spec in BRANCHES.items():
            key = spec["species"]
            a, b = channels(key, branch)
            self.assertNotEqual(a, SPECIES[key]["voice"])
            self.assertNotEqual(b, SPECIES[key]["curiosity"])
            self.assertEqual(channels(key, "unknown"), channels(key))
            a.clear()
            b.clear()
        self.assertEqual(channels("que", "piv.lumen"), channels("que"))
        self.assertEqual(SPECIES, before)


class CallTests(unittest.TestCase):
    def call(self, key, kind="coo", branch=None):
        return build_call(kind, rng=np.random.default_rng(1701), timbre=channels(key, branch)[0])

    def test_pitch_timing_color_and_bounded_waves(self):
        original = self.call(None)
        for k in SPECIES:
            voice = SPECIES[k]["voice"]
            for s, base in zip(self.call(k), original, strict=True):
                self.assertAlmostEqual(s["f0"], base["f0"] * voice["pitch"])
                self.assertAlmostEqual(s["f1"], base["f1"] * voice["pitch"])
                self.assertAlmostEqual(s["bright"], base["bright"] * voice["brightness"])
                for field in ("t", "dur", "attack", "release"):
                    self.assertAlmostEqual(s[field], base[field] / voice["tempo"])
        for kind in ("coo", "chirp", "trill", "purr", "warble"):
            waves = [render(self.call(k, kind)) for k in SPECIES]
            self.assertEqual(len(set(waves)), 3)
            self.assertLess(len(waves[0]), len(waves[1]))
            self.assertLess(len(waves[1]), len(waves[2]))
            for branch, spec in BRANCHES.items():
                wav = render(self.call(spec["species"], kind, branch))
                self.assertLessEqual(len(wav), 44 + MAX_CALL_S*2*SR)
                self.assertTrue(np.any(np.frombuffer(wav[44:], dtype="<i2")))

    def test_manual_sample_is_actual_voice_and_leaves_no_resident_footprint(self):
        for key in SPECIES:
            out = Mock(alive=True)
            v = Voice(enabled=True, volume=.35, out=out, rng=np.random.default_rng(1701))
            before = v.rng.bit_generator.state
            timbre = channels(key)[0]
            self.assertTrue(v.sample("coo", timbre, blocked=False))
            sample = out.play.call_args.args[0]
            self.assertEqual(before, v.rng.bit_generator.state)
            self.assertFalse(v.is_playing())
            self.assertEqual(len(v._spent), 0)
            self.assertFalse(v.say("chirp"))
            v.stop_sample()
            out.stop.assert_called_once()
            v.timbre = timbre
            self.assertTrue(v.say("coo"))
            self.assertEqual(out.play.call_args.args[0], sample)
            self.assertFalse(v.sample("coo", timbre, blocked=False))

    def test_silence_and_failure(self):
        out = Mock(alive=True)
        v = Voice(out=out)
        self.assertFalse(v.sample("coo", {}, blocked=False))
        v.enabled = True
        self.assertFalse(v.sample("coo", {}, blocked=True))
        self.assertFalse(v.sample("unknown", {}, blocked=False))
        v.volume = 0
        self.assertFalse(v.sample("coo", {}, blocked=False))
        out.play.assert_not_called()
        v.volume = .3
        out.play.return_value = False
        self.assertFalse(v.sample("chirp", {}, blocked=False))
        self.assertFalse(v.is_playing())

    def test_native_buffer_survives_failures_until_successful_stop(self):
        with patch.object(SoundOut, "_playing", None):
            a, b = SoundOut(), SoundOut()
            a.alive = b.alive = True
            a._flags = b._flags = 1
            a._play = Mock(return_value=True)
            b._play = Mock(return_value=False)
            self.assertTrue(a.play(b"first"))
            self.assertFalse(b.play(b"second"))
            b.stop()
            self.assertEqual(SoundOut._playing[1].value, b"first")
            a.stop()
            self.assertIsNone(SoundOut._playing)
            a._play.assert_called_with(None, None, 0)

