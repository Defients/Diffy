"""Next-glance predictions — a guess where attention may go next.

This is a "next-glance guess" from cursor motion and window geometry.
It is never eye tracking and never claims to know where you are
looking. Pure, bounded, and fully disabled at sensitivity 0.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math

from .model import clamp01, rect_center, rect_contains, rect_inflate, \
    rect_intersects

MAX_ACTIVE = 8
CONFIRM_MARGIN = 60.0


@dataclass
class Prediction:
    rect: tuple                # (l, t, r, b)
    conf: float
    t: float
    ttl: float
    kind: str                  # "cursor"|"window"|"focus"|"progress"
    announced: bool = False

    @property
    def center(self):
        return rect_center(self.rect)

    def expired(self, now: float) -> bool:
        return now - self.t > self.ttl


class NextGlancePredictor:
    def __init__(self, sens: float = 0.5):
        self.sens = clamp01(sens)
        self.active: list[Prediction] = []
        self._vel = deque(maxlen=16)       # (t, vx, vy)
        self._focused = None
        self.hits = 0
        self.misses = 0

    def _straight(self, now: float) -> bool:
        """Angle change < 25 deg over the last 0.3 s of velocity samples."""
        pts = [(t, vx, vy) for t, vx, vy in self._vel if now - t <= 0.3]
        if len(pts) < 2:
            return True
        a0 = math.atan2(pts[0][2], pts[0][1])
        a1 = math.atan2(pts[-1][2], pts[-1][1])
        d = abs(a1 - a0) % (2 * math.pi)
        return min(d, 2 * math.pi - d) < math.radians(25.0)

    def _push(self, pred: Prediction) -> bool:
        for p in self.active:
            if p.kind == pred.kind and not p.expired(pred.t) \
                    and rect_intersects(
                        rect_inflate(p.rect, 40), rect_inflate(pred.rect, 40)):
                return False
        if len(self.active) >= MAX_ACTIVE:
            self.active.sort(key=lambda p: p.t + p.ttl)
            self.active.pop(0)
        self.active.append(pred)
        return True

    def update(self, now, cursor, cursor_vel, focused_rect,
               new_rects=(), progress_rects=()) -> list:
        out = []
        if self.sens <= 0.0:
            self.active.clear()
            self._vel.clear()
            return out
        if cursor is not None:
            vx, vy = float(cursor_vel[0]), float(cursor_vel[1])
            self._vel.append((now, vx, vy))
            cx, cy = float(cursor[0]), float(cursor[1])
            speed = math.hypot(vx, vy)
            if speed > 250.0 and self._straight(now):
                px, py = cx + vx * 0.35, cy + vy * 0.35
                pred = Prediction(
                    rect=(px - 40, py - 40, px + 40, py + 40),
                    conf=clamp01(speed / 1500.0) * 0.6 * self.sens,
                    t=now, ttl=0.8, kind="cursor")
                if self._push(pred):
                    out.append(pred)
        for r in new_rects or ():
            pred = Prediction(rect=tuple(r), conf=0.55 * self.sens,
                              t=now, ttl=4.0, kind="window")
            if self._push(pred):
                out.append(pred)
        if focused_rect is not None:
            fr = tuple(focused_rect)
            if self._focused is not None and fr != self._focused:
                x = (fr[0] + fr[2]) / 2.0
                y = fr[1] + (fr[3] - fr[1]) / 6.0
                pred = Prediction(rect=(x - 40, y - 40, x + 40, y + 40),
                                  conf=0.35 * self.sens, t=now, ttl=3.0,
                                  kind="focus")
                if self._push(pred):
                    out.append(pred)
            self._focused = fr
        for item in progress_rects or ():
            rect, conf = (item if isinstance(item, (list, tuple))
                          and len(item) == 2 else (item, 0.5))
            pred = Prediction(rect=tuple(rect),
                              conf=clamp01(conf) * self.sens,
                              t=now, ttl=6.0, kind="progress")
            if self._push(pred):
                out.append(pred)
        return out

    def resolve(self, now, cursor, changes=()) -> list:
        """Returns (prediction, outcome): 'confirmed' | 'expired'."""
        out = []
        keep = []
        cx = cy = None
        if cursor is not None:
            cx, cy = float(cursor[0]), float(cursor[1])
        for p in self.active:
            inflated = rect_inflate(p.rect, CONFIRM_MARGIN)
            hit = (cx is not None
                   and rect_contains(inflated, cx, cy)) or any(
                rect_intersects(inflated, tuple(r)) for r in changes or ())
            if hit:
                self.hits += 1
                out.append((p, "confirmed"))
            elif p.expired(now):
                self.misses += 1
                out.append((p, "expired"))
            else:
                keep.append(p)
        self.active = keep
        return out
