"""The shared turn — one exchange holds every companion channel at once.

Covers:
  - Brain.exchange_open() sources: a traded line (duet listening, an
    awaited reply, offer/echo/duet flights), a space boundary, a mark
    being shown (the circling gesture or its live bloom), a point-out,
    a grab, a flinch.
  - What it excludes: a resting ledge perch and ordinary spontaneous
    maneuvers — motion may stay busy while speech stays open.
  - The app-level hold: mind initiatives and difference expression yield;
    the gamecast's own murmur does not mute itself.
  - Held observations survive the turn: just_* flags stay armed until an
    open tick consumes them, and one due initiative fires after release
    instead of a burst.
  - Invariants: seeded trill bytes fixed, sim.rng/voice.rng untouched by
    the hold predicates, muted drains still deliver utterance metadata.
"""
import os
import sys
import tempfile
import unittest
from collections import deque
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from diffy.app import DiffyApp
from diffy.config import Config
from diffy.difference.engine import DifferenceEngine
from diffy.impressions import Impression
from diffy.mind.proactive import ProactiveScheduler
from diffy.room import ExpressionRoom
from diffy.sim.brain import Params, State
from diffy.sim.region import Rect, Region
from diffy.sim.steering import Maneuver
from diffy.sim.world import Sim
from diffy.voice import Voice, build_call

DESKTOP = Region([Rect(0, 0, 1920, 1080)])

_NOW = [0.0]


def _sim(**kw):
    return Sim(DESKTOP, Params(**kw), seed=7)


def _intent(source):
    """A minimal PERFORM intent — exchange_open only reads .source."""
    return SimpleNamespace(source=source)


def _maneuver(name):
    return Maneuver(name, duration=1.0, _fn=lambda t: np.zeros(2))


class _Cfg:
    """Dot-key config stand-in for partial apps."""

    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, dotted, default=None):
        node = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted, value):
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value

    def save(self):
        pass


def _app(sim=None, **data):
    app = DiffyApp.__new__(DiffyApp)
    app.paused = False
    app.hidden = False
    app.cfg = _Cfg(data)
    app.sim = sim
    app.games = None
    # The shared hold evaluator — module-late-bound probes, so the
    # _HOLD_PATCHES mocks reach it exactly like the old inline imports.
    app._room = ExpressionRoom.platform(app)
    return app


