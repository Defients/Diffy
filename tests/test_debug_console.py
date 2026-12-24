"""Debug Console seams — ``DiffyApp.debug_data``/``debug_action``/
``set_debug_marks`` on a ``__new__`` app shell (no Tk, no Win32).

The actions ride real creature paths: the event bus, the
``cursor_sudden`` percept flag, ``brain._enter`` transitions and the
steering REGISTRY — driven by a dedicated ``_debug_rng`` so triggered
maneuvers never consume the sim stream.
"""

from __future__ import annotations

import os
import sys
import unittest
from collections import deque
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from unittest import mock

import diffy.app as A
from diffy.render.debug_marks import DebugMarks
from diffy.room import ExpressionRoom
from diffy.sim.events import EventBus
from diffy.sim.region import Region, Rect
from diffy.sim.telemetry import FrameProfiler


class _Cfg(dict):
    def get(self, k, d=None):
        return dict.get(self, k, d)


class _Percept(SimpleNamespace):
    def __init__(self):
        super().__init__(cursor_pos=np.array([800.0, 400.0]),
                         cursor_speed=10.0, dist_cursor=50.0,
                         user_idle_s=2.0, contact="touch",
                         contact_pos=np.array([401.0, 402.0]),
                         lmb_down=False, cursor_sudden=False)


class _Brain:
    """Just enough brain for debug_data/debug_action."""

    def __init__(self):
        self.state = None
        self.t_state = 1.5
        self.t_since_maneuver = 4.0
        self.attention_left = 3.0
        self.energy_debt = 0.4
        self.events = EventBus()
        self.utterances = deque(maxlen=10)
        self.learning_events = deque(maxlen=32)
        self.curiosity_done = deque(maxlen=8)
        self._interest = {"point": np.array([700.0, 300.0]),
                          "salience": 0.8, "kind": "novel",
                          "cid": "c1", "t": 5.0}
        self.history = deque(["swoop", "arc"], maxlen=14)
        self.log = deque([(1.0, "WANDER->CURIOUS")], maxlen=400)
        self.t = 7.0
        self.region = Region([Rect(0, 0, 1920, 1080)])
        self.p = SimpleNamespace(size_scale=1.0)
        self.ctx = SimpleNamespace(energy=0.4, habit_exp={"poke": 2.0})
        self.rng = np.random.default_rng(1234)   # must stay untouched
        self._ledge_goal = None
        self._perch_y = None
        self._ledge = None
        self._enter_calls = []
        self.attend_calls = []
        self.hear_calls = []

    def busy_embodied(self):
        return False

    def exchange_open(self):
        return False

    def keeping_space(self):
        return False

    def waiting_for_line(self):
        return False

    def _enter(self, s, **kw):
        self._enter_calls.append((s, kw))
        self.state = s

    def attend(self, point, salience, mode, kind="", cid=""):
        self.attend_calls.append((point, salience, mode))
        return True

    def hear(self, kind, intensity=0.6, pos=None):
        self.hear_calls.append((kind, intensity, pos))
        return True


def _app(sim=None):
    a = A.DiffyApp.__new__(A.DiffyApp)
    a.paused = False
    a.hidden = False
    a.debug = False
    a.debug_marks = False
    a._marks = DebugMarks()
    a._dm_error_count = 0
    a._debug_rng = np.random.default_rng(77)
    a.debug_console = None
    a.sim = sim
    a.overlay = None
    a.frame_prof = FrameProfiler()
    a._fps_target = 60
    a._interpolate = True
    a.cfg = _Cfg({"behavior.personality": "playful",
                  "nest.quick_mode": "roam",
                  "motion.style": "expressive",
                  "interaction.level": "playful",
                  "render.theme": "cosmos",
                  "platform.monitor": 0})
    a.trail_engine = None
    a._trail_error_count = 0
    a.stardust = None
    a._sd_error_count = 0
    a.curiosity = None
    a.sampler = None
    a._capture_ok = False
    a.ocr = None
    a.home = None
    a.voice = None
    a.ears = None
    a.music = None
    a.mind = None
    a.difference = None
    a.learning = None
    a.games = None
    a.awareness = None
    a.chat = None
    a._room = ExpressionRoom(
        a, {"locked": False, "fullscreen": False, "proactive": False})
    a.settings_version = 0
    a.stardust_preview = lambda kind: True
    a._on_clear_trails = lambda: None
    return a


