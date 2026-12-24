"""ExpressionRoom parity — the room answers every hold question with
exactly the semantics the per-channel inline checks used to run.

The ``_legacy_*`` functions below are frozen verbatim copies of the
pre-refactor ``DiffyApp`` bodies. The scenario matrix asserts the room
(and the app methods that now delegate to it) agrees with the frozen
copies on every input — including each channel's own failure default,
which deliberately differs: quiet-hours probe errors fail OPEN for
desk/voice/ears but CLOSED for gamecast; lock-probe errors fail closed
everywhere except the mark-whisper; the gamecast's own murmur skips
only the 'game' reason; the capture pair fails closed atomically.
"""

from __future__ import annotations

import os
from types import SimpleNamespace
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

import diffy.app as A
from diffy.room import ExpressionRoom

ERR = object()          # probe raises
_MISSING = object()


# ============================================================== stubs
class _Cfg(dict):
    """Flat dotted-key stand-in (same shape Config.get callers read)."""

    def get(self, k, d=None):
        return dict.get(self, k, d)


def _app(f):
    """A DiffyApp shell holding only what the hold checks touch."""
    a = A.DiffyApp.__new__(A.DiffyApp)
    a.cfg = _Cfg({
        "mind.quiet": f.get("quiet", False),
        "mind.quiet_start": 22,
        "mind.quiet_end": 9,
        "nest.quick_mode": "focus" if f.get("focus") else "roam",
        "diffy.glass": True,
        "diffy.speech": True,
        "curiosity": {
            "enabled": not f.get("cur_off"),
            "screen": {"watch": not f.get("no_watch"),
                       "numbers": bool(f.get("numbers")),
                       "in_games": bool(f.get("in_games"))},
            "exclusions": {"apps": list(f.get("excl", ()))},
        },
    })
    a.paused = bool(f.get("paused"))
    a.hidden = bool(f.get("hidden"))
    a.chat = SimpleNamespace(is_open=bool(f.get("chat")))
    a.games = None if f.get("no_games") else SimpleNamespace(
        covers_game=lambda: bool(f.get("game")))
    brain = None if f.get("no_sim") else SimpleNamespace(
        keeping_space=lambda: bool(f.get("space")),
        exchange_open=lambda: bool(f.get("exchange")))
    a.sim = None if brain is None else SimpleNamespace(brain=brain)
    return a


def _probes(f):
    """Room probes mirroring the patched module functions."""
    def _v(name):
        v = f.get(name, False)
        if v is ERR:
            def boom():
                raise RuntimeError("probe failed")
            return boom
        return v
    return {"locked": _v("locked"), "fullscreen": _v("fs"),
            "proactive": _v("pro")}


def _module_patches(f):
    """The same probes as patched module functions for legacy code —
    every hold function resolves these names lazily, so patching the
    module attribute reaches both sides equally."""
    def _v(name):
        v = f.get(name, False)
        if v is ERR:
            def boom(*a):
                raise RuntimeError("probe failed")
            return boom
        return lambda *a: v
    qh = f.get("qh", False)
    qh_fn = ((lambda *a: (_ for _ in ()).throw(RuntimeError("qh failed")))
             if qh is ERR else (lambda s, e, h: qh))
    fg = f.get("fg", None)
    return (mock.patch("diffy.platform_win.monitors._session_locked",
                       _v("locked")),
            mock.patch("diffy.platform_win.monitors._exclusive_fullscreen",
                       _v("fs")),
            mock.patch(
                "diffy.platform_win.mind_attention.proactive_blocked",
                _v("pro")),
            mock.patch("diffy.difference.model.in_quiet_hours", qh_fn),
            mock.patch("diffy.difference.windows.read_foreground_app",
                       lambda: fg))