# ---------------------------------------------------------------- brain
class TestExchangeOpen(unittest.TestCase):
    def test_idle_brain_has_no_exchange(self):
        b = _sim().brain
        self.assertFalse(b.exchange_open())
        self.assertFalse(b.busy_embodied())

    def test_ledge_perch_does_not_hold_speech(self):
        b = _sim().brain
        b.state = State.REST
        b._ledge = {"kind": "top"}
        self.assertTrue(b.busy_embodied(), "the ledge still protects motion")
        self.assertFalse(b.exchange_open(),
                         "a perch is a rest, not a shared turn")

    def test_startle_and_evade_hold(self):
        for state in (State.STARTLE, State.EVADE):
            b = _sim().brain
            b.state = state
            self.assertTrue(b.exchange_open(), state.name)
            self.assertTrue(b.busy_embodied(), state.name)

    def test_drag_holds(self):
        b = _sim().brain
        b._dragging = True
        self.assertTrue(b.exchange_open())

    def test_space_boundary_holds(self):
        b = _sim().brain
        b.t = 10.0
        b._space_until = 20.0
        self.assertTrue(b.keeping_space())
        self.assertTrue(b.exchange_open())

    def test_space_needs_interaction(self):
        b = _sim(interact=False).brain
        b.t = 10.0
        b._space_until = 20.0
        b._lead_wait_until = 20.0
        self.assertFalse(b.keeping_space())
        self.assertFalse(b.waiting_for_line())
        self.assertFalse(b.exchange_open())

    def test_awaited_line_holds(self):
        b = _sim().brain
        b.t = 10.0
        b._lead_wait_until = 20.0
        self.assertTrue(b.waiting_for_line())
        self.assertTrue(b.exchange_open())

    def test_duet_listening_holds(self):
        b = _sim().brain
        b.duet.listening = True
        self.assertTrue(b.exchange_open())

    def test_remember_gesture_holds(self):
        b = _sim().brain
        b.remember_gesture.target_id = "m1"
        self.assertTrue(b.remember_gesture.active)
        self.assertTrue(b.exchange_open())

    def test_shared_mark_bloom_holds(self):
        sim = _sim()
        b, glass = sim.brain, sim.glass
        glass.enabled = True
        glass.visual = 1.0
        glass.now = 10.0
        glass.items.append(Impression(
            id=1, kind="difference", x=100.0, y=100.0, born=9.0,
            life=60.0, strength=0.9, signature="", fact="", form="dot",
            rgb=(1.0, 1.0, 1.0), rgb2=(1.0, 1.0, 1.0), radius=10.0,
            label=""))
        self.assertTrue(glass.rekindle(1, 10.0))
        self.assertIsNotNone(glass.shared_target())
        self.assertTrue(b.exchange_open(),
                        "the 3.2s shared bloom is part of the turn")
        glass.now = 20.0          # bloom settled
        self.assertFalse(b.exchange_open())

    def test_pointout_holds(self):
        b = _sim().brain
        b._pointout_mark = "m1"
        self.assertTrue(b.exchange_open())

    def test_duet_maneuver_holds(self):
        b = _sim().brain
        b.state = State.PERFORM
        b.maneuver = _maneuver("duet")
        self.assertTrue(b.exchange_open())

    def test_offer_and_echo_intents_hold(self):
        for source in ("offer", "gesture_after_you", "gesture_echo", "duet"):
            b = _sim().brain
            b.state = State.PERFORM
            b.maneuver = _maneuver("swoop")
            b.intent_arb.active = _intent(source)
            self.assertTrue(b.exchange_open(), source)

    def test_spontaneous_perform_does_not_hold(self):
        b = _sim().brain
        b.state = State.PERFORM
        b.maneuver = _maneuver("swoop")
        b.intent_arb.active = _intent("spontaneous")
        self.assertFalse(b.exchange_open(),
                         "a solo flight is busy motion, not a shared turn")
        self.assertTrue(b.busy_embodied())

    def test_exchange_never_touches_rng(self):
        sim = _sim()
        b = sim.brain
        b.t = 10.0
        b._space_until = 20.0
        before = dict(sim.rng.bit_generator.state)
        for _ in range(8):
            b.exchange_open()
            b.busy_embodied()
            sim.snapshot()
        self.assertEqual(before, sim.rng.bit_generator.state)


# ------------------------------------------------------------------ app
_HOLD_PATCHES = (
    patch("diffy.difference.model.in_quiet_hours", return_value=False),
    patch("diffy.platform_win.monitors._session_locked",
          return_value=False),
    patch("diffy.platform_win.mind_attention.proactive_blocked",
          return_value=False),
)


def _clear_desk(fn):
    """Run fn inside the patched-open desk (no quiet hours, no lock,
    no busy-desktop probe)."""
    for p in _HOLD_PATCHES:
        p.start()
    try:
        return fn()
    finally:
        for p in reversed(_HOLD_PATCHES):
            p.stop()


