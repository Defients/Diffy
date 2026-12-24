"""DCE curiosity core: settings, model, perception, numbers, prediction,
attention director, memory, and the engine facade. All synthetic —
injected clocks and numpy frames, no platform code."""

import copy
import json
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffy.config import Config
from diffy.curiosity import events as ev
from diffy.curiosity.attention import Director
from diffy.curiosity.engine import CuriosityEngine
from diffy.curiosity.memory import (AffinityBook, Habituation,
                                    ImpressionLog, JournalGate)
from diffy.curiosity.model import (Candidate, InterestMap,
                                   effective_weights, gate_candidate,
                                   score as cand_score)
from diffy.curiosity.numbers import NumberTracker, parse_numeric_tokens
from diffy.curiosity.perception import Frame, FrameAnalyzer, window_events
from diffy.curiosity.predict import NextGlancePredictor
from diffy.curiosity.settings import (CURIOSITY_PRESETS, DEFAULT_CURIOSITY,
                                      apply_curiosity_preset,
                                      normalize_curiosity)
from diffy.stardust.settings import (DEFAULT_STARDUST, QUALITY_CAPS,
                                     normalize_stardust)


def make_settings(**over):
    s = copy.deepcopy(DEFAULT_CURIOSITY)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(s.get(key), dict):
            s[key].update(value)
        else:
            s[key] = value
    return s


def make_engine(settings=None, **kw):
    s = settings or make_settings()
    return CuriosityEngine(lambda: s, seed=7, **kw)


def tick(engine, now, **kw):
    args = dict(cursor=(50.0, 50.0), cursor_vel=(0.0, 0.0),
                creature_pos=(700.0, 300.0), windows=(), focused=None,
                own_rects=(), foreground_app="", brain_state="wander",
                brain_busy=False, energy=0.8, user_idle_s=10.0,
                focus_mode=False, game_live=False, covered=False,
                reduced_motion=False)
    args.update(kw)
    return engine.tick(now, **args)


def frame(rgb, t, rect=(0, 0, 768, 432), scale=8):
    return Frame(rect=rect, scale=scale, rgb=rgb, t=t)


def base_rgb(w=768, h=432, scale=8, fill=30):
    return np.full((h // scale, w // scale, 3), fill, np.uint8)


def cand(cid, score, rect=(100, 100, 200, 200), category="novelty",
         confidence=0.9, emotion=""):
    c = Candidate(cid=cid, category=category, rect=rect, source="pixels",
                  t=0.0, seen=0.0, ttl=60.0, confidence=confidence,
                  emotion=emotion)
    c.score = score
    return c


def ctx(settings=None, **kw):
    s = copy.deepcopy(DEFAULT_CURIOSITY)
    for key, value in (settings or {}).items():
        if isinstance(value, dict) and isinstance(s.get(key), dict):
            s[key].update(value)
        else:
            s[key] = value
    d = {"brain_state": "wander", "brain_busy": False, "energy": 0.8,
         "user_idle_s": 10.0, "focus_mode": False, "game_live": False,
         "covered": False, "reduced_motion": False,
         "investigate_allowed": True, "creature_pos": (0.0, 0.0),
         "cursor": (0.0, 0.0), "focused_rect": None, "settings": s}
    d.update(kw)
    return d


def topics(events):
    return [e.topic for e in events]


class TestCuriositySettings(unittest.TestCase):
    def test_defaults_round_trip(self):
        self.assertEqual(normalize_curiosity(None), DEFAULT_CURIOSITY)
        self.assertEqual(normalize_curiosity(DEFAULT_CURIOSITY),
                         DEFAULT_CURIOSITY)
        self.assertEqual(normalize_stardust(None), DEFAULT_STARDUST)

    def test_garbage_clamped(self):
        out = normalize_curiosity({
            "intensity": 9.0, "balance": -3, "frequency": "bogus",
            "cooldown_s": 9999, "preset": "ludicrous",
            "weights": {"novelty": 4, "cursor": -2},
            "sensitivity": {"numbers": 99},
            "exclusions": {"apps": ["C:\\Evil\\App.EXE", "../bad", 42],
                           "regions": [[0, 0, 10, 10], [0, 0, 100, 50],
                                       "nope"]}})
        self.assertEqual(out["intensity"], 1.0)
        self.assertEqual(out["balance"], 0.0)
        self.assertEqual(out["frequency"], 0.5)
        self.assertEqual(out["cooldown_s"], 120.0)
        self.assertEqual(out["preset"], "companion")
        self.assertEqual(out["weights"]["novelty"], 1.0)
        self.assertEqual(out["weights"]["cursor"], 0.0)
        self.assertEqual(out["sensitivity"]["numbers"], 1.0)
        self.assertEqual(out["exclusions"]["apps"], ["app.exe", "bad"])
        self.assertEqual(out["exclusions"]["regions"], [[0, 0, 100, 50]])

    def test_numbers_requires_watch(self):
        out = normalize_curiosity(
            {"screen": {"watch": False, "numbers": True}})
        self.assertFalse(out["screen"]["numbers"])
        out = normalize_curiosity(
            {"screen": {"watch": True, "numbers": True}})
        self.assertTrue(out["screen"]["numbers"])

    def test_presets_apply(self):
        for name, spec in CURIOSITY_PRESETS.items():
            out = apply_curiosity_preset({}, name)
            self.assertEqual(out["preset"], name)
            for key, value in spec.items():
                self.assertAlmostEqual(out[key], value)
        self.assertEqual(apply_curiosity_preset({}, "explorer")["balance"],
                         0.30)
        out = apply_curiosity_preset({"preset": "explorer"}, "nonsense")
        self.assertEqual(out["preset"], "explorer")

    def test_old_config_loads_defaults(self):
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"version": "1.2.0", "personality": "chill"}, f)
            cfg = Config(path)
            self.assertTrue(cfg.get("curiosity.enabled"))
            self.assertEqual(cfg.get("curiosity.preset"), "companion")
            self.assertFalse(cfg.get("curiosity.screen.watch"))
            self.assertEqual(cfg.get("stardust.quality"), "balanced")
            self.assertAlmostEqual(cfg.get("stardust.density"), 0.6)
            # hand-edited garbage in the new sections is normalized too
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"curiosity": {"intensity": 42},
                           "stardust": {"quality": "ultra"}}, f)
            cfg = Config(path)
            self.assertAlmostEqual(cfg.get("curiosity.intensity"), 1.0)
            self.assertEqual(cfg.get("stardust.quality"), "balanced")
        finally:
            os.unlink(path)


