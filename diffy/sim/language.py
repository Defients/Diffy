"""Bounded, deterministic cursor words: a boundary and shared attention.

These readers use the same transient cursor stream as the playground.
No buttons, hooks, external data, persistence, or random draws.
"""
from __future__ import annotations

from collections import deque
import math

import numpy as np


def _point(value):
    if value is None:
        return None
    p = np.asarray(value, dtype=float)
    return p if p.shape == (2,) and np.isfinite(p).all() else None


class SpaceGesture:
    """Two slow outward strokes with a return between them, beside the body.

    Radial movement stays within a narrow angular lane. Positive strokes
    need 65 px and at least 180 ms; a fast greeting or flick is not a push.
    World travel corroborates relative movement so body drift cannot speak.
    """
    def __init__(self):
        self.samples = deque(maxlen=100)
        self.cooldown = -1.0

    def cancel(self):
        self.samples.clear()

    def update(self, t, cursor, center, *, eligible):
        point, body = _point(cursor), _point(center)
        if not eligible or point is None or body is None or t < self.cooldown:
            self.cancel()
            return False
        if self.samples and t - self.samples[-1][0] < 0.025 - 1e-8:
            return False
        self.samples.append((t, *point, *(point - body)))
        while self.samples and self.samples[0][0] < t - 2.4:
            self.samples.popleft()
        if len(self.samples) < 22:
            return False
        data = np.asarray(self.samples)
        rel = data[:, 3:5]
        radii = np.linalg.norm(rel, axis=1)
        if radii.min() < 125 or radii.max() > 440:
            return False
        axis = rel[0] / radii[0]
        along = rel @ axis
        across = rel @ np.array([-axis[1], axis[0]])
        if np.ptp(across) > 36 or along.min() < 0:
            return False
        # Find two substantial increasing legs, separated by a real return.
        # Try suffixes so an ordinary approach before the word is harmless.
        for first in range(len(data) - 20):
            baseline = along[first]
            peaks = np.flatnonzero(along[first + 1:] >= baseline + 65) + first + 1
            if not len(peaks):
                continue
            peak = int(peaks[0])
            if not 0.18 <= data[peak, 0] - data[first, 0] <= 0.85:
                continue
            returns = np.flatnonzero(along[peak + 1:] <= baseline + 15) + peak + 1
            if not len(returns):
                continue
            reset = int(returns[0])
            if data[reset, 0] - data[peak, 0] < 0.15:
                continue
            if along[-1] - along[reset] < 65 or not \
                    0.18 <= t - data[reset, 0] <= 0.85:
                continue
            piece = data[first:]
            speeds = np.linalg.norm(np.diff(piece[:, 1:3], axis=0), axis=1) / np.diff(piece[:, 0])
            hand_travel = np.linalg.norm(np.diff(piece[:, 1:3], axis=0), axis=1).sum()
            relative_travel = np.abs(np.diff(along[first:])).sum()
            if speeds.max() > 650 or hand_travel < relative_travel * 0.65:
                continue
            self.samples.clear()
            self.cooldown = t + 3.0
            return True
        return False


