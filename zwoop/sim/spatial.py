"""Spatial model — pure-geometry desktop awareness consumed by the brain.

The Win32 observer (platform_win/spatial.py) feeds snapshots of window
rectangles, per-monitor work areas, and the taskbar rect into this model.
Everything here is platform-free geometry, so behavior is testable with
scripted window layouts.

Zones the brain cares about:
  covered    — point sits inside a top-level window rect (flying there
               overlaps user content; avoid for casual roaming)
  edge       — within `edge_margin` of a window border (peek territory)
  perch      — near a window's TOP edge or the taskbar (rest spots)
  free       — uncovered desktop inside the region

All inputs are bounded upstream (observer caps at MAX_WINDOWS rects) and
every method is O(n_windows) with n_windows <= 24.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np

from .region import Rect, Region


@dataclass(frozen=True)
class SpatialSnapshot:
    """Immutable observed desktop state (one observation tick)."""
    t: float
    windows: tuple = ()          # tuple[Rect] top-level visible, z-order-ish
    work_areas: tuple = ()       # tuple[Rect] per-monitor, taskbar excluded
    taskbar: object = None       # Rect | None
    focused: object = None       # Rect | None foreground window


@dataclass
class SpatialModel:
    """Latest spatial snapshot + geometric queries for the brain."""

    enabled: bool = True
    stale_after: float = 3.0     # s — stale observations stop influencing
    windows: tuple = field(default_factory=tuple)
    work_areas: tuple = field(default_factory=tuple)
    taskbar: object = None
    focused: object = None
    obs_t: float = -1e9

    def update(self, snap: SpatialSnapshot) -> None:
        self.windows = tuple(snap.windows or ())
        self.work_areas = tuple(snap.work_areas or ())
        self.taskbar = snap.taskbar
        self.focused = snap.focused
        self.obs_t = snap.t

    def clear(self) -> None:
        self.windows = ()
        self.work_areas = ()
        self.taskbar = None
        self.focused = None
        self.obs_t = -1e9

    def is_stale(self, t: float | None = None) -> bool:
        """Stale if disabled or the last observation is older than
        `stale_after`. `t` is in the same clock domain as the snapshot
        stamps (perf_counter); defaults to time.perf_counter()."""
        if t is None:
            t = time.perf_counter()
        return (not self.enabled) or (t - self.obs_t > self.stale_after)

    def fresh(self, t: float | None = None) -> bool:
        return not self.is_stale(t)

    # ---------------------------------------------------------- queries
    def covered(self, x: float, y: float, margin: float = 0.0) -> bool:
        """Point inside any observed window rect (with optional shrink)."""
        for w in self.windows:
            if w.left + margin <= x <= w.right - margin and \
                    w.top + margin <= y <= w.bottom - margin:
                return True
        return False

    def coverage_around(self, x: float, y: float, radius: float) -> float:
        """Fraction of a 5-point stencil (center + N/S/E/W at radius) that
        is window-covered — a cheap local occlusion estimate."""
        if not self.windows:
            return 0.0
        pts = ((x, y), (x - radius, y), (x + radius, y),
               (x, y - radius), (x, y + radius))
        return sum(1.0 for px, py in pts if self.covered(px, py)) / 5.0

    def nearest_free(self, x: float, y: float, radius: float = 40.0) -> tuple:
        """If (x,y) is covered, push it out along the cheapest direction to
        the nearest window edge; returns a free point (or the input if
        already free / fully boxed in)."""
        if not self.covered(x, y):
            return (x, y)
        best = None
        for w in self.windows:
            if not (w.left <= x <= w.right and w.top <= y <= w.bottom):
                continue
            for px, py in ((w.left - radius, y), (w.right + radius, y),
                           (x, w.top - radius), (x, w.bottom + radius)):
                d2 = (px - x) ** 2 + (py - y) ** 2
                if best is None or d2 < best[2]:
                    best = (px, py, d2)
        if best is None:
            return (x, y)
        return (best[0], best[1])

    def sample_waypoint(self, rng, region: Region, margin: float,
                        near, radius: float, avoid: bool = True,
                        candidates: int = 7) -> np.ndarray:
        """Waypoint draw biased to uncovered desktop.

        When `avoid` is on, samples `candidates` points via the region
        sampler and keeps the least window-covered one — a soft avoidance
        that still permits window flyovers when nothing better exists.
        """
        best = None
        best_cost = None
        for _ in range(max(1, candidates if avoid else 1)):
            p = np.array(region.random_point(
                rng, margin=margin, near=near, radius=radius), dtype=float)
            cost = self.coverage_around(p[0], p[1], margin * 0.5) if avoid else 0.0
            if best is None or cost < best_cost - 1e-9 or (
                    abs(cost - best_cost) < 1e-9 and rng.random() < 0.3):
                best, best_cost = p, cost
            if best_cost == 0.0:
                break
        return best

    def nearest_window_edge(self, x: float, y: float, max_dist: float = 300.0,
                            out_offset: float = 26.0) -> dict | None:
        """Closest point just OUTSIDE a window border — a peek anchor.

        Returns dict(side, point=(x,y), rect) for the nearest edge within
        max_dist, else None.
        """
        best = None
        for w in self.windows:
            # candidate peek points offset just outside each edge
            cx = min(max(x, w.left), w.right)
            cy = min(max(y, w.top), w.bottom)
            cands = [
                ("left",   (w.left - out_offset, cy),  abs(x - (w.left - out_offset)) + abs(y - cy)),
                ("right",  (w.right + out_offset, cy), abs(x - (w.right + out_offset)) + abs(y - cy)),
                ("top",    (cx, w.top - out_offset),   abs(y - (w.top - out_offset)) + abs(x - cx)),
                ("bottom", (cx, w.bottom + out_offset), abs(y - (w.bottom + out_offset)) + abs(x - cx)),
            ]
            for side, pt, d in cands:
                if d <= max_dist and (best is None or d < best[2]):
                    best = (side, pt, d, w)
        if best is None:
            return None
        return {"side": best[0], "point": best[1], "rect": best[3]}

    def perch_point(self, x: float, y: float, max_dist: float = 600.0,
                    hover: float = 34.0) -> np.ndarray | None:
        """A rest anchor: above the TOP edge of the nearest suitable window
        (or the taskbar's top edge). Windows at least ~90px wide qualify;
        the chosen spot is lifted `hover` px above the edge."""
        best = None
        for w in self.windows:
            if w.right - w.left < 90:
                continue
            cx = min(max(x, w.left + 40), w.right - 40)
            pt = (cx, w.top - hover)
            d = math.hypot(pt[0] - x, pt[1] - y)
            if d <= max_dist and (best is None or d < best[2]):
                best = (pt[0], pt[1], d)
        if best is None and self.taskbar is not None:
            tb = self.taskbar
            cx = min(max(x, tb.left), tb.right)
            pt = (cx, tb.top - hover)
            d = math.hypot(pt[0] - x, pt[1] - y)
            if d <= max_dist:
                best = (pt[0], pt[1], d)
        if best is None:
            return None
        return np.array([best[0], best[1]], dtype=float)