# ====================================== frozen pre-refactor semantics
def _legacy_expression_hold(self) -> str:
    if self.paused:
        return "paused"
    if self.hidden:
        return "hidden"
    if self.cfg.get("mind.quiet"):
        return "quiet"
    try:
        from diffy.difference.model import in_quiet_hours
        if in_quiet_hours(int(self.cfg.get("mind.quiet_start", 22)),
                          int(self.cfg.get("mind.quiet_end", 9)),
                          int(time.localtime().tm_hour)):
            return "quiet_hours"
    except Exception:
        pass
    try:
        from diffy.platform_win.monitors import _session_locked
        if _session_locked():
            return "locked"
    except Exception:
        return "locked"
    if self.cfg.get("nest.quick_mode") == "focus":
        return "focus"
    if self._keeping_space():
        return "space"
    brain = getattr(getattr(self, "sim", None), "brain", None)
    if brain is not None and brain.exchange_open():
        return "exchange"
    if self._game_live():
        return "game"
    return ""


def _legacy_social_hold(self) -> bool:
    if self._keeping_space() or self._game_live():
        return True
    brain = getattr(getattr(self, "sim", None), "brain", None)
    return bool(brain is not None and brain.exchange_open())


def _legacy_voice_blocked(self, ambient: bool, *, game: bool = True):
    if self.paused or self.hidden or self.cfg.get("mind.quiet"):
        return True
    try:
        from diffy.difference.model import in_quiet_hours
        if in_quiet_hours(int(self.cfg.get("mind.quiet_start", 22)),
                          int(self.cfg.get("mind.quiet_end", 9)),
                          int(time.localtime().tm_hour)):
            return True
    except Exception:
        pass
    try:
        from diffy.platform_win.monitors import _session_locked
        if _session_locked():
            return True
    except Exception:
        return True
    if not ambient:
        return False
    hold = _legacy_expression_hold(self)
    if hold and not (hold == "game" and not game):
        return True
    try:
        from diffy.platform_win.mind_attention import proactive_blocked
        return bool(proactive_blocked())
    except Exception:
        return True


def _legacy_ears_held(self) -> bool:
    if self.paused or self.hidden or self.cfg.get("mind.quiet"):
        return True
    try:
        from diffy.difference.model import in_quiet_hours
        if in_quiet_hours(int(self.cfg.get("mind.quiet_start", 22)),
                          int(self.cfg.get("mind.quiet_end", 9)),
                          int(time.localtime().tm_hour)):
            return True
    except Exception:
        pass
    try:
        from diffy.platform_win.monitors import _session_locked
        if _session_locked():
            return True
    except Exception:
        return True
    return False


def _legacy_gamecast_blocked(self):
    if self.paused or self.hidden:
        return True
    if self.chat is not None and self.chat.is_open:
        return True
    if self.cfg.get("mind.quiet"):
        return True
    try:
        from diffy.difference.model import in_quiet_hours
        from datetime import datetime
        if in_quiet_hours(int(self.cfg.get("mind.quiet_start", 22)),
                          int(self.cfg.get("mind.quiet_end", 9)),
                          datetime.now().hour):
            return True
        from diffy.platform_win.monitors import (
            _session_locked, _exclusive_fullscreen)
        if _session_locked():
            return True
        if _exclusive_fullscreen() and not self.games.covers_game():
            return True
    except Exception:
        return True
    return False


def _legacy_whisper_held(self) -> bool:
    """The quiet-hours + locked fragment from _on_utterance — both under
    one try, and the except lets the whisper float (fails OPEN)."""
    try:
        from diffy.difference.model import in_quiet_hours
        if in_quiet_hours(int(self.cfg.get("mind.quiet_start", 22)),
                          int(self.cfg.get("mind.quiet_end", 9)),
                          int(time.localtime().tm_hour)):
            return True
        from diffy.platform_win.monitors import _session_locked
        if _session_locked():
            return True
    except Exception:
        pass
    return False