class RememberGesture:
    """Circle a live mark, then pause. The mark is the fixed world anchor.

    targets are (id, x, y). A target is reserved after a coherent half-loop,
    before ordinary wave recognition can steal it. It is not answered until
    the loop closes and the hand yields. Targets are revalidated each step.
    """
    def __init__(self):
        self.samples = deque(maxlen=164)
        self.target_id = None
        self.focus = None
        self.cooldown = -1.0
        self._quiet_at = None
        self._quiet_since = 0.0
        self._reserved_until = -1.0

    @property
    def active(self):
        return self.target_id is not None

    def cancel(self):
        self.samples.clear()
        self.target_id = None
        self.focus = None
        self._quiet_at = None
        self._reserved_until = -1.0

    def update(self, t, cursor, center, targets, *, eligible):
        point, body = _point(cursor), _point(center)
        if not eligible or point is None or body is None or not targets or t < self.cooldown:
            self.cancel()
            return None
        if self.active and t >= self._reserved_until:
            # An incomplete word cannot hold the creature indefinitely.
            self.cancel()
            self.cooldown = t + 1.0
            return None
        candidates = {key: np.array([x, y]) for key, x, y in targets}
        if self.active and self.target_id not in candidates:
            self.cancel()
            return None
        if self._quiet_at is None or np.linalg.norm(point - self._quiet_at) > 8:
            self._quiet_at = point.copy()
            self._quiet_since = t
        if self.samples and t - self.samples[-1][0] < 0.025 - 1e-8:
            return None
        self.samples.append((t, *point))
        while self.samples and self.samples[0][0] < t - 4.0:
            self.samples.popleft()
        if len(self.samples) < 12:
            return None
        data = np.asarray(self.samples)
        # Ignore the stationary tail, where the creature may settle or move.
        moving = np.flatnonzero(np.linalg.norm(np.diff(data[:, 1:], axis=0), axis=1) > 0.7)
        if len(moving) < 10:
            return None
        data = data[:moving[-1] + 2]
        if t - data[-1, 0] > 1.0:
            self.cancel()
            return None
        for key, anchor in candidates.items():
            if self.active and key != self.target_id:
                continue
            rel = data[:, 1:] - anchor
            radii = np.linalg.norm(rel, axis=1)
            # An approach can precede the loop; retain only the latest
            # continuous orbit-sized suffix around this particular mark.
            outside = np.flatnonzero((radii < 30) | (radii > 210))
            start = int(outside[-1]) + 1 if len(outside) else 0
            orbit = data[start:]
            rr = radii[start:]
            if len(orbit) < 12 or np.ptp(rr) > max(30, float(rr.mean()) * 0.65):
                continue
            # An invitation around the creature belongs to the duet.
            if np.linalg.norm(body - anchor) < float(rr.max()) + 100:
                continue
            angles = np.unwrap(np.arctan2(rel[start:, 1], rel[start:, 0]))
            sweep = abs(float(angles[-1] - angles[0]))
            travel = float(np.abs(np.diff(angles)).sum())
            seconds = float(orbit[-1, 0] - orbit[0, 0])
            if not 0.4 <= seconds <= 3.5 or sweep < 0.9 * math.pi or travel > sweep * 1.25:
                continue
            if not self.active:
                self._reserved_until = t + 2.5
            self.target_id, self.focus = key, anchor.copy()
            gap = float(np.linalg.norm(orbit[-1, 1:] - orbit[0, 1:]))
            if (sweep >= 1.80 * math.pi and sweep <= 2.6 * math.pi
                    and seconds >= 0.65 and gap <= max(16, float(rr.mean()) * 0.30)
                    and t - self._quiet_since >= 0.38):
                self.cancel()
                self.cooldown = t + 6.0
                return key
            return None
        # A reserved mark stops owning the hand once it leaves its orbit.
        if self.active and np.linalg.norm(point - candidates[self.target_id]) > 230:
            self.cancel()
        return None


def retreat_paths(pos, cursor, region, scale=1.0):
    """Offer deterministic retreat segments inside the monitor union."""
    pos, cursor = np.asarray(pos, dtype=float), np.asarray(cursor, dtype=float)
    away = pos - cursor
    dist = float(np.linalg.norm(away))
    if dist < 1:
        return
    away /= dist
    margin = 62.0 * float(np.clip(scale, 0.35, 3.0))
    for angle in (0, math.pi / 6, -math.pi / 6, math.pi / 3, -math.pi / 3):
        co, si = math.cos(angle), math.sin(angle)
        direction = np.array([away[0] * co - away[1] * si, away[0] * si + away[1] * co])
        end = np.array(region.project_inside(*(pos + direction * 260), margin))
        if np.dot(end - pos, away) < 20:
            continue
        path = np.linspace(pos, end, 49)
        if all(region.contains(*p, margin) for p in path):
            yield end