class TestEffectiveWeights(unittest.TestCase):
    def test_balance_half_reproduces_table(self):
        w = effective_weights(DEFAULT_CURIOSITY["weights"], 0.5)
        for key, value in DEFAULT_CURIOSITY["weights"].items():
            self.assertAlmostEqual(w[key], value)

    def test_balance_zero_independent_only(self):
        w = effective_weights(DEFAULT_CURIOSITY["weights"], 0.0)
        self.assertGreater(w["novelty"], 0.0)
        self.assertGreater(w["magnitude"], 0.0)
        for key in ("context", "predicted", "cursor"):
            self.assertEqual(w[key], 0.0)

    def test_sums_to_one(self):
        for balance in (0.0, 0.3, 0.5, 1.0):
            w = effective_weights({"novelty": .4, "magnitude": .1,
                                   "context": .2, "predicted": .9,
                                   "cursor": .5}, balance)
            self.assertAlmostEqual(sum(w.values()), 1.0)

    def test_all_zero_uniform(self):
        w = effective_weights({"novelty": 0, "magnitude": 0, "context": 0,
                               "predicted": 0, "cursor": 0}, 0.5)
        for v in w.values():
            self.assertAlmostEqual(v, 0.2)


class TestHardGates(unittest.TestCase):
    def _hot(self, rect=(100, 100, 300, 300), source="pixels"):
        c = Candidate(cid="x:m", category="magnitude", rect=rect,
                      source=source, t=0.0, seen=0.0, ttl=10.0,
                      novelty=1.0, magnitude=1.0, context=1.0,
                      predicted=1.0, cursor=1.0)
        c.score = 1.0
        return c

    def test_excluded_region(self):
        c = self._hot()
        gate_candidate(c, excluded_rects=[(90, 90, 310, 310)])
        self.assertFalse(c.eligible)
        self.assertEqual(c.reason, "excluded region")
        self.assertEqual(c.score, 1.0)  # a score can never undo a gate

    def test_own_rect(self):
        c = self._hot()
        gate_candidate(c, own_rects=[(100, 100, 120, 120)])
        self.assertFalse(c.eligible)
        self.assertEqual(c.reason, "own window")

    def test_excluded_foreground_app(self):
        c = self._hot()
        gate_candidate(c, foreground_app="game.exe",
                       excluded_apps=["game.exe"])
        self.assertFalse(c.eligible)
        self.assertEqual(c.reason, "excluded app")

    def test_screen_off_gates_pixel_sources(self):
        c = self._hot(source="ocr")
        gate_candidate(c, watch=False)
        self.assertFalse(c.eligible)
        c2 = self._hot(source="window")
        gate_candidate(c2, watch=False)
        self.assertTrue(c2.eligible)     # Tier-1 needs no pixel tier

    def test_session_blocked(self):
        c = self._hot()
        gate_candidate(c, session_blocked=True)
        self.assertFalse(c.eligible)

    def test_engine_never_selects_excluded(self):
        s = make_settings(intensity=1.0, frequency=1.0,
                          screen={"watch": True},
                          sensitivity={"novelty": 1.0},
                          exclusions={"regions": [[96, 48, 384, 240]]})
        e = make_engine(s)
        rgb = base_rgb()
        tick(e, 0.0, frames=[frame(rgb, 0.0)])
        rgb[6:24, 12:40] = 240           # bright blob inside the exclusion
        for i in range(1, 30):
            out = tick(e, i * 0.1, frames=[frame(rgb, i * 0.1)])
            self.assertNotIn(ev.SELECTED, topics(out))