def _legacy_curiosity_policy(self):
    cfg_c = self.cfg.get("curiosity", {}) or {}
    enabled = bool(cfg_c.get("enabled", True))
    screen = cfg_c.get("screen") or {}
    watch = bool(screen.get("watch"))
    numbers = bool(screen.get("numbers"))
    in_games = bool(screen.get("in_games"))
    excl_apps = {str(a) for a in
                 (cfg_c.get("exclusions") or {}).get("apps") or ()}
    try:
        from diffy.platform_win.monitors import (
            _exclusive_fullscreen, _session_locked)
        locked = _session_locked()
        fs = _exclusive_fullscreen()
    except Exception:
        locked, fs = True, True
    covered = self.paused or self.hidden or locked or fs
    game = self._game_live()
    fg_app = None
    if enabled and not covered:
        try:
            from diffy.difference.windows import read_foreground_app
            fg_app = read_foreground_app()
        except Exception:
            fg_app = None
    fg_excluded = fg_app is not None and fg_app in excl_apps
    can = bool(enabled and watch and not covered
               and not fg_excluded and (in_games or not game))
    return can, numbers, covered, locked, game, fg_app


def _legacy_proactive(self) -> bool:
    try:
        from diffy.platform_win.mind_attention import proactive_blocked
        return bool(proactive_blocked())
    except Exception:
        return True


# ========================================================== the matrix
SCENARIOS = [
    # --- baseline + each single hold ---
    ("clear", {}),
    ("paused", {"paused": True}),
    ("hidden", {"hidden": True}),
    ("quiet", {"quiet": True}),
    ("quiet_hours", {"qh": True}),
    ("locked", {"locked": True}),
    ("focus", {"focus": True}),
    ("space", {"space": True}),
    ("exchange", {"exchange": True}),
    ("game", {"game": True}),
    ("proactive", {"pro": True}),
    ("chat", {"chat": True}),
    ("fullscreen", {"fs": True}),
    # --- probe failures (each channel's own default) ---
    ("qh_err", {"qh": ERR}),
    ("locked_err", {"locked": ERR}),
    ("fs_err", {"fs": ERR}),
    ("pro_err", {"pro": ERR}),
    ("qh_err+locked", {"qh": ERR, "locked": True}),
    ("qh_err+fs", {"qh": ERR, "fs": True}),
    ("locked_err+qh", {"locked": ERR, "qh": True}),
    ("all_err", {"qh": ERR, "locked": ERR, "fs": ERR, "pro": ERR}),
    ("fs_err+game", {"fs": ERR, "game": True}),
    # --- desk_hold precedence (winner listed first) ---
    ("paused>all", {"paused": True, "hidden": True, "quiet": True,
                    "qh": True, "locked": True, "focus": True,
                    "space": True, "exchange": True, "game": True,
                    "fs": True, "pro": True, "chat": True}),
    ("hidden>rest", {"hidden": True, "quiet": True, "qh": True,
                     "locked": True, "focus": True, "space": True,
                     "exchange": True, "game": True}),
    ("quiet>rest", {"quiet": True, "qh": True, "locked": True,
                    "focus": True, "space": True, "exchange": True,
                    "game": True}),
    ("qh>rest", {"qh": True, "locked": True, "focus": True,
                 "space": True, "exchange": True, "game": True}),
    ("locked>rest", {"locked": True, "focus": True, "space": True,
                     "exchange": True, "game": True}),
    ("focus>social", {"focus": True, "space": True,
                      "exchange": True, "game": True}),
    ("space>exch>game", {"space": True, "exchange": True,
                         "game": True}),
    ("exchange>game", {"exchange": True, "game": True}),
    ("game_only", {"game": True}),
    # --- gamecast's own rules ---
    ("gcast:fs+cover", {"fs": True, "game": True}),
    ("gcast:nogames+fs", {"fs": True, "no_games": True}),
    ("gcast:nogames+nofs", {"no_games": True}),
    ("gcast:chat+game", {"chat": True, "game": True}),
    ("gcast:chat+qh_err", {"chat": True, "qh": ERR}),
    # --- absent subsystems ---
    ("no_sim", {"no_sim": True}),
    ("no_sim+locked", {"no_sim": True, "locked": True}),
    ("no_games", {"no_games": True}),
    # --- social combos ---
    ("social_all", {"space": True, "exchange": True, "game": True}),
    ("focus+qh_err", {"focus": True, "qh": ERR}),
    ("focus+locked_err", {"focus": True, "locked": ERR}),
    ("game+pro", {"game": True, "pro": True}),
    # --- curiosity policy fields ---
    ("cur:watch_on", {"numbers": True}),
    ("cur:no_watch", {"no_watch": True}),
    ("cur:disabled", {"cur_off": True}),
    ("cur:excluded", {"fg": "evil.exe", "excl": ("evil.exe",)}),
    ("cur:fg_own", {"fg": None}),
    ("cur:in_games+game", {"in_games": True, "game": True}),
    ("cur:game_no_optin", {"game": True}),
    ("cur:covered+fg", {"paused": True, "fg": "evil.exe",
                       "excl": ("evil.exe",)}),
    ("cur:locked_ok_fs_err", {"locked": False, "fs": ERR}),
]


