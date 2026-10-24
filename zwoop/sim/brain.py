"""Zwoop's behavioral brain.

A lightweight utility-driven state machine. One owner of intent; it outputs
steering accelerations consumed by SoftBody. Deterministic given the rng.

States
    WANDER   — self-directed roaming between waypoints (default)
    CURIOUS  — investigate the cursor: follow at a standoff, lead it, orbit it
    EVADE    — active retreat from a close/fast cursor
    STARTLE  — instant recoil from a sudden nearby cursor move
    PERFORM  — execute a maneuver (swoop/dive/orbit/dart/peek/figure8/...)
    RECOVER  — settle after vigorous motion
    REST     — low-energy hover when the user is long gone

Personality scales every threshold; anti-repetition history keeps the show
varied. Transitions are evaluated on a decision cadence with dwell times,
cooldowns and hysteresis — not every frame.

Regard (sim/regard.py) is not another state. It is where the creature is
looking — updated every step, visible as a shift of the inner light, and
only a brief weight-shift when something new is worth a glance.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field, replace
from enum import Enum, auto

import numpy as np

from . import steering as st
from .context import BehavioralContext
from .events import EventBus, StimEvent, PRI_TOUCH, PRI_GESTURE, \
    PRI_DECISION, PRI_AMBIENT
from .intent import AnticipationProfile, IntentArbiter, MotionIntent, \
    PROFILES, SEQUENCE_NEXT, launch_direction
from .regard import Regard
from .region import Region


class State(Enum):
    WANDER = auto()
    CURIOUS = auto()
    EVADE = auto()
    STARTLE = auto()
    PERFORM = auto()
    RECOVER = auto()
    REST = auto()


@dataclass
class Params:
    activity: float = 0.6
    curiosity: float = 0.6
    shyness: float = 0.3
    expressiveness: float = 0.7
    preferred_distance: float = 160.0
    interest_radius: float = 460.0
    scare_radius: float = 170.0
    rest_after_idle: float = 240.0
    maneuver_cooldown: float = 6.0
    size_scale: float = 1.0
    # V1.3: continuous behavioral context (energy/comfort/arousal/
    # engagement/habituation). False -> pure V1.2 decision math.
    # NOTE: modulates behavior only — it never gates tactile/gesture
    # responses (that's `interact`, V1.4.1 semantics).
    adaptive: bool = True
    # V1.3: desktop spatial awareness — when a fresh SpatialModel is
    # attached, roam around app windows, peek from edges, perch to rest.
    spatial_avoid: bool = True
    # V1.4.1: Interaction Playground master switch — tactile pokes,
    # gesture responses and near-touch priming. Autonomous motion and
    # physical skin response (cursor dimple) are unaffected.
    interact: bool = True
    interaction_level: str = "playful"   # passive|gentle|playful|interactive
    # V1.5 Motion Anticipation (PRELUDE §9.1) — how loudly the body
    # announces intent before acting. `anticipation` scales the lean/
    # gather shaping; `anticipation_time` stretches the prepare phases;
    # `follow_through`/`elasticity` shape the after-action wobble and
    # in-flight elongation; `recovery_softness` adds settle damping.
    anticipation: float = 0.7
    anticipation_time: float = 1.0
    follow_through: float = 0.7
    elasticity: float = 0.7
    recovery_softness: float = 0.5
    motion_style: str = "expressive"     # minimal|natural|expressive|
                                         # theatrical|custom
    motion_per_maneuver: dict = None     # kind -> profile-field overrides
                                         # theatrical (label; knobs are
                                         # the live values)


@dataclass
class Percept:
    """Snapshot of the world for one sim step."""
    cursor_pos: np.ndarray | None = None
    cursor_vel: np.ndarray | None = None
    cursor_speed: float = 0.0
    dist_cursor: float = 1e9
    cursor_sudden: bool = False       # jerk event this step
    user_idle_s: float = 0.0
    user_clicked: bool = False        # compat flag — bus is authoritative
    # V1.4.1 silhouette contact (ContactSensor): "none"|"prox"|"near"|
    # "touch" + cursor pos of the closest skin point. Manual percepts
    # leave these unset — somatic code falls back to center distance.
    contact: str = "none"
    contact_pos: np.ndarray | None = None
    lmb_down: bool = False              # left button held (drag detect)


@dataclass
class Output:
    drive: np.ndarray = field(default_factory=lambda: np.zeros(2))
    brace: float = 0.0
    extra_damping: float = 0.0
    state: State = State.WANDER
    maneuver: str | None = None
    somatic: object = None           # body.SomaticState (V1.4)


# Interaction Playground intensity (Stage E): how much *play* a tactile
# stimulus earns. Reflexes (recoils, skin dimples) are never gated —
# only the playful responses on top of them.
_ILEVEL = {
    "passive":     {"play": 0.0,  "gesture": 0.0,  "session": 0.6},
    "gentle":      {"play": 0.45, "gesture": 0.5,  "session": 0.8},
    "playful":     {"play": 1.0,  "gesture": 1.0,  "session": 1.0},
    "interactive": {"play": 1.4,  "gesture": 1.5,  "session": 1.4},
}


class Brain:
    DECISION_DT = 0.12          # s between transition evaluations
    MIN_DWELL = 0.5             # s minimum in a state (except reflexes)

    def __init__(self, region: Region, params: Params,
                 rng: np.random.Generator | None = None):
        self.region = region
        self.p = params
        self.rng = rng or np.random.default_rng()

        self.state = State.WANDER
        self.t_state = 0.0
        self.t_since_decision = 0.0
        self.t_since_maneuver = 999.0
        self.t_since_perform_end = 999.0
        self.attention_left = 0.0
        self.evade_until = 0.0
        self.startle_hold = 0.0
        self.energy_debt = 0.0           # grows with maneuvers -> REST pressure
        self.waypoint = None
        self.wp_deadline = 0.0
        self.orbit_side = 1.0
        self.maneuver: st.Maneuver | None = None
        self.maneuver_t = 0.0
        self.history = deque(maxlen=14)  # recent maneuver names
        # Bounded transition log — diagnostics stay useful without letting an
        # hours-long session grow memory without limit.
        self.log: deque[tuple[float, str]] = deque(maxlen=400)
        self.t = 0.0
        self._sudden_t = -999.0          # last jerk event time (latched)
        self._sudden_handled = True      # one startle roll per jerk event
        # V1.4.1 deterministic event delivery: producers post stamped
        # one-shot stimuli; latches below hold decision-class events
        # until the next planning tick (or TTL), so nothing is lost to
        # tick misalignment.
        self.events = EventBus()
        self._poke_ev = None             # latched tactile poke
        self._near_ev = None             # latched near-touch priming
        self._gesture_ev = {}            # kind -> latest gesture event
        self._sweep_ev = None            # latched window-sweep push
        # V1.5 Motion Anticipation: the single authoritative owner of
        # deliberate action + a short bounded look-ahead queue for
        # coherent multi-step sequences.
        self.intent_arb = IntentArbiter()
        self._intent_seq = deque(maxlen=4)
        self._last_pos = None          # last known body center
        self._last_prof = None         # profile of the last intent (RECOVER damp)
        # V1.3 continuous behavioral context — modulates, never replaces,
        # the discrete utility machine.
        self.ctx = BehavioralContext(enabled=bool(getattr(params, "adaptive", True)))
        # Where the inner light is looking. Follows the adaptive layer:
        # off means the V1.2 creature, eyes included.
        self.regard = Regard(enabled=bool(self.ctx.enabled))
        self._was_near = False           # approach rising-edge detector
        self._cursor_angle = None        # circle detector (rad)
        self._circle_accum = 0.0         # signed angular sweep (rad)
        self._circle_ready = False       # sustained swirl -> invite a dance
        self._perch_y = None             # ledge surface under a REST perch
        self._visited = {}               # cell -> last visit time (bounded)
        # V1.5 Interaction Playground: gesture detection state + the
        # engagement session that repeated touch extends.
        self._pet_hold = 0.0             # sustained skin-contact time
        self._pet_fired = False          # one pet event per hold
        self._scoop_t = -9.0             # last scoop detection (dedup)
        self._dragging = False           # lmb held while touching
        self._session_until = -9.0       # interaction session expiry
        self._session_focus = None       # cursor pos to orbit play around
        self._env_anchor = None          # latched env-change peek point
        self._env_check_t = -1e9         # last obs_t we scanned for change
        # V1.3: desktop spatial model — assigned by Sim (or a test) after
        # construction. Disabled/empty model => pure V1.2 spatial-agnostic
        # behavior; M7 consults it for waypoint sampling and perch/peek.
        from .spatial import SpatialModel
        self.spatial = SpatialModel(enabled=False)

    # ================= transitions =====================================
    def _enter(self, s: State, **kw):
        if s != self.state:
            self.log.append((self.t, f"{self.state.name}->{s.name}"))
        self.state = s
        self.t_state = 0.0
        if s == State.CURIOUS:
            self.attention_left = self.rng.uniform(6, 14) * \
                self.ctx.attention_scale()
            self.orbit_side = self.rng.choice([-1.0, 1.0])
        if s == State.PERFORM:
            # One authoritative intention owns this action (V1.5).
            # Callers may pass a ready MotionIntent or a bare Maneuver —
            # the latter gets wrapped with its kind's profile so the
            # anticipation pipeline always applies.
            it = kw.get("intent")
            if it is None:
                m = kw.get("maneuver")
                if m is None:
                    return            # nothing to perform — stay put
                it = self._make_intent(
                    m, source=kw.get("source", "spontaneous"),
                    priority=IntentArbiter.MANEUVER)
            self.intent_arb.active = it
            self.maneuver = it.maneuver
            self.maneuver_t = 0.0
            self._last_prof = it.profile

    def _pick_maneuver(self, pos, perc: Percept):
        """Weighted choice with anti-repetition and context gating."""
        host = self.region.host(*pos)
        room_below = host.bottom - pos[1]
        room = min(pos[0] - host.left, host.right - pos[0])

        table = {
            "swoop":     1.0,
            "arc":       1.2,
            "dart":      1.1,
            "orbit":     0.8 if perc.cursor_pos is not None and
                         perc.dist_cursor < self.p.interest_radius else 0.45,
            "peek":      0.9 if perc.cursor_pos is not None and
                         perc.dist_cursor < self.p.interest_radius * 1.3 else 0.15,
            "dive":      0.9 if room_below > 420 else 0.0,
            "figure8":   0.5 if min(room_below, room) > 240 else 0.0,
            "corkscrew": 0.6 if room > 320 else 0.0,
        }
        # V1.4 active-workspace respect: flying a show inside the user's
        # focused window is rude — in-place maneuvers are suppressed and
        # displacing maneuvers steer out of it.
        sp = self._sp()
        focused_cover = sp is not None and self.p.spatial_avoid and \
            sp.focused is not None and \
            sp.focused.left <= pos[0] <= sp.focused.right and \
            sp.focused.top <= pos[1] <= sp.focused.bottom
        if focused_cover:
            for in_place in ("figure8", "dive"):
                table[in_place] *= 0.25

        # anti-repetition: the previous maneuver is banned outright,
        # earlier recents are exponentially suppressed
        for name in list(table):
            recent = sum(1 for h in self.history if h == name)
            table[name] *= 0.28 ** recent
            if self.history and self.history[-1] == name:
                table[name] = 0.0
        names = [k for k, w in table.items() if w > 0]
        if not names:
            return None
        weights = np.array([table[k] for k in names])
        weights /= weights.sum()
        name = self.rng.choice(names, p=weights)

        kw = {"scale": self.p.size_scale}
        if name == "orbit" and perc.cursor_pos is not None and \
                self.rng.random() < 0.7:
            center = perc.cursor_pos.astype(float)
        elif name == "peek" and perc.cursor_pos is not None:
            center = perc.cursor_pos.astype(float)
        else:
            center = pos
        if name == "orbit":
            m0 = st.REGISTRY["orbit"](pos, self.rng, self.region,
                                      scale=self.p.size_scale)
            m = st.Maneuver("orbit", m0.duration, 0.0, m0.cruise,
                            m0.max_accel, self._orbit_fn(center))
        elif name == "peek":
            m = st.REGISTRY["peek"](pos, self.rng, self.region,
                                    scale=self.p.size_scale,
                                    at=perc.cursor_pos)
        else:
            m = st.REGISTRY[name](pos, self.rng, self.region, **kw)
        if focused_cover and name in ("swoop", "arc", "dart", "corkscrew"):
            # bias the trajectory out of the focused window: every
            # sampled target point is pushed to free space.
            orig_fn = m._fn
            m._fn = lambda t, f=orig_fn, s=sp: np.array(
                s.nearest_free(*f(t), radius=45.0), dtype=float)
        return m

    def _orbit_fn(self, center):
        rng = self.rng
        r = rng.uniform(110, 170) * self.p.size_scale
        turns = rng.choice([1.0, 1.5])
        phase0 = rng.uniform(0, 2 * math.pi)
        sign = rng.choice([-1, 1])

        def fn(t):
            a = phase0 + sign * 2 * math.pi * turns * t
            rr = r * math.sin(math.pi * min(1.0, t * 1.15))
            return np.asarray(center) + rr * np.array([math.cos(a), math.sin(a)])
        return fn

    # ---- intent helpers --------------------------------------------------
    def _make_intent(self, m, source: str, priority: int) -> MotionIntent:
        """Wrap a maneuver in a MotionIntent: kind profile + launch
        direction derived from the trajectory's initial tangent."""
        prof = PROFILES.get(m.name, AnticipationProfile())
        ov = (getattr(self.p, "motion_per_maneuver", None) or {}).get(m.name)
        if isinstance(ov, dict) and ov:
            # per-kind user overrides (config motion.per_maneuver): only
            # real profile fields, values clamped into sane ranges
            valid = {k: v for k, v in ov.items()
                     if k in AnticipationProfile.__dataclass_fields__}
            if valid:
                prof = replace(prof, **{k: float(v) for k, v in
                                        valid.items()})
        d = launch_direction(m, self._last_pos
                             if self._last_pos is not None else m.target(0.0))
        return self.intent_arb.issue(
            m.name, source, priority, m, prof, d, self.t)

    def _motion_gains(self):
        """(strength, time_scale, follow, elasticity, recover_softness)."""
        p = self.p
        return (float(np.clip(getattr(p, "anticipation", 0.7), 0.0, 1.0)),
                float(np.clip(getattr(p, "anticipation_time", 1.0), 0.4, 2.0)),
                float(np.clip(getattr(p, "follow_through", 0.7), 0.0, 1.0)),
                float(np.clip(getattr(p, "elasticity", 0.7), 0.0, 1.0)),
                float(np.clip(getattr(p, "recovery_softness", 0.5), 0.0, 1.0)))

    def _abort_intent(self, reason: str = "") -> None:
        """Interrupt the active intent safely: mark it aborted and hand
        control to RECOVER — never teleport, never zero velocities."""
        it = self.intent_arb.abort(reason)
        if it is not None:
            self.log.append((self.t, f"intent:{it.kind}:abort:{reason}"))
        self._intent_seq.clear()
        self.maneuver = None
        self._enter(State.RECOVER)

    def _chain_sequence(self, pos, perc) -> bool:
        """Pull the next queued sequence step into a fresh PERFORM.

        Returns True when a follow-up was committed. Bounded look-ahead:
        `_intent_seq` holds at most a few continuation kinds picked when
        the parent maneuver was selected."""
        while self._intent_seq:
            name = self._intent_seq.popleft()
            mk = st.REGISTRY.get(name)
            if mk is None:
                continue
            try:
                if name == "orbit" and perc.cursor_pos is not None:
                    m0 = mk(pos, self.rng, self.region,
                            scale=self.p.size_scale)
                    m = st.Maneuver("orbit", m0.duration, 0.0, m0.cruise,
                                    m0.max_accel,
                                    self._orbit_fn(perc.cursor_pos
                                                   .astype(float)))
                elif name == "peek" and perc.cursor_pos is not None:
                    m = mk(pos, self.rng, self.region,
                           scale=self.p.size_scale, at=perc.cursor_pos)
                else:
                    m = mk(pos, self.rng, self.region,
                           scale=self.p.size_scale)
            except Exception:
                continue
            if not self._path_ok(m):
                continue
            self.energy_debt += 0.6
            self.ctx.spend_energy(0.08)
            self.ctx.note_event("maneuver", 0.3, self.t)
            self.history.append(m.name)
            self._enter(State.PERFORM, maneuver=m, source="sequence")
            return True
        return False

    def _path_ok(self, m, samples: int = 7) -> bool:
        """Swept-path clearance (V1.5 §11.2): reject trajectories whose
        bulk runs through covered user windows. Advisory only when the
        spatial model is absent/stale."""
        sp = self._sp()
        if sp is None or not self.p.spatial_avoid:
            return True
        try:
            # V2: local coverage (5-point stencil, focused-weighted)
            # instead of a bare centerline test — paths that clip a
            # window edge or brush the user's active workspace count.
            cover = sum(
                1 for i in range(samples)
                if sp.coverage_around(
                    *m.target((i + 0.5) / samples), 45.0) > 0.4)
        except Exception:
            return True
        return cover <= max(1, samples // 3)

    def _try_perform(self, pos, perc):
        m = self._pick_maneuver(pos, perc)
        if m is not None and self._path_ok(m):
            self.t_since_maneuver = 0.0
            self.energy_debt += 1.0
            self.ctx.spend_energy(0.13)
            self.ctx.note_event("maneuver", 0.5, self.t)
            self.history.append(m.name)
            # Director V3: occasionally plan a two/three-beat story —
            # the follow-up kind is queued now so the sequence reads as
            # one intention, not two unrelated tricks.
            self._intent_seq.clear()
            nxt = SEQUENCE_NEXT.get(m.name, ())
            if nxt and self.ctx.enabled and self.ctx.energy > 0.35 and \
                    self.rng.random() < 0.18 + 0.30 * self.p.expressiveness:
                pick = self.rng.integers(0, len(nxt))
                beat2 = nxt[int(pick)]
                self._intent_seq.append(beat2)
                # deeper story: a third beat may follow — variety-checked
                # (never the parent's own kind), energy-gated
                nxt2 = tuple(k for k in SEQUENCE_NEXT.get(beat2, ())
                             if k != m.name)
                if nxt2 and self.ctx.energy > 0.55 and \
                        self.rng.random() < 0.10 + \
                        0.20 * self.p.expressiveness:
                    self._intent_seq.append(
                        nxt2[int(self.rng.integers(0, len(nxt2)))])
            self._enter(State.PERFORM, maneuver=m)
            return True
        return False

    # ================= per-step update =================================
    def update(self, dt, body, perc: Percept) -> Output:
        self.t += dt
        # Keep the gaze on the same switch as felt-state. Doing it first
        # means a glance noticed later this step already respects it.
        self.regard.enabled = bool(self.ctx.enabled)
        self.t_state += dt
        self.t_since_decision += dt
        self.t_since_maneuver += dt
        self.t_since_perform_end += dt
        self.energy_debt = max(0.0, self.energy_debt - dt * 0.03)
        pos = body.center
        self._last_pos = pos

        if perc.cursor_sudden:
            self._sudden_t = self.t
            self._sudden_handled = False   # fresh jerk -> one startle roll
            if perc.dist_cursor < self.p.interest_radius:
                self.ctx.note_event("sudden", 0.5, self.t)
            # one-shot: a stored Percept persists across sim steps —
            # consume the flag so the same jerk can't re-arm the latch
            perc.cursor_sudden = False

        # ---- deterministic event delivery (V1.4.1) ---------------------
        # Drain every step: tactile/gesture stimuli latch until the next
        # decision tick — nothing depends on tick alignment anymore.
        self._drain_events(perc)

        # ---- context evolution + stimulus event detection --------------
        self._detect_stimuli(dt, pos, perc)
        self.ctx.update(dt, self.p, perc, body, self.state.name)
        # interaction session (Stage E): sustained play keeps engagement
        # topped up — the creature stays invested while you play with it
        if self.in_session() and self.ctx.enabled:
            self.ctx.engagement = min(
                1.0, self.ctx.engagement + dt * 0.10)

        # ---- reflexes: every step, never queued behind planning -------
        self._reflex(dt, body, perc)

        if self.t_since_decision >= self.DECISION_DT:
            self.t_since_decision = 0.0
            self._decide(body, perc)

        # Regard sees the state *after* this step's reflexes and
        # decisions, so a startle or a committed maneuver outranks a
        # glance that was only just noticed.
        it = self.intent_arb.active if self.state == State.PERFORM else None
        self.regard.update(
            dt, self.t,
            state=self.state.name,
            pos=pos,
            vel=body.vel[0],
            cursor=perc.cursor_pos,
            cursor_vel=perc.cursor_vel,
            dist_cursor=float(perc.dist_cursor),
            cursor_speed=float(perc.cursor_speed),
            interest_radius=float(self.p.interest_radius),
            energy=float(self.ctx.energy),
            comfort=float(self.ctx.comfort),
            engagement=float(self.ctx.engagement),
            perched=bool(getattr(body, "perched", False)),
            rest_age=float(self.t_state if self.state == State.REST else 0.0),
            intent_dir=None if it is None else it.direction,
            intent_phase=None if it is None else it.phase,
            intent_anticipation=0.0 if it is None else float(it.anticipation),
            touching=perc.contact == "touch",
        )
        if self.regard.consume_stir():
            # Wake: one upward lift, deterministic (no rng). The light
            # has already opened; the body follows. A distant glance
            # does not reach this — Regard only stirs for a close wake.
            lift = np.array([0.0, -58.0])
            body.vel[0] += lift
            body.vel[1:] += lift * 0.45

        return self._steer(dt, body, perc, pos)

    # ---- event delivery ------------------------------------------------
    def _drain_events(self, perc: Percept) -> None:
        """Move bus events into latches + note habituation immediately.

        Dedup + expiry: only the freshest unexpired event per kind is
        held; noting stimuli at drain time keeps the context accurate
        even when the next decision tick is far away.
        """
        got_poke = False
        for ev in self.events.drain(self.t):
            if ev.kind == "poke":
                if not got_poke:
                    self._poke_ev = ev
                    got_poke = True
                self.ctx.note_event("poke", 0.9 * ev.confidence, self.t)
            elif ev.kind == "near_touch":
                self._near_ev = ev
                # priming: skin-level proximity is mildly arousing —
                # the body notices the cursor before the mind commits.
                if self.ctx.enabled:
                    self.ctx.arousal = min(1.0, self.ctx.arousal + 0.05)
                if ev.pos is not None:
                    self.regard.notice(ev.pos, self.t, salience=0.82)
            elif ev.kind.startswith("gesture_"):
                self._gesture_ev[ev.kind] = ev
            elif ev.kind == "window_sweep" and ev.pos is not None:
                self._sweep_ev = ev
        # compat: a raw `user_clicked` flag (manual percepts, replays)
        # still becomes a poke latch — once, and only if the bus didn't
        # already deliver one this step.
        if perc.user_clicked:
            perc.user_clicked = False
            if self._poke_ev is None and not got_poke:
                self._poke_ev = StimEvent(
                    eid=0, kind="poke", t=self.t, pos=perc.cursor_pos,
                    source="percept", priority=PRI_TOUCH, ttl=0.8)
                self.ctx.note_event("poke", 0.9, self.t)
        for name in ("_poke_ev", "_near_ev"):
            ev = getattr(self, name)
            if ev is not None and ev.expired(self.t):
                setattr(self, name, None)

    def _detect_stimuli(self, dt: float, pos, perc: Percept) -> None:
        """Translate raw perception into habituation events:
        approach edges, cursor circling, pursuit (chase).

        Detection always runs — it is the adaptive layer's *perception*.
        Whether a stimulus earns a response is gated downstream by
        `p.interact` (playground) and context factors (modulation); a
        disabled context simply stops recording (note_event no-ops)."""
        near = perc.cursor_pos is not None and \
            perc.dist_cursor < self.p.interest_radius
        if near and not self._was_near:
            # Glance at the arrival before habituation spends it, so the
            # first entrance is the strongest look.
            h = self.ctx.habit("approach")
            self.ctx.note_event("approach", 0.7, self.t)
            if perc.cursor_pos is not None:
                self.regard.notice(perc.cursor_pos, self.t,
                                   salience=0.72 * h)
        self._was_near = bool(near)

        # V1.5 spatial env change: a window appearing/shifting nearby is
        # the desktop moving — noticed once per new observation, latched
        # as a peek anchor for the director. Detection is cheap (only on
        # a fresh obs_t) and habituated like any other stimulus.
        sp = self._sp()
        if sp is not None and self.p.spatial_avoid and \
                sp.obs_t != self._env_check_t:
            self._env_check_t = sp.obs_t
            chg = sp.detect_env_change(
                pos[0], pos[1], interest_r=self.p.interest_radius * 1.5)
            if chg is not None:
                pt = np.asarray(chg["point"], dtype=float)
                self._env_anchor = (pt, self.t)
                # Habit before the note: the first change is fully novel.
                # env_change is its own stimulus (it used to be stored as
                # "approach", so windows never became familiar).
                h = self.ctx.habit("env_change")
                self.ctx.note_event("env_change", 0.6, self.t)
                self.regard.notice(pt, self.t, salience=0.95 * h)
                if self.ctx.enabled:
                    self.ctx.arousal = min(
                        1.0, self.ctx.arousal + 0.10 * h)

        if near and perc.cursor_pos is not None:
            # pursuit: cursor moving fast and roughly toward the body
            if perc.cursor_speed > 320.0 and perc.cursor_vel is not None:
                toward = pos - perc.cursor_pos
                d = np.linalg.norm(toward) or 1.0
                align = float(np.dot(toward / d,
                                     perc.cursor_vel / (perc.cursor_speed + 1e-6)))
                if align > 0.55:
                    self.ctx.note_event("chase", dt * 0.9, self.t)
            # circling: sustained angular sweep around the body
            ang = math.atan2(perc.cursor_pos[1] - pos[1],
                             perc.cursor_pos[0] - pos[0])
            if self._cursor_angle is not None and dt > 1e-6:
                d_ang = (ang - self._cursor_angle + math.pi) % (2 * math.pi) - math.pi
                if abs(d_ang) / dt > 1.0 and \
                        perc.dist_cursor < self.p.interest_radius * 0.65:
                    self.ctx.note_event("circle", dt * 0.8, self.t)
                    # signed sweep: back-and-forth wiggles cancel, real
                    # orbits accumulate — ~0.8 turns invites a dance.
                    self._circle_accum += d_ang
                    if abs(self._circle_accum) >= 1.6 * math.pi:
                        self._circle_accum = 0.0
                        h = self.ctx.habit("circle")
                        self.ctx.arousal = min(1.0, self.ctx.arousal + 0.18 * h)
                        self.ctx.engagement = min(
                            1.0, self.ctx.engagement + 0.22 * h)
                        self.ctx.comfort = min(1.0, self.ctx.comfort + 0.08)
                        self._circle_ready = True
                else:
                    self._circle_accum *= max(0.0, 1.0 - dt * 1.2)
            self._cursor_angle = ang
        else:
            self._cursor_angle = None
            self._circle_accum = 0.0

        # ---- playground gestures (Stage E) ---------------------------
        # Platform-free detection on the cursor stream; each recognized
        # gesture posts a latched gesture_* event — the director consumes
        # it next tick like any other stimulus.
        if perc.cursor_pos is not None:
            cx, cy = float(perc.cursor_pos[0]), float(perc.cursor_pos[1])
            touch = perc.contact == "touch"
            # pet: a sustained rest on the skin reads as stroking
            if touch:
                self._pet_hold += dt
                if self._pet_hold >= 0.7 and not self._pet_fired:
                    self._pet_fired = True
                    self.events.post("gesture_pet", self.t,
                                     pos=perc.cursor_pos,
                                     priority=PRI_GESTURE, ttl=0.6)
            else:
                self._pet_hold = 0.0
                self._pet_fired = False
            # scoop: cursor sweeping up under the body = a lift
            if perc.cursor_vel is not None and \
                    perc.cursor_vel[1] < -160.0 and \
                    cy > pos[1] + 30.0 and \
                    abs(cx - pos[0]) < 100.0 * self.p.size_scale and \
                    self.t - self._scoop_t > 1.0:
                self._scoop_t = self.t
                self.events.post("gesture_scoop", self.t,
                                 pos=perc.cursor_pos,
                                 priority=PRI_GESTURE, ttl=0.6)
            # drag: button held on the skin while moving = grabbed
            dragging = perc.lmb_down and touch and \
                perc.cursor_speed > 50.0
            if dragging and not self._dragging:
                self.events.post("gesture_drag", self.t,
                                 pos=perc.cursor_pos,
                                 priority=PRI_GESTURE, ttl=0.6)
            elif self._dragging and not (perc.lmb_down and touch):
                # released (or slipped off) — freedom!
                self.events.post("gesture_release", self.t,
                                 pos=perc.cursor_pos,
                                 priority=PRI_GESTURE, ttl=0.6)
            self._dragging = bool(dragging)
        else:
            self._pet_hold = 0.0
            self._pet_fired = False
            if self._dragging:
                self.events.post("gesture_release", self.t,
                                 priority=PRI_GESTURE, ttl=0.6)
            self._dragging = False

    # ---- playground helpers (Stage E) ---------------------------------
    def _ilevel(self, key: str) -> float:
        """Interaction-level multiplier; interact off == zero play."""
        if not self.p.interact:
            return 0.0
        return _ILEVEL.get(self.p.interaction_level,
                           _ILEVEL["playful"]).get(key, 1.0)

    def _extend_session(self, pos=None) -> None:
        """A tactile/gesture stimulus extends the engagement session —
        sustained play keeps the creature nearby and invested."""
        if self.p.interact:
            self._session_until = self.t + 6.0 * self._ilevel("session")
            if pos is not None:
                self._session_focus = np.asarray(pos, dtype=float).copy()

    def in_session(self) -> bool:
        return self.t < self._session_until

    # ---- reflexes ------------------------------------------------------
    def _reflex(self, dt: float, body, perc: Percept) -> None:
        """Urgent reactions — evaluated EVERY sim step, not queued behind
        the 120 ms planning cadence (V1.4.1 §2.2).

        * window sweep: the desktop physically pushes — same-step nudge.
        * startle: a latched jerk event gets exactly ONE roll (dedup).
        * evade: a sustained fast+close threat rolls at the same
          per-second rate as before (dt-scaled against the old cadence).
        """
        p = self.p
        pos = body.center
        sp = self._sp()
        if sp is not None and p.spatial_avoid:
            sweep = sp.detect_window_sweep(pos[0], pos[1])
            if sweep is not None and (sweep[0] ** 2 + sweep[1] ** 2) > 1.0:
                body.impulse((sweep[0] * 3.0, sweep[1] * 3.0))
                if self.state == State.REST:
                    self._enter(State.WANDER)
                self.waypoint = None
        # drag pull (Stage E): while the user holds the creature and
        # moves, the body squirms after the hand — a physical tug, not a
        # decision (works even with interaction toned down; the *release
        # response* is the gated part).
        if self._dragging and perc.cursor_pos is not None:
            pull = perc.cursor_pos - pos
            body.force[0] += pull * 28.0 * body.mass[0]
            if self.ctx.enabled:
                self.ctx.arousal = min(
                    1.0, self.ctx.arousal + dt * 0.35)
        cursor_near = perc.cursor_pos is not None and \
            perc.dist_cursor < p.scare_radius
        cursor_fast = perc.cursor_speed > 900.0
        sudden = (self.t - self._sudden_t < 0.4) and \
            perc.dist_cursor < p.interest_radius

        if sudden and not self._sudden_handled:
            self._sudden_handled = True        # one roll per jerk — dedup
            # a reflex outranks a not-yet-committed intention: preparing
            # (orient/anticipate) may be aborted; committed flight is
            # protected by momentum (PRELUDE §10.4)
            prep = self.state == State.PERFORM and \
                self.intent_arb.active is not None and \
                self.intent_arb.active.phase in ("orient", "anticipate")
            if self.state != State.STARTLE and \
                    (self.state != State.PERFORM or prep) and \
                    self.rng.random() < (0.45 + p.shyness * 0.4) * \
                    self.ctx.fear_factor() * \
                    (0.4 + 0.6 * self.ctx.habit("sudden")):
                away = pos - perc.cursor_pos
                n = np.linalg.norm(away)
                d = away / n if n > 1 else np.array([0.0, -1.0])
                body.impulse(
                    d * self.rng.uniform(220, 330) * (0.6 + p.shyness))
                if prep:
                    self._abort_intent("startle")
                self.startle_hold = 0.28
                self._enter(State.STARTLE)
                return

        if self.state in (State.WANDER, State.CURIOUS, State.REST,
                          State.RECOVER) and cursor_near and cursor_fast:
            # same per-second evade rate the old tick roll produced:
            # p_step = 1 - (1-p)^(dt/0.12) ≈ p*dt/0.12
            p_sec = (0.35 + p.shyness * 0.55) * self.ctx.fear_factor() * \
                (0.5 + 0.5 * self.ctx.habit("chase"))
            p_step = 1.0 - (1.0 - min(1.0, p_sec)) ** (dt / self.DECISION_DT)
            if self.rng.random() < p_step:
                self.evade_until = self.t + self.rng.uniform(0.7, 1.3)
                self._enter(State.EVADE)

    # ---- transitions ---------------------------------------------------
    def _decide(self, body, perc: Percept, clicked: bool | None = None):
        p = self.p
        pos = body.center
        s = self.state

        # --- tactile poke: a click that lands on the skin feels like a
        # touch — a playful hop when comfortable, a recoil when uneasy.
        # V1.4.1: delivered via the latched event bus, so it survives to
        # this tick no matter which sim step it arrived on.
        poke = self._poke_ev
        if clicked:                       # explicit override (tests)
            poke = poke or StimEvent(
                eid=0, kind="poke", t=self.t, pos=perc.cursor_pos,
                source="percept", priority=PRI_TOUCH, ttl=0.8)
        self._poke_ev = None              # consume the latch either way
        # user touch outranks a not-yet-committed intention (§10.4):
        # a poke may interrupt ORIENT/ANTICIPATE; committed flight is
        # protected until the maneuver lands.
        prep = s == State.PERFORM and \
            self.intent_arb.active is not None and \
            self.intent_arb.active.phase in ("orient", "anticipate")
        if s != State.STARTLE and (s != State.PERFORM or prep) and \
                poke is not None and perc.cursor_pos is not None and \
                p.interact:
            if prep:
                self._abort_intent("poke")
                s = self.state
            h_poke = self.ctx.habit("poke")
            self._extend_session(perc.cursor_pos)
            away = pos - perc.cursor_pos
            n = np.linalg.norm(away)
            d = away / n if n > 1 else np.array([0.0, -1.0])
            if self.ctx.comfort >= 0.55 and p.shyness < 0.5:
                if h_poke > 0.45 and self.t_since_maneuver > 1.0 and \
                        self.ctx.can_perform() and \
                        self.rng.random() < (0.30 + 0.30 *
                                             p.expressiveness) * \
                        self._ilevel("play"):
                    m = st.REGISTRY["dart"](pos, self.rng, self.region,
                                            scale=p.size_scale)
                    self.t_since_maneuver = 0.0
                    self.energy_debt += 0.5
                    self.ctx.spend_energy(0.06)
                    self.ctx.note_event("maneuver", 0.3, self.t)
                    self.history.append(m.name)
                    return self._enter(State.PERFORM, maneuver=m)
                body.impulse(d * self.rng.uniform(140, 230) * h_poke +
                             np.array([0.0, -70.0]))
                self.ctx.arousal = min(1.0, self.ctx.arousal + 0.10 * h_poke)
            else:
                body.impulse(d * self.rng.uniform(190, 300) *
                             (0.7 + p.shyness * 0.6) * h_poke)
                self.ctx.comfort = max(0.0, self.ctx.comfort - 0.10)
                if self.rng.random() < (0.35 + 0.45 * p.shyness) * h_poke:
                    self.startle_hold = 0.22
                    return self._enter(State.STARTLE)

        # --- circle play: a sustained cursor swirl earns a co-orbital
        # dance — habit("circle") keeps repeats from spamming. Gated by
        # `p.interact` (playground), not by the adaptive layer.
        if self._circle_ready:
            self._circle_ready = False
            if s in (State.WANDER, State.CURIOUS) and p.interact and \
                    self.ctx.can_perform() and \
                    perc.cursor_pos is not None and \
                    self.t_since_maneuver > 1.5 and \
                    self.rng.random() < (0.4 + 0.4 * p.expressiveness) * \
                    self.ctx.habit("circle"):
                if self.rng.random() < 0.65:
                    m0 = st.REGISTRY["orbit"](pos, self.rng, self.region,
                                              scale=p.size_scale)
                    m = st.Maneuver(
                        "orbit", m0.duration, 0.0, m0.cruise, m0.max_accel,
                        self._orbit_fn(perc.cursor_pos.astype(float)))
                else:
                    m = st.REGISTRY["figure8"](pos, self.rng, self.region,
                                               scale=p.size_scale)
                self.t_since_maneuver = 0.0
                self.energy_debt += 1.0
                self.ctx.spend_energy(0.13)
                self.ctx.note_event("maneuver", 0.5, self.t)
                self.history.append(m.name)
                return self._enter(State.PERFORM, maneuver=m)

        # --- playground gestures (Stage E): consume the latched events.
        # `gesture` level scales responses; `play` gates the big ones
        # (dances/maneuvers). Sessions keep the creature invested.
        gev = self._gesture_ev
        self._gesture_ev = {}
        if gev and self.p.interact:
            gm = self._ilevel("gesture")
            for kind, ev in gev.items():
                self._extend_session(ev.pos)
                if kind == "gesture_pet" and ev.pos is not None and gm > 0:
                    # a sustained rest on the skin: lean in, melt a little
                    self.ctx.comfort = min(
                        1.0, self.ctx.comfort + 0.10 * gm)
                    self.ctx.engagement = min(
                        1.0, self.ctx.engagement + 0.15 * gm)
                    self.regard.notice(ev.pos, self.t,
                                       salience=min(1.0, 0.85 * gm))
                    toward = ev.pos - pos
                    body.impulse(toward * 0.20 * gm +
                                 np.array([0.0, -28.0 * gm]))
                elif kind == "gesture_scoop" and gm > 0:
                    # an under-hand lift: hop with it — a playful dart if
                    # the playground is wide open. Look at the hand first.
                    if ev.pos is not None:
                        self.regard.notice(ev.pos, self.t,
                                           salience=min(1.0, 0.75 * gm))
                    body.impulse(np.array([0.0, -1.0]) *
                                 self.rng.uniform(140, 220) * gm)
                    if self._ilevel("play") > 0 and \
                            self.ctx.comfort >= 0.55 and \
                            self.ctx.can_perform() and \
                            self.rng.random() < 0.22 * gm:
                        m = st.REGISTRY["swoop"](
                            pos, self.rng, self.region, scale=p.size_scale)
                        if self._path_ok(m):
                            self.t_since_maneuver = 0.0
                            self.energy_debt += 0.8
                            self.ctx.spend_energy(0.10)
                            self.history.append(m.name)
                            return self._enter(State.PERFORM, maneuver=m)
                elif kind == "gesture_release" and gm > 0:
                    # slipped free: a wiggle away, scaled by how much the
                    # creature enjoyed the grab
                    if ev.pos is not None:
                        away = pos - ev.pos
                        n = float(np.linalg.norm(away)) or 1.0
                        body.impulse(away / n * self.rng.uniform(90, 160)
                                     * gm + np.array([0.0, -50.0 * gm]))

        if s == State.STARTLE:
            return  # hold time handled in _steer
        if s == State.PERFORM:
            # path revalidation (V2): a window that opens into the
            # planned path aborts preparation — commitment protects only
            # committed flight, not intentions still on the runway.
            it = self.intent_arb.active
            if it is not None and it.phase in ("orient", "anticipate") \
                    and it.maneuver is not None and \
                    not self._path_ok(it.maneuver):
                self._abort_intent("path_blocked")
            return  # maneuvers run to completion (short)
        if self.t_state < self.MIN_DWELL:
            return

        # --- normal utility transitions ---------------------------------
        if s == State.EVADE:
            if self.t > self.evade_until and \
                    (perc.cursor_pos is None or
                     perc.dist_cursor > p.scare_radius * 1.6):
                self._enter(State.RECOVER if body.speed > 320 else State.WANDER)
            return

        if s == State.RECOVER:
            if body.speed < 240 or self.t_state > 1.6:
                self._enter(State.WANDER)
            return

        if s == State.REST:
            curious_pull = perc.cursor_pos is not None and \
                perc.dist_cursor < p.interest_radius * 0.8 and \
                perc.cursor_speed > 40
            if curious_pull and self.rng.random() < p.curiosity:
                self._enter(State.CURIOUS)
            elif perc.user_idle_s < p.rest_after_idle * 0.5:
                self._enter(State.WANDER)
            elif self.t_state > self.rng.uniform(20, 45):
                self._enter(State.WANDER)
            return

        # curiosity — a moving cursor is magnetic; a still one is still
        # worth an occasional look (that's how the peek happens).
        # Director V3: the cursor pull is *scored* now (below) and competes
        # against the perform urge on one utility scale — the stronger
        # desire is committed to first, instead of a fixed-order roll.
        if s == State.CURIOUS:
            gone = perc.cursor_pos is None or \
                perc.dist_cursor > p.interest_radius * 1.4
            if self.t_state > self.attention_left or gone:
                return self._enter(State.WANDER)

        # rest when the user is long idle (and we're not mid-interaction) —
        # or when the context battery is genuinely drained. (exit rule —
        # exhaustion outranks any desire, it is not a "want".)
        tired = self.energy_debt > 0.4 or \
            (self.ctx.enabled and self.ctx.energy < 0.15)
        if perc.user_idle_s > p.rest_after_idle and s == State.WANDER and tired:
            return self._enter(State.REST)
        if perc.user_idle_s > p.rest_after_idle * 1.5 and s == State.WANDER:
            return self._enter(State.REST)

        # --- env change: a new/shifted window edge earns an investigative
        # peek — stretch toward it, approach, look. Environmental novelty
        # is habituated like any other stimulus, and gated to wander so it
        # never pulls the creature out of a genuine interaction.
        if self._env_anchor is not None:
            anchor, anchor_t = self._env_anchor
            if self.t - anchor_t > 8.0 or s != State.WANDER:
                self._env_anchor = None
            elif p.spatial_avoid and self.ctx.can_perform() and \
                    self.t_since_maneuver > 1.5 and \
                    self.rng.random() < (0.35 + 0.35 * p.curiosity) * \
                    self.ctx.habit("env_change"):
                self._env_anchor = None
                try:
                    m = st.REGISTRY["peek"](pos, self.rng, self.region,
                                            scale=p.size_scale, at=anchor)
                except Exception:
                    m = None
                if m is not None and self._path_ok(m):
                    self.t_since_maneuver = 0.0
                    self.energy_debt += 0.7
                    self.ctx.spend_energy(0.08)
                    self.ctx.note_event("maneuver", 0.4, self.t)
                    self.history.append(m.name)
                    return self._enter(State.PERFORM, maneuver=m)

        # --- Director V3: ranked candidate beats ----------------------
        # `curious` (investigate) and `perform` (spontaneous show) compete
        # on one scale; each desire rolls at its own odds, and when both
        # hit the higher-utility want commits — intentional selection.
        # Marginal rates match the old sequential cascade, but a dominant
        # urge now wins contested ticks instead of losing the coin order.
        beats = self._score_beats(pos, perc)
        if beats:
            hit = max(
                (kv for kv in beats.items()
                 if self.rng.random() < kv[1]),
                key=lambda kv: kv[1], default=None)
            if hit is not None:
                if hit[0] == "curious":
                    return self._enter(State.CURIOUS)
                if hit[0] == "perform" and \
                        self._try_perform(pos, perc):
                    return

        # wandering: pick new waypoint on arrival or when stale
        if s == State.WANDER:
            if self.waypoint is None:
                self._new_waypoint(pos)
            elif np.linalg.norm(self.waypoint - pos) < 90 or \
                    self.t > self.wp_deadline:
                self._new_waypoint(pos)

    def _score_beats(self, pos, perc):
        """Director V3 (PRELUDE §10.2): the live candidate desires scored
        on one utility scale. The caller rolls them ranked — strongest
        want first. Hard rules (exits, dwell, reflexes) never compete.
        """
        p = self.p
        c = self.ctx
        s = self.state
        beats: dict[str, float] = {}
        # CURIOUS — felt safety scales the pull; repeated approaches lose
        # novelty — but positional proximity stays relevant.
        if perc.cursor_pos is not None and s != State.CURIOUS:
            moving = 30 < perc.cursor_speed < 1400
            # still-cursor weight raised 0.05 -> 0.09: contested beats
            # suppress the weaker want ~1/3 of the time, and a nearby
            # resting cursor is still worth noticing (V1.2 feel kept)
            u = p.curiosity * (0.5 if moving else 0.09) * \
                (0.5 + 0.5 * c.habit("approach"))
            if perc.dist_cursor < p.preferred_distance * 1.5:
                u += p.curiosity * 0.10       # it got close: interesting
            u *= c.comfort_factor()
            if self.in_session():
                u *= 1.3            # playing already — stay invested
            if perc.dist_cursor < p.interest_radius:
                beats["curious"] = u
        # PERFORM — eagerness ramps in over ~9s after the cooldown so
        # maneuvers are spaced but not metronomic.
        if s in (State.WANDER, State.CURIOUS) and \
                self.t_since_maneuver > p.maneuver_cooldown and \
                c.can_perform():
            ramp = min(1.0, (self.t_since_maneuver - p.maneuver_cooldown)
                       / 9.0)
            idle_boost = 1.35 if perc.user_idle_s > 8 else 1.0
            ctx_boost = 0.5 + 0.8 * c.arousal * c.energy \
                if c.enabled else 1.0
            ctx_boost *= 0.65 + 0.35 * c.habit("maneuver")
            beats["perform"] = (0.05 + 0.30 * p.expressiveness) * ramp * \
                idle_boost * ctx_boost
        return beats

    def _novelty(self, cell) -> float:
        """Seconds since this coarse region was last visited (inf => new)."""
        return self.t - self._visited.get(cell, -1e9)

    def _new_waypoint(self, pos):
        near_r = self.rng.uniform(380, 1100) * (0.7 + self.p.activity) * \
            self.ctx.roam_scale()
        # session gravity (Stage E): during an interaction session the
        # creature roams near the person playing with it, not the void
        near = pos
        if self.in_session() and self._session_focus is not None:
            near = self._session_focus
            near_r = min(near_r, 700.0)
        sp = self._sp()
        # V3 novelty: sample up to 3 candidates, commit to the least
        # recently visited region — wandering explores instead of pacing
        # the same patch of screen. The spatial-aware sampler still does
        # soft window avoidance per candidate.
        best, best_nov = None, -1.0
        for _ in range(3):
            if sp is not None and self.p.spatial_avoid:
                cand = np.array(sp.sample_waypoint(
                    self.rng, self.region, margin=130, near=near,
                    radius=near_r, avoid=True))
            else:
                cand = np.array(self.region.random_point(
                    self.rng, margin=130, near=near, radius=near_r))
            nov = self._novelty((int(cand[0]) // 320, int(cand[1]) // 320))
            if nov > best_nov:
                best, best_nov = cand, nov
            if nov > 240.0:
                break                      # fresh enough — stop early
        self.waypoint = best
        cell = (int(best[0]) // 320, int(best[1]) // 320)
        self._visited[cell] = self.t
        if len(self._visited) > 96:        # bounded: drop the oldest 25%
            for k in sorted(self._visited, key=self._visited.get)[:24]:
                del self._visited[k]
        self.wp_deadline = self.t + self.rng.uniform(7, 13)

    def _sp(self):
        """Fresh spatial model or None — None means V1.2 behavior."""
        s = self.spatial
        return s if s is not None and s.fresh() else None

    # ---- steering ------------------------------------------------------
    def _somatic_state(self, body, perc, pos):
        """V1.4: felt state -> physical body expression.

        Translates BehavioralContext + state + cursor proximity into a
        SomaticState consumed by SoftBody.step. All values are analytic
        (zero rng) so the deterministic replay contract is untouched."""
        from .body import SomaticState
        p = self.p
        ring = float(getattr(getattr(body, "p", None),
                             "ring_radius", 50.0) or 50.0)
        if self.ctx.enabled:
            c = self.ctx
            breath_rate = 1.1 + 1.8 * c.arousal + 0.7 * c.energy
            breath_amp = 0.55 if self.state == State.REST else \
                0.65 + 0.75 * c.energy
            tension = 0.30 * (1.0 - c.comfort) + 0.20 * c.arousal - \
                (0.20 if self.state == State.REST else 0.0)
            buoy = 0.75 + 0.45 * c.energy
        else:
            breath_rate, breath_amp, tension, buoy = 1.9, 1.0, 0.0, 1.0

        perch_y = None
        if self.state == State.REST:
            # "The Exhale" (§8.10): buoyancy ramps down over ~1.2 s as
            # the creature settles onto the ledge — approach, gentle
            # contact, compression, rest. No instant weight shift.
            settle_u = min(1.0, self.t_state / 1.2)
            settle_u = settle_u * settle_u * (3.0 - 2.0 * settle_u)
            buoy = buoy + (min(buoy, 0.20) - buoy) * settle_u
            if self._perch_y is not None and \
                    0.0 <= self._perch_y - pos[1] < ring * 1.6:
                perch_y = self._perch_y

        cursor_pos = None
        brush = 0.0
        if perc.cursor_pos is not None:
            # V1.4.1: shared silhouette bands — the same ContactSensor
            # bands that gate pokes drive the touch field, so behavioral
            # and somatic contact agree exactly. Manual percepts (tests,
            # replays) fall back to a skin-distance estimate from
            # dist_cursor.
            band = getattr(perc, "contact", "none") or "none"
            if band == "none":
                skin = perc.dist_cursor - ring * 1.5
                if skin <= max(14.0, ring * 0.22):
                    band = "touch"
                elif skin <= max(46.0, ring * 0.85):
                    band = "near"
            if band == "touch":
                # contact: skin dimples away from the touch — deeper for
                # shy or uncomfortable creatures
                base = 0.45 + 0.30 * p.shyness
                if self.ctx.enabled:
                    base += 0.25 * (1.0 - self.ctx.comfort)
                brush = -min(1.0, base)
                cursor_pos = perc.cursor_pos
            elif band == "near":
                cursor_pos = perc.cursor_pos
                if self.ctx.enabled and self.p.interact and (
                        self.state == State.CURIOUS or
                        self.ctx.comfort > 0.6):
                    # standoff: the facing ring reaches out curiously
                    brush = min(1.0, 0.25 + 0.55 * self.ctx.engagement +
                                0.15 * self.ctx.comfort)
                else:
                    brush = -0.15       # wary creatures still dimple
        # Notice-only pointing. Other looks are the shader's job —
        # shaping the springs during flight or flight-from-threat would
        # fight anticipation and evasion.
        gaze_dir = None
        gaze_shape = 0.0
        if self.regard.enabled and self.regard.mode == "notice":
            gaze_dir = self.regard.dir.copy()
            gaze_shape = float(self.regard.interest)
        return SomaticState(
            breath_rate=breath_rate, breath_amp=breath_amp,
            tension=tension, buoyancy_scale=buoy,
            perch_y=perch_y, cursor_pos=cursor_pos, cursor_brush=brush,
            gaze_dir=gaze_dir, gaze_shape=gaze_shape)

    def _steer(self, dt, body, perc, pos) -> Output:
        out = Output(state=self.state)
        out.somatic = self._somatic_state(body, perc, pos)
        p = self.p
        cruise_base = 90 + 190 * p.activity        # px/s wander cruise
        speed = body.speed

        if self.state == State.STARTLE:
            self.startle_hold -= dt
            out.extra_damping = 6.0
            if self.startle_hold <= 0:
                self._enter(State.EVADE if perc.cursor_pos is not None and
                            perc.dist_cursor < p.scare_radius * 1.8
                            else State.RECOVER)
            return out

        if self.state == State.WANDER:
            if self.waypoint is None:
                self._new_waypoint(pos)
            out.drive = st.arrive(pos, body.vel[0], self.waypoint,
                                  cruise=cruise_base,
                                  slow_radius=220, gain=4.2, max_accel=3200)
            # spatial drift: while wandering, ease off deep window coverage
            # so casual flight doesn't loiter on user content
            sp = self._sp()
            if sp is not None and self.p.spatial_avoid and \
                    sp.covered(pos[0], pos[1], margin=-18):
                fx, fy = sp.nearest_free(pos[0], pos[1], radius=70)
                toward = np.array([fx - pos[0], fy - pos[1]])
                n = np.linalg.norm(toward)
                if n > 4:
                    out.drive += toward / n * 900.0
            # A glance has weight: while wandering slowly, a fresh notice
            # eases the body toward what the eyes just found. Fast flight
            # and every other state are left alone — this is not a decision.
            if self.regard.enabled and self.regard.mode == "notice" and \
                    self.regard.interest > 0.40 and speed < 220.0:
                out.drive = out.drive + self.regard.dir * (
                    240.0 * float(self.regard.interest))

        elif self.state == State.CURIOUS and perc.cursor_pos is not None:
            # standoff target: beside/behind cursor, biased by its motion,
            # slowly circling so it looks like inspection
            to_c = pos - perc.cursor_pos
            d = np.linalg.norm(to_c) or 1.0
            side = np.array([-to_c[1], to_c[0]]) / d * self.orbit_side
            self.orbit_side = float(np.clip(
                self.orbit_side + dt * 0.3 * self.rng.choice([-1, 1]),
                -1.0, 1.0))
            lead = perc.cursor_vel * 0.38 if perc.cursor_vel is not None else 0
            target = perc.cursor_pos + lead + \
                to_c / d * p.preferred_distance + side * 55
            # spatial curiosity: shy/uneasy Zwoop peeks from behind a
            # window edge when one is handy; otherwise it simply avoids
            # settling on top of user windows while inspecting the cursor.
            sp = self._sp()
            if sp is not None:
                edge = None
                if p.shyness > 0.35 or self.ctx.fear_factor() > 1.1:
                    if self.rng.random() < (0.25 + p.shyness * 0.5):
                        edge = sp.nearest_window_edge(
                            perc.cursor_pos[0], perc.cursor_pos[1],
                            max_dist=p.interest_radius * 0.7)
                if edge is not None:
                    target = np.array(edge["point"], dtype=float)
                elif self.p.spatial_avoid:
                    fx, fy = sp.nearest_free(target[0], target[1], radius=60)
                    target = np.array([fx, fy], dtype=float)
            eagerness = 1.0 + p.curiosity * 0.9
            out.drive = st.arrive(pos, body.vel[0], target,
                                  cruise=340 * eagerness + perc.cursor_speed * 0.5,
                                  slow_radius=160, gain=5.2, max_accel=5200)
            # overshoot flavor: slight velocity matching with the cursor
            if perc.cursor_vel is not None:
                out.drive += perc.cursor_vel * 2.2

        elif self.state == State.EVADE and perc.cursor_pos is not None:
            away = pos - perc.cursor_pos
            d = np.linalg.norm(away) or 1.0
            perp = np.array([-away[1], away[0]]) / d * self.orbit_side * 0.6
            target = pos + (away / d + perp) * 260
            target = np.array(self.region.project_inside(*target, 90))
            # fleeing shouldn't land ON user windows — flee to open desktop
            sp = self._sp()
            if sp is not None and self.p.spatial_avoid:
                fx, fy = sp.nearest_free(target[0], target[1], radius=80)
                target = np.array([fx, fy], dtype=float)
            out.drive = st.arrive(pos, body.vel[0], target,
                                  cruise=760, slow_radius=400,
                                  gain=7.0, max_accel=6800)

        elif self.state == State.PERFORM and self.maneuver is not None:
            # V1.5 intent-to-motion pipeline: ORIENT -> ANTICIPATE ->
            # (COMMIT) -> EXECUTE -> FOLLOW -> RECOVER. The trajectory is
            # still executed purely by steering forces; the phases only
            # shape *how* the body prepares, releases, and settles.
            m = self.maneuver
            it = self.intent_arb.active
            if it is None:
                it = self._make_intent(m, source="spontaneous",
                                       priority=IntentArbiter.MANEUVER)
            prof = it.profile if it is not None else \
                PROFILES.get(m.name, AnticipationProfile())
            strength, tsc, ft_s, el_s, rs_s = self._motion_gains()
            som = out.somatic
            t = self.maneuver_t
            self.maneuver_t += dt

            orient_span = prof.orient_s * tsc
            antic_span = m.windup * tsc
            flight_t0 = orient_span + antic_span
            name = m.name

            if t < flight_t0:
                # ---- ORIENT + ANTICIPATE ------------------------------
                out.extra_damping = 5.0
                if t < orient_span and orient_span > 1e-4:
                    it.phase = "orient"
                    u = t / orient_span
                    # gentle alignment drift toward the launch tangent —
                    # the creature physically turns toward its intent
                    aim = pos + it.direction * (55.0 + 45.0 * u)
                    out.drive = st.arrive(
                        pos, body.vel[0], aim, cruise=105.0,
                        slow_radius=80.0, gain=3.0, max_accel=850.0)
                    lean = prof.lean_gain * 0.45 * u * strength
                    gath = prof.gather_gain * 0.35 * u * strength
                    it.anticipation = 0.5 * u
                    out.maneuver = f"{name}:orient"
                else:
                    it.phase = "anticipate"
                    u = min(1.0, (t - orient_span) /
                            max(antic_span, 1e-4))
                    out.brace = u                  # uniform compression
                    lean = prof.lean_gain * (0.45 + 0.55 * u) * strength
                    gath = prof.gather_gain * u * strength
                    it.anticipation = 0.5 + 0.5 * u
                    out.maneuver = f"{name}:windup"
                if som is not None:
                    som.anticipate_dir = it.direction
                    som.anticipate_origin = it.origin
                    som.anticipate = float(np.clip(lean, 0.0, 1.0))
                    som.gather = float(np.clip(gath, 0.0, 1.0))
            else:
                tau = (t - flight_t0) / m.duration
                if tau >= 1.0:
                    # ---- FOLLOW THROUGH -------------------------------
                    if it is not None and it.phase != "follow":
                        it.advance_phase("follow")
                    follow_len = prof.follow_s * (0.25 + 0.75 * ft_s)
                    ft = it.phase_t if it is not None else 0.0
                    if it is not None:
                        it.phase_t += dt
                    if ft >= follow_len:
                        self.t_since_perform_end = 0.0
                        # a queued continuation turns this beat into the
                        # next intention's ORIENT — one unfolding story
                        if not (self._intent_seq and
                                self.ctx.can_perform() and
                                self._chain_sequence(pos, perc)):
                            self._enter(State.RECOVER)
                        return out
                    # momentum carry-through: decaying elastic wobble
                    # along the last real travel direction
                    fdir = it.follow_dir if it is not None and \
                        np.linalg.norm(it.follow_dir) > 1e-3 \
                        else it.direction if it is not None else \
                        np.array([0.0, -1.0])
                    wob = prof.follow_amp * math.exp(-ft / 0.30) * \
                        math.cos(2 * math.pi * prof.follow_freq * ft) * \
                        (0.3 + 0.7 * el_s)
                    out.drive = st.arrive(
                        pos, body.vel[0], pos + fdir * 12.0,
                        cruise=60.0, slow_radius=200.0, gain=2.4,
                        max_accel=1400.0)
                    out.extra_damping = 2.0
                    if som is not None:
                        som.anticipate_dir = fdir
                        som.elongate = float(np.clip(wob, -1.0, 1.0))
                    out.maneuver = f"{name}:follow"
                    if it is not None:
                        it.anticipation = 0.0
                else:
                    # ---- COMMIT + EXECUTE -----------------------------
                    it.phase = "flight"
                    target = m.target(tau)
                    target = np.array(
                        self.region.project_inside(*target, 40))
                    out.drive = st.arrive(
                        pos, body.vel[0], target,
                        cruise=m.cruise, slow_radius=150,
                        gain=7.5, max_accel=m.max_accel)
                    if tau < 0.12:
                        # commit: release the crouch into the tangent
                        out.drive += it.direction * (
                            prof.launch_boost * m.max_accel * 0.35 *
                            (0.3 + 0.7 * el_s))
                    v = body.vel[0]
                    spd = float(np.linalg.norm(v))
                    if spd > 60.0:
                        edir = v / spd
                        if it is not None:
                            it.follow_dir = edir
                        if som is not None:
                            som.anticipate_dir = edir
                            som.elongate = prof.elongate * \
                                (0.3 + 0.7 * el_s) * \
                                min(1.0, spd / 500.0)
                    out.maneuver = name
                    if it is not None:
                        it.anticipation = 0.0

        elif self.state == State.RECOVER:
            out.drive = st.arrive(pos, body.vel[0], pos + np.array([0, -30]),
                                  cruise=140, slow_radius=240,
                                  gain=3.2, max_accel=2200)
            rs_s = float(np.clip(getattr(self.p, "recovery_softness", 0.5),
                                 0.0, 1.0))
            # recovery damping follows the last intent's profile — a
            # hard dive settles harder than a lazy arc
            prof_damp = 0.0
            if self._last_prof is not None:
                prof_damp = self._last_prof.recover_damp
            out.extra_damping = 2.6 + prof_damp * (0.4 + 0.6 * rs_s)

        elif self.state == State.REST:
            if self.waypoint is None or self.t_state < 0.1:
                # spatial perch: nap above a window's top edge (or a
                # taskbar ledge) — seek close first, then further afield;
                # the approach IS the behavior (§8.10 approach/settle).
                sp = self._sp()
                perch = None
                if sp is not None:
                    perch = sp.perch_point(pos[0], pos[1],
                                           region=self.region)
                    if perch is None:
                        perch = sp.perch_point(
                            pos[0], pos[1], max_dist=1100.0,
                            region=self.region)
                self.waypoint = np.array(perch, dtype=float) \
                    if perch is not None else pos.copy()
                # the ledge surface sits `hover` px below the perch point
                self._perch_y = float(perch[1] + 34.0) \
                    if perch is not None else None
            out.drive = st.arrive(pos, body.vel[0], self.waypoint,
                                  cruise=45, slow_radius=60,
                                  gain=2.4, max_accel=900)
            out.extra_damping = 3.2

        return out
