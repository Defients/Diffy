"""Behavioral context — the continuous inner state that makes behavior
feel motivated rather than scripted (V1.3 Behavioral Intelligence V2).

The discrete state machine in brain.py answers *what* Diffy is doing;
this module tracks *how it feels* — five bounded dimensions that evolve
continuously and modulate the utility transitions:

  energy       — spent by exertion/maneuvers, recovered by rest; gates
                 spontaneous performance and wander range
  comfort      — felt safety around the cursor; sudden approaches and
                 close fast moves lower it, calm presence raises it.
                 Comfortable Diffy startles less and inspects longer.
  arousal      — excitement from stimulus; rises on approach/motion,
                 decays toward a personality baseline
  engagement   — investment in the current interaction; extends curious
                 attention span
  habituation  — per-stimulus familiarity memory: the same trick
                 repeated loses its pull (approach/circle/chase/sudden/
                 poke/maneuver/env_change all habituate independently)

All state is bounded: habituation kinds are a fixed set, the event log is
a ring buffer, and every dimension is clamped to [0, 1]. Deterministic —
no rng here; the brain owns randomness.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any


# The only stimuli the creature can habituate to — fixed set so the
# habituation table can never grow unboundedly.
# env_change is its own stimulus. Folding it into "approach" made
# windows spend the creature's curiosity about the cursor, and made
# environmental peeks permanently novel. wave/beckon habituate like
# any other greeting: repeated hellos keep working, just quieter.
# The Reaching Out stimuli habituate the same way: a hello every time
# you step away still works, just softer; invitations and thrown games
# stay welcome without becoming a loop. echo is the answered line's
# stimulus — repeated exchanges keep delighting, just quieter. motif is
# the recalled line's: a memory offered too often stops feeling shared.
# offer is the creature's own question: a line asked too often stops
# feeling like a question. sound is the ears' whole vocabulary — a
# whistle called again and again loses its pull like a waved hello.
STIMULI = ("approach", "sudden", "chase", "circle", "poke", "maneuver",
           "env_change", "wave", "beckon", "return", "throw", "invite",
           "echo", "motif", "offer", "sound", "curiosity")


@dataclass
class BehavioralContext:
    """Continuous behavioral state, updated once per sim step."""

    energy: float = 0.85        # [0,1] reservoir for maneuvers & roaming
    comfort: float = 0.55       # [0,1] felt safety near the cursor
    arousal: float = 0.3        # [0,1] excitement/stimulus level
    engagement: float = 0.0     # [0,1] investment in current interaction

    # habituation: stimulus -> accumulated exposure (decays over minutes)
    habit_exp: dict[str, float] = field(default_factory=dict)
    # bounded diagnostic memory (newest last)
    events: deque = field(default_factory=lambda: deque(maxlen=64))

    enabled: bool = True        # False -> all modulations neutral (V1.2 path)

    # PROJECT HOME: the bond lifts the felt-safety baseline a touch —
    # a creature among familiar places settles a little easier. Fed
    # by the brain from HomeMap.bond_score (≤0.08); 0 = no effect.
    home_warmth: float = 0.0

    HABIT_TAU = 260.0           # s — exposure decay time constant
    HABIT_FLOOR = 0.30          # response can never drop below this
    MAX_EVENT_LOG = 64

    # ------------------------------------------------------------ events
    def note_event(self, kind: str, intensity: float, t: float) -> None:
        """Record a stimulus occurrence — accumulates habituation exposure
        and appends to the bounded event log."""
        if not self.enabled:
            return
        if kind not in STIMULI:
            kind = "approach"
        inten = max(0.0, min(2.0, float(intensity)))
        self.habit_exp[kind] = self.habit_exp.get(kind, 0.0) + inten
        self.events.append((t, kind, round(inten, 3)))

    def spend_energy(self, cost: float) -> None:
        if self.enabled:
            self.energy = max(0.0, self.energy - float(cost))

    # --------------------------------------------------------- queries
    def habit(self, kind: str) -> float:
        """Response multiplier for a stimulus: 1.0 = novel, approaches
        HABIT_FLOOR as exposure accumulates. exp(-x) habituation curve."""
        if not self.enabled:
            return 1.0
        x = self.habit_exp.get(kind, 0.0)
        return self.HABIT_FLOOR + (1.0 - self.HABIT_FLOOR) * math.exp(-0.7 * x)

    def comfort_factor(self) -> float:
        """0.5..1.0 — curiosity pull scales with felt safety."""
        if not self.enabled:
            return 1.0
        return 0.5 + 0.5 * self.comfort

    def fear_factor(self) -> float:
        """0.7..1.3 — startle/evade sensitivity scales inversely with
        comfort: a relaxed creature is harder to spook."""
        if not self.enabled:
            return 1.0
        return 1.3 - 0.6 * self.comfort

    def can_perform(self) -> bool:
        if not self.enabled:
            return True
        return self.energy >= 0.20

    def attention_scale(self) -> float:
        """0.7..1.3 — engagement extends curious attention span."""
        if not self.enabled:
            return 1.0
        return 0.7 + 0.6 * self.engagement

    def roam_scale(self) -> float:
        """0.6..1.4 — tired Diffy picks nearer waypoints."""
        if not self.enabled:
            return 1.0
        return 0.6 + 0.8 * self.energy

    def as_dict(self) -> dict[str, Any]:
        """Snapshot for trails reactivity / diagnostics."""
        if not self.enabled:
            return {}
        return {
            "energy": round(self.energy, 3),
            "comfort": round(self.comfort, 3),
            "arousal": round(self.arousal, 3),
            "engagement": round(self.engagement, 3),
            "home_warmth": round(float(self.home_warmth), 3),
            "habit_approach": round(self.habit("approach"), 3),
            "habit_poke": round(self.habit("poke"), 3),
            "habit_circle": round(self.habit("circle"), 3),
            "habit_maneuver": round(self.habit("maneuver"), 3),
            "habit_env_change": round(self.habit("env_change"), 3),
            "habit_wave": round(self.habit("wave"), 3),
            "habit_beckon": round(self.habit("beckon"), 3),
            "habit_return": round(self.habit("return"), 3),
            "habit_throw": round(self.habit("throw"), 3),
            "habit_invite": round(self.habit("invite"), 3),
            "habit_echo": round(self.habit("echo"), 3),
            "habit_motif": round(self.habit("motif"), 3),
            "habit_offer": round(self.habit("offer"), 3),
        }

    # ---------------------------------------------------------- update
    def update(self, dt: float, p, perc, body, state_name: str) -> None:
        """Evolve all dimensions one sim step. Personality params `p`
        modulate rates (shy warms slowly, curious habituates slowly)."""
        if not self.enabled:
            return
        dt = min(dt, 0.1)               # fixed-step in practice; clamp anyway
        speed = float(body.speed)

        # ---- habituation exposure decay (per-minute timescale) --------
        tau = self.HABIT_TAU * (0.6 + 0.8 * p.curiosity)
        decay = math.exp(-dt / tau)
        for k in list(self.habit_exp):
            v = self.habit_exp[k] * decay
            if v < 1e-3:
                del self.habit_exp[k]
            else:
                self.habit_exp[k] = v

        # ---- arousal ---------------------------------------------------
        baseline = 0.15 + 0.35 * p.activity
        self.arousal += (baseline - self.arousal) * min(1.0, dt * 0.45)
        # live stimulus pull: a moving nearby cursor is exciting
        if perc.cursor_pos is not None and perc.dist_cursor < p.interest_radius:
            prox = 1.0 - perc.dist_cursor / p.interest_radius
            stim = prox * min(1.0, perc.cursor_speed / 900.0)
            self.arousal = min(1.0, self.arousal + stim * dt * 0.9)

        # ---- energy ----------------------------------------------------
        exert = (speed / 1100.0) ** 2            # normalized kinetic load
        if state_name == "REST":
            gain = 0.075
        elif speed < 220.0:
            gain = 0.030
        else:
            gain = -0.02 - 0.10 * exert
        if state_name == "PERFORM":
            gain -= 0.06
        self.energy = float(_clip(self.energy + gain * dt * (0.7 + 0.6 * p.activity)))

        # ---- comfort ---------------------------------------------------
        # personality-anchored baseline: shy creatures cap lower; a
        # bonded creature's floor rises a little (PROJECT HOME warmth)
        base_comfort = 0.62 - 0.35 * p.shyness + \
            float(_clip(self.home_warmth, 0.0, 0.08))
        if perc.cursor_pos is None:
            target = base_comfort
        elif perc.dist_cursor > p.interest_radius:
            target = base_comfort
        elif perc.cursor_speed < 120 and \
                perc.dist_cursor > p.scare_radius * 1.1:
            target = base_comfort + 0.28      # calm nearby cursor soothes
        elif perc.cursor_speed > 700 or \
                perc.dist_cursor < p.scare_radius * 0.7:
            target = base_comfort - 0.30      # fast/close pressure
        else:
            target = base_comfort
        rate = 0.16 if target > self.comfort else 0.55   # fear is fast, trust slow
        rate *= 1.0 - 0.45 * p.shyness                  # shy warms slower
        self.comfort = float(_clip(
            self.comfort + (target - self.comfort) * min(1.0, dt * rate)))

        # ---- engagement ------------------------------------------------
        if state_name == "CURIOUS":
            self.engagement = min(1.0, self.engagement + dt * (0.20 + 0.25 * p.curiosity))
        elif state_name == "PERFORM":
            self.engagement = min(1.0, self.engagement + dt * 0.35)
        elif state_name == "REST":
            self.engagement = max(0.0, self.engagement - dt * 0.30)
        elif perc.cursor_pos is None or perc.dist_cursor > p.interest_radius:
            self.engagement = max(0.0, self.engagement - dt * 0.08)


def _clip(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else (hi if v > hi else v)
