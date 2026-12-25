"""The pressing — how a memory becomes an object.

Not construction. No materials gather, nothing is assembled. The
creature goes to a quiet place in the room, becomes still for a
moment, and the keepsake is simply there — pressed out of a moment
it carries. The beat is deliberately shorter and quieter than a
build: this is recollection, not engineering.

Phases: approach -> still -> press -> linger -> finished. All
guidance is refusal-tolerant exactly like the build director's — the
creature's honest behavior reads around the beat rather than being
steamrolled by it.
"""

from __future__ import annotations

import numpy as np

from ..sim.brain import State

# timing — recollection is brief. Species pace does not modulate the
# pressing: this is not craft, it is memory, and memory takes the
# time it takes for every creature alike.
APPROACH_S = 4.0         # worst-case travel before pressing anyway
STILL_S = 2.6            # the quiet moment — the emotional center
PRESS_S = 1.2            # the object arriving
LINGER_S = 2.4           # a last regard before the beat releases
GUIDE_RADIUS = 46.0      # close enough to the spot to count as there


class PressingDirector:
    """One-shot choreographer for a crystallization. The runtime owns
    its lifetime exactly as it owns the BuildDirector's."""

    def __init__(self, rect, rng, spot_local, entry_kind=None):
        self.rect = rect                # desktop-space den Rect
        self.rng = rng                  # the den-local rng, never the sim's
        self.spot = (float(spot_local[0]), float(spot_local[1]))
        self.entry_kind = entry_kind
        self.phase = "approach"
        self.t = 0.0
        self.t_phase = 0.0
        self.finished = False
        self.pressed = False            # the object arrived this beat
        self._still_accum = 0.0         # quiet time gathered near the spot
        self.press_at_local = self.spot  # where the press will land
        self.events = []

    # ------------------------------------------------------------ helpers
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

    def _body_near(self, body_center, x, y):
        if body_center is None:
            return False
        try:
            dx = float(body_center[0]) - self._desktop(x, y)[0]
            dy = float(body_center[1]) - self._desktop(x, y)[1]
        except (TypeError, IndexError, ValueError):
            return False
        return (dx * dx + dy * dy) ** 0.5 < GUIDE_RADIUS + 20.0

    # ------------------------------------------------------------ stepping
    def step(self, dt, now, brain, body_center=None):
        """The brain guides; the body is the truth. `body_center` is
        the resident's desktop position — the brain has no body of its
        own, so nearness arrives from the runtime, which has both."""
        if self.finished:
            return
        self.t += dt
        self.t_phase += dt
        ph = self.phase
        if ph == "approach":
            self._guide(brain, self.spot[0], self.spot[1])
            if self._body_near(body_center, self.spot[0],
                               self.spot[1]) or \
                    self.t_phase >= APPROACH_S:
                self._advance("still")
        elif ph == "still":
            # the quiet — the emotional center of the beat. The soft
            # invitation continues regardless; stillness accumulates
            # while the body is genuinely near and decays when it
            # wanders — recollection interrupted honestly resumes,
            # it does not snap back to zero.
            self._guide(brain, self.spot[0], self.spot[1], salience=0.35)
            if self._body_near(body_center, self.spot[0], self.spot[1]):
                self._still_accum = min(STILL_S + 1.0,
                                        self._still_accum + dt)
            else:
                self._still_accum = max(0.0, self._still_accum - dt * 0.5)
            if self._still_accum >= STILL_S:
                self._advance("press")
        elif ph == "press":
            # the arrival — the runtime listens for pressed and makes
            # the object exist. One frame of ceremony, nothing more.
            if not self.pressed:
                self.pressed = True
                self.events.append("pressed")
            if self.t_phase >= PRESS_S:
                self._advance("linger")
        elif ph == "linger":
            self._guide(brain, self.spot[0], self.spot[1], salience=0.3)
            if self.t_phase >= LINGER_S:
                self._release(brain)
                self.finished = True
