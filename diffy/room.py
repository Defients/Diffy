"""The Expression Room — one shared answer to "can it express now?"

Every channel used to recompute its own mix of desk holds (paused,
hidden, quiet mode, quiet hours, locked session) and social holds
(a 'give me space' boundary, a live game, an open exchange). The Room
runs each channel's decision with exactly the logic it had inline —
including each channel's own failure defaults, which deliberately
differ: a lock-probe error silences the voice and ears (fail closed)
but leaves a mark-whisper free to float (fail open).

The three Win32 probes (session locked, exclusive fullscreen,
proactive-blocked) are resolved lazily and memoized for the Room's
lifetime, so one frame asks for the lock state at most once no matter
how many channels ask. Probes are injectable — a plain value or a
callable — so tests drive the whole matrix without a desktop.

Live inputs stay live: paused/hidden/quiet/space/game/exchange/chat
are read off the app at call time, exactly where the inline checks
read them.
"""

from __future__ import annotations

import time

_UNSET = object()


class ExpressionRoom:
    """One evaluation context for every desk/social hold."""

    __slots__ = ("_app", "_probes", "_memo")

    def __init__(self, app, probes=None):
        self._app = app
        self._probes = probes or {}
        self._memo = {}

    @classmethod
    def platform(cls, app):
        """Production room: the real Win32 queries, lazily bound.
        Names resolve through their modules at call time — the same
        late binding the inline `from ... import` gave every check,
        so tests patching the module attributes reach the room too."""
        from .platform_win import monitors, mind_attention
        return cls(app, {
            "locked": lambda: monitors._session_locked(),
            "fullscreen": lambda: monitors._exclusive_fullscreen(),
            "proactive": lambda: mind_attention.proactive_blocked(),
        })

    # -------------------------------------------------------- probes
    def _probe(self, name):
        """bool probe result, or None when the probe itself failed.
        The probes dict accepts a callable or a plain value."""
        v = self._memo.get(name, _UNSET)
        if v is _UNSET:
            try:
                p = self._probes[name]
                v = bool(p() if callable(p) else p)
            except Exception:
                v = None
            self._memo[name] = v
        return v

    def _locked(self):
        """Session locked? None = probe failed; consumers pick a side."""
        return self._probe("locked")

    def _fullscreen(self):
        """Exclusive (borderless/D3D) fullscreen? None = probe failed."""
        return self._probe("fullscreen")

    def proactive(self) -> bool:
        """Busy desktop / presentation / focus assist — fails closed
        exactly as the proactive_blocked() helper did."""
        return self._probe("proactive") is not False

    def _quiet_hours(self):
        """Inside the quiet window: True/False, or None when the window
        itself could not be resolved — consumers keep their own
        failure default."""
        try:
            from .difference.model import in_quiet_hours
            return bool(in_quiet_hours(
                int(self._app.cfg.get("mind.quiet_start", 22)),
                int(self._app.cfg.get("mind.quiet_end", 9)),
                int(time.localtime().tm_hour)))
        except Exception:
            return None

    def _brain(self):
        return getattr(getattr(self._app, "sim", None), "brain", None)

    # ------------------------------------------------- the holds
    def desk_hold(self) -> str:
        """One reason the room is held, or '' when the desk is open.

        A label for the single strongest hold — used where a channel
        needs to know *why* it is silent (the gamecast's own murmur
        asks only to skip the 'game' reason). Social-turn sources are
        reported last so 'game' means the game is the *only* hold.
        """
        app = self._app
        if app.paused:
            return "paused"
        if app.hidden:
            return "hidden"
        if app.cfg.get("mind.quiet"):
            return "quiet"
        if self._quiet_hours():
            return "quiet_hours"
        if self._locked() is not False:
            return "locked"
        if app.cfg.get("nest.quick_mode") == "focus":
            return "focus"
        if app._keeping_space():
            return "space"
        brain = self._brain()
        if brain is not None and brain.exchange_open():
            return "exchange"
        if app._game_live():
            return "game"
        return ""

    def social_hold(self) -> bool:
        """A shared turn or asserted boundary is open — an asked-for
        'give me space', a live game, or an open exchange. These can be
        concurrent with any desk-level hold, so they are checked as
        independent booleans, not as one reason the room is held."""
        app = self._app
        # An invite may be visible in a private message while pairing.
        # Hold screen-aware initiative through setup and play.
        if getattr(app, "_visit_phase", "idle") != "idle":
            return True
        if app._keeping_space() or app._game_live():
            return True
        brain = self._brain()
        return bool(brain is not None and brain.exchange_open())

    def voice_blocked(self, ambient: bool, *, game: bool = True) -> bool:
        """Conservative silence — everything that can reasonably hold a
        call does. Ambient calls (the ones the creature started) also
        wait for a busy desktop; answers the hand just asked for don't
        hold for focus alone. `game=False` is the gamecast's own murmur
        asking not to silence itself."""
        app = self._app
        if app.paused or app.hidden or app.cfg.get("mind.quiet"):
            return True
        if self._quiet_hours():
            return True
        if self._locked() is not False:
            return True
        if not ambient:
            return False
        # Ambient calls answer to the one shared hold — a space
        # boundary, a live game, a traded line, focus mode, every desk
        # reason at once. `game=False` is the gamecast's own murmur
        # asking not to silence itself.
        hold = self.desk_hold()
        if hold and not (hold == "game" and not game):
            return True
        return self.proactive()

    def ears_held(self) -> bool:
        """The privacy holds that suspend capture entirely — the same
        hard holds that silence the voice (paused, hidden, quiet mode,
        quiet hours, locked session). Social deference holds — a live
        game, focus mode, a busy desktop — don't apply: hearing you
        yell at the game is half the point."""
        app = self._app
        if app.paused or app.hidden or app.cfg.get("mind.quiet"):
            return True
        if self._quiet_hours():
            return True
        if self._locked() is not False:
            return True
        return False

    def whisper_held(self) -> bool:
        """The mark-whisper's own pair — quiet hours + locked, checked
        under one umbrella that FAILS OPEN on any probe error. The old
        inline block caught everything and let the whisper float —
        a quiet-hours failure means the lock state is never even
        queried. Kept verbatim: the voice's caution is not the
        whisper's."""
        qh = self._quiet_hours()
        if qh is None:
            return False
        if qh:
            return True
        return self._locked() is True

    def gamecast_blocked(self) -> bool:
        """Everything that should hold a commentary line.

        A full-screen window only blocks when it is *not* the game
        being commentated — the game covering its monitor is the
        whole point. Every downstream check (quiet window, lock,
        fullscreen) fails closed under one umbrella."""
        app = self._app
        if app.paused or app.hidden:
            return True
        if app.chat is not None and app.chat.is_open:
            return True
        if app.cfg.get("mind.quiet"):
            return True
        if self._quiet_hours() is not False:
            return True
        if self._locked() is not False:
            return True
        fs = self._fullscreen()
        if fs is None:
            return True
        if fs:
            try:
                if not app.games.covers_game():
                    return True
            except Exception:
                return True
        return False

    # ------------------------------------------------- capture gates
    def capture_pair(self):
        """(locked, covered) — the curiosity policy's guarded pair.

        The two probes sat under one umbrella in the old code: a
        failure in EITHER marked BOTH failed-closed (a False lock was
        even overwritten to True when the fullscreen probe raised).
        Kept atomic so the reported 'locked' field stays honest to
        what callers saw."""
        lk, fs = self._locked(), self._fullscreen()
        if lk is None or fs is None:
            lk = fs = True
        covered = bool(self._app.paused or self._app.hidden or lk or fs)
        return bool(lk), covered