class TestPerception(unittest.TestCase):
    def test_new_bright_rect_blob(self):
        a = FrameAnalyzer()
        rgb = base_rgb()
        a.analyze(frame(rgb, 0.0))
        rgb[10:20, 20:40] = 240          # desktop x 160..320, y 80..160
        blobs = a.analyze(frame(rgb, 0.5))
        self.assertEqual(len(blobs), 1)
        b = blobs[0]
        self.assertEqual(b.kind, "novel")
        self.assertEqual(b.category, "novelty")
        cx, cy = (b.rect[0] + b.rect[2]) / 2, (b.rect[1] + b.rect[3]) / 2
        self.assertAlmostEqual(cx, 240.0, delta=60.0)
        self.assertAlmostEqual(cy, 120.0, delta=60.0)
        self.assertGreater(b.novelty, 0.5)

    def test_blinking_region_becomes_motion(self):
        a = FrameAnalyzer()
        rgb = base_rgb()
        a.analyze(frame(rgb, 0.0))
        last = None
        for i in range(10):
            rgb[10:20, 20:40] = 240 if i % 2 else 30
            blobs = a.analyze(frame(rgb, (i + 1) * 0.1))
            if blobs:
                last = blobs[-1]
        self.assertIsNotNone(last)
        self.assertEqual(last.kind, "motion")
        self.assertLessEqual(last.novelty, 0.25)

    def test_whole_frame_change_is_one_transition(self):
        a = FrameAnalyzer()
        rgb = base_rgb()
        a.analyze(frame(rgb, 0.0))
        rgb[:] = 220
        blobs = a.analyze(frame(rgb, 0.5))
        self.assertEqual(len(blobs), 1)
        self.assertEqual(blobs[0].kind, "transition")

    def test_own_rect_never_produces_blobs(self):
        a = FrameAnalyzer()
        rgb = base_rgb()
        a.analyze(frame(rgb, 0.0))
        rgb[10:20, 20:40] = 240
        own = (160.0, 80.0, 320.0, 160.0)
        blobs = a.analyze(frame(rgb, 0.5), own_rects=[own])
        self.assertEqual(blobs, [])
        # if it were ever unmasked, any blob there is still hard-gated
        blobs = a.analyze(frame(rgb, 1.0))
        for b in blobs:
            c = Candidate(cid="t", category="novelty", rect=b.rect,
                          source="pixels", t=0.0, seen=0.0, ttl=1.0)
            gate_candidate(c, own_rects=[own])
            self.assertFalse(c.eligible)

    def test_analyze_perf_240x135(self):
        # 240x135 frame = a scale-8 1920x1080 tile; the analyzer runs on
        # the render thread so it must stay in the single-digit ms range.
        import time
        rng = np.random.default_rng(7)
        a = FrameAnalyzer()
        ts = []
        base = rng.integers(0, 40, (135, 240, 3), dtype=np.uint8)
        for i in range(24):
            rgb = base.copy()
            rgb[40:60, 100:140] = rng.integers(
                150, 255, (20, 40, 3), dtype=np.uint8)
            t0 = time.perf_counter()
            a.analyze(Frame(rect=(0, 0, 1920, 1080), scale=8, rgb=rgb,
                            t=i * 0.3))
            ts.append((time.perf_counter() - t0) * 1e3)
        med = sorted(ts[4:])[len(ts[4:]) // 2]   # skip warmup, lenient CI bound
        self.assertLess(med, 8.0, f"median {med:.1f} ms")

    def test_window_events(self):
        prev = [(0, 0, 400, 300)]
        cur = prev + [(500, 100, 700, 250)]
        obs = window_events(prev, cur, None, (0, 0, 400, 300))
        kinds = {(o["kind"], o["category"]) for o in obs}
        self.assertIn(("window", "novelty"), kinds)
        self.assertIn(("focus", "context"), kinds)
        # moved/resized windows are not novelty
        obs = window_events(cur, [(0, 0, 420, 300), (505, 102, 705, 252)],
                            (0, 0, 400, 300), (0, 0, 400, 300))
        self.assertEqual([o for o in obs if o["kind"] == "window"], [])


class TestNumbers(unittest.TestCase):
    def _words(self, *texts):
        return [(t, (100 + i * 80, 200, 60, 20))
                for i, t in enumerate(texts)]

    def _tokens(self, text, rect=(100, 200, 60, 20)):
        tokens, sensitive = parse_numeric_tokens([(text, rect)])
        self.assertFalse(sensitive)
        return tokens

    def test_parse_kinds(self):
        tokens, sensitive = parse_numeric_tokens(
            self._words("2,000", "87%", "12/40", "00:09", "3.5k"))
        self.assertFalse(sensitive)
        got = {t.rect[0]: t for t in tokens}
        self.assertEqual(got[100].value, 2000.0)
        self.assertEqual(got[180].kind, "percent")
        self.assertAlmostEqual(got[260].value, 0.3)
        self.assertEqual(got[260].kind, "ratio")
        self.assertEqual(got[340].kind, "time")
        self.assertEqual(got[340].value, 9.0)
        self.assertEqual(got[420].value, 3500.0)

    def test_unit_allowlist(self):
        tokens, _ = parse_numeric_tokens(self._words("150", "DMG"))
        self.assertEqual(tokens[0].unit, "DMG")
        tokens, _ = parse_numeric_tokens(self._words("150", "banana"))
        self.assertEqual(tokens[0].unit, "")
        self.assertEqual(len(tokens), 1)   # the word itself is dropped

    def test_sensitive_returns_empty(self):
        tokens, sensitive = parse_numeric_tokens(
            self._words("password", "12345"))
        self.assertTrue(sensitive)
        self.assertEqual(tokens, [])

    def test_big_jump_high_magnitude(self):
        tr = NumberTracker()
        tr.observe(self._tokens("100"), 0.0)
        events = tr.observe(self._tokens("2100"), 0.5)
        jumps = [e for e in events if e.kind == "jump"]
        self.assertEqual(len(jumps), 1)
        self.assertGreater(jumps[0].magnitude, 0.5)

    def test_static_big_number_never_retriggers(self):
        tr = NumberTracker()
        count = 0
        for i in range(20):
            count += len(tr.observe(
                self._tokens("12345678", (100, 200, 90, 20)), i * 0.5))
        self.assertEqual(count, 1)       # only the first "new" sighting

    def test_progress_then_one_completion(self):
        tr = NumberTracker()
        events = []
        for i, text in enumerate(("40%", "70%", "100%")):
            events += tr.observe(self._tokens(text), i * 0.5)
        kinds = [e.kind for e in events]
        self.assertIn("progress", kinds)
        self.assertEqual(kinds.count("complete"), 1)
        self.assertEqual(
            [e.emotion for e in events if e.kind == "complete"],
            ["satisfaction"])
        self.assertEqual(
            [e.emotion for e in events if e.kind == "progress"],
            ["anticipation"])

    def test_flip_flop_is_noisy(self):
        tr = NumberTracker()
        events = []
        for i, text in enumerate(("100", "200", "100", "200", "100")):
            events += tr.observe(self._tokens(text), i * 0.5)
        noisy = [e for e in events if e.kind == "noisy"]
        self.assertTrue(noisy)
        self.assertLessEqual(noisy[0].confidence, 0.2)
        self.assertEqual(noisy[0].emotion, "confusion")

    def test_events_never_carry_raw_value(self):
        tr = NumberTracker()
        tr.observe(self._tokens("100"), 0.0)
        events = tr.observe(self._tokens("2100"), 0.5)
        for e in events:
            self.assertFalse(hasattr(e, "value"))
            self.assertNotIn("2100", repr(e))
            self.assertNotIn("2100", json.dumps(e.__dict__))


class TestPredict(unittest.TestCase):
    def _straight_run(self, p, n=8):
        for i in range(n):
            t = i * 0.05
            p.update(t, (100 + 60 * i, 300), (1200.0, 0.0), None)

    def test_fast_straight_cursor_predicts_ahead(self):
        p = NextGlancePredictor(sens=1.0)
        self._straight_run(p)
        p.update(0.4, (580, 300), (1200.0, 0.0), None)
        cur = [q for q in p.active if q.kind == "cursor"]
        self.assertTrue(cur)
        self.assertGreater(cur[-1].center[0], 580)
        self.assertLessEqual(cur[-1].conf, 0.6 + 1e-9)

    def test_confirmed_when_cursor_enters(self):
        p = NextGlancePredictor(sens=1.0)
        self._straight_run(p)
        p.update(0.4, (580, 300), (1200.0, 0.0), None)
        self.assertTrue(p.active)
        pred = p.active[-1]
        out = p.resolve(0.5, (pred.center[0], pred.center[1]))
        self.assertEqual(out[-1][1], "confirmed")
        self.assertEqual(p.hits, 1)

    def test_expires_otherwise(self):
        p = NextGlancePredictor(sens=1.0)
        self._straight_run(p)
        p.update(0.4, (580, 300), (1200.0, 0.0), None)
        self.assertTrue(p.active)
        out = p.resolve(0.4 + 5.0, (0, 0))   # past every ttl
        self.assertTrue(out)
        self.assertEqual(out[-1][1], "expired")
        self.assertEqual(p.misses, len(out))

    def test_sensitivity_zero_disables(self):
        p = NextGlancePredictor(sens=0.0)
        self.assertEqual(p.update(0.0, (0, 0), (2000.0, 0.0), None,
                                  [(0, 0, 100, 100)]), [])
        self.assertEqual(p.active, [])


class TestAttention(unittest.TestCase):
    def _collect(self, d, steps):
        out = []
        for now, ranked, c in steps:
            out += d.step(now, ranked, c)
        return out

    def test_hysteresis(self):
        d = Director(seed=3)
        c = ctx({"frequency": 1.0, "cooldown_s": 2.0})
        a = cand("a", 0.6)
        d.step(0.0, [a], c)
        d.step(1.0, [a], c)              # ORIENT -> INVESTIGATE
        b = cand("b", 0.65, rect=(400, 400, 500, 500))
        out = d.step(2.3, [a, b], c)     # slightly higher: no steal
        self.assertNotIn(ev.SELECTED, topics(out))
        self.assertEqual(d.target.cid, "a")
        b2 = cand("b", 0.95, rect=(400, 400, 500, 500))
        out = d.step(2.4, [a, b2], c)    # much higher after 1.2 s: steals
        self.assertIn(ev.SELECTED, topics(out))
        self.assertEqual(d.target.cid, "b")

    def test_urgent_steals_immediately(self):
        d = Director(seed=3)
        c = ctx({"frequency": 1.0, "cooldown_s": 2.0})
        a = cand("a", 0.6)
        d.step(0.0, [a], c)
        b = cand("b", 0.9, category="magnitude",
                 rect=(400, 400, 500, 500))
        out = d.step(0.2, [a, b], c)     # < 1.2 s held, but urgent
        self.assertIn(ev.SELECTED, topics(out))
        self.assertEqual(d.target.cid, "b")

    def test_vanished_target(self):
        d = Director(seed=3)
        c = ctx({"frequency": 1.0, "cooldown_s": 2.0})
        a = cand("a", 0.9)
        d.step(0.0, [a], c)
        d.step(0.8, [a], c)
        out = d.step(1.0, [], c)
        ends = [e for e in out if e.topic == ev.INVESTIGATE_END]
        self.assertEqual(ends[0].detail["outcome"], "vanished")
        self.assertEqual(d.state, "release")

    def test_cooldown_downgrades_to_glance(self):
        d = Director(seed=3)
        c = ctx({"frequency": 1.0, "cooldown_s": 30.0})
        a = cand("a", 0.9)
        d.step(0.0, [a], c)
        d.step(0.8, [a], c)
        d.investigation_done(1.0, "arrived")
        d.step(1.0, [a], c)
        d.step(2.0, [], c)               # RELEASE -> OBSERVE
        b = cand("b", 0.9, rect=(400, 400, 500, 500))
        out = d.step(4.0, [b], c)        # inside the 30 s cooldown
        impulses = [e for e in out if e.topic == ev.IMPULSE]
        self.assertEqual(impulses[0].detail["mode"], "glance")

    def test_foreground_protection(self):
        d = Director(seed=3)
        a = cand("a", 0.9, rect=(100, 100, 200, 200))
        c = ctx({"frequency": 1.0}, focused_rect=(0, 0, 500, 500),
                user_idle_s=1.0)
        out = d.step(0.0, [a], c)
        modes = [e.detail["mode"] for e in out if e.topic == ev.IMPULSE]
        self.assertNotIn("investigate", modes)

    def test_never_investigate_when_busy(self):
        for flag in ("focus_mode", "game_live", "brain_busy",
                     "covered", "reduced_motion"):
            d = Director(seed=3)
            a = cand("a", 0.9)
            out = d.step(0.0, [a], ctx({"frequency": 1.0}, **{flag: True}))
            modes = [e.detail["mode"] for e in out
                     if e.topic == ev.IMPULSE]
            self.assertNotIn("investigate", modes, flag)

    def test_observer_preset_never_investigates(self):
        d = Director(seed=3)
        c = ctx({"frequency": 1.0, "investigate": False},
                investigate_allowed=False)
        a = cand("a", 0.95)
        out = d.step(0.0, [a], c)
        modes = [e.detail["mode"] for e in out if e.topic == ev.IMPULSE]
        self.assertNotIn("investigate", modes)
        self.assertTrue(modes)

    def test_independent_exploration(self):
        modest = [cand("m", 0.3, rect=(800, 800, 900, 900))]
        seen = 0
        d = Director(seed=5)
        c = ctx({"frequency": 0.8, "balance": 0.0, "investigate": False},
                investigate_allowed=False, cursor=(0.0, 0.0))
        for i in range(1200):            # 600 s
            out = d.step(i * 0.5, modest, c)
            seen += sum(1 for e in out if e.topic == ev.SELECTED)
        self.assertGreaterEqual(seen, 1)
        d = Director(seed=5)
        c["settings"]["balance"] = 1.0
        seen = 0
        for i in range(1200):
            out = d.step(i * 0.5, modest, c)
            seen += sum(1 for e in out if e.topic == ev.SELECTED)
        self.assertEqual(seen, 0)

    def test_rest_after_quiet(self):
        d = Director(seed=3)
        c = ctx({"frequency": 1.0})
        out = []
        for i in range(30):
            out += d.step(i * 1.0, [], c)
        self.assertEqual(d.state, "rest")
        self.assertTrue(any(e.emotion == "rest" for e in out
                            if e.topic == ev.EMOTION))

    def test_constellation_needs_three_related(self):
        d = Director(seed=3)
        c = ctx({"frequency": 1.0, "cooldown_s": 2.0})
        out = []
        for i, t0 in enumerate((0.0, 3.0, 6.5)):
            a = cand(f"t{i}", 0.9, rect=(100 + i * 20, 100, 200 + i * 20,
                                         200))
            out += d.step(t0, [a], c)
            out += d.step(t0 + 0.8, [a], c)
            d.investigation_done(t0 + 0.9, "arrived")
            out += d.step(t0 + 0.9, [a], c)
            out += d.step(t0 + 1.6, [a], c)
        constell = [e for e in out if e.topic == ev.CONSTELLATION]
        self.assertEqual(len(constell), 1)
        self.assertGreaterEqual(len(constell[0].detail["points"]), 3)
        # rate limited: another completion within 40 s emits nothing
        a = cand("t3", 0.9, rect=(100, 100, 200, 200))
        out = []
        out += d.step(9.5, [a], c)
        out += d.step(10.3, [a], c)
        d.investigation_done(10.4, "arrived")
        out += d.step(10.4, [a], c)
        self.assertNotIn(ev.CONSTELLATION, topics(out))

    def test_constellation_two_not_enough(self):
        d = Director(seed=3)
        c = ctx({"frequency": 1.0, "cooldown_s": 2.0})
        out = []
        for i, t0 in enumerate((0.0, 3.0)):
            a = cand(f"t{i}", 0.9, rect=(100 + i * 20, 100, 200 + i * 20,
                                         200))
            out += d.step(t0, [a], c)
            out += d.step(t0 + 0.8, [a], c)
            d.investigation_done(t0 + 0.9, "arrived")
            out += d.step(t0 + 0.9, [a], c)
        self.assertNotIn(ev.CONSTELLATION, topics(out))


class TestMemory(unittest.TestCase):
    def test_habituation_decay_and_recover(self):
        h = Habituation()
        self.assertAlmostEqual(h.factor("c", 0.0), 1.0)
        for i in range(5):
            h.bump("c", float(i))
        low = h.factor("c", 6.0)
        self.assertLess(low, 0.35)
        h.recover("c", 6.0)
        self.assertGreater(h.factor("c", 6.0), low)
        # exposure decays back with tau 90 s
        later = h.factor("c", 6.0 + 180.0)
        self.assertGreater(later, h.factor("c", 6.0))

    def test_affinity_more_less_forget_reset(self):
        b = AffinityBook(None)
        keys = ("cat:magnitude", "hue:3")
        b.feedback("more", keys, 0.0)
        self.assertGreater(b.multiplier(keys), 1.0)
        b.feedback("less", keys, 1.0)
        self.assertLess(b.multiplier(keys), 1.0)
        self.assertTrue(b.forget("hue:3"))
        self.assertFalse(b.forget("hue:9"))
        b.reset()
        self.assertEqual(b.rows(), [])
        self.assertAlmostEqual(b.multiplier(keys), 1.0)

    def test_persist_false_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "curiosity.json")
            b = AffinityBook(None)               # persist off: no path
            b.adjust(("cat:novelty",), 0.2, 0.0)
            b.flush()
            self.assertFalse(os.path.exists(path))

    def test_persist_true_writes_and_reloads(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "curiosity.json")
            b = AffinityBook(path)
            b.adjust(("cat:novelty",), 0.5, 0.0)
            b.flush()
            self.assertTrue(os.path.exists(path))
            b2 = AffinityBook(path)
            self.assertAlmostEqual(
                b2.data["keys"]["cat:novelty"]["value"], 0.5)
            # reset deletes the file
            b2.reset()
            self.assertFalse(os.path.exists(path))

    def test_decay_toward_zero_over_days(self):
        b = AffinityBook(None)
        b.adjust(("cat:magnitude",), 0.8, 1000.0)
        b._decay(1000.0)
        before = b.data["keys"]["cat:magnitude"]["value"]
        b._decay(1000.0 + 3 * 86400.0 + 60.0)    # ~ one half-life
        after = b.data["keys"]["cat:magnitude"]["value"]
        self.assertAlmostEqual(after, before * 0.5, delta=0.05)

    def test_journal_gate(self):
        gate = JournalGate(lambda: True)
        imp = {"t": 10.0, "category": "magnitude", "kind": "jump",
               "emotion": "wonder", "score": 0.8, "confidence": 0.7,
               "mode": "investigate", "outcome": "arrived",
               "prediction": "", "ratio": 2.4}
        entry = gate.entry(imp, 10.0)
        self.assertIsNotNone(entry)
        self.assertEqual(entry["category"], "curiosity_magnitude")
        self.assertEqual(entry["source"], "curiosity")
        self.assertIn("2.4", entry["what_changed"])
        self.assertNotIn("value", entry["evidence"])
        # thresholds: weak impressions and non-investigate modes are out
        self.assertIsNone(gate.entry({**imp, "score": 0.5}, 11.0))
        self.assertIsNone(gate.entry({**imp, "mode": "study"}, 11.0))
        self.assertIsNone(gate.entry({**imp, "preview": True}, 11.0))
        # per-category rate limit
        strong = dict(imp)
        self.assertIsNone(gate.entry(strong, 20.0))
        self.assertIsNotNone(gate.entry(strong, 20.0 + 181.0))
        # gate off -> never
        off = JournalGate(lambda: False)
        self.assertIsNone(off.entry(imp, 300.0))

    def test_impression_log_bounded_and_clean(self):
        log = ImpressionLog()
        for i in range(60):
            log.add(t=i, category="magnitude", kind="jump",
                    score=0.7, confidence=0.6, mode="study",
                    outcome="done", ratio=1.5)
        self.assertEqual(len(log.list(100)), 40)
        self.assertNotIn("value", log.list(1)[0])