def _hold_tuple(app, room=None):
    """Every channel's answer, one scenario — app methods (which now
    delegate to the room) plus the room-only gates."""
    r = room if room is not None else app._room
    return (
        app._expression_hold(),
        app._social_hold(),
        app._voice_blocked(ambient=False),
        app._voice_blocked(ambient=True),
        app._voice_blocked(ambient=True, game=False),
        app._ears_held(),
        app._gamecast_blocked(),
        r.whisper_held(),
        app._curiosity_policy(),
        r.proactive(),
    )


def _legacy_tuple(app):
    return (
        _legacy_expression_hold(app),
        _legacy_social_hold(app),
        _legacy_voice_blocked(app, ambient=False),
        _legacy_voice_blocked(app, ambient=True),
        _legacy_voice_blocked(app, ambient=True, game=False),
        _legacy_ears_held(app),
        _legacy_gamecast_blocked(app),
        _legacy_whisper_held(app),
        _legacy_curiosity_policy(app),
        _legacy_proactive(app),
    )


class TestRoomParity(unittest.TestCase):
    def test_matrix(self):
        for name, flags in SCENARIOS:
            with self.subTest(scenario=name):
                app = _app(flags)
                app._room = ExpressionRoom(app, _probes(flags))
                patches = _module_patches(flags)
                for p in patches:
                    p.start()
                try:
                    self.assertEqual(_hold_tuple(app),
                                     _legacy_tuple(app))
                finally:
                    for p in patches:
                        p.stop()

    # ---- literal spot checks: the semantics worth naming -----------
    def _room(self, flags):
        """App + room with the same module patches applied — the
        literal checks below must not read real wall-clock state."""
        app = _app(flags)
        app._room = ExpressionRoom(app, _probes(flags))
        for p in _module_patches(flags):
            p.start()
            self.addCleanup(p.stop)
        return app, app._room

    def test_desk_hold_reasons(self):
        for flags, want in (
                ({}, ""), ({"paused": True}, "paused"),
                ({"hidden": True}, "hidden"), ({"quiet": True}, "quiet"),
                ({"qh": True}, "quiet_hours"), ({"locked": True}, "locked"),
                ({"focus": True}, "focus"), ({"space": True}, "space"),
                ({"exchange": True}, "exchange"), ({"game": True}, "game")):
            with self.subTest(reason=want or "open"):
                _, r = self._room(flags)
                patches = _module_patches(flags)
                for p in patches:
                    p.start()
                try:
                    self.assertEqual(r.desk_hold(), want)
                finally:
                    for p in patches:
                        p.stop()

    def test_lock_probe_failure_divergence(self):
        """A lock-probe error silences voice/ears/gamecast/capture —
        but the mark-whisper still floats. That asymmetry is today's
        real behavior, kept on purpose."""
        app, r = self._room({"locked": ERR})
        self.assertTrue(r.voice_blocked(ambient=False))
        self.assertTrue(r.ears_held())
        self.assertTrue(r.gamecast_blocked())
        self.assertFalse(r.whisper_held())      # fails OPEN
        self.assertEqual(r.capture_pair(), (True, True))
        self.assertEqual(r.desk_hold(), "locked")

    def test_quiet_hours_failure_divergence(self):
        """Quiet-hours resolution failing opens desk/voice/ears but
        blocks the gamecast (its umbrella except covers all three
        probes at once)."""
        _, r = self._room({"qh": ERR})
        self.assertEqual(r.desk_hold(), "")
        self.assertFalse(r.voice_blocked(ambient=True))
        self.assertFalse(r.ears_held())
        self.assertTrue(r.gamecast_blocked())
        self.assertFalse(r.whisper_held())      # lock never reached

    def test_capture_pair_atomic_failure(self):
        """locked ok + fullscreen probe dead -> BOTH report True, the
        same overwrite the single umbrella except produced."""
        _, r = self._room({"locked": False, "fs": ERR})
        self.assertEqual(r.capture_pair(), (True, True))
        _, r2 = self._room({"locked": True, "fs": False})
        self.assertEqual(r2.capture_pair(), (True, True))

    def test_gamecast_murmur_and_fullscreen(self):
        """The murmur skips only the 'game' hold; the game covering its
        monitor is allowed, any other exclusive fullscreen blocks."""
        _, r = self._room({"game": True})
        self.assertTrue(r.voice_blocked(ambient=True))
        self.assertFalse(r.voice_blocked(ambient=True, game=False))
        _, r = self._room({"game": True, "fs": True})
        self.assertFalse(r.gamecast_blocked())   # it IS the game
        _, r = self._room({"fs": True})
        self.assertTrue(r.gamecast_blocked())    # unrelated fullscreen
        _, r = self._room({"fs": True, "no_games": True})
        self.assertTrue(r.gamecast_blocked())    # covers_game() raised

    def test_answers_skip_social_holds(self):
        """Answers the hand asked for wait only for hard desk holds —
        focus, space, exchange, game, busy desktop all leave them."""
        for flags in ({"focus": True}, {"space": True},
                      {"exchange": True}, {"game": True},
                      {"pro": True}):
            _, r = self._room(flags)
            self.assertFalse(r.voice_blocked(ambient=False), flags)
            self.assertTrue(r.voice_blocked(ambient=True), flags)

    def test_probe_memoization(self):
        """Each probe resolves at most once per room — one frame shares
        one answer no matter how many channels ask."""
        calls = {"locked": 0, "fullscreen": 0, "proactive": 0}

        def counter(name):
            def f():
                calls[name] += 1
                return False
            return f
        probes = {k: counter(k) for k in calls}
        for p in _module_patches({}):
            p.start()
            self.addCleanup(p.stop)

        app = _app({})
        room = ExpressionRoom(app, probes)
        room.desk_hold(); room.voice_blocked(ambient=True)
        room.ears_held(); room.gamecast_blocked()
        room.capture_pair(); room.proactive()
        self.assertEqual(calls, {"locked": 1, "fullscreen": 1,
                                 "proactive": 1})

        # A held desk short-circuits the same way today did — only the
        # capture pair probed unconditionally (as the old try did).
        calls.clear()
        calls.update(locked=0, fullscreen=0, proactive=0)
        app2 = _app({"paused": True})
        room2 = ExpressionRoom(app2, probes)
        room2.desk_hold(); room2.voice_blocked(ambient=True)
        room2.ears_held(); room2.gamecast_blocked()
        room2.capture_pair(); room2.proactive()
        self.assertEqual(calls, {"locked": 1, "fullscreen": 1,
                                 "proactive": 1})


if __name__ == "__main__":
    unittest.main()
