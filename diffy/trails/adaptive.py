"""Adaptive tail — the creature dresses its wake to fit the moment.

Where the reactive layer modulates the *same* tail continuously
(intensity, length, glow), the adaptive layer answers a different
question: which tail should it be wearing at all? Each `step()` the
controller scores the live snapshot — brain state, maneuver, the felt
context (energy/arousal/engagement), regard, duet turn, shared
attention, the 'give me space' boundary, and raw speed — into a mood.
Every mood names a bundled preset to wear and a felt wave frequency:
slow ink for a hush, electric storm for a startle, playful swirl for
a flight. The frequency glides between targets with attack/release
smoothing, and it is injected through `ReactiveModulation.
adaptive_wave_hz` so per-layer `motion.wave_frequency` yields to the
felt rate wherever a path family reads it.

Boundaries:
  * Mood switches respect a dwell + score hysteresis so the tail never
    flickers; only a startle pre-empts immediately.
  * Wearing a preset never writes config, never touches favorites or
    recents, and never clears history — the same strokes simply draw
    under the new family, so the tail morphs instead of restarting.
  * A manual preset pick (Studio Apply, the Nest, the tray) silences
    the wardrobe for a grace window: the hand's choice wins first.
  * `home` is not a bundled tail — it resolves through the engine's
    normal `_resolve_active_preset`, so the creature's resting wear is
    whatever the user actually configured, custom_working included.
"""

from __future__ import annotations

import copy
import math
from typing import Any

import numpy as np


MOODS: dict[str, tuple[str, float, str]] = {
    "alarm": ("storm_arc", 7.5, "startled"),
    "space": ("ink_in_water", 1.1, "giving space"),
    "rest": ("moon_mist", 0.9, "resting"),
    "sharing": ("ghost_veil", 1.4, "showing a mark"),
    "duet": ("aurora_threads", 2.4, "trading lines"),
    "dart": ("plasma_jet", 5.2, "darting"),
    "play": ("candy_swirl", 4.0, "playing"),
    "curious": ("pixie_dust", 3.2, "curious"),
    "home": ("home", 2.5, "at ease"),
}

_DART_MANEUVERS = frozenset(("dive", "dart"))
_PLAY_MANEUVERS = frozenset(
    ("swoop", "arc", "figure8", "corkscrew", "orbit",
     "bounce", "spiral", "weave", "loop", "zigzag"))
_SHARED_PHASES = frozenset(("circling", "remembering", "pointing"))

HZ_MIN, HZ_MAX = 0.4, 11.5
DWELL_S = 1.6
STICKY_BONUS = 2.0
USER_GRACE_S = 45.0
ATTACK_S, RELEASE_S = 0.3, 1.1


def _f(v: Any, default: float = 0.0) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if math.isfinite(x) else default