def _sim():
    brain = _Brain()
    return SimpleNamespace(
        t=7.0, brain=brain, last_percept=_Percept(),
        body=SimpleNamespace(center=np.array([400.0, 400.0])),
        glass=SimpleNamespace(clear=lambda: None),
        snapshot=lambda: {
            "state": "WANDER", "t": 7.0,
            "center": np.array([400.0, 400.0]),
            "waypoint": np.array([500.0, 300.0]),
            "regard": {"mode": "follow", "dir": (1.0, 0.0),
                       "openness": 0.8, "interest": 0.6, "hold": 0.2,
                       "focus": (800.0, 400.0), "haunts": 2},
            "curiosity": {"interest": True, "point": (700.0, 300.0)},
            "behavior": {"energy": 0.5},
            "somatic": {"breath_rate": 1.9, "tactile": 0.1,
                        "perched": False, "cursor_pos": None},
            "spatial": {"enabled": True, "stale": False, "windows": 4,
                        "covered": False, "ledge": False,
                        "ledge_mode": "idle", "place_ready": False},
            "space": {"active": False, "seconds": 0.0},
            "duet": {"phase": "idle", "riff": False, "motif": False},
            "pos": np.zeros((13, 2)), "vel": np.zeros((13, 2)),
            "radius": np.full(13, 10.0), "speed": 12.0,
            "deform": 0.1, "energy": 0.2, "edge_hit": False,
            "size_scale": 1.0, "size_target": 1.0, "body_radius": 26.0,
            "maneuver": None, "intent": {},
            "glass": {}, "shared_attention": {"phase": "idle"}})


class TestDebugData(unittest.TestCase):
    def test_shape_keys_present(self):
        a = _app(sim=_sim())
        with mock.patch("diffy.difference.model.in_quiet_hours",
                        lambda s, e, h: False):
            d = a.debug_data()
        for k in ("now", "sim_t", "paused", "hidden", "marks",
                  "marks_on", "reticles", "perf", "perception",
                  "brain_x", "room", "subsystems", "cfg", "snap"):
            self.assertIn(k, d)
        self.assertEqual(d["sim_t"], 7.0)
        self.assertEqual(d["perception"]["contact"], "touch")
        self.assertEqual(d["brain_x"]["interest"]["kind"], "novel")
        self.assertEqual(d["brain_x"]["history"], ["swoop", "arc"])
        self.assertEqual(d["room"]["desk_hold"], "open")
        ids = [r["id"] for r in d["subsystems"]]
        self.assertIn("marks", ids)
        self.assertIn("trails", ids)

    def test_no_sim_graceful(self):
        a = _app(sim=None)
        d = a.debug_data()
        self.assertIsNone(d["sim_t"])
        self.assertEqual(d["snap"], {})
        self.assertEqual(d["brain_x"]["utterances"], 0)
        self.assertEqual(d["brain_x"]["events_posted"], 0)

    def test_snapshot_failure_graceful(self):
        sim = _sim()
        def boom():
            raise RuntimeError("snap died")
        sim.snapshot = boom
        d = _app(sim=sim).debug_data()
        self.assertEqual(d["snap"], {})

    def test_reticles_listed(self):
        a = _app(sim=_sim())
        a.debug_marks = True
        snap = a.sim.snapshot()
        a._marks.points(snap, a.sim)
        d = a.debug_data()
        kinds = {p["kind"] for p in d["reticles"]}
        self.assertIn("waypoint", kinds)
        self.assertIn("curiosity", kinds)
        self.assertIn("contact", kinds)   # touch band → contact_pos


