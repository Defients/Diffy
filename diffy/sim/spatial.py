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


def _rects_overlap(a: Rect, b: Rect) -> bool:
    return a.left < b.right and b.left < a.right and \
        a.top < b.bottom and b.top < a.bottom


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
    # V1.4: previous observation — lets the brain notice when a window
    # edge itself moved/resized over the creature (desktop pushes back).
    _prev_windows: tuple = field(default_factory=tuple)
    _prev_obs_t: float = -1e9
    _last_sweep_t: float = -1e9
    _last_env_t: float = -1e9

    def update(self, snap: SpatialSnapshot) -> None:
        self._prev_windows = self.windows
        self._prev_obs_t = self.obs_t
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
        self._prev_windows = ()
        self._prev_obs_t = -1e9
        self._last_sweep_t = -1e9
        self._last_env_t = -1e9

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
        """Weighted local occlusion cost of a 5-point stencil (center +
        N/S/E/W at radius). V1.4: points inside the user's *focused*
        window count 1.5x — the active workspace gets extra respect."""
        if not self.windows:
            return 0.0
        pts = ((x, y), (x - radius, y), (x + radius, y),
               (x, y - radius), (x, y + radius))
        total = 0.0
        f = self.focused
        for px, py in pts:
            hit = False
            for w in self.windows:
                if w.left <= px <= w.right and w.top <= py <= w.bottom:
                    hit = True
                    break
            if hit:
                in_focus = f is not None and \
                    f.left <= px <= f.right and f.top <= py <= f.bottom
                total += 1.5 if in_focus else 1.0
        return total / 5.0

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

    def taskbar_ledges(self, region: Region | None = None) -> list:
        """Taskbar/dock strips on every monitor (V1.4).

        Each monitor's work area is inset wherever a bar reserves an edge
        (>= 16 px strips count — auto-hidden bars leave no ledge). The
        primary `taskbar` rect is included as a fallback when the work-
        area derivation yields nothing overlapping it."""
        ledges: list[Rect] = []
        if region is not None and self.work_areas:
            for mon, work in zip(region.rects, self.work_areas):
                if work is None:
                    continue
                if mon.bottom - work.bottom >= 16:
                    ledges.append(Rect(work.left, work.bottom,
                                       work.right, mon.bottom))
                if work.top - mon.top >= 16:
                    ledges.append(Rect(mon.left, mon.top,
                                       mon.right, work.top))
                if work.left - mon.left >= 16:
                    ledges.append(Rect(mon.left, work.top,
                                       work.left, work.bottom))
                if mon.right - work.right >= 16:
                    ledges.append(Rect(work.right, work.top,
                                       mon.right, work.bottom))
        tb = self.taskbar
        if tb is not None and not any(
                _rects_overlap(l, tb) for l in ledges):
            ledges.append(tb)
        return ledges

    def _perches(self, x: float, y: float, hover: float = 34.0,
                 region: Region | None = None):
        """Perch candidates as (point, dist, kind, rect, top, interval).

        kind "window" / "ledge" is a real floor — a window titlebar top
        or a bottom taskbar strip — carrying its surface `top` and the
        x-`interval` a perched body may walk. kind "side" is a hover
        beside a vertical strip or under a top dock: still a valid perch
        point, but never a floor a body could stand on."""
        f = self.focused
        for w in self.windows:
            if w.right - w.left < 90:
                continue
            # the right ~120 px of a wide titlebar holds the
            # min/max/close cluster — anchors land clear of it so a
            # perch never parks the creature on the window's controls
            right_pad = 120.0 if w.right - w.left >= 260.0 else 40.0
            cx = min(max(x, w.left + 40), w.right - right_pad)
            pt = (cx, w.top - hover)
            d = math.hypot(pt[0] - x, pt[1] - y)
            if f is not None and (w is f or w == f):
                d *= 0.82
            yield (pt, d, "window", w, float(w.top),
                   (float(w.left), float(w.right)))
        for tb in self.taskbar_ledges(region):
            cx = min(max(x, tb.left), tb.right)
            cy = min(max(y, tb.top), tb.bottom)
            # perch on the ledge face that looks at the desktop — for a
            # bottom taskbar that's above the strip, for a top dock it's
            # below it, for a side dock it's beside it
            dx_out = min(x - tb.left, tb.right - x)
            dy_out = min(y - tb.top, tb.bottom - y)
            if dx_out < dy_out:
                pt = (tb.left - hover if x < (tb.left + tb.right) * 0.5
                      else tb.right + hover, cy)
                yield (pt, math.hypot(pt[0] - x, pt[1] - y), "side", tb,
                       None, (float(tb.left), float(tb.right)))
            else:
                top_face = y < (tb.top + tb.bottom) * 0.5
                pt = (cx, tb.top - hover if top_face
                      else tb.bottom + hover)
                yield (pt, math.hypot(pt[0] - x, pt[1] - y),
                       "ledge" if top_face else "side", tb,
                       float(tb.top) if top_face else None,
                       (float(tb.left), float(tb.right)))

    def perch_point(self, x: float, y: float, max_dist: float = 600.0,
                    hover: float = 34.0,
                    region: Region | None = None) -> np.ndarray | None:
        """A rest anchor: above the TOP edge of the nearest suitable
        window, taskbar, or dock ledge. Windows at least ~90px wide
        qualify; the focused window's titlebar earns a small preference
        (a companionable perch on the user's active workspace)."""
        best = None
        for pt, d, _k, _r, _t, _i in self._perches(x, y, hover, region):
            if d <= max_dist and (best is None or d < best[2]):
                best = (pt[0], pt[1], d)
        if best is None:
            return None
        return np.array([best[0], best[1]], dtype=float)

    def perch_anchor(self, x: float, y: float, max_dist: float = 600.0,
                     hover: float = 34.0,
                     region: Region | None = None) -> dict | None:
        """The nearest perch a body could actually rest ON: a floor, not
        a hover beside a side dock. Returns {point, top, kind, rect,
        interval} — everything a landing or a ledge walk needs — or None
        when no floor sits within `max_dist`."""
        best = None
        for pt, d, kind, rect, top, interval in \
                self._perches(x, y, hover, region):
            if top is None:
                continue                    # side faces are not floors
            if d <= max_dist and (best is None or d < best[0]):
                best = (d, pt, kind, rect, top, interval)
        if best is None:
            return None
        _d, pt, kind, rect, top, interval = best
        return {"point": np.array(pt, dtype=float), "top": float(top),
                "kind": kind, "rect": rect, "interval": interval}

    def ledge_at(self, x: float, y: float, grab: float = 64.0,
                 up_grab: float = 8.0,
                 region: Region | None = None) -> dict | None:
        """The horizontal surface under (x, y): a window top edge or a
        bottom taskbar strip whose surface line sits within `grab` px
        below the point and whose x-range covers it. `up_grab` tolerates
        the surface sitting *above* the point — an acquired ledge keeps
        hold while its window is dragged upward between observations.

        Returns {kind, rect, top, interval} or None — the live answer to
        "what is the creature standing on right now?", so a moved or
        closed window invalidates the ledge on the next snapshot."""
        best = None
        for w in self.windows:
            if w.right - w.left < 90:
                continue
            if not (w.left - 30.0 <= x <= w.right + 30.0):
                continue
            depth = w.top - y
            if -up_grab <= depth <= grab and \
                    (best is None or depth < best[0]):
                best = (depth, "window", w, float(w.top),
                        (float(w.left), float(w.right)))
        for tb in self.taskbar_ledges(region):
            if tb.right - tb.left < 90:
                continue
            if not (tb.left - 30.0 <= x <= tb.right + 30.0):
                continue
            depth = tb.top - y
            if -up_grab <= depth <= grab and \
                    (best is None or depth < best[0]):
                best = (depth, "ledge", tb, float(tb.top),
                        (float(tb.left), float(tb.right)))
        if best is None:
            return None
        _d, kind, rect, top, interval = best
        return {"kind": kind, "rect": rect, "top": top,
                "interval": interval}

    def detect_env_change(self, x: float, y: float,
                          interest_r: float = 420.0,
                          cooldown: float = 4.0) -> dict | None:
        """A window appeared or moved *near* the creature — the desktop
        changed. Distinct from `detect_window_sweep` (which only fires
        when the creature itself is covered): this notices a new/shifted
        window whose nearest edge is within `interest_r` and returns a
        peek anchor for it — "something popped up over there."

        Matching is geometric (no window handles cross the platform
        seam): a current rect counts as changed when no previous rect
        matches it within 10 px on all four sides.
        """
        if not self.windows:
            return None
        if self.obs_t - self._last_env_t < cooldown:
            return None
        changed = self.appeared_windows()
        if not changed:
            return None
        best = None
        for w in changed:
            # candidate anchors: just outside each edge of this window
            cx = min(max(x, w.left), w.right)
            cy = min(max(y, w.top), w.bottom)
            cands = [
                ((w.left - 26.0, cy),  abs(x - w.left) + abs(y - cy)),
                ((w.right + 26.0, cy), abs(x - w.right) + abs(y - cy)),
                ((cx, w.top - 26.0),   abs(y - w.top) + abs(x - cx)),
                ((cx, w.bottom + 26.0), abs(y - w.bottom) + abs(x - cx)),
            ]
            pt, d = min(cands, key=lambda c: c[1])
            if d <= interest_r and (best is None or d < best[1]):
                best = (pt, d, w)
        if best is None:
            return None
        self._last_env_t = self.obs_t
        return {"side": "near", "point": best[0], "rect": best[2]}

    def appeared_windows(self, tol: float = 10.0) -> tuple:
        """Rects present now with no previous rect matching within
        `tol` px on all four sides — the "a window appeared or moved"
        set. Empty on a model gap (a sleep/resume would make every
        window look new); an empty previous observation inside the
        gap still counts as a re-appearance, matching the original
        detect_env_change semantics."""
        if not self.windows:
            return ()
        if self.obs_t - self._prev_obs_t > 1.5:
            return ()
        out = []
        for w in self.windows:
            for pw in self._prev_windows:
                if abs(w.left - pw.left) < tol and \
                        abs(w.top - pw.top) < tol and \
                        abs(w.right - pw.right) < tol and \
                        abs(w.bottom - pw.bottom) < tol:
                    break
            else:
                out.append(w)
        return tuple(out)

    def detect_window_sweep(self, x: float, y: float,
                            radius: float = 48.0,
                            cooldown: float = 1.5) -> tuple | None:
        """Detect a window edge that moved/resized to newly cover (x,y)
        since the previous observation — the desktop itself pushing onto
        the creature. Returns a push-out vector (dx, dy) toward free
        space, or None. Latched: one nudge per sweep + cooldown."""
        if not self._prev_windows or not self.windows:
            return None
        if self.obs_t - self._last_sweep_t < cooldown:
            return None
        if self.obs_t - self._prev_obs_t > 1.5:
            return None
        for w in self._prev_windows:
            if w.left <= x <= w.right and w.top <= y <= w.bottom:
                return None          # already covered last observation
        hit = None
        for w in self.windows:
            if w.left <= x <= w.right and w.top <= y <= w.bottom:
                hit = w
                break
        if hit is None:
            return None
        for w in self._prev_windows:
            if abs(w.left - hit.left) < 1 and abs(w.top - hit.top) < 1 and \
                    abs(w.right - hit.right) < 1 and \
                    abs(w.bottom - hit.bottom) < 1:
                return None          # same stationary rect — not a sweep
        fx, fy = self.nearest_free(x, y, radius=radius)
        dx, dy = fx - x, fy - y
        if dx * dx + dy * dy < 1.0:
            return None
        self._last_sweep_t = self.obs_t
        return (dx, dy)
