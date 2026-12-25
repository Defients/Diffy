"""The transformation ceremony — the witnessed beat of becoming.

Not a restart swap, not a menu consequence: the creature gathers
itself in the heart of its room, dissolves into light, and what the
light returns is more than it was. The mind never leaves — the same
brain steps through every frame of its own transformation, because
identity continuity is not a metaphor here, it is the architecture.

Phases:

  gather    — steered to the room's heart; patient and refusal-
              tolerant exactly like the pressing (a dragged creature
              is never force-marched through its own becoming)
  swaddle   — the creature dims into a growing cocoon of light-motes;
              the room dims with it, attention narrowing to one point
  reform    — at peak occlusion the body reforms. Unseen, instant,
              permanent — and flushed to disk before the light moves
              again, exactly like the build snap
  emerge    — the light opens outward and the new form rises with it:
              the first motion it ever makes, species-keyed by the
              guidance pull (sharp for the edge, curving for the
              lumen, a slow grand rise for the crown)
  regard    — a held beat looking out at the one who watched. Then
              the room is simply the room again, with someone new
              standing in it

The director is pure choreography, guided through the same refusal-
tolerant vocabulary as the pressing: regard notices and waypoint
invitations, never force. It exposes visual state (alpha, cocoon,
room dim) — the runtime and renderer do the drawing.
"""

from __future__ import annotations

import math

import numpy as np

from ..sim.brain import State

GATHER_TIMEOUT_S = 16.0       # patient, not forever — interruption
                              # simply re-arms at the next opening
GATHER_NEAR_PX = 44.0
GATHER_SLOW_PX_S = 95.0
GATHER_STILL_S = 1.1
SWADDLE_S = 2.8
REFORM_HOLD_S = 0.7
EMERGE_S = 2.4
REGARD_S = 2.6

# species-keyed emergence pull: (rise px, lateral curve px, pull
# salience). The body's own physics does the expressive work — the
# guidance only asks.
EMERGENCE_PULL = {
    "dart":     (70.0, 30.0, 0.85),     # que.edge — sharp, decided
    "spiral":   (55.0, 65.0, 0.6),      # piv.lumen — the unfurling
    "flourish": (85.0, 10.0, 0.45),     # glim.crown — the grand rise
}