class TestDebugAction(unittest.TestCase):
    def test_poke_posts_debug_event(self):
        a = _app(sim=_sim())
        res = a.debug_action("poke")
        self.assertTrue(res["ok"])
        evs = a.sim.brain.events.drain(7.0)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].kind, "poke")
        self.assertEqual(evs[0].source, "debug")

    def test_startle_sets_percept_flag(self):
        a = _app(sim=_sim())
        self.assertTrue(a.debug_action("startle")["ok"])
        self.assertTrue(a.sim.last_percept.cursor_sudden)

    def test_attend_and_hear(self):
        a = _app(sim=_sim())
        self.assertTrue(a.debug_action("attend")["ok"])
        pt, sal, mode = a.sim.brain.attend_calls[0]
        self.assertEqual(mode, "study")
        np.testing.assert_allclose(pt, [800.0, 400.0])
        self.assertTrue(a.debug_action("hear", "whistle")["ok"])
        self.assertEqual(a.sim.brain.hear_calls[0][0], "whistle")

    def test_rest_wake_enter(self):
        from diffy.sim.brain import State
        a = _app(sim=_sim())
        a.debug_action("rest")
        a.debug_action("wake")
        states = [s for s, _ in a.sim.brain._enter_calls]
        self.assertEqual(states, [State.REST, State.WANDER])

    def test_maneuver_validates_and_uses_debug_rng(self):
        from diffy.sim.brain import State
        a = _app(sim=_sim())
        res = a.debug_action("maneuver", "swoop")
        self.assertTrue(res["ok"], res)
        s, kw = a.sim.brain._enter_calls[-1]
        self.assertEqual(s, State.PERFORM)
        self.assertEqual(kw.get("source"), "debug")
        self.assertIsNotNone(kw.get("maneuver"))
        bad = a.debug_action("maneuver", "nonsense")
        self.assertFalse(bad["ok"])

    def test_maneuver_never_touches_sim_rng(self):
        """The debug stream and the sim stream stay separate — replay
        determinism is sacred."""
        a = _app(sim=_sim())
        brain = a.sim.brain
        brain.rng = "SIM-STREAM-SENTINEL"      # would explode if used
        res = a.debug_action("maneuver", "arc")
        self.assertTrue(res["ok"], res)
        self.assertEqual(brain.rng, "SIM-STREAM-SENTINEL")

    def test_speak_queues_utterance(self):
        a = _app(sim=_sim())
        self.assertTrue(a.debug_action("speak")["ok"])
        self.assertEqual(len(a.sim.brain.utterances), 1)
        self.assertEqual(a.sim.brain.utterances[0]["kind"], "coo")

    def test_energy_and_habituation(self):
        a = _app(sim=_sim())
        a.debug_action("refill_energy")
        self.assertEqual(a.sim.brain.ctx.energy, 1.0)
        a.debug_action("reset_habituation")
        self.assertEqual(a.sim.brain.ctx.habit_exp, {})

    def test_toggles(self):
        a = _app(sim=_sim())
        self.assertTrue(a.debug_action("reticles")["ok"])
        self.assertTrue(a.debug_marks)
        self.assertTrue(a.debug_action("marks")["ok"])
        self.assertTrue(a.debug)

    def test_no_sim_graceful(self):
        a = _app(sim=None)
        self.assertFalse(a.debug_action("poke")["ok"])
        self.assertFalse(a.debug_action("rest")["ok"])
        # but app-level toggles still answer
        self.assertTrue(a.debug_action("reticles")["ok"])

    def test_unknown_action(self):
        a = _app(sim=_sim())
        res = a.debug_action("delete_everything")
        self.assertFalse(res["ok"])
        self.assertIn("unknown", res["msg"])

    def test_action_never_raises(self):
        a = _app(sim=_sim())
        a.sim.brain = "not a brain"
        res = a.debug_action("poke")
        self.assertFalse(res["ok"])


class TestMarksToggle(unittest.TestCase):
    def test_set_debug_marks(self):
        a = _app()
        self.assertTrue(a.set_debug_marks())
        self.assertTrue(a.debug_marks)
        self.assertFalse(a.set_debug_marks())
        self.assertTrue(a.set_debug_marks(on=True))

    def test_open_debug_no_console(self):
        a = _app()
        a.open_debug()          # must not raise
        seen = []
        a.debug_console = SimpleNamespace(
            open=lambda: seen.append(1))
        a.open_debug()
        self.assertEqual(seen, [1])

    def test_debug_mode_master_toggle(self):
        a = _app()
        seen = []
        a.debug_console = SimpleNamespace(
            open=lambda: seen.append("open"),
            close_window=lambda: seen.append("close"))
        self.assertTrue(a.set_debug_mode())
        self.assertTrue(a.debug and a.debug_marks)
        self.assertEqual(seen, ["open"])
        self.assertFalse(a.set_debug_mode())
        self.assertFalse(a.debug or a.debug_marks)
        self.assertEqual(seen, ["open", "close"])

    def test_debug_mode_partial_state_is_off(self):
        a = _app()
        a.debug_marks = True                  # only one layer on
        self.assertTrue(a.set_debug_mode())   # treated as off → enables all
        self.assertTrue(a.debug)

    def test_debug_mode_action(self):
        a = _app(sim=_sim())
        res = a.debug_action("debug_mode")
        self.assertTrue(res["ok"])
        self.assertTrue(a.debug and a.debug_marks)


if __name__ == "__main__":
    unittest.main()