class TestExpressionHold(unittest.TestCase):
    def test_open_desk_returns_empty(self):
        app = _app(_sim())
        self.assertEqual(_clear_desk(app._expression_hold), "")

    def test_desk_level_reasons(self):
        app = _app(_sim())
        app.paused = True
        self.assertEqual(_clear_desk(app._expression_hold), "paused")
        app.paused, app.hidden = False, True
        self.assertEqual(_clear_desk(app._expression_hold), "hidden")
        app.hidden = False
        app.cfg.set("mind.quiet", True)
        self.assertEqual(_clear_desk(app._expression_hold), "quiet")
        app.cfg.set("mind.quiet", False)
        app.cfg.set("nest.quick_mode", "focus")
        self.assertEqual(_clear_desk(app._expression_hold), "focus")

    def test_space_game_exchange_reasons(self):
        sim = _sim()
        app = _app(sim)
        sim.brain.t = 10.0
        sim.brain._space_until = 20.0
        self.assertEqual(_clear_desk(app._expression_hold), "space")
        sim.brain._space_until = -1.0
        app.games = SimpleNamespace(covers_game=lambda: True)
        self.assertEqual(_clear_desk(app._expression_hold), "game")
        app.games = None
        sim.brain.duet.listening = True
        self.assertEqual(_clear_desk(app._expression_hold), "exchange")

    def test_perch_is_not_a_hold(self):
        sim = _sim()
        sim.brain.state = State.REST
        sim.brain._ledge = {"kind": "top"}
        app = _app(sim)
        self.assertEqual(_clear_desk(app._expression_hold), "")


class TestVoiceHold(unittest.TestCase):
    def test_exchange_blocks_ambient_only(self):
        sim = _sim()
        sim.brain.duet.listening = True
        app = _app(sim)
        self.assertTrue(_clear_desk(
            lambda: app._voice_blocked(ambient=True)),
            "a murmur mid-duet is chatter over the traded line")
        self.assertFalse(_clear_desk(
            lambda: app._voice_blocked(ambient=False)),
            "the turn's own answers are responsive and unheld")

    def test_space_and_game_still_block_ambient(self):
        sim = _sim()
        sim.brain.t = 10.0
        sim.brain._space_until = 20.0
        app = _app(sim)
        self.assertTrue(_clear_desk(
            lambda: app._voice_blocked(ambient=True)))
        sim.brain._space_until = -1.0
        app.games = SimpleNamespace(covers_game=lambda: True)
        self.assertTrue(_clear_desk(
            lambda: app._voice_blocked(ambient=True)))
        self.assertFalse(_clear_desk(
            lambda: app._voice_blocked(ambient=True, game=False)),
            "the gamecast murmur doesn't hold for its own game")

    def test_open_desk_lets_ambient_through(self):
        app = _app(_sim())
        self.assertFalse(_clear_desk(
            lambda: app._voice_blocked(ambient=True)))

    def test_gamecast_murmur_still_holds_for_quiet_hours(self):
        """game=False skips only the game's own coverage — a quiet
        night still silences the commentary murmur."""
        sim = _sim()
        app = _app(sim)
        app.games = SimpleNamespace(covers_game=lambda: True)
        with patch("diffy.difference.model.in_quiet_hours",
                   return_value=True), \
             patch("diffy.platform_win.monitors._session_locked",
                   return_value=False):
            self.assertTrue(app._voice_blocked(ambient=True, game=False))


class TestSocialHold(unittest.TestCase):
    """A social hold is an independent boolean, not one reason: a space
    boundary during quiet hours still holds every companion channel."""

    def test_space_during_quiet_hours_still_social(self):
        sim = _sim()
        sim.brain.t = 10.0
        sim.brain._space_until = 20.0
        app = _app(sim)
        with patch("diffy.difference.model.in_quiet_hours",
                   return_value=True), \
             patch("diffy.platform_win.monitors._session_locked",
                   return_value=False):
            self.assertTrue(app._social_hold())
            self.assertEqual(app._expression_hold(), "quiet_hours")

    def test_exchange_during_quiet_hours_still_social(self):
        sim = _sim()
        sim.brain.duet.listening = True
        app = _app(sim)
        with patch("diffy.difference.model.in_quiet_hours",
                   return_value=True), \
             patch("diffy.platform_win.monitors._session_locked",
                   return_value=False):
            self.assertTrue(app._social_hold())

    def test_game_only_hold_labels_game(self):
        sim = _sim()
        app = _app(sim)
        app.games = SimpleNamespace(covers_game=lambda: True)
        self.assertTrue(_clear_desk(app._social_hold))
        self.assertEqual(_clear_desk(app._expression_hold), "game")