class TransformationCeremony:
    """One-shot choreographer. The runtime owns its lifetime exactly
    as it owns the build and pressing directors'."""

    def __init__(self, rect, branch, spec, center_local):
        self.rect = rect                  # desktop-space den Rect
        self.branch = branch
        self.spec = spec or {}
        self.spot = (float(center_local[0]), float(center_local[1]))
        self.phase = "gather"
        self.t = 0.0
        self.t_phase = 0.0
        self.finished = False
        self.aborted = False              # gather timed out — re-arm later
        self.reform_fired = False         # the latch — exactly once
        self.events = []
        self._still = 0.0

    # --------------------------------------------------------- visuals
    @property
    def creature_alpha(self):
        """How visible the body itself is — the dissolve into light
        and back. The compositor scales the creature frame by this."""
        if self.phase == "swaddle":
            u = min(1.0, self.t_phase / SWADDLE_S)
            return 1.0 - 0.88 * (u * u)              # ease-in dim
        if self.phase == "reform":
            return 0.12
        if self.phase == "emerge":
            u = min(1.0, self.t_phase / EMERGE_S)
            return 0.12 + 0.88 * (u ** 0.6)          # quicken back
        return 1.0

    @property
    def cocoon(self):
        """Cocoon descriptor for the renderer: converging light-motes
        and a central bloom at the ceremony spot, den-local."""
        if self.phase == "swaddle":
            u = min(1.0, self.t_phase / SWADDLE_S)
            return {"x": self.spot[0], "y": self.spot[1], "u": u,
                    "bloom": u * 0.8, "ring": 1.0 - u * 0.55,
                    "outward": 0.0}
        if self.phase == "reform":
            pulse = 0.5 + 0.5 * math.sin(
                self.t_phase * math.pi / max(0.1, REFORM_HOLD_S))
            return {"x": self.spot[0], "y": self.spot[1], "u": 1.0,
                    "bloom": 0.8 + 0.2 * pulse, "ring": 0.45,
                    "outward": 0.0}
        if self.phase == "emerge":
            u = min(1.0, self.t_phase / EMERGE_S)
            return {"x": self.spot[0], "y": self.spot[1], "u": 1.0 - u,
                    "bloom": (1.0 - u) * 0.85, "ring": 0.45 + u * 0.9,
                    "outward": u}
        return None

    @property
    def room_dim(self):
        """How much the room itself dims — attention narrowing."""
        if self.phase in ("swaddle", "reform"):
            c = self.cocoon
            return 0.35 * (c["u"] if c else 0.0)
        if self.phase == "emerge":
            return 0.35 * max(0.0, 1.0 - self.t_phase / EMERGE_S)
        return 0.0

    # --------------------------------------------------------- helpers
    def _desktop(self, x, y):
        return (self.rect.left + x, self.rect.top + y)

    def _guide(self, brain, x, y, salience=0.5):
        at = self._desktop(x, y)
        try:
            brain.regard.notice(np.array(at, dtype=float), brain.t,
                                salience=salience)
        except Exception:
            pass
        if brain.state == State.WANDER:
            try:
                brain.waypoint = np.array(at, dtype=float).copy()
                brain.wp_deadline = brain.t + 1.0
            except Exception:
                pass

    def _release(self, brain):
        try:
            brain.waypoint = None
        except Exception:
            pass

    def _advance(self, phase):
        self.phase = phase
        self.t_phase = 0.0

    def _body_near(self, body_center, x, y, radius):
        if body_center is None:
            return False
        try:
            dx = float(body_center[0]) - self._desktop(x, y)[0]
            dy = float(body_center[1]) - self._desktop(x, y)[1]
        except (TypeError, IndexError, ValueError):
            return False
        return (dx * dx + dy * dy) ** 0.5 < radius

    # --------------------------------------------------------- stepping
    def step(self, dt, now, brain, body_center=None, body_speed=0.0):
        """Same contract as the pressing: the brain guides, the body
        is the truth, nearness arrives from the runtime."""
        if self.finished or self.aborted:
            return
        self.t += dt
        self.t_phase += dt
        ph = self.phase

        if ph == "gather":
            self._guide(brain, self.spot[0], self.spot[1], salience=0.55)
            near = self._body_near(body_center, self.spot[0],
                                   self.spot[1], GATHER_NEAR_PX + 20.0)
            slow = float(body_speed) < GATHER_SLOW_PX_S
            if near and slow:
                self._still = min(GATHER_STILL_S + 0.5, self._still + dt)
            else:
                self._still = max(0.0, self._still - dt * 0.5)
            if self._still >= GATHER_STILL_S:
                self._advance("swaddle")
            elif self.t_phase >= GATHER_TIMEOUT_S:
                # the room never forces a becoming — release the
                # creature; consent stays armed for the next opening
                self._release(brain)
                self.aborted = True
            return

        if ph == "swaddle":
            # held in place by the light's own invitation — gentle,
            # the body physics settling into stillness on its own
            self._guide(brain, self.spot[0], self.spot[1], salience=0.3)
            if self.t_phase >= SWADDLE_S:
                self._advance("reform")
            return

        if ph == "reform":
            if not self.reform_fired:
                self.reform_fired = True
                self.events.append("reform")   # the runtime acts once
            if self.t_phase >= REFORM_HOLD_S:
                self._advance("emerge")
            return

        if ph == "emerge":
            gesture = str((self.spec.get("emergence") or {})
                          .get("gesture", "dart"))
            rise, curve, salience = EMERGENCE_PULL.get(
                gesture, EMERGENCE_PULL["dart"])
            u = min(1.0, self.t_phase / EMERGE_S)
            # the pull rises and curves as the light opens — the new
            # form's first motion, asked, never scripted
            px = self.spot[0] + curve * math.sin(u * math.pi)
            py = self.spot[1] - rise * u
            self._guide(brain, px, py, salience=salience)
            if self.t_phase >= EMERGE_S:
                self._advance("regard")
            return

        if ph == "regard":
            # outward — toward the glass, the one who watched. The
            # den's front is +y in local space; the regard notice does
            # the looking, no steering.
            self._guide(brain, self.spot[0], self.spot[1] + 30.0,
                        salience=0.25)
            if self.t_phase >= REGARD_S:
                self._release(brain)
                self.finished = True
            return
