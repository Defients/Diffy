"""Sim — wires Region + SoftBody + Brain into one deterministic creature.

    sim = Sim(region, params, seed=7)
    sim.step(dt, percept)         # fixed-step update
    snap = sim.snapshot(alpha)    # interpolated render state

Everything here is platform-free: percept inputs come from a CursorTracker
fed by Win32 code in production, or by scripted paths in tests/replays.
"""

from __future__ import annotations

import numpy as np

from ..impressions import Glass
from .body import SoftBody, BodyParams
from .brain import Brain, Params, Percept, State
from .events import ContactSensor, PRI_TOUCH
from .region import Region
from .perception import CursorTracker
from .spatial import SpatialModel


class Sim:
    def __init__(self, region: Region, params: Params | None = None,
                 body_params: BodyParams | None = None,
                 center=None, seed: int | None = None):
        self.rng = np.random.default_rng(seed)
        self.region = region
        self.p = params or Params()
        if center is None:
            host = region.rects[0]
            center = (host.cx, host.cy)
        # BodyParams are the *canonical* unscaled baseline — SoftBody keeps a
        # deep copy and derives effective geometry via set_scale(), so runtime
        # resizing never compounds (no double-scaling, no drift).
        self.body = SoftBody(body_params or BodyParams(), center=center,
                             rng=self.rng)
        if self.p.size_scale != 1.0:
            self.body.set_scale(self.p.size_scale, instant=True)
        self.brain = Brain(region, self.p, rng=self.rng)
        # V1.3 spatial awareness: platform-free model fed by the app's
        # Win32 observer. The brain shares it for spatial intent (M7).
        self.spatial = SpatialModel(enabled=False)
        self.brain.spatial = self.spatial
        self.tracker = CursorTracker()
        self.contact = ContactSensor()   # silhouette-aware touch bands
        self.cursor_ok = True
        self.last_percept = Percept()
        self.last_out = None            # most recent brain Output
        self.mind_bridge = None         # optional; no provider/UI imports in sim
        self._home = None               # HomeMap — app wires it via the
                                        # home property so one assignment
                                        # reaches brain + regard too
        self.glass = Glass()
        self.glass.bounds = self            # live via contains() — the
        self.brain.glass = self.glass       # region may be rebuilt later
        self._click_prev = False        # left-button edge tracking
        self.t = 0.0

    @property
    def home(self):
        return self._home

    @home.setter
    def home(self, v):
        """The place-memory seam: brain reads it (Phase 3+), regard
        writes to it on every place note. All stay valid at None."""
        self._home = v
        self.brain.home = v
        self.brain.regard.home = v

    def feed_cursor(self, pos):
        """Feed a raw cursor sample (or None) at the current sim time."""
        # the hand's point also wakes the glass — marks near it open up
        self.glass.set_attention(pos)
        frag = self.tracker.update(self.t, pos) if pos is not None else None
        c = self.body.center
        if frag is None:
            self.contact.update(self.body, None)
            self.last_percept = Percept(
                user_idle_s=self.last_percept.user_idle_s)
            return
        d = float(np.linalg.norm(frag["pos"] - c))
        level, entered = self.contact.update(
            self.body, frag["pos"], ring_radius=self.body.p.ring_radius)
        self.last_percept = Percept(
            cursor_pos=frag["pos"], cursor_vel=frag["vel"],
            cursor_speed=frag["speed"], dist_cursor=d,
            cursor_sudden=frag["sudden"],
            user_idle_s=self.last_percept.user_idle_s,
            contact=level, contact_pos=(
                None if self.contact.nearest is None else
                np.array(self.contact.nearest[1:], dtype=np.float64)),
            lmb_down=self._click_prev)
        # Rising-edge contact events — posted to the brain's bus so a
        # cursor arriving at the skin can prime anticipation even when
        # no decision tick lands on this step.
        if entered in (ContactSensor.NEAR, ContactSensor.TOUCH):
            self.brain.events.post(
                "near_touch", self.t, pos=frag["pos"],
                local=self.contact.nearest, source="cursor",
                priority=PRI_TOUCH, ttl=0.5)

    def feed_click(self, down: bool) -> bool:
        """Left-button edge routed through the sim so click semantics
        stay platform-free: a click is only a *poke* when the cursor is
        genuinely on the creature's skin (ContactSensor TOUCH band —
        silhouette-aware, hysteresis-stable). Ambient clicks elsewhere
        on the desktop are user activity, not stimulus.

        V1.4.1: qualifying clicks post a latched `poke` event on the
        brain's event bus — delivery no longer depends on which sim
        step relative to the 120 ms decision cadence it arrives on.
        `last_percept.user_clicked` is kept as a one-step compatibility
        flag (tests/debug); behavior consumes the event, not the flag.
        """
        down = bool(down)
        poke = False
        if down and not self._click_prev:
            if self.contact.touching and \
                    self.last_percept.cursor_pos is not None:
                self.brain.events.post(
                    "poke", self.t, pos=self.last_percept.cursor_pos,
                    local=self.contact.nearest, source="cursor",
                    priority=PRI_TOUCH, ttl=0.8)
                self.last_percept.user_clicked = True
                poke = True
        self._click_prev = down
        return poke

    def set_user_idle(self, seconds: float):
        self.last_percept.user_idle_s = seconds

    def contains(self, x, y, margin=0.0):
        """Region containment for the glass's bounds — resolves against
        the CURRENT region so a monitor-layout rebuild can't strand the
        glass on a stale map."""
        return self.region.contains(x, y, margin)

    def reform(self, body_params: BodyParams) -> None:
        """Transform the body's geometry in place — evolution's physical
        act. The mind is untouched: the brain reads the body fresh as a
        per-step argument, so memory, intention, mood and every work-in-
        progress gesture persist exactly as they should. What transfers
        is physical continuity: position and the motion it carried.

        Deterministic given the same life replayed: the new body's
        cosmetic layout draws from the sim's own rng stream, so the
        same seed at the same moment reforms identically. Must be
        called BETWEEN steps, never mid-step."""
        old = self.body
        center = old.center.copy()
        core_vel = old.vel[0].copy()
        scale = float(getattr(self.p, "size_scale", 1.0))
        new = SoftBody(body_params, center=center, rng=self.rng)
        # the motion it carried: core velocity transfers whole, the
        # ring inherits it too — the spring lattice re-equilibrates
        # within a breath, which is honestly what a new body does
        new.vel[:] = core_vel
        self.body = new
        if scale != 1.0:
            new.set_scale(scale, instant=True)

    def set_size_scale(self, s: float, instant: bool = False) -> float:
        """Runtime body-size control. Updates `Params.size_scale` (brain
        maneuver geometry reads it live) and drives a smooth, drift-free
        soft-body resize. Returns the applied target after clamping."""
        s = float(np.clip(s, SoftBody.SIZE_MIN, SoftBody.SIZE_MAX))
        self.p.size_scale = s
        self.body.set_scale(s, instant=instant)
        return s

    def step(self, dt):
        self._glass_step(dt)
        if (self.mind_bridge is not None and self.mind_bridge.attending
                and self.mind_bridge.gaze_target is not None
                and not self.brain.busy_embodied()):
            self.brain.regard.notice(self.mind_bridge.gaze_target, self.t, salience=0.45)
        out = self.brain.update(dt, self.body, self.last_percept)
        if self.mind_bridge is not None:
            try:
                self.mind_bridge.apply(out, self.body, dt,
                                       busy=self.brain.busy_embodied())
            except TypeError:
                # A duck-typed bridge predating the busy kwarg still works.
                self.mind_bridge.apply(out, self.body, dt)
        self.body.step(dt, drive=out.drive, region=self.region,
                       extra_damping=out.extra_damping, brace=out.brace,
                       somatic=getattr(out, "somatic", None))
        self.t += dt
        self.last_out = out
        # one-step compatibility flag: consumed every step (V1.4.1 —
        # behavior reads the latched event, never this flag)
        self.last_percept.user_clicked = False
        return out

    def _glass_step(self, dt):
        rest_age = float(self.brain.t_state if self.brain.state == State.REST else 0.0)
        self.glass.observe(
            t=self.t, dt=float(dt), state=self.brain.state.name,
            pos=self.body.center, rest_age=rest_age,
            perched=bool(getattr(self.body, "perched", False)),
        )
        # the mark the creature is pointing out — the glass makes it
        # beckon so the hand can see which memory it was shown
        self.glass.point(self.brain._pointout_mark)
        self.brain.recall_point = self.glass.recall_target(self.body.center)

    def snapshot(self):
        """Render-facing state (positions are fixed-step; caller may
        interpolate between successive snapshots)."""
        return {
            "pos": self.body.pos.copy(),
            "radius": self.body.radius.copy(),
            "vel": self.body.vel.copy(),
            "center": self.body.center.copy(),
            "speed": self.body.speed,
            "deform": self.body.deformation(),
            "energy": self.body.kinetic_energy(),
            "state": self.brain.state.name,
            "maneuver": self.last_out.maneuver if self.last_out else None,
            # V1.5: authoritative intent/phase for trails + Studio debug —
            # consumers no longer parse "name:phase" strings.
            "intent": ({} if self.brain.intent_arb.active is None else {
                "kind": self.brain.intent_arb.active.kind,
                "phase": self.brain.intent_arb.active.phase,
                "dir": tuple(float(x) for x in
                             self.brain.intent_arb.active.direction),
                "anticipation": float(
                    self.brain.intent_arb.active.anticipation),
                "source": self.brain.intent_arb.active.source,
            }) if self.brain.state.name == "PERFORM" else {},
            "waypoint": None if self.brain.waypoint is None else
                        self.brain.waypoint.copy(),
            "edge_hit": self.body.edge_hit,
            "t": self.t,
            "size_scale": self.body.size_scale,
            "size_target": self.body.size_target,
            "body_radius": float(self.body.radius[0]),
            # V1.3: continuous behavioral context for trails reactivity and
            # diagnostics — {} when the adaptive layer is disabled.
            "behavior": self.brain.ctx.as_dict(),
            # Regard: where the inner light is looking. {} when adaptive
            # presence is off, so the shader stays on the legacy path.
            "regard": self.brain.regard.as_dict(),
            # DCE curiosity: whether an investigate interest is latched
            # (diagnostics + stardust, never the target's raw payload).
            "curiosity": {
                "interest": self.brain._interest is not None,
                "point": (None if self.brain._interest is None else
                          (float(self.brain._interest["point"][0]),
                           float(self.brain._interest["point"][1]))),
            },
            "duet": {
                "phase": ("listening" if self.brain.duet.listening else
                          "asking" if self.brain.state == State.PERFORM
                          and self.brain.intent_arb.active is not None
                          and self.brain.intent_arb.active.source == "offer" else
                          "offering" if self.brain.state == State.PERFORM
                          and self.brain.intent_arb.active is not None
                          and self.brain.intent_arb.active.source == "gesture_after_you" else
                          "echo" if self.brain.state == State.PERFORM
                          and self.brain.intent_arb.active is not None
                          and self.brain.intent_arb.active.source == "gesture_echo" else
                          "answering" if self.brain.state == State.PERFORM
                          and self.brain.maneuver is not None
                          and self.brain.maneuver.name == "duet" else
                          "your_turn" if self.brain.waiting_for_line() else "idle"),
                "riff": bool(self.brain.duet.offered_riff),
                "motif": bool(self.brain.duet.offered_motif),
            },
            "space": {
                "active": self.brain.keeping_space(),
                "seconds": max(0.0, self.brain._space_until - self.brain.t)
                if self.brain.keeping_space() else 0.0,
            },
            "shared_attention": {
                "phase": ("circling" if self.brain.remember_gesture.active else
                          "remembering" if self.glass.shared_target() is not None else
                          "pointing" if self.brain._pointout_mark is not None else
                          "idle"),
            },
            "glass": self.glass.snapshot(),
            # V1.4: somatic embodiment — breathing cadence, perch and
            # tactile contact state for the creature shader.
            "somatic": {
                "breath_rate": getattr(
                    getattr(self.last_out, "somatic", None),
                    "breath_rate", 1.9),
                "tactile": float(self.body.tactile_strain),
                "perched": bool(self.body.perched),
                "cursor_pos": None
                if getattr(self.last_out, "somatic", None) is None
                or self.last_out.somatic.cursor_pos is None
                else np.asarray(self.last_out.somatic.cursor_pos,
                                dtype=np.float32),
            },
            # V1.3: desktop spatial awareness — window coverage at the
            # creature's center + observed topology for diagnostics/M7+.
            "spatial": {
                "enabled": self.spatial.enabled,
                "stale": self.spatial.is_stale(),
                "windows": len(self.spatial.windows),
                "covered": self.spatial.covered(
                    self.body.center[0], self.body.center[1]),
                "ledge": self.brain._ledge is not None,
                # where the perched body is headed along its surface —
                # "perched" while settled, the walk kind while exploring
                "ledge_mode": ("idle" if self.brain._ledge is None else
                               (self.brain._ledge_goal[2]
                                if self.brain._ledge_goal is not None
                                else "perched")),
                # carry-to-perch readiness: the hand is slow+calm over a
                # real ledge — the tell before the release lands
                "place_ready": self.brain._place_ready_anchor(
                    self.body.center, self.last_percept) is not None,
            },
        }
