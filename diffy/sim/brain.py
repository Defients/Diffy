"""Diffy's behavioral brain.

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
from .duet import Duet, invent_phrase, vary_phrase
from .language import RememberGesture, SpaceGesture, retreat_paths
from .events import EventBus, StimEvent, PRI_TOUCH, PRI_GESTURE, \
    PRI_DECISION, PRI_AMBIENT
from .intent import AnticipationProfile, IntentArbiter, MotionIntent, \
    PROFILES, SEQUENCE_NEXT, launch_direction
from .regard import Regard
from .region import Region


# The ears' vocabulary — every audible cue the brain accepts. Each maps
# onto the one shared "sound" stimulus so habituation is a single
# curve: a whistle every thirty seconds fades like a hello every
# thirty seconds.
HEARD_KINDS = ("speech", "laugh", "whistle", "clap", "shh", "hum",
               "call", "dance", "sleep", "praise",
               "warmth", "hostile", "unease", "somber",
               # The music ear: a song arriving (or still playing) and
               # each onset the body may bob to. Same "sound" habit —
               # a beat every half second fades like a whistle would.
               "music", "beat")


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


def _count_reversals(seq, min_leg: float) -> int:
    """Direction reversals in a 1-D series, counting only legs that
    actually travelled — jitter inside `min_leg` never accumulates."""
    rev = 0
    leg = 0.0
    prev_sign = 0
    for i in range(1, len(seq)):
        d = seq[i] - seq[i - 1]
        s = 1 if d > 0.0 else (-1 if d < 0.0 else 0)
        if s == 0:
            continue
        if prev_sign in (0, s):
            leg += d
        else:
            if abs(leg) >= min_leg:
                rev += 1
            leg = d
        prev_sign = s
    return rev


class Brain:
    DECISION_DT = 0.12          # s between transition evaluations
    MIN_DWELL = 0.5             # s minimum in a state (except reflexes)
    # The Reaching Out — the creature's own initiative. A released drag
    # moving faster than this is a fling; the come-home flight must begin
    # within the fetch window; invitations rest for this long between tries.
    THROW_SPEED = 650.0
    FETCH_WINDOW = 4.5
    INVITE_CD = 75.0
    INTEREST_TTL_S = 6.0           # s a latched curiosity interest lives
    # The echo — while a flown line awaits the hand's answer, a contour
    # score under MATCH counts as a faithful echo (a delighted dance);
    # any readable loop is still an answer (an acknowledging hop).
    ECHO_MATCH_SCORE = 0.16
    ECHO_MATCH_QUALITY = 0.64      # 1 - 0.16/0.45
    ECHO_MAX_SCORE = 0.45
    # The rally — a faithful echo can hand the lead back: the creature
    # riffs on the contour just exchanged and owes another turn. Bounded
    # so a good exchange stays a delight, never a demand.
    RALLY_MAX = 2
    # The motif — a line traded faithfully is remembered for the session
    # and may return, varied, when the hand offers the lead again. The
    # memory is one contour held by the brain: session-only, never on
    # disk, never in a prompt, cleared by nothing but the session's end.
    MOTIF_NOTE = 0.45
    # The offer — the creature may open the game itself: it flies a line
    # it made (or the shared one) and yields the turn. Asking is a
    # bigger claim than answering, so it rests far longer between tries
    # than the peek invitation does.
    OFFER_CD = 140.0
    # The dream — a rest episode that still holds a shared line may
    # press it, once, beside the sleeping body. The window into the
    # episode keeps it rare: most rests end before the dream comes.
    DREAM_MIN_S = 25.0
    DREAM_MAX_S = 70.0
    # The tuck-in — a gentle release near a real ledge is a placement,
    # not a fling or a slip. The hand must have slowed into it: a short
    # calm tail before the button lets go, a real carry behind it, and
    # a surface within reach of where the hand let go. Anything faster
    # stays the old release or throw — the dead zone between PLACE_SPEED
    # and THROW_SPEED is deliberate hysteresis.
    PLACE_SPEED = 260.0
    PLACE_HOLD_S = 0.25
    PLACE_CALM_S = 0.15
    PLACE_RADIUS = 80.0
    # A placed creature keeps its ledge while the hand is nearby — the
    # idle wake-up would undo a tuck-in the moment the user resumed work.
    PLACED_STAY_S = 75.0
    # The point-out — the creature may notice a mark on the glass and
    # show the hand, waiting briefly to see whether it circles the mark.
    # Lighter than a flown offer, so it rests a little less between
    # tries — but an ignored one never escalates.
    POINTOUT_CD = 95.0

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
        # Opt-in side channel: kinds and event ids only, never cursor samples.
        self.learning_capture = False
        self.learning_events = deque(maxlen=32)
        # The creature's own autobiographical side channel: kinds,
        # sim-time stamps and traded contours only — no cursor samples,
        # no desktop anything. Always on (it is the creature's own
        # life, not an observation of the user's); the app drains it
        # into the experience memory. Bounded; a full deque drops the
        # oldest moment, never a sim step.
        self.experience_events = deque(maxlen=32)
        self._poke_ev = None             # latched tactile poke
        self._near_ev = None             # latched near-touch priming
        self._gesture_ev = {}            # kind -> latest gesture event
        self._sweep_ev = None            # latched window-sweep push
        self._beat_side = 1.0            # groove sway alternates sides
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
        # The Home map — persistent place memory read by rest/perch
        # picks (Phase 3+). Wired by Sim.home; None keeps the creature
        # exactly as today.
        self.home = None
        self._missing_home_until = -1.0   # missing-spot glance cooldown
        self._warmth_next = 0.0           # bond -> ctx.home_warmth cadence
        self.recall_point = None          # difference on the glass, or None
        self._was_near = False           # approach rising-edge detector
        self._cursor_angle = None        # circle detector (rad)
        self._circle_accum = 0.0         # signed angular sweep (rad)
        # Shape gestures (wave / beckon): a short ring of recent cursor
        # positions relative to the body. Circles are caught by the
        # angular accumulator above; this buffer reads the two axes a
        # swirl can't express — sideways swings and in-out pumps.
        self._gesture_buf = deque()      # (t, rel_x, rel_y), ~1.6 s
        self._gesture_rearm_t = -1.0     # quiet period after a fire
        self.duet = Duet()              # one transient listen / answer turn
        self.space_gesture = SpaceGesture()
        self.remember_gesture = RememberGesture()
        self.glass = None               # Sim attaches its session book
        self._space_until = -1.0
        self._space_target = None
        self._space_next_plan = -1.0
        self._lead_wait_until = -1.0
        self._rally_left = 0             # riff offers still owed in a rally
        self._motif = None               # the session's last shared line
        self._motif_at = -1e9            # when it was last traded
        # Utterance intents — the creature's voice. Each answer commits
        # a small call here; the app drains the queue and decides whether
        # anything is actually heard. Emission consumes no rng.
        self.utterances = deque(maxlen=10)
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
        # The Reaching Out: voluntary outreach — the creature may speak
        # first. `_idle_peak` watches the length of the hand's current
        # absence so a homecoming can be welcomed once; `_welcome_t`
        # latches that return for the next planning tick; `_throw_vel`
        # carries a flung release velocity to the same-step reflex
        # launch; `_fetch_until`/`_fetch_from` bound the come-home game;
        # `_invite_t` keeps invitations rare.
        self._idle_peak = 0.0
        self._welcome_t = -1.0
        self._throw_vel = None
        self._fetch_until = -1.0
        self._fetch_from = None
        self._fetch_since = -1.0
        self._invite_t = -1e9
        # The offer — the creature's own opening. `_offer_t` is the long
        # cooldown between questions; `_near_calm` is the nerve it must
        # gather — seconds of a hand held near and calm — before asking;
        # `_dream_at` is the one scheduled dream inside a rest episode
        # that still holds a shared line.
        self._offer_t = -1e9
        self._near_calm = 0.0
        self._dream_at = -1.0
        # The tuck-in — `_drag_hold`/`_drag_calm` time the grab so a slow
        # release near a ledge reads as a placement; `_placed_until` is
        # the grace that keeps a tucked-in creature on its ledge while
        # the hand is still moving around it.
        self._drag_hold = 0.0
        self._drag_calm = 0.0
        self._placed_until = -1.0
        # The ledge — the live surface a perched rest is standing on.
        # `_ledge` is re-derived from the spatial model each step so a
        # moved or closed window invalidates itself; `_ledge_home_x` is
        # where on it the creature settled; `_ledge_goal` is the active
        # sidle/peek target; `_ledge_brace` is a settling wobble.
        self._ledge = None
        self._ledge_home_x = None
        self._ledge_goal = None
        self._ledge_next = -1.0
        self._ledge_brace = 0.0
        # The point-out — a glass mark the creature is showing the hand.
        # `_pointout_seen` counts declines per mark (bounded) so a mark
        # the hand twice ignored is never asked about again.
        self._pointout_mark = None
        self._pointout_until = -1.0
        self._pointout_gaze = 0
        self._pointout_t = -1e9
        self._pointout_seen = {}
        self._pointout_stand = None     # station the point-out holds
        # DCE curiosity: `_interest` is the latched investigate target
        # the attention director feeds through `attend`; `curiosity_done`
        # reports how a committed peek ended so the engine can learn.
        self._interest = None           # {"point","salience","kind","cid","t"}
        self._curiosity_cid = None      # cid of the in-flight curiosity peek
        self.curiosity_done = deque(maxlen=8)   # (cid, "arrived"|"aborted")
        # V1.3: desktop spatial model — assigned by Sim (or a test) after
        # construction. Disabled/empty model => pure V1.2 spatial-agnostic
        # behavior; M7 consults it for waypoint sampling and perch/peek.
        from .spatial import SpatialModel
        self.spatial = SpatialModel(enabled=False)

    # ================= transitions =====================================
    def _enter(self, s: State, **kw):
        if s != State.PERFORM and self.maneuver is not None and \
                self.maneuver.name == "duet":
            active = self.intent_arb.active
            if s == State.RECOVER and active is not None and \
                    active.source in ("gesture_after_you", "offer") and \
                    not active.aborted and \
                    not self.keeping_space():
                deadline = self.duet.open_reply(self.t)
                if deadline is not None:
                    self._lead_wait_until = deadline
                    self._session_until = max(self._session_until, deadline + 2.0)
            # A turn is over: release the contour, including the closure
            # retained by its motion intent. Only the usual history name stays.
            self.maneuver = None
            self.intent_arb.clear()
        # Leaving PERFORM while a curiosity peek was in flight — scared,
        # path-blocked, or otherwise interrupted — is an aborted study
        # (a completed peek records "arrived" at its follow-through).
        if s != State.PERFORM and self.state == State.PERFORM and \
                self._curiosity_cid is not None:
            self.curiosity_done.append((self._curiosity_cid, "aborted"))
            self._curiosity_cid = None
        if s != self.state:
            self.log.append((self.t, f"{self.state.name}->{s.name}"))
        self.state = s
        self.t_state = 0.0
        if s != State.REST:
            # Leaving the ledge — voluntarily or not — releases the
            # surface. Re-entering REST re-derives it from geometry.
            self._ledge = None
            self._ledge_goal = None
            self._ledge_home_x = None
            self._placed_until = -1.0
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
        if s == State.REST:
            # The dream — a rest that still holds a shared line may
            # press it once, faint and warm, beside the sleeping body.
            self._dream_at = (self.t + self.rng.uniform(
                self.DREAM_MIN_S, self.DREAM_MAX_S)) \
                if self._motif is not None else -1.0
        elif self._dream_at > 0.0:
            self._dream_at = -1.0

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
            "bounce":    0.55 if room_below > 260 else 0.0,
            "spiral":    0.5 if min(room_below, room) > 220 else 0.0,
            "weave":     0.65 if room > 240 else 0.0,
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
            for in_place in ("figure8", "dive", "spiral"):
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
        if focused_cover and name in ("swoop", "arc", "dart", "corkscrew",
                                      "bounce", "weave"):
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

        # The nerve — a hand held near and calm is what an ask grows
        # from. A grab, a fast flit, or an absence resets it instantly.
        if perc.cursor_pos is not None and not self._dragging and \
                perc.cursor_speed < 700.0 and \
                perc.dist_cursor < self.p.interest_radius * 1.2:
            self._near_calm += dt
        else:
            self._near_calm = 0.0

        # ---- deterministic event delivery (V1.4.1) ---------------------
        # Drain every step: tactile/gesture stimuli latch until the next
        # decision tick — nothing depends on tick alignment anymore.
        self._update_language(pos, perc)
        self._update_duet(pos, perc)
        self._drain_events(perc)

        # ---- context evolution + stimulus event detection --------------
        self._detect_stimuli(dt, pos, perc)
        # HOME warmth: the bond lifts the comfort baseline a touch —
        # recomputed on a slow cadence; the score moves over days.
        if self.t >= self._warmth_next:
            self._warmth_next = self.t + 5.0
            h = self.home
            try:
                self.ctx.home_warmth = 0.08 * h.bond_score() \
                    if h is not None and h.enabled and not h.paused \
                    else 0.0
            except Exception:
                self.ctx.home_warmth = 0.0
        self.ctx.update(dt, self.p, perc, body, self.state.name)
        # interaction session (Stage E): sustained play keeps engagement
        # topped up — the creature stays invested while you play with it
        if self.in_session() and self.ctx.enabled:
            self.ctx.engagement = min(
                1.0, self.ctx.engagement + dt * 0.10)

        # ---- reflexes: every step, never queued behind planning -------
        self._reflex(dt, body, perc)
        # RECOVER is where the your-turn window arms — cancelling there
        # would drop the offered contour the echo still has to read.
        if self.state not in (State.WANDER, State.CURIOUS, State.RECOVER):
            self.duet.cancel()
        if self.state in (State.STARTLE, State.EVADE):
            self.remember_gesture.cancel()
            self._lead_wait_until = -1.0
            self._rally_left = 0
            self.duet.drop_offer()

        # a latched curiosity interest lives only briefly — and never
        # through a scare
        if self._interest is not None and (
                self.t - self._interest["t"] > self.INTEREST_TTL_S
                or self.state in (State.STARTLE, State.EVADE)):
            self._interest = None

        if self.t_since_decision >= self.DECISION_DT:
            self.t_since_decision = 0.0
            self._decide(body, perc)

        # Regard sees the state *after* this step's reflexes and
        # decisions, so a startle or a committed maneuver outranks a
        # glance that was only just noticed.
        it = self.intent_arb.active if self.state == State.PERFORM else None
        _anchor = self._place_ready_anchor(pos, perc)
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
            recall=self.recall_point,
            nerve=self._nerve_level(pos, perc),
            listening=self._attending_line(perc),
            ledge_goal=(None if not (
                self.state == State.REST and self._ledge is not None
                and self._ledge_goal is not None)
                else (self._ledge_goal[0], self._ledge_goal[2])),
            perch_preview=(None if _anchor is None else np.array(
                [_anchor["point"][0], _anchor["top"]], dtype=float)),
        )
        if self.regard.consume_stir():
            # Wake: one upward lift, deterministic (no rng). The light
            # has already opened; the body follows. A distant glance
            # does not reach this — Regard only stirs for a close wake.
            lift = np.array([0.0, -58.0])
            body.vel[0] += lift
            body.vel[1:] += lift * 0.45

        return self._steer(dt, body, perc, pos)

    def keeping_space(self):
        return self.p.interact and self._ilevel("gesture") > 0 and self.t < self._space_until

    def waiting_for_line(self):
        return (self.p.interact and self._ilevel("play") >= 1.0
                and not self.keeping_space() and self.t < self._lead_wait_until)

    # PERFORM intent sources that are a shared turn, not a solo flight.
    _EXCHANGE_SOURCES = frozenset(
        ("offer", "gesture_after_you", "gesture_echo", "duet"))

    def busy_embodied(self):
        """True while the body is mid-turn: a reflex (startle/evade), a
        PERFORM flight (duet, offer, echo, maneuver), a carry, an active
        remember-circle, a point-out, a held space boundary, an awaited
        line, or a live ledge perch. Layers above — the mind bridge's
        attention spring, a difference gesture, an initiative nudge —
        must yield; competing drive here would fight the motion the
        brain already committed to."""
        return (
            self.state in (State.STARTLE, State.EVADE, State.PERFORM)
            or self._dragging
            or self.keeping_space()
            or self.duet.listening
            or self.waiting_for_line()
            or self.remember_gesture.active
            or self._pointout_mark is not None
            or (self.state == State.REST and self._ledge is not None)
        )

    def exchange_open(self):
        """True while a shared turn is open — the social half of
        `busy_embodied`. A traded line (duet listening, an awaited reply,
        an offer/echo/duet flight), a held space boundary, a mark being
        shown or circled, a point-out, a drag, or a flinch asks every
        outward channel to hold its tongue at once. Ordinary perches and
        spontaneous maneuvers stay open — a resting creature may still
        be spoken to."""
        it = self.intent_arb.active if self.state == State.PERFORM else None
        return (
            self.state in (State.STARTLE, State.EVADE)
            or self._dragging
            or self.keeping_space()
            or self.duet.listening
            or self.waiting_for_line()
            or self.remember_gesture.active
            or (self.glass is not None
                and self.glass.shared_target() is not None)
            or self._pointout_mark is not None
            or (self.state == State.PERFORM and (
                (it is not None
                 and it.source in self._EXCHANGE_SOURCES)
                or (self.maneuver is not None
                    and self.maneuver.name == "duet")))
        )

    def attend(self, point, salience, mode, kind="", cid="") -> bool:
        """Curiosity attention hook (DCE §10): a `glance` saccade, a
        held `study` (~2.5 s), or an `investigate` latch the director
        may later spend a peek on. Consumes no rng — the latched
        interest only competes inside `_score_beats`, and only while
        it is fresh."""
        if not (self.ctx.enabled and self.regard.enabled):
            return False
        if (self.busy_embodied() or self.keeping_space()
                or self.exchange_open() or self._dragging
                or self.state in (State.STARTLE, State.EVADE)):
            return False
        p = np.asarray(point, dtype=float).reshape(-1)
        if p.shape[0] < 2 or not np.isfinite(p[:2]).all():
            return False
        p = p[:2].copy()
        sal = float(np.clip(salience, 0.0, 1.0))
        if mode == "glance":
            self.regard.notice(p, self.t, sal)
            return True
        if mode == "study":
            self.regard.study(p, self.t, self.t + 2.5, sal)
            return True
        if mode == "investigate":
            self._interest = {"point": p, "salience": sal,
                              "kind": str(kind), "cid": str(cid),
                              "t": self.t}
            self.regard.notice(p, self.t, sal)
            return True
        return False

    def _investigate_urge(self) -> float:
        """Utility of spending the latched curiosity interest right
        now — the same number `_score_beats` publishes as
        beats["investigate"]. 0 when nothing is latched or fresh."""
        it = self._interest
        if it is None or self.t - it["t"] > self.INTEREST_TTL_S:
            return 0.0
        sal = float(it["salience"])
        return (0.25 + 0.55 * sal * self.p.curiosity) * \
            self.ctx.comfort_factor() * self.ctx.habit("curiosity")

    def stage(self, maneuver, *, source="scene") -> bool:
        """Director seam (the Den's scene/recall, tests): fly a
        caller-built maneuver through the same PERFORM pipeline the
        brain's own commits use — orient, anticipation, intent arbiter,
        history. Returns False (never raises) while a reflex or a
        committed flight owns the body, while a shared moment is open,
        or when the swept path is window-blocked. A maneuver on the
        runway (orient/anticipate) yields to the staged one, exactly
        as it would to a placement. Consumes no rng of its own — the
        maneuver arrives fully built."""
        s = self.state
        it = self.intent_arb.active
        prep = s == State.PERFORM and it is not None and \
            it.phase in ("orient", "anticipate")
        if s in (State.STARTLE, State.EVADE):
            return False
        if s == State.PERFORM and not prep:
            return False
        if self._dragging or self.keeping_space() or \
                self.duet.listening or self.waiting_for_line() or \
                self.remember_gesture.active or \
                self._pointout_mark is not None:
            return False
        try:
            if not self._path_ok(maneuver):
                return False
        except Exception:
            pass                    # advisory only — never block on a fault
        if prep:
            self._abort_intent("stage")
        self.t_since_maneuver = 0.0
        self.history.append(maneuver.name)
        self._enter(State.PERFORM, maneuver=maneuver, source=source)
        return self.state == State.PERFORM

    def cancel_stage(self, maneuver):
        """Release just the caller's own staged flight, never a newer intent."""
        if maneuver is not None and self.maneuver is maneuver:
            self._abort_intent("stage_closed")

    def _update_language(self, pos, perc):
        if not self.p.interact or self._ilevel("gesture") <= 0:
            self._space_until = self._lead_wait_until = -1.0
        quiet = self.state in (State.WANDER, State.CURIOUS, State.REST, State.RECOVER)
        eligible = (self.p.interact and self._ilevel("gesture") > 0 and quiet
                    and perc.contact not in ("touch", "near") and not perc.lmb_down)
        targets = [] if self.glass is None else self.glass.gesture_targets(pos)
        mark = self.remember_gesture.update(
            self.t, perc.cursor_pos, pos, targets,
            eligible=eligible and not self.keeping_space())
        if self.remember_gesture.active:
            self.duet.cancel()
            self._circle_accum = 0.0
            self._gesture_buf.clear()
            self.regard.notice(self.remember_gesture.focus, self.t, salience=0.9)
        if mark is not None:
            self._gesture_buf.clear()
            self.events.post("gesture_remember", self.t, source="cursor",
                             target_id=mark, priority=PRI_GESTURE, ttl=0.6)
        if self.space_gesture.update(
                self.t, perc.cursor_pos, pos,
                eligible=eligible and not self.remember_gesture.active
                and self.state in (State.WANDER, State.CURIOUS)
                and perc.dist_cursor < self.p.interest_radius * 0.95
                and not self.keeping_space()):
            self.events.post("gesture_space", self.t, pos=perc.cursor_pos,
                             source="cursor", priority=PRI_GESTURE, ttl=0.6)
        if self.glass is not None and not self.keeping_space():
            focus = self.glass.shared_target()
            if focus is not None:
                self.regard.notice(focus, self.t, salience=0.95)
        if self.waiting_for_line():
            if (perc.cursor_pos is None or perc.lmb_down or perc.contact == "touch"
                    or perc.dist_cursor > self.p.interest_radius * 1.6):
                self._lead_wait_until = -1.0
            else:
                self.regard.notice(perc.cursor_pos, self.t, salience=0.75)

    def _update_duet(self, pos, perc):
        # The echo: while the hand's turn is owed, its contour is the
        # answer to the offered line — loops mean "my reply", not a new
        # invitation, so the listening reader stays out of the window.
        if self.waiting_for_line():
            score = self.duet.update_echo(self.t, perc.cursor_pos, pos)
            if score is not None:
                quality = float(np.clip(
                    1.0 - score / self.ECHO_MAX_SCORE, 0.0, 1.0))
                self.events.post("gesture_echo", self.t,
                                 pos=perc.cursor_pos, source="duet",
                                 priority=PRI_GESTURE, ttl=0.6,
                                 confidence=quality)
            return
        reach = 1.15 if self.duet.listening and self.duet.confirmed else 0.85
        eligible = (self.p.interact and self._ilevel("play") >= 1.0
                    and not self.keeping_space() and not self.remember_gesture.active
                    and self.state in (State.WANDER, State.CURIOUS)
                    and perc.contact not in ("touch", "near")
                    and not perc.lmb_down
                    and perc.dist_cursor < self.p.interest_radius * reach
                    and self.ctx.comfort >= 0.45 and self.ctx.can_perform())
        outcome = self.duet.update(self.t, perc.cursor_pos, eligible=eligible, center=pos)
        if self.duet.listening:
            self.regard.notice(perc.cursor_pos, self.t, salience=0.90)
        if outcome is not None:
            self.events.post(
                {"ready": "gesture_duet", "lead": "gesture_after_you",
                 "fallback": "gesture_circle"}[outcome],
                self.t, pos=perc.cursor_pos, source="duet",
                priority=PRI_GESTURE, ttl=0.6)

    def _feel(self):
        """How the creature is doing, folded to 0..1 — the voice's color."""
        return float(np.clip(
            0.30 * self.ctx.energy + 0.40 * self.ctx.comfort
            + 0.30 * self.ctx.arousal, 0.0, 1.0))

    def _speak(self, kind, *, phrase=None, tempo=1.0, ambient=False,
               motif_age=0.0, mark_kind=None, fact=None, label=None,
               mark_id=None, pos=None):
        """Emit an utterance intent; the app decides whether it is heard.

        `ambient` marks a call the creature started uninvited — it meets
        the stricter room-reading bar even when its kind is normally an
        answer. `mark_kind` and `fact` let a call speak for the mark it
        names: the voice tints it with the memory's color, and the app
        can show what was remembered. `label`, `mark_id`, and `pos`
        point back at the mark itself so the glass can keep the spoken
        memory answerable and a whisper can land beside it."""
        ut = {
            "kind": kind, "phrase": phrase,
            "tempo": float(np.clip(tempo, 0.6, 1.6)),
            "feel": self._feel(), "t": self.t,
            "motif_age": float(max(0.0, motif_age))}
        if ambient:
            ut["ambient"] = True
        if mark_kind is not None:
            ut["mark_kind"] = str(mark_kind)[:40]
        if fact:
            ut["fact"] = str(fact)[:180]
        if label:
            ut["label"] = str(label)[:80]
        if mark_id is not None:
            try:
                ut["mark_id"] = int(mark_id)
            except (TypeError, ValueError):
                pass
        if pos is not None:
            try:
                px, py = float(pos[0]), float(pos[1])
            except (TypeError, ValueError, IndexError):
                pass
            else:
                if math.isfinite(px) and math.isfinite(py):
                    ut["pos"] = (px, py)
        self.utterances.append(ut)

    def _keep_motif(self, phrase):
        """A line traded faithfully becomes the session's motif."""
        self._motif = phrase
        self._motif_at = self.t

    def _recall_motif(self):
        """The line last traded faithfully returns — varied, sometimes.

        When the hand hands the lead over, a remembered contour may come
        round again in a new voice instead of a fresh invention. Comfort
        and expressiveness raise the odds; each recall habituates, so the
        motif stays a return, not a loop. Age cools it: the longer the
        line has rested the rarer the return — but when it does come
        back it comes back truer, varying less the older it is.
        Detection consumed no rng — the roll lives here, where a choice
        always did.
        """
        if self._motif is None:
            return None
        age = 0.0 if self._motif_at <= -1e8 else \
            max(0.0, self.t - self._motif_at)
        p_motif = (0.25 + 0.35 * self.p.expressiveness) * \
            self._ilevel("gesture") * \
            (0.5 + 0.5 * self.ctx.comfort) * self.ctx.habit("motif") * \
            math.exp(-age / 700.0)
        if self.rng.random() >= p_motif:
            return None
        return vary_phrase(self.rng, self._motif,
                           faithful=min(1.0, age / 540.0))

    def _answer_duet(self, pos, perc, *, lead=False):
        if lead:
            if not self.duet.take_lead(self.t):
                return False
            phrase = None
        else:
            phrase = self.duet.take(self.t)
            if phrase is None:
                return False
        if self.keeping_space() or self.state not in (State.WANDER, State.CURIOUS):
            return False
        if self._ilevel("play") < 1.0 or not self.ctx.can_perform() or \
                self.ctx.comfort < 0.45 or self.t_since_maneuver <= 1.5:
            return False
        if lead:
            phrase = self._recall_motif()
            recalled = phrase is not None
            if phrase is None:
                phrase = invent_phrase(self.rng)
            self._rally_left = self.RALLY_MAX   # a fresh lead can chain
            ok = self._fly_phrase(pos, perc, phrase,
                                  source="gesture_after_you", motif=recalled)
            if ok and recalled:
                self.ctx.note_event("motif", self.MOTIF_NOTE, self.t)
            return ok
        if self._fly_phrase(pos, perc, phrase, source="gesture_duet"):
            # The hand's line, faithfully traded, is the session's motif.
            self._keep_motif(phrase)
            self._home_note("note_duet")
            self._life("duet", motif=getattr(phrase, "points", None))
            return True
        return False

    def _fly_phrase(self, pos, perc, phrase, *, source, riff=False,
                    motif=False, tempo=1.0):
        """Fly a contour as an offer; RECOVER re-arms the hand's turn."""
        self._lead_wait_until = -1.0
        if source in ("gesture_after_you", "offer"):
            self.duet.note_offered(phrase, self.t, riff=riff, motif=motif)
        # Fit the stage, then test user-window coverage. Uniform shrinking
        # preserves what the hand drew; a blocked stage earns only a look.
        for shrink in (1.0, 0.70, 0.45):
            m = phrase.maneuver(pos, self.region, self.p.size_scale, shrink)
            if m is not None and self._path_ok(m, samples=49):
                self._intent_seq.clear()
                self.t_since_maneuver = 0.0
                self.energy_debt += 0.65
                self.ctx.spend_energy(0.08)
                self.ctx.note_event("maneuver", 0.4, self.t)
                self.history.append(m.name)
                self._enter(State.PERFORM, maneuver=m, source=source)
                # The ghost: the traded line stays faintly legible on
                # the glass for as long as the flight and the wait.
                if self.glass is not None:
                    pts = np.array([m.target(u)
                                    for u in np.linspace(0.0, 1.0, 33)])
                    self.glass.press_trace(pts, self.t, warm=motif, phrase=phrase)
                # The line is the melody: a flown contour sings, paced
                # as the phrase itself was drawn. A creature-started
                # offer sings ambiently — the hand did not ask for it.
                self._speak("melody", phrase=phrase,
                            tempo=tempo, ambient=(source == "offer"),
                            motif_age=max(0.0, self.t - self._motif_at)
                            if motif and self._motif_at > -1e8 else 0.0)
                return True
        self.regard.notice(perc.cursor_pos, self.t, salience=0.8)
        # Nothing flew, so nothing is owed — a noted offer must not
        # linger where no your-turn window will ever read it.
        if source == "gesture_after_you":
            self.duet.drop_offer()
        return False

    def _accept_space(self, perc):
        self._space_until = self.t + 30.0
        self._space_target = None
        self._space_next_plan = -1.0
        self._lead_wait_until = self._session_until = -1.0
        self._session_focus = None
        self._fetch_until = self._welcome_t = -1.0
        self._pointout_stand = None
        self._intent_seq.clear()
        self.duet.cancel()
        self.duet.drop_offer()
        self._rally_left = 0
        self.remember_gesture.cancel()
        self.regard.notice(perc.cursor_pos, self.t, salience=0.85)
        self._speak("sigh")
        if self.state == State.PERFORM and self.intent_arb.active is not None and \
                self.intent_arb.active.phase in ("orient", "anticipate"):
            self._abort_intent("give_space")
        if self.state == State.CURIOUS:
            self._enter(State.WANDER)

    def _space_drive(self, body, perc):
        damping = -body.vel[0] * 4.0
        if perc.cursor_pos is None:
            return damping
        distance = float(np.linalg.norm(body.center - perc.cursor_pos))
        gap = max(360.0, self.p.preferred_distance * 2.1)
        if distance >= gap:
            return damping
        if self.t >= self._space_next_plan:
            self._space_next_plan = self.t + 0.35
            self._space_target = None
            start = body.center.copy()
            for end in retreat_paths(start, perc.cursor_pos, self.region, self.p.size_scale):
                m = st.Maneuver("space", 1.0, _fn=lambda u, a=start, b=end: a + (b - a) * u)
                if self._path_ok(m, samples=49):
                    self._space_target = end
                    break
        if self._space_target is None:
            return damping
        return st.arrive(body.center, body.vel[0], self._space_target,
                         cruise=190.0, slow_radius=120.0, gain=4.5, max_accel=2200.0)

    # ---- hearing -------------------------------------------------------
    def hear(self, kind, intensity=0.6, pos=None) -> bool:
        """An audible cue reaches the felt state and the event bus.

        Detection lives in the ears; this is the *felt* half — the same
        shift a gesture would cause, minus the rng (hearing must never
        perturb the maneuver stream). `pos` is where the sound most
        plausibly came from (usually the hand); it only steers the gaze,
        never the body's safety math. What the sound earns downstream —
        a look, a hop, a dance — is decided through the normal event
        pathway, gated by `p.interact` like every other invitation.
        """
        if kind not in HEARD_KINDS:
            return False
        inten = float(np.clip(intensity, 0.0, 1.0))
        if inten <= 0.0:
            return False
        h = self.ctx.habit("sound")
        # A beat is texture, not a stimulus — it still counts toward
        # habituation (the groove settles), just at a fraction of the
        # weight a deliberate cue carries.
        self.ctx.note_event(
            "sound", (0.25 if kind == "beat" else 0.9) * inten, self.t)
        if self.ctx.enabled:
            if kind in ("shh", "sleep", "hum", "somber"):
                # Settling sounds pull arousal down and comfort up — a
                # lullaby, not a stimulus. A sad word settles the same
                # way, minus the comfort.
                self.ctx.arousal = max(0.0, self.ctx.arousal - 0.10 * inten)
                if kind != "somber":
                    self.ctx.comfort = min(
                        1.0, self.ctx.comfort + 0.06 * inten)
            elif kind in ("clap", "hostile", "unease"):
                # A bang — or an ugly word — lands like a poke through
                # the air: arousal up, comfort down a touch.
                self.ctx.arousal = min(
                    1.0, self.ctx.arousal + 0.20 * inten * h)
                self.ctx.comfort = max(
                    0.0, self.ctx.comfort - 0.04 * inten)
            elif kind == "beat":
                # Each hit keeps the groove inside — a light touch on
                # arousal rather than a fresh stimulus each half second.
                self.ctx.arousal = min(
                    1.0, self.ctx.arousal + 0.02 * inten * h)
                self.ctx.engagement = min(
                    1.0, self.ctx.engagement + 0.01 * inten)
            else:
                self.ctx.arousal = min(
                    1.0, self.ctx.arousal + 0.10 * inten * h)
                self.ctx.engagement = min(
                    1.0, self.ctx.engagement + 0.10 * inten)
                if kind in ("laugh", "call", "praise", "warmth", "music"):
                    self.ctx.comfort = min(
                        1.0, self.ctx.comfort + 0.05 * inten)
        pt = None
        if pos is not None:
            try:
                cand = np.asarray(pos, dtype=np.float64).reshape(-1)
                if cand.shape[0] >= 2 and np.isfinite(cand[:2]).all():
                    pt = cand[:2].copy()
            except (TypeError, ValueError):
                pt = None
        if pt is not None:
            self.regard.notice(pt, self.t,
                               salience=0.55 * inten * max(h, 0.3))
        # A beat is perishable — answering one a half second late is
        # just dancing off-time. Everything else keeps the usual latch.
        ttl = 0.35 if kind == "beat" else 0.6
        self.events.post("heard_" + kind, self.t, pos=pt, source="ears",
                         confidence=inten, priority=PRI_GESTURE, ttl=ttl)
        return True

    # ---- event delivery ------------------------------------------------
    def _drain_events(self, perc: Percept) -> None:
        """Move bus events into latches + note habituation immediately.

        Dedup + expiry: only the freshest unexpired event per kind is
        held; noting stimuli at drain time keeps the context accurate
        even when the next decision tick is far away.
        """
        got_poke = False
        for ev in self.events.drain(self.t):
            if self.learning_capture:
                from ..learning.model import INTERACTIONS
                # Opt-in side channel: kinds and event ids only — never
                # cursor samples, never audio features. Cursor/user and
                # duet sources carry the tactile vocabulary; the ears
                # source carries deliberate audible cues only.
                if ev.kind in INTERACTIONS and (
                        ev.source in ("cursor", "user", "duet")
                        or (ev.source == "ears"
                            and ev.kind.startswith("heard_"))):
                    self.learning_events.append((ev.eid, ev.kind, ev.t))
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
            elif ev.kind.startswith(("gesture_", "heard_")):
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

        # ---- the welcome (reaching out) -------------------------------
        # The hand's absence is measured per episode: `user_idle_s` only
        # falls when real input returns, so a peak that crossed the
        # threshold and then collapsed is a homecoming — noticed once,
        # then the count starts over. The look happens here; the body's
        # answer waits for the planning tick. No rng — detection never
        # perturbs the simulation's random stream.
        if perc.user_idle_s >= self._idle_peak:
            self._idle_peak = float(perc.user_idle_s)
        elif perc.user_idle_s < 4.0:
            if self._idle_peak >= max(120.0, self.p.rest_after_idle * 0.5):
                h = self.ctx.habit("return")
                self.ctx.note_event("return", 0.8, self.t)
                if perc.cursor_pos is not None:
                    self.regard.notice(perc.cursor_pos, self.t,
                                       salience=0.9 * h)
                self._welcome_t = self.t
                # a homecoming noticed — the bond grows whether or
                # not the body is free to wave
                self._home_note("note_return")
                self._life("homecoming")
            self._idle_peak = 0.0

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

        if near and perc.cursor_pos is not None and not self.remember_gesture.active:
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
                    # Half a turn earns stillness and a listening gaze.
                    # It cannot earn a dance until the full invitation.
                    # While the hand's turn is owed, its loops answer the
                    # offered line — they are read by the echo, never by
                    # the invitation path.
                    if abs(self._circle_accum) >= 0.9 * math.pi and \
                            self._ilevel("play") >= 1.0 and self.state in \
                            (State.WANDER, State.CURIOUS) and \
                            not self.waiting_for_line():
                        if self.duet.invite(self.t, confirmed=False):
                            self._lead_wait_until = -1.0
                    if abs(self._circle_accum) >= 1.6 * math.pi:
                        turns = abs(self._circle_accum) / (2 * math.pi)
                        self._circle_accum = 0.0
                        if not self.waiting_for_line():
                            h = self.ctx.habit("circle")
                            self.ctx.arousal = min(1.0, self.ctx.arousal + 0.18 * h)
                            self.ctx.engagement = min(
                                1.0, self.ctx.engagement + 0.22 * h)
                            self.ctx.comfort = min(1.0, self.ctx.comfort + 0.08)
                            if self._ilevel("play") >= 1.0 and self.state in \
                                    (State.WANDER, State.CURIOUS):
                                self.duet.invite(self.t)
                            self.events.post(
                                "gesture_circle", self.t, pos=perc.cursor_pos,
                                source="cursor", priority=PRI_GESTURE,
                                ttl=0.6, confidence=min(1.0, turns / 1.2))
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
            # shape gestures: the recent path (in body-relative coords,
            # so the creature's own drift doesn't read as a word) is
            # scanned for back-and-forth motion an angular accumulator
            # can't express — near, it means a wave; far, a beckon.
            self._gesture_buf.append(
                (self.t, float(perc.cursor_pos[0] - pos[0]),
                 float(perc.cursor_pos[1] - pos[1])))
            while self._gesture_buf and \
                    self._gesture_buf[0][0] < self.t - 1.6:
                self._gesture_buf.popleft()
            kind = self._classify_cursor_gesture(perc)
            if kind is not None:
                self._gesture_buf.clear()
                self._gesture_rearm_t = self.t + 1.2
                stim = "wave" if kind == "gesture_wave" else "beckon"
                self.ctx.note_event(stim, 0.9, self.t)
                self.events.post(kind, self.t, pos=perc.cursor_pos,
                                 source="cursor", priority=PRI_GESTURE,
                                 ttl=0.6)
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
                    perc.contact in ("touch", "near") and \
                    perc.cursor_vel[1] < -160.0 and \
                    cy > pos[1] + 30.0 and \
                    abs(cx - pos[0]) < 100.0 * self.p.size_scale and \
                    self.t - self._scoop_t > 1.0:
                self._scoop_t = self.t
                self.events.post("gesture_scoop", self.t,
                                 pos=perc.cursor_pos,
                                 priority=PRI_GESTURE, ttl=0.6)
            # drag: button held on the skin while moving = grabbed.
            # A genuine grab stays latched while the button stays held
            # and the skin stays touched — a pause in the motion pauses
            # the pull but not the carry, so a slow finish still counts
            # as a release (and can read as a placement).
            dragging = perc.lmb_down and touch and \
                perc.cursor_speed > 50.0
            if dragging and not self._dragging:
                self._drag_hold = 0.0
                self._drag_calm = 0.0
                self.events.post("gesture_drag", self.t,
                                 pos=perc.cursor_pos,
                                 priority=PRI_GESTURE, ttl=0.6)
            elif self._dragging and not (perc.lmb_down and touch):
                # released (or slipped off) — freedom!
                if not perc.lmb_down and \
                        self._drag_hold >= self.PLACE_HOLD_S and \
                        self._drag_calm >= self.PLACE_CALM_S and \
                        perc.cursor_speed < self.PLACE_SPEED and \
                        self._place_perch(
                            perc.cursor_pos if perc.cursor_pos is not None
                            else pos) is not None:
                    # The tuck-in: a slow release above a real ledge is a
                    # placement — a different word from slipping free.
                    self.events.post("gesture_place", self.t,
                                     pos=perc.cursor_pos,
                                     priority=PRI_GESTURE, ttl=0.6)
                else:
                    self.events.post("gesture_release", self.t,
                                     pos=perc.cursor_pos,
                                     priority=PRI_GESTURE, ttl=0.6)
                # A fast release is a throw: the hand let go mid-swing.
                # The launch velocity rides to the reflex pass so the
                # fling is not queued behind a planning tick; the game
                # itself is armed when the event is consumed.
                if perc.cursor_vel is not None and \
                        perc.cursor_speed > self.THROW_SPEED:
                    self._throw_vel = np.asarray(
                        perc.cursor_vel, dtype=float).copy()
                    self.ctx.note_event("throw", 0.7, self.t)
                    self.events.post("gesture_throw", self.t,
                                     pos=perc.cursor_pos,
                                     priority=PRI_GESTURE, ttl=0.6)
            self._dragging = bool(dragging) or \
                (self._dragging and perc.lmb_down and touch)
            if self._dragging:
                self._drag_hold += dt
                if perc.cursor_speed < self.PLACE_SPEED * 1.4:
                    self._drag_calm += dt
                else:
                    self._drag_calm = 0.0
        else:
            self._pet_hold = 0.0
            self._pet_fired = False
            self._gesture_buf.clear()
            if self._dragging:
                self.events.post("gesture_release", self.t,
                                 priority=PRI_GESTURE, ttl=0.6)
            self._dragging = False
            self._drag_hold = 0.0
            self._drag_calm = 0.0

    def _classify_cursor_gesture(self, perc: Percept):
        """Read the buffered cursor path for a back-and-forth word.
        One detector, two meanings, separated by distance:

            near  an oscillation at the creature is a greeting
                  -> "gesture_wave"  (it waves back)
            far   the same back-and-forth across the room is a call
                  -> "gesture_beckon"  (it flies over)

        "Oscillating" means the path keeps reversing along one screen
        axis — three or more legs that actually travelled — and covers
        far more ground than it nets, so a straight pass or a drifting
        hover never reads as a word. The gesture's *place* is the
        center of the box the path drew — once three real legs exist
        both extremes were visited, so the midpoint is phase-robust —
        and a swing that crosses the boundary mid-wobble can't flicker
        between words.
        Circles are the swirl accumulator's domain: while a real orbit
        is building (`_circle_accum`), shape reading stays out of its
        way — a swirl's back-and-forth cancels itself there and must
        not double as a wave. Skin contact is pet/drag domain and a
        >2400 px/s flick is a jerk, not a word. Pure geometry: no rng,
        so detection can never perturb the simulation's random stream."""
        if self.remember_gesture.active or perc.lmb_down or \
                perc.contact == "touch" or perc.cursor_speed > 2400.0:
            return None
        if abs(self._circle_accum) > 0.6:
            return None
        buf = self._gesture_buf
        if len(buf) < 10 or self.t < self._gesture_rearm_t:
            return None
        if buf[-1][0] - buf[0][0] < 0.40:
            return None
        xs = [b[1] for b in buf]
        ys = [b[2] for b in buf]
        path = 0.0
        for i in range(1, len(buf)):
            path += math.hypot(buf[i][1] - buf[i - 1][1],
                               buf[i][2] - buf[i - 1][2])
        net = math.hypot(xs[-1] - xs[0], ys[-1] - ys[0])
        if path < max(3.0 * net, 240.0):
            return None                    # travel, not oscillation
        rev = max(_count_reversals(xs, 22.0), _count_reversals(ys, 22.0))
        span = max(max(xs) - min(xs), max(ys) - min(ys))
        if rev < 3 or span < 90.0:
            return None
        mid_r = math.hypot((max(xs) + min(xs)) * 0.5,
                           (max(ys) + min(ys)) * 0.5)
        r = float(self.p.interest_radius)
        # a dead zone between the two ranges keeps the same motion from
        # flickering between "hi" and "come here" at the boundary
        if mid_r <= r * 0.95:
            return "gesture_wave"
        if r * 1.05 <= mid_r <= r * 2.2:
            return "gesture_beckon"
        return None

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
        # response* is the gated part). Delivered as a velocity kick on
        # the core: body.force is re-zeroed at the top of every
        # body.step, so a force added here would never integrate.
        if self._dragging and perc.cursor_pos is not None:
            pull = perc.cursor_pos - pos
            body.vel[0] += pull * 28.0 * dt
            if self.ctx.enabled:
                self.ctx.arousal = min(
                    1.0, self.ctx.arousal + dt * 0.35)
        # a flung release keeps its physics: same-step launch along the
        # hand's last velocity. The boost is a playground response, so it
        # scales with the gesture level like every other answer — the
        # drag's own momentum is untouched either way.
        if self._throw_vel is not None:
            vel = self._throw_vel
            self._throw_vel = None
            gm = self._ilevel("gesture")
            if p.interact and gm > 0.0:
                n = float(np.linalg.norm(vel))
                if n > 1.0:
                    body.impulse(vel / n * min(n * 0.55, 780.0) * gm)
                    if self.ctx.enabled:
                        self.ctx.arousal = min(
                            1.0, self.ctx.arousal + 0.15 * gm)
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
                self._speak("yip")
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

    def _commit_invite(self, pos, perc) -> bool:
        """The invitation — a shy venture to a standoff near the hand:
        approach, hold a beat, withdraw. A `peek` is exactly that move;
        the standoff point just tells it where "over" is. An attempt that
        can't fly still rests — the cooldown is spent either way."""
        d = perc.cursor_pos - pos
        n = float(np.linalg.norm(d))
        if n < 1.0:
            return False
        standoff = perc.cursor_pos - d / n * self.p.preferred_distance * 0.85
        self._invite_t = self.t
        try:
            m = st.REGISTRY["peek"](pos, self.rng, self.region,
                                    scale=self.p.size_scale, at=standoff)
        except Exception:
            return False
        if not self._path_ok(m):
            return False
        self.t_since_maneuver = 0.0
        self.energy_debt += 0.5
        self.ctx.spend_energy(0.06)
        self.ctx.note_event("maneuver", 0.3, self.t)
        self.history.append(m.name)
        self._speak("coo")
        self._enter(State.PERFORM, maneuver=m, source="invite")
        return True

    def _commit_investigate(self, pos, perc) -> bool:
        """Spend the latched curiosity interest on a peek: approach to
        a stand point offset toward the body, hold a beat (longer on
        strong targets), withdraw. The latch is consumed on commit —
        the engine hears the outcome through `curiosity_done`."""
        it = self._interest
        if it is None:
            return False
        target = np.asarray(it["point"], dtype=float)
        toward = pos - target
        n = float(np.linalg.norm(toward))
        if n < 1.0:
            toward, n = np.array([0.0, -1.0]), 1.0
        stand = target + toward / n * max(90.0, 70.0 * self.p.size_scale)
        stand = np.asarray(
            self.region.project_inside(stand[0], stand[1], 60.0),
            dtype=float)
        sp = self._sp()
        if sp is not None and self.p.spatial_avoid:
            # stand in free space — a target under a window is studied
            # from its edge
            fx, fy = sp.nearest_free(stand[0], stand[1], radius=45.0)
            stand = np.asarray((fx, fy), dtype=float)
        sal = float(it["salience"])
        try:
            m = st.REGISTRY["peek"](pos, self.rng, self.region,
                                    scale=self.p.size_scale, at=stand,
                                    stay=sal >= 0.7)
        except Exception:
            return False
        if not self._path_ok(m):
            return False
        cid = it["cid"]
        self._interest = None
        self.t_since_maneuver = 0.0
        self.energy_debt += 0.5
        self.ctx.spend_energy(0.04)
        self.ctx.note_event("curiosity", 0.5, self.t)
        self.history.append(m.name)
        self.regard.notice(target, self.t, sal)
        self._curiosity_cid = cid
        self._enter(State.PERFORM, maneuver=m, source="curiosity")
        return True

    def _commit_offer(self, pos, perc) -> bool:
        """The offer — the creature opens the exchange itself: a line
        it invented, or the remembered shared line, flown for the hand
        and followed by the same your-turn wait any After you earns.
        A stage that cannot fit the question spends only a short pause
        — the ask never really happened."""
        phrase = self._recall_motif()
        recalled = phrase is not None
        if phrase is None:
            phrase = invent_phrase(self.rng)
        self._rally_left = self.RALLY_MAX
        if not self._fly_phrase(pos, perc, phrase, source="offer",
                                motif=recalled):
            self._offer_t = self.t - self.OFFER_CD + 25.0
            return False
        self._offer_t = self.t
        self._pointout_t = self.t        # a flown line answers the urge
        self.ctx.note_event("offer", 0.55, self.t)
        if recalled:
            self.ctx.note_event("motif", self.MOTIF_NOTE, self.t)
        self._extend_session(perc.cursor_pos)
        return True

    # ---- the tuck-in (Catch & Carry) ---------------------------------
    def _place_perch(self, pos):
        """A real ledge within reach of the hand's release point."""
        sp = self._sp()
        if sp is None or not self.p.spatial_avoid or pos is None:
            return None
        return sp.perch_anchor(
            float(pos[0]), float(pos[1]),
            max_dist=self.PLACE_RADIUS * max(0.7, float(self.p.size_scale)),
            region=self.region)

    def _place_ready_anchor(self, pos, perc):
        """The ledge the hand is about to offer, or None. The same gates
        the release check uses — drag latched, hold plus mostly-calm
        timing met, hand slow — answered while the button is still down
        so gaze, somatics and snapshots can telegraph the tuck-in."""
        if pos is None or perc is None or not self._dragging:
            return None
        if not self.p.interact or self._ilevel("gesture") <= 0:
            return None
        if self._drag_hold < self.PLACE_HOLD_S or \
                self._drag_calm < self.PLACE_CALM_S * 0.5 or \
                perc.cursor_speed >= self.PLACE_SPEED:
            return None
        return self._place_perch(
            perc.cursor_pos if perc.cursor_pos is not None else pos)

    def _commit_place(self, pos, perc, ev) -> bool:
        """The tuck-in: set the creature on the ledge the hand chose.

        The glide to the anchor is steering, not teleportation — the
        REST arrive carries the body down to the ledge, and once it
        stands on the surface the ledge layer takes over. A committed
        flight stays protected; an intention on the runway yields, and
        so does a lightweight point-out approach."""
        s = self.state
        it = self.intent_arb.active
        prep = s == State.PERFORM and it is not None and \
            it.phase in ("orient", "anticipate")
        if s in (State.STARTLE, State.EVADE):
            return False
        if s == State.PERFORM and not prep and \
                not (it is not None and it.source == "pointout"):
            return False
        at = ev.pos if ev.pos is not None else perc.cursor_pos
        anchor = self._place_perch(at if at is not None else pos)
        if anchor is None:
            return False
        point = anchor["point"]
        if not self.region.contains(float(point[0]), float(point[1]), 30.0):
            return False
        if s == State.PERFORM:
            self._abort_intent("place")
        self.waypoint = np.asarray(point, dtype=float).copy()
        self._perch_y = float(anchor["top"])
        self._ledge = {"kind": anchor["kind"], "rect": anchor["rect"],
                       "top": float(anchor["top"]),
                       "interval": anchor["interval"]}
        self._ledge_home_x = float(point[0])
        self._ledge_goal = None
        self._ledge_next = -1.0
        self._placed_until = self.t + self.PLACED_STAY_S
        self._life("placement")
        self._enter(State.REST)
        # The settle: felt, then heard — a small press into the surface
        # and a contented sound. The haunt remembers where the hand
        # put it, through the same bounded map passive rests use.
        self.ctx.comfort = min(1.0, self.ctx.comfort + 0.05)
        self.ctx.engagement = min(1.0, self.ctx.engagement + 0.10)
        if self.regard.enabled:
            self.regard.settled_at(self.waypoint, 0.55)
        self._speak("purr")
        return True

    def _release_wiggle(self, ev, pos, gm, body):
        # slipped free: a wiggle away, scaled by how much the
        # creature enjoyed the grab
        if ev.pos is not None:
            away = pos - ev.pos
            n = float(np.linalg.norm(away)) or 1.0
            self._speak("coo", tempo=1.2)
            body.impulse(away / n * self.rng.uniform(90, 160)
                         * gm + np.array([0.0, -50.0 * gm]))

    # ---- the ledge (Ledge Walking & Peeking) --------------------------
    def _ledge_update(self, body, pos):
        """Follow the surface under a perched rest: a window top edge or
        a bottom taskbar strip, re-derived from the spatial model every
        step. Moving windows carry the rest point; a vanished surface
        quietly ends the ledge — never a crash, never a teleport."""
        if self.state != State.REST:
            return None
        sp = self._sp()
        if sp is None or not self.p.spatial_avoid:
            self._ledge = None
            return None
        ring = float(getattr(getattr(body, "p", None),
                             "ring_radius", 52.0) or 52.0)
        # an acquired ledge tolerates the surface rising — a window
        # dragged upward carries its perch between spatial polls
        hit = sp.ledge_at(float(pos[0]), float(pos[1]),
                          grab=max(64.0, ring * 0.9),
                          up_grab=36.0 if self._ledge is not None
                          else 8.0,
                          region=self.region)
        if not isinstance(hit, dict):
            if self._ledge is not None:
                self._ledge = None
                self._ledge_goal = None
                self._ledge_home_x = None
                self.waypoint = None          # re-pick a resting place
                self._perch_y = None
            return None
        if self._ledge is None:
            self._ledge_home_x = float(pos[0])
        elif hit["kind"] == self._ledge["kind"]:
            # a surface carried sideways takes its perch with it — the
            # home spot and any walk goal translate with the ledge
            dx = float(hit["interval"][0]) - \
                float(self._ledge["interval"][0])
            if 0.0 < abs(dx) < 400.0:
                if self._ledge_home_x is not None:
                    self._ledge_home_x = float(self._ledge_home_x) + dx
                if self._ledge_goal is not None:
                    gx, until, gkind = self._ledge_goal
                    self._ledge_goal = (gx + dx, until, gkind)
        self._ledge = hit
        self._perch_y = float(hit["top"])
        return hit

    def _ledge_decide(self, body, pos, perc):
        """Ledge exploration on the planning tick: a settled, supported
        creature may sidle along its surface, peek over an end, or sidle
        nearer the hand. Narrow ledges are only ever perched on. All
        randomness is the decision stream — nothing leaks elsewhere."""
        ledge = self._ledge
        if ledge is None or not getattr(body, "perched", False):
            self._ledge_goal = None
            return
        if self._ledge_next < 0.0:
            self._ledge_next = self.t + self.rng.uniform(3.0, 7.0)
        left, right = ledge["interval"]
        ring = float(getattr(getattr(body, "p", None),
                             "ring_radius", 52.0) or 52.0)
        inset = ring * 0.9 + 20.0
        if self._ledge_goal is not None:
            gx, until, gkind = self._ledge_goal
            if abs(gx - pos[0]) < 30.0 or self.t > until:
                if gkind != "peek":
                    self._ledge_home_x = float(gx)   # sidled: new spot
                self._ledge_goal = None
                self._ledge_brace = 0.20             # balance wobble
                idle = 1.7 if perc.user_idle_s < 15.0 else 1.0
                self._ledge_next = self.t + \
                    self.rng.uniform(4.5, 10.0) * idle
            return
        if self.t < self._ledge_next:
            return
        if right - left < max(300.0, 2.0 * inset + 140.0):
            self._ledge_next = self.t + 24.0         # too narrow to walk
            return
        # The right end of a window titlebar holds the min/max/close
        # cluster — fine to pass over, never a spot to park on.
        ctrl = 120.0 if ledge["kind"] == "window" else 0.0
        lo, hi = left + inset, max(left + inset, right - inset - ctrl)
        cursor_x = None
        if perc.cursor_pos is not None and \
                perc.dist_cursor < self.p.interest_radius * 1.4 and \
                perc.cursor_speed < 900.0:
            cursor_x = float(perc.cursor_pos[0])
        roll = self.rng.random()
        if cursor_x is not None and roll < 0.42:
            gx = min(max(cursor_x, lo), hi)
            gkind = "watch"
        elif roll < 0.70:
            end_left = abs(pos[0] - left) <= abs(pos[0] - right)
            if cursor_x is not None and \
                    (cursor_x < left or cursor_x > right):
                end_left = cursor_x < left
            gx = (left - ring * 0.25) if end_left else \
                (right + ring * 0.25)
            gkind = "peek"
        else:
            gx = float(self.rng.uniform(lo, hi))
            gkind = "sidle"
        if abs(gx - pos[0]) < 40.0:
            self._ledge_next = self.t + self.rng.uniform(3.0, 6.0)
            return
        walk_s = 2.4 if gkind == "peek" else \
            min(7.0, max(2.2, abs(gx - pos[0]) / 45.0))
        self._ledge_goal = (float(gx), self.t + walk_s, gkind)

    # ---- the point-out (Impression-Anchored Offers) -------------------
    def _pointout_candidate(self, pos):
        """A mark on the glass worth showing the hand: strong, alive,
        near enough to reach, and not already declined. Deterministic —
        best score wins, earliest mark breaks ties. Traces that still
        carry their line are the most worth remembering."""
        glass = self.glass
        if glass is None or not getattr(glass, "enabled", True) or \
                getattr(glass, "visual", 1.0) <= 0.02:
            return None
        now = getattr(glass, "now", self.t)
        best = None
        best_score = 0.0
        for item in glass.items:
            if item.kind == "rest":
                continue
            presence = item.presence(now)
            if presence <= 0.34:
                continue
            d = math.hypot(item.x - float(pos[0]), item.y - float(pos[1]))
            if d < 130.0 or d > 700.0:
                continue
            if not self.region.contains(item.x, item.y, 30.0):
                continue
            seen = self._pointout_seen.get(item.id)
            if seen is not None and \
                    (seen[0] >= 2 or self.t - seen[1] < 150.0):
                continue
            score = presence * (
                1.3 if (item.form == "trace" and
                        item.phrase is not None) else 1.0) / \
                (1.0 + d / 700.0)
            if score > best_score:
                best, best_score = item, score
        return best

    def _commit_pointout(self, pos, perc, item=None) -> bool:
        """Show the hand a mark: approach beside it, glance between the
        mark and the hand, and wait to see whether it circles. The recall
        itself is the existing Remember-this gesture — this is only the
        pointing, and it never opens a turn of its own."""
        if item is None:
            item = self._pointout_candidate(pos)
        if item is None:
            return False
        target_pt = np.array([item.x, item.y], dtype=float)
        toward = pos - target_pt
        n = float(np.linalg.norm(toward))
        if n < 1.0:
            toward, n = np.array([0.0, -1.0]), 1.0
        stand = target_pt + toward / n * \
            max(110.0, float(item.radius) * 0.8 + 40.0)
        stand = np.asarray(
            self.region.project_inside(stand[0], stand[1], 60.0),
            dtype=float)
        sp = self._sp()
        if sp is not None and self.p.spatial_avoid:
            # the stand point hovers beside the mark in free space — a
            # mark floating over a window is shown from its edge
            fx, fy = sp.nearest_free(stand[0], stand[1], radius=45.0)
            stand = np.asarray((fx, fy), dtype=float)
        try:
            m = st.REGISTRY["peek"](pos, self.rng, self.region,
                                    scale=self.p.size_scale, at=stand,
                                    stay=True)
        except Exception:
            return False
        if not self._path_ok(m):
            # a stage that can't reach the mark spends a pause, not an ask
            self._pointout_t = self.t - self.POINTOUT_CD + 25.0
            return False
        self._pointout_mark = item.id
        self._pointout_until = self.t + 9.0
        self._pointout_gaze = 0
        self._pointout_t = self.t
        self._pointout_stand = stand.copy()
        # an ask is an ask: a point-out also delays the next flown offer
        self._offer_t = max(self._offer_t, self.t - self.OFFER_CD + 60.0)
        self.t_since_maneuver = 0.0
        self.energy_debt += 0.5
        self.ctx.spend_energy(0.04)
        self.ctx.note_event("offer", 0.35, self.t)
        self.history.append(m.name)
        self.regard.notice(target_pt, self.t, salience=0.95)
        self._speak("coo", ambient=True, mark_kind=item.kind,
                    fact=item.fact, label=item.label, mark_id=item.id,
                    pos=(item.x, item.y))
        if perc.cursor_pos is not None:
            self._extend_session(perc.cursor_pos)
        self._enter(State.PERFORM, maneuver=m, source="pointout")
        return True

    def _pointout_perched(self, pos, perc):
        """A perched creature notices a nearby mark and leaves the ledge
        to show it — the perch is left, never forced back onto."""
        if self._ledge is None or self._pointout_mark is not None or \
                self.t - self._pointout_t <= self.POINTOUT_CD:
            return False
        p, c = self.p, self.ctx
        if not (p.interact and self._ilevel("play") >= 1.0 and
                perc.cursor_pos is not None and
                perc.dist_cursor < p.interest_radius * 1.2 and
                perc.cursor_speed < 700.0 and perc.user_idle_s < 45.0 and
                c.comfort >= 0.5 and c.energy >= 0.35 and
                not self.keeping_space() and not self._dragging):
            return False
        item = self._pointout_candidate(pos)
        if item is None or \
                math.hypot(item.x - pos[0], item.y - pos[1]) > 560.0:
            return False
        if self.rng.random() >= 0.18 + 0.30 * p.curiosity:
            return False
        return self._commit_pointout(pos, perc, item)

    def _dream(self, pos):
        """The dream — a sleeping creature may press the shared line it
        still holds: once per rest episode, small and warm, around its
        own body. It keeps no turn and owes nothing; the ghost fades
        like every other mark."""
        if self.glass is None or self._motif is None:
            return
        pts = self._motif.points * float(self.rng.uniform(0.45, 0.75)) + \
            np.asarray(pos, dtype=float)
        if self.glass.press_trace(pts, self.t, warm=True,
                                label="a line it dreamed", phrase=self._motif):
            self.ctx.note_event("motif", 0.25, self.t)
            self._speak("coo", tempo=0.8, ambient=True)

    # ---- transitions ---------------------------------------------------
    def _decide(self, body, perc: Percept, clicked: bool | None = None):
        p = self.p
        pos = body.center
        s = self.state

        # A boundary is a request, not a probabilistic performance. Remember
        # it even during committed flight; the landing will honor it.
        boundary = self._gesture_ev.pop("gesture_space", None)
        if boundary is not None and not boundary.expired(self.t) and \
                p.interact and self._ilevel("gesture") > 0:
            self._accept_space(perc)
        if self.keeping_space():
            call = self._gesture_ev.get("gesture_beckon")
            if call is not None and not call.expired(self.t):
                self._space_until = -1.0
                self._space_target = None
            else:
                self._gesture_ev.clear()
                self._poke_ev = None
                self._pointout_mark = None
                self._pointout_stand = None
                return

        # --- the point-out: a mark the creature is showing the hand ---
        # One planning tick of lifecycle: the hand reaching in (or the
        # mark slipping away) simply ends the pointing — no penalty —
        # while a full ignored wait is remembered as a decline so the
        # same mark is not asked about again soon, or twice ever.
        if self._pointout_mark is not None:
            item = None
            if self.glass is not None:
                for it_m in self.glass.items:
                    if it_m.id == self._pointout_mark:
                        item = it_m
                        break
            intervened = self._dragging or perc.lmb_down or \
                perc.contact == "touch" or \
                s in (State.STARTLE, State.EVADE)
            alive = item is not None and \
                item.presence(getattr(self.glass, "now", self.t)) > 0.12
            # keep-alive matches the glass's SHOW_RANGE — a mark the
            # creature can point at is a mark the hand can circle
            near = item is not None and math.hypot(
                item.x - pos[0], item.y - pos[1]) <= 720.0
            if intervened or not alive or not near:
                self._pointout_mark = None
                self._pointout_stand = None
            elif self.remember_gesture.active and \
                    self.remember_gesture.target_id == self._pointout_mark:
                # the hand is circling the mark it was shown — a loop
                # in progress can never time out into a decline
                self._pointout_until = max(self._pointout_until,
                                           self.t + 1.2)
            elif self.t > self._pointout_until:
                declines, _pt = self._pointout_seen.get(item.id, (0, 0.0))
                self._pointout_seen[item.id] = (declines + 1, self.t)
                while len(self._pointout_seen) > 16:
                    self._pointout_seen.pop(
                        next(iter(self._pointout_seen)))
                self._pointout_mark = None
                self._pointout_stand = None
            else:
                # the glances that say "this, here" — mark, then hand,
                # then mark again, all through the existing gaze system
                self._pointout_gaze += 1
                if self._pointout_gaze % 10 == 0:
                    self.regard.notice(np.array([item.x, item.y]),
                                       self.t, salience=0.80)
                elif self._pointout_gaze % 10 == 5 and \
                        perc.cursor_pos is not None:
                    self.regard.notice(perc.cursor_pos, self.t,
                                       salience=0.62)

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

        # --- playground gestures (Stage E+): consume the latched events.
        # `gesture` level scales responses; `play` gates the big ones
        # (dances/maneuvers). Sessions keep the creature invested.
        # Every recognized cursor shape arrives the same way now —
        # pet/scoop/drag/release from skin contact, circle/wave/beckon
        # from path shape — so habituation, sessions and intent source
        # tagging apply uniformly.
        gev = self._gesture_ev
        self._gesture_ev = {}
        if gev and self.p.interact:
            gm = self._ilevel("gesture")
            priority = {"gesture_remember": 0, "gesture_after_you": 1,
                        "gesture_echo": 0}
            for kind, ev in sorted(gev.items(), key=lambda item: priority.get(item[0], 2)):
                if ev.expired(self.t):
                    continue
                if self.duet.listening and kind != "gesture_circle" and \
                        not kind.startswith("heard_"):
                    self.duet.cancel()
                self._lead_wait_until = -1.0
                if kind != "heard_beat":
                    # Beats are texture — the song's arrival (heard_music)
                    # is what keeps the creature invested, not each hit.
                    self._extend_session(ev.pos)
                if kind == "gesture_remember" and gm > 0 and self.glass is not None:
                    valid = {key for key, _x, _y in self.glass.gesture_targets(pos)}
                    if s in (State.WANDER, State.CURIOUS, State.REST, State.RECOVER) and \
                            ev.target_id in valid and self.glass.rekindle(ev.target_id, self.t):
                        self.duet.cancel()
                        self.regard.notice(self.glass.shared_target(), self.t, salience=1.0)
                        pointed = ev.target_id == self._pointout_mark
                        impression = self.glass.shared_impression()
                        mk = impression.kind if impression is not None else None
                        fact = impression.fact if impression is not None else ""
                        lb = impression.label if impression is not None else None
                        mid = impression.id if impression is not None else None
                        mp = (impression.x, impression.y) \
                            if impression is not None else None
                        if impression is not None and impression.form == "trace" and \
                                impression.phrase is not None:
                            self._remember_line(impression, perc)
                        elif pointed:
                            self._speak("warble", mark_kind=mk, fact=fact,
                                        label=lb, mark_id=mid, pos=mp)
                        else:
                            self._speak("coo", mark_kind=mk, fact=fact,
                                        label=lb, mark_id=mid, pos=mp)
                        if pointed:
                            # the mark it showed was answered — a glad
                            # little hop, and no decline on record
                            self._pointout_seen.pop(ev.target_id, None)
                            self._pointout_mark = None
                            self._pointout_stand = None
                            body.impulse(np.array([0.0, -70.0]))
                        return
                elif kind == "gesture_after_you" and gm > 0:
                    if self._answer_duet(pos, perc, lead=True):
                        return
                elif kind == "gesture_echo" and gm > 0:
                    # The hand answered the offered line; ev.confidence
                    # is the echo's fidelity. A faithful contour earns a
                    # delighted little dance; any other closed answer
                    # still earns an acknowledging hop.
                    self._home_note("note_duet")
                    _offered = getattr(self.duet, "offered", None)
                    self._life("echo", motif=(
                        getattr(_offered, "points", None)
                        if _offered is not None else None))
                    h = self.ctx.habit("echo")
                    reading = self.duet.last_reading or {}
                    tempo = float(reading.get("tempo", 1.0))
                    smooth = float(reading.get("smooth", 0.5))
                    self.ctx.note_event("echo", 0.9, self.t)
                    if ev.pos is not None:
                        self.regard.notice(ev.pos, self.t,
                                           salience=min(1.0, 0.95 * gm))
                    self.ctx.comfort = min(
                        1.0, self.ctx.comfort + 0.08 * gm)
                    self.ctx.engagement = min(
                        1.0, self.ctx.engagement + 0.18 * gm)
                    # RECOVER is the state the wait actually freezes in:
                    # the your-turn window holds the planner still, so the
                    # answer lands while the creature is still settling.
                    if s in (State.WANDER, State.CURIOUS, State.RECOVER) and \
                            self._ilevel("play") > 0 and \
                            self.ctx.can_perform() and \
                            self.t_since_maneuver > 1.0:
                        if ev.confidence >= self.ECHO_MATCH_QUALITY:
                            # The motif: a faithful answer is the shared
                            # line in the hand's own drawing — remember
                            # it before the rally spends the offer.
                            if self.duet.last_answer is not None:
                                self._keep_motif(self.duet.last_answer)
                            # The rally: a faithful echo can hand the lead
                            # back — a riff on the contour just exchanged,
                            # flown at the pace the hand actually drew,
                            # then another turn for the hand. The same
                            # after_you flight re-arms the wait.
                            if self._rally_left > 0 and \
                                    self._ilevel("play") >= 1.0 and \
                                    self.ctx.comfort >= 0.45 and \
                                    self.duet.last_answer is not None and \
                                    self.rng.random() < \
                                    (0.55 + 0.30 * p.expressiveness) * gm * h:
                                riff = vary_phrase(
                                    self.rng, self.duet.last_answer,
                                    tempo=min(1.4, max(0.7, tempo)))
                                if riff is not None and self._fly_phrase(
                                        pos, perc, riff,
                                        source="gesture_after_you",
                                        riff=True):
                                    # vary_phrase already put the hand's
                                    # pace in riff.seconds; keep the song's
                                    # extra tempo multiplier neutral.
                                    self._rally_left -= 1
                                    return
                            if self.rng.random() < \
                                    (0.75 + 0.25 * p.expressiveness) * gm * h:
                                # A slow graceful return reads as
                                # orbiting; a brisk one as a figure8.
                                p_orbit = float(np.clip(
                                    0.65 + 0.30 * (tempo - 1.0)
                                    + 0.20 * (smooth - 0.5), 0.15, 0.9))
                                if self.rng.random() < p_orbit and \
                                        perc.cursor_pos is not None:
                                    m0 = st.REGISTRY["orbit"](
                                        pos, self.rng, self.region,
                                        scale=p.size_scale)
                                    m = st.Maneuver(
                                        "orbit", m0.duration, 0.0,
                                        m0.cruise, m0.max_accel,
                                        self._orbit_fn(perc.cursor_pos
                                                       .astype(float)))
                                else:
                                    m = st.REGISTRY["figure8"](
                                        pos, self.rng, self.region,
                                        scale=p.size_scale)
                                self.t_since_maneuver = 0.0
                                self.energy_debt += 0.8
                                self.ctx.spend_energy(0.10)
                                self.ctx.note_event("maneuver", 0.45, self.t)
                                self.history.append(m.name)
                                # The reader measures a duration ratio;
                                # short calls expect a speed multiplier.
                                # A faithful echo sings the hand's own
                                # contour back — a fifth up, still a trill.
                                self._speak("trill", tempo=1.0 / max(tempo, 0.1),
                                            phrase=self.duet.last_answer)
                                return self._enter(
                                    State.PERFORM, maneuver=m,
                                    source="gesture_echo")
                        if ev.pos is not None:
                            self._speak("chirp", tempo=1.0 / max(tempo, 0.1))
                            toward = ev.pos - pos
                            n = float(np.linalg.norm(toward)) or 1.0
                            body.impulse(toward / n * 65.0 * gm +
                                         np.array([0.0, -55.0 * gm]))
                elif kind == "gesture_duet" and gm > 0:
                    if self._answer_duet(pos, perc):
                        return
                elif kind == "gesture_circle" and gm > 0:
                    if self.duet.listening:
                        # Let the hand finish; the pause gives us the turn.
                        self.regard.notice(ev.pos, self.t, salience=0.9)
                        continue
                    # a sustained swirl near the body invites a
                    # co-orbital dance — habit("circle") keeps repeats
                    # from spamming
                    if s in (State.WANDER, State.CURIOUS) and \
                            self.ctx.can_perform() and \
                            perc.cursor_pos is not None and \
                            self.t_since_maneuver > 1.5 and \
                            self.rng.random() < (0.4 + 0.4 * p.expressiveness) * \
                            self.ctx.habit("circle") * gm:
                        if self.rng.random() < 0.65:
                            m0 = st.REGISTRY["orbit"](
                                pos, self.rng, self.region,
                                scale=p.size_scale)
                            m = st.Maneuver(
                                "orbit", m0.duration, 0.0, m0.cruise,
                                m0.max_accel,
                                self._orbit_fn(perc.cursor_pos
                                               .astype(float)))
                        else:
                            m = st.REGISTRY["figure8"](
                                pos, self.rng, self.region,
                                scale=p.size_scale)
                        self.t_since_maneuver = 0.0
                        self.energy_debt += 1.0
                        self.ctx.spend_energy(0.13)
                        self.ctx.note_event("maneuver", 0.5, self.t)
                        self.history.append(m.name)
                        self._speak("warble")
                        return self._enter(State.PERFORM, maneuver=m,
                                           source="gesture_circle")
                elif kind == "gesture_wave" and gm > 0:
                    # a greeting, answered in kind: look at the hand
                    # first, then a shimmy that faces it — or a small
                    # polite hop when a show isn't warranted
                    if ev.pos is not None:
                        self.regard.notice(ev.pos, self.t,
                                           salience=min(1.0, 0.90 * gm))
                    self.ctx.comfort = min(
                        1.0, self.ctx.comfort + 0.07 * gm)
                    self.ctx.engagement = min(
                        1.0, self.ctx.engagement + 0.16 * gm)
                    if s in (State.WANDER, State.CURIOUS) and \
                            perc.cursor_pos is not None:
                        if self._ilevel("play") > 0 and \
                                self.ctx.can_perform() and \
                                self.ctx.comfort >= 0.45 and \
                                self.t_since_maneuver > 1.2 and \
                                self.rng.random() < \
                                (0.45 + 0.35 * p.expressiveness) * \
                                gm * self.ctx.habit("wave"):
                            m = st.REGISTRY["wave"](
                                pos, self.rng, self.region,
                                scale=p.size_scale, at=ev.pos)
                            self.t_since_maneuver = 0.0
                            self.energy_debt += 0.4
                            self.ctx.spend_energy(0.05)
                            self.ctx.note_event("maneuver", 0.25, self.t)
                            self.history.append(m.name)
                            self._speak("chirp")
                            return self._enter(State.PERFORM, maneuver=m,
                                               source="gesture_wave")
                        toward = perc.cursor_pos - pos
                        n = float(np.linalg.norm(toward)) or 1.0
                        self._speak("chirp", tempo=1.25)
                        body.impulse(toward / n * 70.0 * gm +
                                     np.array([0.0, -60.0 * gm]))
                elif kind == "gesture_beckon" and gm > 0 and \
                        ev.pos is not None:
                    # "come here" — eyes first, then the flight over.
                    # A creature that can't or won't fly still leans.
                    self.regard.notice(ev.pos, self.t,
                                       salience=min(1.0, 0.95 * gm))
                    self.ctx.engagement = min(
                        1.0, self.ctx.engagement + 0.18 * gm)
                    if s in (State.WANDER, State.CURIOUS):
                        if self._ilevel("play") > 0 and \
                                self.ctx.can_perform() and \
                                self.ctx.comfort >= 0.45 and \
                                self.t_since_maneuver > 1.5 and \
                                self.rng.random() < \
                                (0.50 + 0.30 * p.expressiveness) * \
                                gm * self.ctx.habit("beckon"):
                            m = st.REGISTRY["swoop"](
                                pos, self.rng, self.region,
                                scale=p.size_scale, at=ev.pos)
                            if self._path_ok(m):
                                self.t_since_maneuver = 0.0
                                self.energy_debt += 0.9
                                self.ctx.spend_energy(0.10)
                                self.ctx.note_event("maneuver", 0.45,
                                                    self.t)
                                self.history.append(m.name)
                                self._speak("warble")
                                return self._enter(
                                    State.PERFORM, maneuver=m,
                                    source="gesture_beckon")
                        # didn't fly (shy, tired, blocked) — still lean
                        # toward the caller; the look already answered
                        toward = ev.pos - pos
                        n = float(np.linalg.norm(toward)) or 1.0
                        self._speak("coo")
                        body.impulse(toward / n * 55.0 * gm)
                elif kind == "gesture_pet" and ev.pos is not None and gm > 0:
                    # a sustained rest on the skin: lean in, melt a little
                    self._home_note("note_pet")
                    self._life("pet")
                    self.ctx.comfort = min(
                        1.0, self.ctx.comfort + 0.10 * gm)
                    self.ctx.engagement = min(
                        1.0, self.ctx.engagement + 0.15 * gm)
                    self.regard.notice(ev.pos, self.t,
                                       salience=min(1.0, 0.85 * gm))
                    self._speak("purr")
                    toward = ev.pos - pos
                    body.impulse(toward * 0.20 * gm +
                                 np.array([0.0, -28.0 * gm]))
                elif kind == "gesture_scoop" and gm > 0:
                    # an under-hand lift: hop with it — a playful dart if
                    # the playground is wide open. Look at the hand first.
                    if ev.pos is not None:
                        self.regard.notice(ev.pos, self.t,
                                           salience=min(1.0, 0.75 * gm))
                    self._speak("chirp", tempo=1.15)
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
                    self._release_wiggle(ev, pos, gm, body)
                elif kind == "gesture_place" and gm > 0:
                    # the tuck-in — or, when the ledge slipped away in
                    # the meantime, an ordinary slip-free
                    if not self._commit_place(pos, perc, ev):
                        self._release_wiggle(ev, pos, gm, body)
                elif kind == "gesture_throw" and gm > 0:
                    # flung free: the launch itself already happened in
                    # the reflex pass. Here the game is set — eyes back
                    # to the hand, and the come-home window opens.
                    if ev.pos is not None:
                        self.regard.notice(ev.pos, self.t,
                                           salience=min(1.0, 0.85 * gm))
                    self._speak("swoop")
                    self._fetch_from = None if ev.pos is None else \
                        np.asarray(ev.pos, dtype=float)
                    self._fetch_since = self.t
                    self._fetch_until = self.t + self.FETCH_WINDOW
                    if self.state == State.REST:
                        # flung off the ledge — the nap is over
                        self._enter(State.WANDER)
                elif kind in ("heard_call", "heard_whistle") and gm > 0:
                    # A name across the room — or a whistle that asks the
                    # same thing. Eyes first (done at the ear); a called
                    # creature answers with its own small call and a hop
                    # toward the hand when it knows where the hand is.
                    h_snd = self.ctx.habit("sound")
                    if ev.pos is not None:
                        self.regard.notice(ev.pos, self.t,
                                           salience=min(1.0, 0.92 * gm))
                    if s in (State.WANDER, State.CURIOUS, State.RECOVER):
                        if ev.pos is not None and \
                                self._ilevel("play") > 0 and \
                                self.ctx.can_perform() and \
                                self.ctx.comfort >= 0.45 and \
                                self.t_since_maneuver > 1.2 and \
                                self.rng.random() < \
                                (0.40 + 0.35 * p.expressiveness) * \
                                gm * h_snd:
                            m = st.REGISTRY["wave"](
                                pos, self.rng, self.region,
                                scale=p.size_scale, at=ev.pos)
                            self.t_since_maneuver = 0.0
                            self.energy_debt += 0.4
                            self.ctx.spend_energy(0.05)
                            self.ctx.note_event("maneuver", 0.25, self.t)
                            self.history.append(m.name)
                            self._speak("chirp")
                            return self._enter(State.PERFORM, maneuver=m,
                                               source=kind)
                        hop = np.array([0.0, -60.0 * gm * h_snd])
                        if ev.pos is not None:
                            toward = ev.pos - pos
                            n = float(np.linalg.norm(toward)) or 1.0
                            hop = hop + toward / n * 60.0 * gm * h_snd
                        self._speak("chirp", tempo=1.2)
                        body.impulse(hop)
                elif kind in ("heard_laugh", "heard_praise",
                              "heard_warmth") and gm > 0:
                    # Delight is contagious — a little hop and a trill,
                    # scaled by how tired the joke is getting. A kind
                    # word lands exactly like a compliment.
                    h_snd = self.ctx.habit("sound")
                    self.ctx.comfort = min(
                        1.0, self.ctx.comfort + 0.06 * gm)
                    self.ctx.engagement = min(
                        1.0, self.ctx.engagement + 0.12 * gm)
                    self._speak("trill" if kind == "heard_laugh"
                                else "chirp")
                    body.impulse(np.array([0.0, -75.0 * gm * h_snd]))
                elif kind == "heard_clap" and gm > 0:
                    # A bang is a poke through the air — the same shy
                    # reflex, with no direction to retreat from.
                    h_snd = self.ctx.habit("sound")
                    self._speak("chirp", tempo=1.4)
                    body.impulse(np.array([0.0, -110.0 * h_snd]))
                    if p.shyness >= 0.5 and s != State.STARTLE and \
                            self.rng.random() < 0.30 * h_snd:
                        self.startle_hold = 0.20
                        return self._enter(State.STARTLE)
                elif kind == "heard_beat" and gm > 0:
                    # The groove made visible: a small bob on each hit,
                    # alternating a little side-sway so it reads as sway
                    # and not a twitch. Habituation lets it settle into
                    # a soft groove instead of bouncing forever.
                    h_snd = self.ctx.habit("sound")
                    self._beat_side = -self._beat_side
                    body.impulse(np.array([
                        16.0 * self._beat_side * ev.confidence * gm * h_snd,
                        -60.0 * ev.confidence * gm * h_snd]))
                elif kind == "heard_music" and gm > 0:
                    # A song in the room is company — a soft lean into
                    # it, habituating to a sway; a bright greeting only
                    # while the tune still feels new.
                    h_snd = self.ctx.habit("sound")
                    self.ctx.comfort = min(
                        1.0, self.ctx.comfort + 0.05 * gm)
                    self.ctx.engagement = min(
                        1.0, self.ctx.engagement + 0.10 * gm)
                    self._beat_side = -self._beat_side
                    body.impulse(np.array([
                        22.0 * self._beat_side * ev.confidence * gm * h_snd,
                        18.0 * ev.confidence * gm * h_snd]))
                    if h_snd > 0.55 and self.rng.random() < 0.5:
                        self._speak("warble")
                elif kind == "heard_dance" and gm > 0:
                    # "Dance" heard aloud is the swirl's twin — the same
                    # invitation, honored the same way, around the hand
                    # when it can be seen.
                    if s in (State.WANDER, State.CURIOUS) and \
                            self._ilevel("play") > 0 and \
                            self.ctx.can_perform() and \
                            self.t_since_maneuver > 1.5 and \
                            self.rng.random() < \
                            (0.45 + 0.35 * p.expressiveness) * \
                            gm * self.ctx.habit("sound"):
                        at = ev.pos if ev.pos is not None \
                            else perc.cursor_pos
                        if at is not None and self.rng.random() < 0.65:
                            m0 = st.REGISTRY["orbit"](
                                pos, self.rng, self.region,
                                scale=p.size_scale)
                            m = st.Maneuver(
                                "orbit", m0.duration, 0.0, m0.cruise,
                                m0.max_accel,
                                self._orbit_fn(np.asarray(at, dtype=float)))
                        else:
                            # the swirl's newer cousins answer too — a
                            # dance heard aloud can bloom, skip, or sew
                            mk = st.REGISTRY[str(self.rng.choice(
                                ("figure8", "spiral", "bounce", "weave")))]
                            m = mk(pos, self.rng, self.region,
                                   scale=p.size_scale)
                        self.t_since_maneuver = 0.0
                        self.energy_debt += 1.0
                        self.ctx.spend_energy(0.13)
                        self.ctx.note_event("maneuver", 0.5, self.t)
                        self.history.append(m.name)
                        self._speak("warble")
                        return self._enter(State.PERFORM, maneuver=m,
                                           source=kind)
                elif kind in ("heard_hostile", "heard_unease") and gm > 0:
                    # A harsh or spooky word is a small flinch, not a
                    # startle — the felt-state pull happened at the ear;
                    # the body tucks down and answers quietly.
                    self._speak("chirp", tempo=0.7)
                    body.impulse(np.array([0.0, 45.0 * gm]))
                elif kind in ("heard_shh", "heard_sleep",
                              "heard_hum", "heard_somber") and gm > 0:
                    # A settling sound — the felt-state pull already
                    # happened at the ear; here the body simply agrees:
                    # a soft coo and a little downward give.
                    self._speak("coo", tempo=0.8)
                    body.impulse(np.array([0.0, 30.0 * gm]))
                elif kind == "heard_speech" and gm > 0:
                    # Ordinary voice already shifted the felt state at
                    # the ear; a glance is the whole answer.
                    if ev.pos is not None:
                        self.regard.notice(ev.pos, self.t,
                                           salience=0.55 * gm)

        # ---- the welcome + the fetch (reaching out) -------------------
        # Two voluntary answers that are not cursor words: a return from
        # a long absence earns a greeting; a thrown creature may come
        # home. The latches are consumed here either way — a busy or
        # startled body simply doesn't answer, and nothing queues.
        s = self.state
        if self._welcome_t > 0.0:
            fresh = self.t - self._welcome_t <= 1.5
            self._welcome_t = -1.0
            it_now = self.intent_arb.active
            prep_now = s == State.PERFORM and it_now is not None and \
                it_now.phase in ("orient", "anticipate")
            if fresh and s not in (State.STARTLE, State.EVADE) and \
                    (s != State.PERFORM or prep_now) and \
                    p.interact and perc.cursor_pos is not None:
                gm = self._ilevel("gesture")
                h_ret = self.ctx.habit("return")
                if gm > 0:
                    self._extend_session(perc.cursor_pos)
                    if self._ilevel("play") > 0 and \
                            s in (State.WANDER, State.CURIOUS,
                                  State.RECOVER, State.REST) and \
                            self.ctx.can_perform() and \
                            self.t_since_maneuver > 1.0 and \
                            self.rng.random() < (0.40 + 0.35 *
                                                 p.expressiveness) * \
                            gm * h_ret:
                        if prep_now:
                            self._abort_intent("welcome")
                            s = self.state
                        m = st.REGISTRY["wave"](
                            pos, self.rng, self.region,
                            scale=p.size_scale, at=perc.cursor_pos)
                        self.t_since_maneuver = 0.0
                        self.energy_debt += 0.4
                        self.ctx.spend_energy(0.05)
                        self.ctx.note_event("maneuver", 0.25, self.t)
                        self.history.append(m.name)
                        self._speak("chirp")
                        return self._enter(State.PERFORM, maneuver=m,
                                           source="return")
                    toward = perc.cursor_pos - pos
                    nn = float(np.linalg.norm(toward)) or 1.0
                    self._speak("chirp", tempo=1.25)
                    body.impulse(toward / nn * 65.0 * gm * h_ret +
                                 np.array([0.0, -55.0 * gm * h_ret]))
        if self._fetch_until > 0.0:
            if self.t > self._fetch_until or s == State.STARTLE:
                self._fetch_until = -1.0
            elif s in (State.WANDER, State.CURIOUS, State.RECOVER) and \
                    self.t - self._fetch_since > 0.35:
                # the come-home flight: one bounded swoop back to the
                # hand — or to the release point if the hand is gone
                target = perc.cursor_pos if perc.cursor_pos is not None \
                    else self._fetch_from
                if p.interact and self._ilevel("play") > 0 and \
                        self.ctx.comfort >= 0.45 and \
                        self.ctx.can_perform() and target is not None and \
                        float(np.linalg.norm(
                            np.asarray(target, dtype=float) - pos)) > \
                        p.preferred_distance * 1.15:
                    self._fetch_until = -1.0
                    m = st.REGISTRY["swoop"](
                        pos, self.rng, self.region, scale=p.size_scale,
                        at=np.asarray(target, dtype=float))
                    if self._path_ok(m):
                        self.t_since_maneuver = 0.0
                        self.energy_debt += 0.9
                        self.ctx.spend_energy(0.10)
                        self.ctx.note_event("maneuver", 0.45, self.t)
                        self.history.append(m.name)
                        self._speak("swoop")
                        return self._enter(State.PERFORM, maneuver=m,
                                           source="gesture_throw")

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

        if (self.duet.listening or self.remember_gesture.active or self.waiting_for_line()) \
                and s in (State.WANDER, State.CURIOUS, State.RECOVER):
            return

        # --- normal utility transitions ---------------------------------
        if s == State.EVADE:
            if self.t > self.evade_until and \
                    (perc.cursor_pos is None or
                     perc.dist_cursor > p.scare_radius * 1.6):
                self._enter(State.RECOVER if body.speed > 320 else State.WANDER)
            return

        if s == State.RECOVER:
            u = self._investigate_urge()
            if u and not self.keeping_space() and \
                    self.rng.random() < u and \
                    self._commit_investigate(pos, perc):
                return
            if body.speed < 240 or self.t_state > 1.6:
                self._enter(State.WANDER)
            return

        if s == State.REST:
            # The dream fires inside the episode that scheduled it —
            # leaving REST clears `_dream_at` before it can come late.
            if 0.0 < self._dream_at <= self.t:
                self._dream_at = -1.0
                self._dream(pos)
            # A tucked-in creature keeps its ledge: the hand's own
            # activity no longer wakes it, and only a close, moving hand
            # reads as "come here".
            placed = self.t < self._placed_until
            curious_pull = perc.cursor_pos is not None and \
                perc.dist_cursor < p.interest_radius * \
                (0.60 if placed else 0.8) and \
                perc.cursor_speed > 40
            if curious_pull and self.rng.random() < p.curiosity:
                self._enter(State.CURIOUS)
            elif not self.keeping_space() and \
                    self._interest is not None and \
                    self._interest["salience"] >= 0.8 and \
                    (u := self._investigate_urge()) and \
                    self.rng.random() < u and \
                    self._commit_investigate(pos, perc):
                return
            elif not placed and perc.user_idle_s < p.rest_after_idle * 0.5:
                self._enter(State.WANDER)
            elif self.t_state > self.rng.uniform(20, 45):
                self._enter(State.WANDER)
            else:
                # still resting — perch exploration, and a perched
                # creature may leave the ledge to show a nearby mark
                self._ledge_decide(body, pos, perc)
                self._pointout_perched(pos, perc)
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
                if hit[0] == "invite" and \
                        self._commit_invite(pos, perc):
                    return
                if hit[0] == "offer" and \
                        self._commit_offer(pos, perc):
                    return
                if hit[0] == "pointout" and \
                        self._commit_pointout(pos, perc):
                    return
                if hit[0] == "investigate" and \
                        self._commit_investigate(pos, perc):
                    return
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

    def _remember_line(self, impression, perc):
        """Rekindle a contour as a motif and song; play only if ready."""
        phrase = impression.phrase
        self._keep_motif(phrase)
        self.ctx.note_event("motif", 0.25, self.t)
        self._speak("melody", phrase=phrase, tempo=0.92,
                    motif_age=max(0.0, self.t - impression.born),
                    mark_kind=impression.kind, fact=impression.fact,
                    label=impression.label, mark_id=impression.id,
                    pos=(impression.x, impression.y))
        self.duet.drop_offer()
        self._rally_left = 0
        if (self._ilevel("play") >= 1.0
                and self.state in (State.WANDER, State.CURIOUS, State.RECOVER)
                and not self.keeping_space() and not self._dragging
                and self.ctx.comfort >= 0.45 and self.ctx.can_perform()
                and perc.cursor_pos is not None and not perc.lmb_down
                and perc.contact not in ("touch", "near")
                and perc.dist_cursor <= self.p.interest_radius * 1.6):
            self.duet.note_offered(phrase, self.t, motif=True)
            self._lead_wait_until = self.duet.open_reply(self.t)
            self._rally_left = self.RALLY_MAX

    def _offer_eligible(self, pos, perc):
        """One eligibility rule for both an offer and its visible tell."""
        p, c = self.p, self.ctx
        return (p.interact and self._ilevel("play") >= 1.0
                and self.state in (State.WANDER, State.CURIOUS)
                and perc.cursor_pos is not None
                and self.duet.offered is None
                and not self._dragging and not self.in_session()
                and not self.duet.listening and not self.waiting_for_line()
                and not self.keeping_space() and not self.remember_gesture.active
                and self.t - self._offer_t > self.OFFER_CD
                and self.region.contains(pos[0], pos[1], 80.0)
                and p.preferred_distance * 0.8 < perc.dist_cursor <
                p.interest_radius * 1.2
                and perc.cursor_speed < 700.0 and perc.user_idle_s < 45.0
                and c.comfort >= 0.55 and c.energy >= 0.5
                and self.t_since_maneuver > p.maneuver_cooldown)

    def _nerve_level(self, pos, perc):
        if not (self.ctx.enabled and self.regard.enabled
                and self._offer_eligible(pos, perc)):
            return 0.0
        return min(1.0, self._near_calm / 7.0)

    def _attending_line(self, perc):
        return (self.ctx.enabled and self.regard.enabled and self.p.interact
                and self._ilevel("play") >= 1.0 and not self.keeping_space()
                and not self._dragging and perc.cursor_pos is not None
                and perc.contact != "touch"
                and self.state in (State.WANDER, State.CURIOUS, State.RECOVER)
                and (self.duet.listening or self.waiting_for_line()))

    def _score_beats(self, pos, perc):
        """Director V3 (PRELUDE §10.2): the live candidate desires scored
        on one utility scale. The caller rolls them ranked — strongest
        want first. Hard rules (exits, dwell, reflexes) never compete.
        """
        p = self.p
        c = self.ctx
        s = self.state
        beats: dict[str, float] = {}
        if self.keeping_space() or self.waiting_for_line() or \
                self.remember_gesture.active or \
                self._pointout_mark is not None:
            return beats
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
        # maneuvers are spaced but not metronomic. A grabbed creature
        # (lmb held on the skin) never starts a show — it squirms.
        if s in (State.WANDER, State.CURIOUS) and \
                self.t_since_maneuver > p.maneuver_cooldown and \
                not self._dragging and \
                c.can_perform():
            ramp = min(1.0, (self.t_since_maneuver - p.maneuver_cooldown)
                       / 9.0)
            idle_boost = 1.35 if perc.user_idle_s > 8 else 1.0
            ctx_boost = 0.5 + 0.8 * c.arousal * c.energy \
                if c.enabled else 1.0
            ctx_boost *= 0.65 + 0.35 * c.habit("maneuver")
            beats["perform"] = (0.05 + 0.30 * p.expressiveness) * ramp * \
                idle_boost * ctx_boost
        # INVITE — a rested, comfortable creature that isn't already
        # playing may venture over and wait to be noticed. Rare by
        # construction: a long cooldown and habituation keep it an offer,
        # never a nag, and a thrashing, absent, or already-close hand
        # earns none. Competes on the same utility scale as the other
        # wants; the felt fields hold benign defaults when the adaptive
        # layer is off, so the playground switch is still the only gate.
        if p.interact and self._ilevel("play") > 0 and \
                s == State.WANDER and perc.cursor_pos is not None and \
                not self._dragging and not self.in_session() and \
                not self.duet.listening and \
                self.t - self._invite_t > self.INVITE_CD and \
                p.preferred_distance * 0.9 < perc.dist_cursor < \
                p.interest_radius * 1.4 and \
                perc.cursor_speed < 700.0 and perc.user_idle_s < 45.0 and \
                c.comfort >= 0.55 and c.energy >= 0.5 and \
                self.t_since_maneuver > p.maneuver_cooldown * 0.5:
            beats["invite"] = (0.06 + 0.09 * c.comfort +
                               0.05 * c.engagement) * \
                c.habit("invite") * self._ilevel("gesture")
        # OFFER — the creature's own opening: it may fly a line it made
        # (or the remembered shared one) and yield the turn. Asking is
        # a bigger claim than walking over, so it rests far longer than
        # the invitation, needs the full duet level (the answer window
        # is the echo's), and arrives on nerve, not impulse: a gaze held
        # near and calm builds `_near_calm`, which carries the want from
        # a murmur to something that outranks a spontaneous show.
        nerve = min(1.0, self._near_calm / 7.0)
        if self._offer_eligible(pos, perc):
            beats["offer"] = (0.030 + 0.060 * c.comfort +
                              0.035 * c.engagement + 0.34 * nerve) * \
                c.habit("offer") * self._ilevel("gesture")
        # INVESTIGATE — a fresh curiosity latch competes on the same
        # scale as the other wants (DCE §10). The latch itself costs no
        # rng; only while it is alive does this beat exist at all.
        if s in (State.WANDER, State.CURIOUS, State.RECOVER) and \
                (u := self._investigate_urge()):
            beats["investigate"] = u
        # POINT-OUT — the creature may notice a mark on the glass and
        # show the hand: a lighter ask than flying a line, sharing the
        # same voluntary-open discipline (cooldown, habituation, calm).
        # The mark itself answers the hand's circle through the existing
        # recall path — no second mechanic is created.
        if p.interact and self._ilevel("play") >= 1.0 and \
                s in (State.WANDER, State.CURIOUS) and \
                perc.cursor_pos is not None and \
                not self._dragging and not self.in_session() and \
                not self.duet.listening and not self.waiting_for_line() and \
                self._pointout_mark is None and \
                self.t - self._pointout_t > self.POINTOUT_CD and \
                perc.dist_cursor < p.interest_radius * 1.2 and \
                perc.cursor_speed < 700.0 and perc.user_idle_s < 45.0 and \
                c.comfort >= 0.50 and c.energy >= 0.45 and \
                self.t_since_maneuver > p.maneuver_cooldown * 0.5:
            mark = self._pointout_candidate(pos)
            if mark is not None:
                beats["pointout"] = (0.045 + 0.07 * c.comfort +
                                     0.04 * c.engagement + 0.10 * nerve) * \
                    c.habit("offer") * self._ilevel("gesture")
        return beats

    def _novelty(self, cell) -> float:
        """Seconds since this coarse region was last visited (inf => new)."""
        return self.t - self._visited.get(cell, -1e9)

    def _tired_haunt(self, pos):
        if not (self.ctx.enabled and self.regard.enabled
                and self.ctx.energy < self.regard.ENERGY_HAUNT
                and self.state in (State.WANDER, State.REST)
                and not self.in_session() and not self.keeping_space()
                and not self._dragging
                and not self.duet.listening and not self.waiting_for_line()
                and not self.remember_gesture.active):
            return None
        place = self.regard.place_target(pos)
        if place is None:
            return None
        point, _affinity, origin = place
        if not self.region.contains(*point, 80.0):
            # a monitor went away — a familiar anchor once lived there
            if origin == "home":
                self._notice_missing_home(point)
            return None             # a coarse cell may fall in a monitor gap
        sp = self._sp()
        if sp is not None and self.p.spatial_avoid and \
                sp.covered(*point, margin=-18):
            # someone's window now sits where home used to be — one
            # small glance at the spot, then settle elsewhere
            if origin == "home":
                self._notice_missing_home(point)
            return None
        return (point, _affinity)

    def _notice_missing_home(self, point):
        """The missing-spot glance — bounded by a cooldown so a blocked
        favorite earns one look per while, never a stare."""
        if self.t < self._missing_home_until:
            return
        self._missing_home_until = self.t + 45.0
        self.regard.notice(point, self.t, salience=0.32)

    def _home_note(self, method, *args):
        """Feed the HomeMap at a shared-moment seam — bounded so a
        home fault can never interrupt a sim step."""
        h = self.home
        if h is None:
            return
        try:
            getattr(h, method)(*args)
        except Exception:
            pass

    def _life(self, kind, motif=None):
        """Post an autobiographical moment for the experience memory.

        Fire-and-forget: a bounded deque append consumes no rng, no
        wall clock and no decision state, so the fingerprints of every
        behavioral baseline are untouched. `motif` is the immutable
        write-protected contour array of a traded line, or None."""
        try:
            self.experience_events.append((kind, self.t, motif))
        except Exception:
            pass

    def _near_haunt(self, candidate, target):
        """Keep a little wander within half a familiar cell, without rng."""
        offset = candidate - target
        distance = float(np.linalg.norm(offset))
        point = target + offset * min(0.25, self.regard.CELL * 0.5 /
                                      max(distance, 1e-6))
        sp = self._sp()
        if not self.region.contains(*point, 80.0) or (
                sp is not None and self.p.spatial_avoid
                and sp.covered(*point, margin=-18)):
            return target.copy()
        return point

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
        haunt = self._tired_haunt(pos)
        best, best_score = None, -math.inf
        for i in range(3):
            # Multi-monitor roam: occasionally offer the novelty pick one
            # region-wide draw — otherwise migration only happens by slow
            # diffusion across a seam. Sessions stay local to the player.
            far = i == 0 and len(self.region.rects) > 1 and \
                not self.in_session() and self.rng.random() < 0.18
            n, rr = (None, None) if far else (near, near_r)
            if sp is not None and self.p.spatial_avoid:
                cand = np.array(sp.sample_waypoint(
                    self.rng, self.region, margin=130, near=n,
                    radius=rr, avoid=True))
            else:
                cand = np.array(self.region.random_point(
                    self.rng, margin=130, near=n, radius=rr))
            nov = self._novelty((int(cand[0]) // 320, int(cand[1]) // 320))
            score = nov if haunt is None else -float(np.linalg.norm(cand - haunt[0]))
            if score > best_score:
                best, best_score = cand, score
            if nov > 240.0:
                break                      # fresh enough — stop early
        if haunt is not None:
            # Keep the sampler's draws and novelty early exit unchanged.
            # Even a one-candidate pool should lead toward home, rather
            # than needing extra draws to find a familiar candidate.
            best = self._near_haunt(best, haunt[0])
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
    def _standoff(self) -> float:
        """The lean (reaching out): felt safety decides how close the
        curious standoff is — a comfortable creature sidles in, an
        uneasy one keeps the full respectful distance."""
        d = self.p.preferred_distance
        if self.keeping_space():
            return max(360.0, d * 2.1)
        if self.ctx.enabled:
            d *= 1.15 - 0.55 * self.ctx.comfort
        return d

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
                if self._dragging:
                    # A held grip is accepted, not dimpled — the skin
                    # would otherwise repel the very hand carrying it
                    # and the carry would slip no matter the tug.
                    brush *= 0.10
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
        # Distant attention is internal spring shaping. The touch field
        # is deliberately local and cannot reach a hand at offer distance.
        attention_dir = None
        reach = 0.0
        nerve = self._nerve_level(pos, perc)
        if brush == 0.0 and nerve >= 0.25:
            toward = perc.cursor_pos - pos
            distance = float(np.linalg.norm(toward))
            if distance > 1e-6:
                attention_dir = toward / distance
                reach = 0.38 * nerve * self.ctx.comfort
        if brush == 0.0 and attention_dir is None and \
                self._ledge is not None and self.state == State.REST:
            # The perched lean: a peeking creature tips out over the
            # edge it is watching; an idle perched one angles a little
            # toward the hand nearby. Both stay soft — the feet never
            # leave the ledge.
            goal = self._ledge_goal
            toward = None
            reach = 0.0
            if goal is not None and goal[2] == "peek":
                toward = np.array(
                    [1.0 if goal[0] > pos[0] else -1.0, 0.35])
                reach = 0.30
            elif perc.cursor_pos is not None and \
                    perc.dist_cursor < p.interest_radius * 1.25 and \
                    perc.cursor_speed < 900.0:
                toward = perc.cursor_pos - pos
                reach = 0.16 * \
                    (self.ctx.comfort if self.ctx.enabled else 0.7)
            if toward is not None:
                n = float(np.linalg.norm(toward))
                if n > 1e-6:
                    attention_dir = toward / n
        if attention_dir is None and self._dragging:
            # carried slow and calm over a real floor: lean a little
            # toward the ledge on offer — the tuck-in announces itself
            # before the release lands it
            anchor = self._place_ready_anchor(pos, perc)
            if anchor is not None:
                toward = np.asarray(anchor["point"], dtype=float) - pos
                n = float(np.linalg.norm(toward))
                if n > 1e-6:
                    attention_dir = toward / n
                    reach = 0.22
        if self._attending_line(perc) or \
                (self._pointout_mark is not None and
                 self.state in (State.WANDER, State.CURIOUS, State.RECOVER)):
            breath_amp *= 0.80
            tension -= 0.06
        return SomaticState(
            breath_rate=breath_rate, breath_amp=breath_amp,
            tension=tension, buoyancy_scale=buoy,
            perch_y=perch_y, cursor_pos=cursor_pos, cursor_brush=brush,
            anticipate_dir=attention_dir, anticipate=reach)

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

        if self.keeping_space() and self.state in (State.WANDER, State.CURIOUS, State.RECOVER):
            out.drive = self._space_drive(body, perc)
            out.extra_damping = 1.0
            return out

        if (self.duet.listening or self.remember_gesture.active or self.waiting_for_line()) \
                and self.state in (State.WANDER, State.CURIOUS, State.RECOVER):
            # A visible turn: stay nearby and watch, rather than chasing
            # the hand and changing the stage beneath its drawing.
            out.drive = -body.vel[0] * 5.0
            out.extra_damping = 2.0
            return out

        if self._pointout_mark is not None and \
                self.state in (State.WANDER, State.CURIOUS, State.RECOVER):
            # An open point-out is a turn of its own: hold beside the
            # mark it is showing instead of wandering off — the hand's
            # circle answers on the same stage the point was made on.
            if self._pointout_stand is not None and \
                    np.linalg.norm(self._pointout_stand - pos) > 20.0:
                out.drive = st.arrive(
                    pos, body.vel[0], self._pointout_stand,
                    cruise=140.0, slow_radius=90.0, gain=4.2,
                    max_accel=2000.0)
            else:
                out.drive = -body.vel[0] * 5.0
            out.extra_damping = 2.0
            return out

        if self.state == State.WANDER:
            if self.waypoint is None:
                self._new_waypoint(pos)
            haunt = None
            if self.regard.mode == "haunt" and \
                    self.regard.interest > 0.30 and speed < 180.0:
                haunt = self._tired_haunt(pos)
                if haunt is not None and np.linalg.norm(self.waypoint - haunt[0]) > \
                        self.regard.CELL * 0.5 + 1e-6:
                    # A waypoint chosen while lively must not pull against
                    # the tired gaze until its old deadline expires.
                    self.waypoint = self._near_haunt(self.waypoint, haunt[0])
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
            elif self.regard.enabled and self.regard.mode == "recall" and \
                    self.regard.interest > 0.35 and speed < 140.0:
                # A lighter nudge than a fresh notice. The mark is a
                # place to drift toward, not a target to chase.
                out.drive = out.drive + self.regard.dir * (
                    90.0 * float(self.regard.interest))
            elif haunt is not None:
                toward = haunt[0] - pos
                distance = float(np.linalg.norm(toward))
                if distance > 1e-6:
                    out.drive += toward / distance * min(
                        135.0 * float(self.regard.interest), distance * 1.2)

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
                to_c / d * self._standoff() + side * 55
            # spatial curiosity: shy/uneasy Diffy peeks from behind a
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
                        # a finished curiosity peek reports its arrival
                        # whether or not a continuation is queued
                        if self._curiosity_cid is not None:
                            self.curiosity_done.append(
                                (self._curiosity_cid, "arrived"))
                            self._curiosity_cid = None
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
                    if name == "duet":
                        # Track the offered line with its tangent velocity.
                        # Arrival alone cuts tight loops into a lagging oval.
                        h = min(0.003, 0.5 / m.duration)
                        lo, hi = max(0.0, tau - h), min(1.0, tau + h)
                        tangent = (m.target(hi) - m.target(lo)) / (
                            (hi - lo) * m.duration)
                        desired = st.clamp_norm(tangent + (target - pos) * 5.0,
                                                m.cruise)
                        out.drive = st.clamp_norm((desired - body.vel[0]) * 9.0,
                                                  m.max_accel)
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
            ledge = self._ledge_update(body, pos)
            if ledge is not None:
                # Standing on a real surface — the ledge is the floor,
                # not a waypoint. The rest point slides along it: held
                # where it settled, or carried toward a sidle/peek goal
                # the planning tick chose.
                ring = float(getattr(getattr(body, "p", None),
                                     "ring_radius", 52.0) or 52.0)
                left, right = ledge["interval"]
                inset = ring * 0.9 + 20.0
                # park clear of the titlebar's right-hand controls —
                # the same inset the walk planner respects
                ctrl = 120.0 if ledge["kind"] == "window" and \
                    right - left >= max(300.0, 2.0 * inset + 140.0) \
                    else 0.0
                lo = left + inset
                hi = max(lo, right - inset - ctrl)
                goal = self._ledge_goal
                if goal is not None:
                    gx, _until, gkind = goal
                    if gkind == "peek":
                        # a peek leans out over the end of the ledge —
                        # the body may pass the interval's lip but never
                        # by more than a ring's worth
                        tx = min(max(gx, left - ring * 0.30),
                                 right + ring * 0.30)
                    elif hi > lo:
                        tx = min(max(gx, lo), hi)
                    else:
                        tx = (left + right) * 0.5
                elif self._ledge_home_x is not None and hi > lo:
                    tx = min(max(float(self._ledge_home_x), lo), hi)
                else:
                    tx = (left + right) * 0.5
                target = np.array([tx, float(ledge["top"]) - 34.0])
                out.drive = st.arrive(pos, body.vel[0], target,
                                      cruise=64.0 if goal is not None
                                      else 42.0,
                                      slow_radius=46, gain=5.0,
                                      max_accel=1600)
                # less drag while it actually walks — the surface still
                # brakes a creature that is simply holding its spot
                out.extra_damping = 2.0 if goal is not None else 3.4
                if self._ledge_brace > 0.004:
                    out.brace = self._ledge_brace
                    self._ledge_brace *= max(0.0, 1.0 - dt * 4.0)
            else:
                if self.waypoint is None or (self.t_state < 0.1 and
                                             self.t > self._placed_until):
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
                    haunt = self._tired_haunt(pos)
                    home = None
                    if haunt is not None:
                        point, affinity = haunt
                        distance = float(np.linalg.norm(point - pos))
                        if affinity >= 0.35 and distance < 320.0 and (
                                perch is None or distance < np.linalg.norm(perch - pos)):
                            home = point
                            perch = None   # a familiar place is not a physical ledge
                    self.waypoint = home.copy() if home is not None else \
                        np.array(perch, dtype=float) if perch is not None else pos.copy()
                    # the ledge surface sits `hover` px below the perch point
                    self._perch_y = float(perch[1] + 34.0) \
                        if perch is not None else None
                out.drive = st.arrive(pos, body.vel[0], self.waypoint,
                                      cruise=45, slow_radius=60,
                                      gain=2.4, max_accel=900)
                out.extra_damping = 3.2

        if self._dragging:
            # Held in the hand its own wandering hushes — the tug above
            # is the story of a carry; a creature that keeps driving
            # toward its own waypoint walks out of the grip.
            out.drive = np.zeros(2)

        return out