class AdaptiveTail:
    """Situation scorer + wardrobe keeper for the trail engine."""

    def __init__(self) -> None:
        self.mood = "home"
        self.worn_id = None
        self.current_hz = 2.5
        self._mood_since = -1e9
        self._grace_until = -1e9
        self._scores = {m: 0.0 for m in MOODS}

    def _score(self, snap: dict[str, Any], mod) -> dict[str, float]:
        s = {m: 0.0 for m in MOODS}
        state = str(snap.get("state", "WANDER")).upper()
        maneuver = str(snap.get("maneuver") or "").lower().split(":")[0]
        intent = snap.get("intent") or {}
        phase = str(intent.get("phase") or "").lower()
        flight = state == "PERFORM" and phase == "flight"

        bctx = snap.get("behavior") or {}
        energy = _f(bctx.get("energy"), 1.0)
        arousal = _f(bctx.get("arousal"), 0.5)
        engaged = _f(bctx.get("engagement"), 0.5)

        reg = snap.get("regard") or {}
        rmode = str(reg.get("mode") or "")
        rinterest = max(0.0, min(1.0, _f(reg.get("interest"))))

        duet_phase = str((snap.get("duet") or {}).get("phase") or "idle")
        shared = str(
            (snap.get("shared_attention") or {}).get("phase") or "idle")
        space = bool((snap.get("space") or {}).get("active"))
        speed = _f(
            mod.norm_speed if mod is not None else snap.get("speed"), 0.0)

        s["alarm"] = 12.0 if state in ("STARTLE", "EVADE") else 0.0
        s["space"] = 6.0 if space else 0.0
        s["rest"] = ((5.0 if state == "REST" else 0.0)
                     + (3.0 if state == "RECOVER" else 0.0)
                     + (2.5 if energy < 0.3 else 0.0)
                     + (2.0 if rmode == "doze" else 0.0))
        s["sharing"] = 5.0 if shared in _SHARED_PHASES else 0.0
        s["duet"] = 4.0 if duet_phase not in ("", "idle") else 0.0
        s["dart"] = 5.0 if flight and maneuver in _DART_MANEUVERS else 0.0
        s["play"] = ((4.0 if flight and maneuver in _PLAY_MANEUVERS
                      else (2.0 if flight else 0.0))
                     + (1.5 if arousal > 0.65 else 0.0)
                     + (1.0 if engaged > 0.6 else 0.0))
        s["curious"] = ((3.5 if state == "CURIOUS" else 0.0)
                        + (1.5 if rmode in ("notice", "watch")
                           and rinterest > 0.55 else 0.0))
        s["home"] = 1.0

        if speed > 0.55:
            for m in ("play", "dart", "curious", "duet"):
                s[m] += 0.8 * speed
        else:
            s["rest"] += 0.5
        return s

    def _wear(self, engine, pid: str) -> None:
        """Swap the engine's worn preset — a morph, not a reload: config,
        favorites and recents stay untouched and history keeps drawing."""
        if pid == "home":
            preset = engine._resolve_active_preset()
        else:
            preset = engine.store.get(pid)
            if preset is None:
                return
            preset = copy.deepcopy(preset)
        engine.active_preset = preset
        engine._sync_particle_systems()
        self.worn_id = preset.get("id")

    def release(self, engine) -> None:
        """Take the wardrobe off — the configured preset is worn again."""
        self._wear(engine, "home")
        self.mood = "home"
        self.worn_id = None

    def note_user_pick(self, engine) -> None:
        """The hand picked a tail — hold the wardrobe for a grace
        window, and remember the pick as the new resting wear."""
        now = self._now(engine)
        self._grace_until = now + USER_GRACE_S
        self.mood = "home"
        self.worn_id = engine.active_preset.get("id")

    @staticmethod
    def _now(engine) -> float:
        import time
        if engine is not None:
            return time.perf_counter()
        return 0.0

    def update(self, dt: float, snap: dict[str, Any], mod,
               engine) -> float | None:
        """Score the moment, maybe switch tails, and return the felt
        wave frequency (Hz) — None leaves per-layer values in charge."""
        now = self._now(engine)
        scores = self._score(snap, mod)
        self._scores = scores

        eff = dict(scores)
        eff[self.mood] = eff.get(self.mood, 0.0) + STICKY_BONUS
        winner = max(eff, key=lambda m: (eff[m], m == self.mood))

        if winner != self.mood and now >= self._grace_until:
            if winner == "alarm" or now - self._mood_since >= DWELL_S:
                pid = MOODS[winner][0]
                self._wear(engine, pid)
                self.mood = winner
                self._mood_since = now

        base = MOODS[self.mood][1]
        speed = _f(mod.norm_speed if mod is not None else 0.0)
        arousal = _f((snap.get("behavior") or {}).get("arousal"), 0.5)
        target = base * (0.75 + 0.5 * min(speed, 1.0)) \
            + (arousal - 0.5) * 1.2
        target = float(np.clip(target, HZ_MIN, HZ_MAX))

        tau = ATTACK_S if target >= self.current_hz else RELEASE_S
        alpha = 1.0 - math.exp(-max(0.0, dt) / max(0.015, tau))
        self.current_hz += (target - self.current_hz) * alpha
        return self.current_hz

    def status(self) -> str:
        """One Nest-readable line: what's worn and why."""
        label = MOODS.get(self.mood, ("", 0.0, self.mood))[2]
        return f"{label} · {self.current_hz:.1f} Hz"
