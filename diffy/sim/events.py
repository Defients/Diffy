"""Deterministic stimulus event delivery (V1.4.1).

One-shot stimuli (pokes, gestures, window sweeps, perch offers) are
*events*, not per-step flags. The brain owns a bounded bus; producers
(Sim.feed_click, gesture detectors, spatial observers) post stamped
events. The brain drains the bus every sim step:

  * reflex-class events (sudden cursor jerk, window sweep) may trigger
    a same-step physical response — they never wait for a planning tick;
  * decision-class events (pokes, gestures, perch offers) latch inside
    the brain until the next DECISION_DT tick or their TTL expires.

This removes the V1.4.0 defect where a click arriving between decision
ticks was consumed and silently dropped, and keeps delivery order
deterministic (FIFO, stamped with sim time).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np


# --- event classes ------------------------------------------------------
# Lower number -> handled sooner. Reflexes are acted on during the drain
# step itself; the rest latch until the next planning evaluation.
PRI_REFLEX = 0        # urgent physical reaction (jerk, sweep, collision)
PRI_TOUCH = 1         # tactile interaction (poke, brush, sustained touch)
PRI_GESTURE = 2       # recognized cursor gesture (pet, scoop, circle, wave, beckon)
PRI_DECISION = 3      # planning inputs (perch offer, topology change)
PRI_AMBIENT = 4       # informational only


@dataclass
class StimEvent:
    """One delivered stimulus. `pos` is screen-space; `local` is the
    body-space contact descriptor (particle index + offset) when the
    event physically touches the creature."""
    eid: int
    kind: str                      # "poke"|"near_touch"|"brush"|"sudden"|
                                   # "window_sweep"|"perch"|"topology"|
                                   # "user_request"|"gesture_pet"|
                                   # "gesture_scoop"|"gesture_drag"|
                                   # "gesture_release"|"gesture_circle"|
                                   # "gesture_wave"|"gesture_beckon"|
                                   # "gesture_throw"
    t: float                       # sim-time stamp of arrival
    pos: np.ndarray | None = None
    local: tuple | None = None     # (particle_idx, dx, dy) body-relative
    source: str = "user"
    confidence: float = 1.0
    priority: int = PRI_DECISION
    ttl: float = 0.8               # s before an unconsumed event expires
    consumed: bool = False
    target_id: int | None = None   # session impression id, never a fact

    def expired(self, now: float) -> bool:
        return (now - self.t) > self.ttl


class EventBus:
    """Bounded FIFO of unexpired stimulus events.

    Producers post; the brain drains once per sim step. `drain` pops
    everything posted since the last call — latching/expiration policy
    lives in the consumer, keeping the bus itself trivially correct.
    """

    def __init__(self, capacity: int = 48):
        self._q: deque[StimEvent] = deque(maxlen=capacity)
        self._next_id = 1
        self.posted_total = 0

    def __len__(self) -> int:
        return len(self._q)

    def post(self, kind: str, t: float, pos=None, local=None,
             source: str = "user", confidence: float = 1.0,
             priority: int = PRI_DECISION, ttl: float = 0.8,
             target_id: int | None = None) -> StimEvent:
        ev = StimEvent(
            eid=self._next_id, kind=kind, t=float(t),
            pos=None if pos is None else np.asarray(pos, dtype=np.float64),
            local=local, source=source,
            confidence=float(confidence), priority=int(priority),
            ttl=float(ttl), target_id=target_id)
        self._next_id += 1
        self.posted_total += 1
        self._q.append(ev)
        return ev

    def drain(self, now: float) -> list[StimEvent]:
        """Pop all queued events not yet expired (FIFO order)."""
        out: list[StimEvent] = []
        while self._q:
            ev = self._q.popleft()
            if not ev.expired(now):
                out.append(ev)
        return out

    def clear(self) -> None:
        self._q.clear()


class ContactSensor:
    """Silhouette-aware contact bands with hysteresis (V1.4.1 §3).

    Contact is measured against the *rendered* skin — the same inflated
    particle radii the rasterizer uses (outer balls ×1.2, core ×1.4) —
    so "touch" means the cursor visibly overlaps the blob, not merely
    approaching its center. Bands (skin distance `d`, px):

        TOUCH  d <= touch_pad          — cursor on/inside the skin
        NEAR   d <= near_pad           — anticipation / cautious zone
        PROX   d <= prox_pad           — awareness, somatic reach

    Every band uses enter/exit hysteresis (exit threshold = enter + ~14%)
    so a cursor hovering at a boundary can't flicker levels. O(n_particles)
    per query — no per-pixel work.
    """

    NONE, PROX, NEAR, TOUCH = "none", "prox", "near", "touch"
    _ORDER = {NONE: 0, PROX: 1, NEAR: 2, TOUCH: 3}

    def __init__(self):
        self.level = self.NONE
        self.skin_dist = 1e9          # px to nearest skin surface
        self.nearest = None           # (particle_idx, px, py) of contact
        self._latched = self.NONE

    def measure(self, body, cursor) -> tuple[float, tuple | None]:
        """(skin_dist, nearest) — distance to the inflated silhouette."""
        cp = np.asarray(cursor, dtype=np.float64)
        dvec = body.pos - cp[None, :]
        di = np.linalg.norm(dvec, axis=1)
        inflate = body.radius * np.where(
            np.arange(body.n) == 0, 1.4, 1.2)
        skin = di - inflate
        i = int(np.argmin(skin))
        return float(skin[i]), (i, float(cp[0]), float(cp[1]))

    def update(self, body, cursor_pos, ring_radius: float | None = None):
        """Advance the band state for this step; returns (level, entered).

        `entered` is the new level when it rose this step (edge trigger),
        else None — producers use it to post near_touch/brush events.
        """
        if cursor_pos is None:
            self.skin_dist = 1e9
            self.nearest = None
            self._latched = self.NONE
            self.level = self.NONE
            return self.NONE, None
        rr = float(ring_radius or body.p.ring_radius)
        touch_pad = max(14.0, rr * 0.22)
        near_pad = max(46.0, rr * 0.85)
        prox_pad = max(130.0, rr * 2.4)
        self.skin_dist, self.nearest = self.measure(body, cursor_pos)
        d = self.skin_dist
        if d <= touch_pad:
            new = self.TOUCH
        elif d <= near_pad:
            new = self.NEAR
        elif d <= prox_pad:
            new = self.PROX
        else:
            new = self.NONE
        # hysteresis: dropping a band requires clearing it by ~14%
        prev = self._latched
        if self._ORDER[new] < self._ORDER[prev]:
            hys = {self.TOUCH: touch_pad, self.NEAR: near_pad,
                   self.PROX: prox_pad}.get(prev, 0.0) * 0.14
            band_edge = {self.TOUCH: touch_pad, self.NEAR: near_pad,
                         self.PROX: prox_pad}.get(prev, 0.0)
            if d <= band_edge + hys:
                new = prev             # still inside the exit margin
        self._latched = new
        self.level = new
        entered = new if self._ORDER[new] > self._ORDER.get(prev, 0) else None
        # recompute: entered only when the *unlatched* rise is genuine
        return new, entered

    @property
    def touching(self) -> bool:
        return self.level == self.TOUCH