class TestMindHold(unittest.TestCase):
    """_tick_mind with the exchange open: nothing initiates, nothing
    shows; after release one due line lands — never a burst."""

    def _mind_app(self, sim):
        app = _app(sim)
        initiated, outbox = [], deque(["a due line"])
        sched = ProactiveScheduler(now=0)
        sched.last = sched.last_check = -1e6       # long due
        app.mind = SimpleNamespace(
            tick=lambda now: None,
            behavior=SimpleNamespace(reduced_motion=False),
            scheduler=sched, busy=False, notice="", _touch=lambda: None,
            initiate=lambda exclude_hwnds=(): (
                initiated.append(True),
                sched.spoke(_NOW[0])),
            take_initiative=lambda: outbox.popleft() if outbox else None)
        app.chat = SimpleNamespace(
            is_open=False, shown=[],
            show_aside=lambda line, **kw: app.chat.shown.append(line))
        app.mind_settings = SimpleNamespace(is_open=False)
        app.ui_host = SimpleNamespace(owned_hwnds=lambda: set())
        app.overlay = SimpleNamespace(
            configure_chat_hotkey=lambda s: True)
        app._mind_next = 0.0
        app._mind_shortcut = "Ctrl+Alt+Z"
        app._note_initiative_gate = lambda: None
        app._initiative_activity = lambda: {}
        app._remember_initiative = lambda line: None
        app.cfg.set("mind.enabled", True)
        app.cfg.set("mind.proactive", True)
        app.cfg.set("mind.proactive_minutes", 1)
        app._initiated = initiated
        return app

    def test_exchange_holds_mind_then_one_line(self):
        sim = _sim()
        sim.brain.duet.listening = True
        app = self._mind_app(sim)
        held = [patch("diffy.difference.model.in_quiet_hours",
                      return_value=False),
                patch("diffy.platform_win.monitors._session_locked",
                      return_value=False),
                patch("diffy.platform_win.mind_attention.proactive_blocked",
                      return_value=False),
                patch("diffy.platform_win.nest_window.reduced_motion",
                      return_value=False),
                patch("diffy.mind.proactive.datetime")]
        for p in held:
            p.start()
        try:
            from diffy.mind import proactive as _proactive
            _proactive.datetime.now.return_value.astimezone.return_value = \
                SimpleNamespace(hour=15)
            _NOW[0] = 0.0
            app._tick_mind(0.0)
            app._tick_mind(0.5)
            self.assertEqual(app._initiated, [])
            self.assertEqual(app.chat.shown, [])
            # The turn closes — the due line lands exactly once.
            sim.brain.duet.listening = False
            app._tick_mind(1.5)
            self.assertEqual(len(app._initiated), 1)
            self.assertEqual(app.chat.shown, ["a due line"])
            app._tick_mind(2.0)
            app._tick_mind(2.5)
            self.assertEqual(len(app.chat.shown), 1,
                             "one initiative, not a burst")
        finally:
            for p in held:
                p.stop()


# ------------------------------------------------------------ difference
class _World:
    """Scriptable sensor world (mirrors the orphaned difference suite)."""

    def __init__(self):
        self.wall = datetime.now().replace(
            hour=15, minute=0, second=0, microsecond=0).timestamp()
        self.perf = 0.0
        self.app = None
        self.idle_for = 0.0
        self.calls = 0

    def clock(self):
        return self.wall

    def foreground(self):
        self.calls += 1
        return self.app

    def idle(self):
        return self.idle_for

    def step(self, engine, dt=1.0, **kw):
        result = engine.tick(
            perf_now=self.perf, quiet_start=3, quiet_end=4,
            speech_blocked=False, reduced_motion=False, **kw)
        self.wall += dt
        self.perf += dt
        return result


def _engine(root, world, **flags):
    cfg = Config(os.path.join(root, "config.json"))
    cfg.set("diffy.permissions", {
        "app_activity": flags.get("apps", False),
        "idle_state": flags.get("idle", False)})
    cfg.set("diffy.speech", flags.get("speech", False))
    cfg.set("diffy.journal_enabled", flags.get("journal", False))
    cfg.set("diffy.onboarded", True)
    cfg.set("mind.quiet_start", 3)
    cfg.set("mind.quiet_end", 4)
    return DifferenceEngine(cfg, root, clock=world.clock,
                            foreground=world.foreground, idle=world.idle)


