"""Motion intention — the intent-to-motion pipeline (V1.5, PRELUDE §6).

    Perceive -> Evaluate -> Intend -> Orient -> Anticipate -> Commit
             -> Execute -> Follow Through -> Recover -> Reevaluate

A `MotionIntent` is the single authoritative owner of an in-progress
deliberate action. It couples a steering `Maneuver` (the trajectory)
with an `AnticipationProfile` (how the body prepares, commits, and
settles) plus arbitration metadata (priority, interruptibility).

The pipeline lives inside Brain._steer: PERFORM no longer means
"play a path after a flat wind-up" — it means advance through named
phases that each have a physical expression:

    ORIENT      align body language with the launch direction; a gentle
                steer toward the first trajectory point, lean begins
    ANTICIPATE  compression + directional shaping: trailing side gathers,
                leading edge reaches — the readable "crouch"
    FLIGHT      the existing force-driven trajectory + directional
                elongation along actual travel velocity
    FOLLOW      brief momentum carry-through: decaying elastic wobble
                along the last travel direction
    (RECOVER is the brain's own state — intent hands control back)

Profiles are per-maneuver-kind so a dive crouches dramatically while a
peek *reaches* hesitantly and a reflex barely prepares at all. Every
dial is scaled by the motion expressiveness params, so "Minimal" style
keeps the mechanics without the theatre.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


@dataclass
class AnticipationProfile:
    """How one kind of action prepares, commits, and settles.

    orient_s / anticipate_s  phase durations (seconds, pre-scale)
    lean_gain                leading-edge reach strength 0..1
    gather_gain              trailing-side compression 0..1
    elongate                 in-flight stretch along travel dir 0..1
    launch_boost             fraction of max accel added at commit 0..1
    follow_s                 follow-through duration
    follow_amp               decaying wobble amplitude 0..1
    follow_freq              wobble frequency (Hz)
    recover_damp             extra damping added during RECOVER
    urgency                  0..1 — reflexes bypass most anticipation
    """
    orient_s: float = 0.10
    anticipate_s: float = 0.20
    lean_gain: float = 0.4
    gather_gain: float = 0.4
    elongate: float = 0.25
    launch_boost: float = 0.2
    follow_s: float = 0.35
    follow_amp: float = 0.4
    follow_freq: float = 6.0
    recover_damp: float = 0.0
    urgency: float = 0.4


# Per-kind anticipation vocabulary (PRELUDE §8). Durations are pre-scale;
# `anticipation_time` rescales them globally at runtime.
PROFILES: dict[str, AnticipationProfile] = {
    # SWOOP — "The Graceful Commitment": visible lean, modest gather,
    # elegant elongation and a soft settle.
    "swoop": AnticipationProfile(
        orient_s=0.14, anticipate_s=0.26, lean_gain=0.62, gather_gain=0.50,
        elongate=0.38, launch_boost=0.24, follow_s=0.50, follow_amp=0.50,
        follow_freq=5.0, recover_damp=1.0, urgency=0.45),
    # ARC — casual travel with style: a softened swoop profile.
    "arc": AnticipationProfile(
        orient_s=0.10, anticipate_s=0.18, lean_gain=0.45, gather_gain=0.35,
        elongate=0.25, launch_boost=0.15, follow_s=0.35, follow_amp=0.35,
        follow_freq=5.5, recover_damp=0.5, urgency=0.4),
    # DIVE — "The Dramatic Drop": the showpiece. Deep crouch, strong
    # alignment, hard launch, pronounced pull-out wobble.
    "dive": AnticipationProfile(
        orient_s=0.20, anticipate_s=0.30, lean_gain=0.72, gather_gain=0.78,
        elongate=0.58, launch_boost=0.42, follow_s=0.60, follow_amp=0.62,
        follow_freq=4.5, recover_damp=1.6, urgency=0.55),
    # DART — "The Sudden Decision": short sharp preparation.
    "dart": AnticipationProfile(
        orient_s=0.05, anticipate_s=0.12, lean_gain=0.38, gather_gain=0.42,
        elongate=0.20, launch_boost=0.34, follow_s=0.25, follow_amp=0.38,
        follow_freq=8.0, recover_damp=0.4, urgency=0.7),
    # ORBIT — "The Curious Examination": gentle align, curved entry.
    "orbit": AnticipationProfile(
        orient_s=0.14, anticipate_s=0.12, lean_gain=0.34, gather_gain=0.22,
        elongate=0.18, launch_boost=0.10, follow_s=0.40, follow_amp=0.30,
        follow_freq=5.0, recover_damp=0.6, urgency=0.35),
    # PEEK — "The Hesitant Investigator": reach, don't crouch. Long
    # orient + a reachy anticipation, minimal gather.
    "peek": AnticipationProfile(
        orient_s=0.22, anticipate_s=0.32, lean_gain=0.66, gather_gain=0.16,
        elongate=0.12, launch_boost=0.05, follow_s=0.45, follow_amp=0.34,
        follow_freq=4.0, recover_damp=0.8, urgency=0.3),
    # FIGURE-EIGHT — "The Show-Off": long windup, sustained show shape.
    "figure8": AnticipationProfile(
        orient_s=0.22, anticipate_s=0.28, lean_gain=0.56, gather_gain=0.48,
        elongate=0.34, launch_boost=0.18, follow_s=0.55, follow_amp=0.48,
        follow_freq=4.5, recover_damp=1.1, urgency=0.35),
    # CORKSCREW — "The Acrobat": tight coil before the roll.
    "corkscrew": AnticipationProfile(
        orient_s=0.12, anticipate_s=0.22, lean_gain=0.52, gather_gain=0.60,
        elongate=0.42, launch_boost=0.30, follow_s=0.50, follow_amp=0.55,
        follow_freq=6.5, recover_damp=1.2, urgency=0.5),
    # RECOIL — "The Reflex": near-zero preparation; urgency bypasses
    # theatre (PRELUDE §8.8 — reflexes stay fast).
    "recoil": AnticipationProfile(
        orient_s=0.0, anticipate_s=0.05, lean_gain=0.15, gather_gain=0.30,
        elongate=0.18, launch_boost=0.55, follow_s=0.30, follow_amp=0.50,
        follow_freq=7.0, recover_damp=0.8, urgency=1.0),
    # PERCH / REST — handled structurally by the brain (approach ->
    # contact -> settle), profile only informs the settle softness.
    "perch": AnticipationProfile(
        orient_s=0.30, anticipate_s=0.40, lean_gain=0.20, gather_gain=0.30,
        elongate=0.0, launch_boost=0.0, follow_s=0.6, follow_amp=0.30,
        follow_freq=3.0, recover_damp=1.4, urgency=0.15),
    "rest": AnticipationProfile(
        orient_s=0.0, anticipate_s=0.0, lean_gain=0.0, gather_gain=0.0,
        elongate=0.0, launch_boost=0.0, follow_s=0.5, follow_amp=0.25,
        follow_freq=3.0, recover_damp=1.6, urgency=0.1),
    # WAVE — "The Answered Greeting": brief, warm, barely any runway.
    # An answer should feel reflex-quick, not staged.
    "wave": AnticipationProfile(
        orient_s=0.06, anticipate_s=0.10, lean_gain=0.50, gather_gain=0.25,
        elongate=0.15, launch_boost=0.08, follow_s=0.35, follow_amp=0.35,
        follow_freq=5.5, recover_damp=0.5, urgency=0.55),
    # DUET — a considered answer to the hand, with no ballistic launch.
    "duet": AnticipationProfile(
        orient_s=0.16, anticipate_s=0.18, lean_gain=0.42, gather_gain=0.25,
        elongate=0.20, launch_boost=0.0, follow_s=0.38, follow_amp=0.28,
        follow_freq=4.5, recover_damp=1.0, urgency=0.30),
    # BOUNCE — "The Joyful Skip": a deep gather before the spring,
    # spring-loaded release, elastic follow-through.
    "bounce": AnticipationProfile(
        orient_s=0.10, anticipate_s=0.24, lean_gain=0.50, gather_gain=0.66,
        elongate=0.45, launch_boost=0.36, follow_s=0.45, follow_amp=0.60,
        follow_freq=7.5, recover_damp=1.0, urgency=0.5),
    # SPIRAL — "The Unfurling": a rotational orient, sustained bloom,
    # and a long soft settle as the coil comes home.
    "spiral": AnticipationProfile(
        orient_s=0.18, anticipate_s=0.24, lean_gain=0.46, gather_gain=0.40,
        elongate=0.40, launch_boost=0.16, follow_s=0.55, follow_amp=0.42,
        follow_freq=4.5, recover_damp=1.1, urgency=0.35),
    # WEAVE — "The Slalom": a quick lateral lean and a rhythmic follow.
    "weave": AnticipationProfile(
        orient_s=0.08, anticipate_s=0.18, lean_gain=0.55, gather_gain=0.38,
        elongate=0.36, launch_boost=0.22, follow_s=0.40, follow_amp=0.46,
        follow_freq=6.0, recover_damp=0.8, urgency=0.45),
}

# Sequence continuations: after a showy maneuver, these follow-ups read
# as one unfolding story rather than isolated tricks (PRELUDE §10.1).
SEQUENCE_NEXT: dict[str, tuple[str, ...]] = {
    "swoop": ("corkscrew", "dart"),
    "arc": ("swoop", "dart"),
    "dive": ("dart", "swoop"),
    "dart": ("peek", "swoop"),
    "orbit": ("figure8", "peek"),
    "figure8": ("corkscrew", "swoop"),
    "corkscrew": ("swoop", "dart"),
    "peek": ("orbit", "dart"),
    "bounce": ("weave", "dart"),
    "spiral": ("figure8", "orbit"),
    "weave": ("bounce", "swoop"),
}


@dataclass
class MotionIntent:
    """Authoritative owner of one in-progress deliberate action."""
    intent_id: int
    kind: str
    source: str                     # "spontaneous"|"poke"|"gesture_circle"|
                                    # "gesture_wave"|"gesture_beckon"|
                                    # "sequence"|"reflex"|"user_request"
    priority: int                   # higher interrupts lower
    maneuver: object                # steering.Maneuver
    profile: AnticipationProfile
    direction: np.ndarray           # unit launch tangent (world space)
    origin: np.ndarray = field(default_factory=lambda: np.zeros(2))
    selected_at: float = 0.0
    seed: int = 0
    urgency: float = 0.4
    interruptible: bool = True
    phase: str = "orient"           # orient|anticipate|flight|follow
    phase_t: float = 0.0
    follow_dir: np.ndarray = field(default_factory=lambda: np.zeros(2))
    aborted: bool = False
    anticipation: float = 0.0       # live 0..1 readable anticipation level

    def advance_phase(self, phase: str) -> None:
        self.phase = phase
        self.phase_t = 0.0


class IntentArbiter:
    """The single owner of the active MotionIntent.

    Priorities (PRELUDE §10.4): reflex > user-triggered > committed
    maneuver > behavioral sequence > ambient. `request` returns True when
    the new intent takes ownership; an active intent may be aborted only
    by strictly higher priority — and only while it is interruptible.
    """

    REFLEX = 5
    USER = 4
    MANEUVER = 3
    SEQUENCE = 2
    AMBIENT = 1

    def __init__(self):
        self.active: MotionIntent | None = None
        self._next_id = 1

    def issue(self, kind: str, source: str, priority: int, maneuver,
              profile: AnticipationProfile, direction, now: float,
              seed: int = 0, urgency: float | None = None) -> MotionIntent:
        it = MotionIntent(
            intent_id=self._next_id, kind=kind, source=source,
            priority=priority, maneuver=maneuver, profile=profile,
            direction=np.asarray(direction, dtype=np.float64),
            origin=np.asarray(maneuver.target(0.0), dtype=np.float64),
            selected_at=now, seed=seed,
            urgency=profile.urgency if urgency is None else urgency)
        self._next_id += 1
        self.active = it
        return it

    def request(self, kind: str, source: str, priority: int, maneuver,
                profile: AnticipationProfile, direction, now: float,
                seed: int = 0, urgency: float | None = None
                ) -> MotionIntent | None:
        """Arbitrate a new intent against the active one."""
        cur = self.active
        if cur is not None and not cur.aborted:
            # A committed flight phase is hard to interrupt below reflex
            # level — momentum has its own priority.
            hard = cur.phase == "flight" and priority < self.REFLEX
            if priority <= cur.priority or (not cur.interruptible) or hard:
                return None
        return self.issue(kind, source, priority, maneuver, profile,
                          direction, now, seed=seed, urgency=urgency)

    def abort(self, reason: str = "") -> MotionIntent | None:
        cur = self.active
        if cur is not None:
            cur.aborted = True
        return cur

    def clear(self) -> None:
        self.active = None


def launch_direction(maneuver, pos, sample_tau: float = 0.06) -> np.ndarray:
    """Unit vector of the trajectory's initial tangent — where the
    creature should visibly *intend* to go before it moves."""
    t0 = np.asarray(maneuver.target(0.0), dtype=np.float64)
    t1 = np.asarray(maneuver.target(min(0.25, max(sample_tau, 0.02))),
                    dtype=np.float64)
    d = t1 - t0
    n = float(np.linalg.norm(d))
    if n < 1e-3:
        d = t0 - np.asarray(pos, dtype=np.float64)
        n = float(np.linalg.norm(d))
    if n < 1e-3:
        return np.array([0.0, -1.0])
    return d / n