class TestEngine(unittest.TestCase):
    def test_disabled_returns_empty(self):
        e = make_engine(make_settings(enabled=False))
        self.assertEqual(tick(e, 0.0), [])

    def test_number_jump_scenario(self):
        s = make_settings(intensity=1.0, frequency=1.0, investigate=True,
                          screen={"watch": True, "numbers": True},
                          sensitivity={"numbers": 1.0, "novelty": 0.6,
                                       "prediction": 0.5})
        e = make_engine(s)
        steady = base_rgb()
        words = [("100", (800, 200, 60, 48))]
        events = []
        for i in range(0, 100):
            t = i * 0.1
            if i == 5:
                words = [("2100", (800, 200, 60, 48))]
            events += tick(e, t, frames=[frame(steady, t)],
                           ocr_words=words,
                           cursor=(50.0, 50.0))    # > 600 px from the number
        tp = topics(events)
        self.assertIn(ev.NUMBER, tp)
        self.assertIn(ev.SELECTED, tp)
        self.assertIn(ev.IMPULSE, tp)
        self.assertLess(tp.index(ev.NUMBER), tp.index(ev.SELECTED))
        bursts = [x for x in events if x.topic == ev.BURST]
        self.assertTrue(bursts)
        burst = bursts[0]
        self.assertEqual(burst.emotion, "wonder")
        self.assertEqual(burst.category, "magnitude")
        r = burst.rect
        self.assertTrue(r[0] <= 830 <= r[2] and r[1] <= 224 <= r[3])

    def test_cursor_wiggling_never_investigates(self):
        e = make_engine(make_settings(intensity=1.0, frequency=1.0))
        events = []
        for i in range(100):
            pos = (400.0 + (i % 3) * 50.0, 400.0)
            events += tick(e, i * 0.1, cursor=pos,
                           cursor_vel=(800.0, 0.0))
        self.assertNotIn(ev.INVESTIGATE_START, topics(events))
        impulses = [x for x in events if x.topic == ev.IMPULSE]
        self.assertNotIn("investigate",
                         [x.detail.get("mode") for x in impulses])

    def test_default_weights_single_signal_selects(self):
        """Regression: under default weights a single strong signal
        must reach the selection floor — before the max-weight
        normalization its score capped below it and nothing was ever
        selectable."""
        e = make_engine(make_settings(
            screen={"watch": True, "numbers": True}))
        events, t = [], 0.0
        for _ in range(100):
            t += 0.1
            events += tick(e, t, ocr_words=[("12", (200, 200, 30, 12))])
        for _ in range(60):
            t += 0.1
            events += tick(e, t, ocr_words=[
                ("4,200", (200, 200, 80, 20)),
                ("12", (400, 200, 30, 12))])
        self.assertIn(ev.NUMBER, topics(events))
        self.assertIn(ev.SELECTED, topics(events))
        self.assertIn(ev.IMPULSE, topics(events))

    def test_cursorless_tick_is_safe(self):
        """Regression: tick must tolerate cursor=None — the predictor
        and cursor tracker used to index it unconditionally."""
        e = make_engine(make_settings(
            screen={"watch": True, "numbers": True}))
        events = tick(e, 1.0, cursor=None, cursor_vel=None,
                      frames=[frame(base_rgb(), 1.0)],
                      ocr_words=[("42", (100, 100, 30, 12))])
        self.assertIsInstance(events, list)
        events = tick(e, 1.1, cursor=None, cursor_vel=None)
        self.assertIsInstance(events, list)

    def test_motion_churn_never_confirms_predictions(self):
        """A prediction is a guess that something NEW arrives — pure
        motion churn in its region must not count as a hit."""
        from diffy.curiosity.perception import Blob
        from diffy.curiosity.predict import Prediction
        e = make_engine(make_settings(
            screen={"watch": True, "numbers": False}))
        e.predictor.active.append(Prediction(
            rect=(10, 10, 90, 90), conf=0.5, t=0.0, ttl=5.0,
            kind="window"))
        churn = Blob(rect=(20, 20, 60, 60), cells=(), mean_change=1.0,
                     edge_density=0.1, hue=0, area=1600.0,
                     kind="motion")
        e.analyzer.analyze = lambda *a, **k: [churn]
        tick(e, 0.5, cursor=(900.0, 900.0),
             frames=[frame(base_rgb(), 0.5)])
        self.assertEqual(e.predictor.hits, 0)
        tick(e, 6.0, cursor=(900.0, 900.0),
             frames=[frame(base_rgb(), 6.0)])
        self.assertEqual(e.predictor.misses, 1)

    def test_inspector_clean_and_complete(self):
        s = make_settings(intensity=1.0, frequency=1.0,
                          screen={"watch": True, "numbers": True},
                          sensitivity={"numbers": 1.0})
        e = make_engine(s)
        for t_, w_ in ((0.0, "4231"), (0.5, "98765")):
            tokens, _ = parse_numeric_tokens([(w_, (800, 200, 60, 48))])
            e.tracker.observe(tokens, t_)
        tick(e, 1.0, ocr_words=[("98765", (800, 200, 60, 48))])
        ins = e.inspector()
        for key in ("enabled", "state", "mode", "emotion", "target",
                    "gates", "impressions", "affinities", "habituated",
                    "predictor", "perception", "number_slots",
                    "candidates", "status"):
            self.assertIn(key, ins)
        dump = json.dumps(ins)
        self.assertNotIn("4231", dump)
        self.assertNotIn("98765", dump)
        self.assertIsInstance(e.status(), str)

    def test_bounded_maps(self):
        e = make_engine(make_settings(
            screen={"watch": True, "numbers": True},
            sensitivity={"numbers": 1.0}))
        rng = np.random.default_rng(11)
        for i in range(10000):
            rgb = rng.integers(0, 255, (24, 36, 3), dtype=np.uint8)
            tick(e, i * 0.1, frames=[frame(rgb, i * 0.1,
                                           rect=(0, 0, 288, 192))],
                 ocr_words=[(str(i % 97), (100, 200, 60, 20))]
                 if i % 25 == 0 else ())
        self.assertLessEqual(len(e.map), 48)
        self.assertLessEqual(len(e.analyzer.cells), 4096)
        self.assertLessEqual(len(e.tracker), 96)
        self.assertLessEqual(len(e.impressions.list(100)), 40)
        self.assertLessEqual(len(e.queue), 128)
        self.assertLessEqual(len(e.predictor.active), 8)

    def test_progress_slot_ocr_rects_are_flat(self):
        """Regression: progress_slots yields (rect, confidence) pairs —
        the engine must append the rect only. The production failure
        (diffy.log 2026-12-21) was a nested tuple reaching
        screen_sampler._rect4, which died with
        "'tuple' object has no attribute 'left'" and took the whole
        curiosity tick with it whenever a progress slot was fresh."""
        s = make_settings(intensity=1.0, frequency=1.0,
                          screen={"watch": True, "numbers": True},
                          sensitivity={"numbers": 1.0, "novelty": 0.6,
                                       "prediction": 0.5})
        now = [0.0]
        e = make_engine(s, clock=lambda: now[0])
        steady = base_rgb()
        # a percent slot climbing monotonically: after two increases the
        # slot is mid-progress, so progress_slots() yields it freshly
        for i, pct in enumerate((10, 25, 40, 55)):
            t = i * 0.5
            now[0] = t
            tick(e, t, frames=[frame(steady, t)],
                 ocr_words=[(f"{pct}%", (800, 200, 60, 48))])
        reqs = e.ocr_requests()
        self.assertTrue(reqs,
                        "a fresh progress slot must queue an OCR crop")
        for r in reqs:
            self.assertIsInstance(r, tuple)
            self.assertEqual(len(r), 4,
                             f"OCR rect must be a flat (l,t,r,b), got {r!r}")
            for v in r:
                self.assertIsInstance(v, (int, float),
                                      f"rect components must be numeric: {r!r}")
        # the production crash shape, end to end: whatever the engine
        # emits must survive the sampler's rect coercion
        if sys.platform == "win32":
            from diffy.platform_win.screen_sampler import _rect4
            for r in reqs:
                l, t, rr, b = _rect4(r)
                self.assertGreater(rr - l, 0)
                self.assertGreater(b - t, 0)


if __name__ == "__main__":
    unittest.main()