class TestDifferenceHold(unittest.TestCase):
    def test_hold_polls_but_commits_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            world = _World()
            world.app = "code.exe"
            world.idle_for = 1000.0          # extended_idle candidate
            eng = _engine(root, world, apps=True, idle=True,
                          journal=True)
            # A held tick still polls the world.
            r1 = world.step(eng, hold_expression=True)
            self.assertIsNone(r1)
            self.assertEqual(eng.session["probes"], 1)
            # Second held tick: foreground confirmed -> just_* armed,
            # but the hold keeps them armed instead of consuming them.
            r2 = world.step(eng, hold_expression=True)
            self.assertIsNone(r2)
            self.assertTrue(eng.session["just_foreground"])
            self.assertTrue(eng.session["just_idle"])
            self.assertEqual(len(eng.signatures), 0)
            self.assertEqual(len(eng.last_family), 0)
            self.assertEqual(eng.journal_store.list(), [])
            self.assertIsNone(eng.last_decision)
            r3 = world.step(eng, hold_expression=True)
            self.assertIsNone(r3)
            self.assertTrue(eng.session["just_foreground"])
            # The turn ends: the observation is still in the session.
            r4 = world.step(eng, hold_expression=False)
            self.assertIsNotNone(
                r4, "a real change during a long turn is decided once "
                    "the turn ends")
            self.assertFalse(eng.session["just_foreground"])
            self.assertFalse(eng.session["just_idle"])

    def test_hold_is_only_expression_not_observation(self):
        with tempfile.TemporaryDirectory() as root:
            world = _World()
            world.app = "code.exe"
            eng = _engine(root, world, apps=True)
            for _ in range(3):
                world.step(eng, hold_expression=True)
            # Observation bookkeeping accumulated throughout the hold.
            self.assertEqual(eng.session["current_app"], "code.exe")
            self.assertTrue(eng.session["seen"])
            self.assertGreater(len(eng.events), 0)
            self.assertGreaterEqual(eng.session["probes"], 2)


# -------------------------------------------------------------- invariants
class TestVoiceInvariants(unittest.TestCase):
    def test_seeded_trill_bytes_fixed(self):
        sylls = build_call("trill", phrase=None,
                           rng=np.random.default_rng(5))
        self.assertEqual(len(sylls), 4)
        self.assertEqual(
            [round(s["f0"], 3) for s in sylls],
            [783.18, 1088.808, 1513.703, 2229.544])
        self.assertEqual(
            [round(s["t"], 4) for s in sylls],
            [0.0, 0.067, 0.1339, 0.2009])
        self.assertAlmostEqual(
            sum(s["dur"] for s in sylls), 0.248, places=5)

    def test_muted_drain_still_notifies(self):
        seen = []
        voice = Voice(enabled=False,
                      out=SimpleNamespace(alive=False))
        uts = deque([{"kind": "trill", "mark_id": 7,
                      "label": "a mark", "fact": "it moved"}])
        spoke = voice.drain(uts, blocked=True, ambient_blocked=True,
                            on_utterance=seen.append)
        self.assertEqual(spoke, 0)
        self.assertEqual(len(seen), 1,
                         "blocked calls still reach the glass metadata seam")
        self.assertEqual(seen[0]["mark_id"], 7)
        self.assertEqual(len(uts), 0)

    def test_blocked_say_costs_no_rng(self):
        voice = Voice(enabled=True,
                      out=SimpleNamespace(alive=True,
                                          play=lambda wav: True),
                      rng=np.random.default_rng(3),
                      clock=lambda: 100.0)
        before = dict(voice.rng.bit_generator.state)
        self.assertFalse(voice.say("coo", blocked=True))
        self.assertFalse(voice.say("coo", ambient_blocked=True))
        self.assertEqual(before, voice.rng.bit_generator.state)


if __name__ == "__main__":
    unittest.main()
