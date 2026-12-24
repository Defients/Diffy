"""Monitor-union region: where Diffy may exist.

Models the usable desktop as a union of monitor rectangles in virtual
coordinates (may include negative coords). Provides:
  - containment checks
  - soft repulsion from edges that border the void
  - hard projection back into the nearest valid position
  - waypoint sampling inside the region

Replaces the legacy "combined bounding rect" which let the creature drift
into dead space between monitors and past the overlay window.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class Rect:
    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self): return self.right - self.left
    @property
    def height(self): return self.bottom - self.top
    @property
    def cx(self): return (self.left + self.right) / 2
    @property
    def cy(self): return (self.top + self.bottom) / 2

    def contains(self, x, y, margin=0.0):
        return (self.left + margin <= x < self.right - margin and
                self.top + margin <= y < self.bottom - margin)

    def clamp(self, x, y, margin=0.0):
        return (min(max(x, self.left + margin), self.right - margin),
                min(max(y, self.top + margin), self.bottom - margin))


class Region:
    """Union of Rects representing all displays (or one selected display)."""

    def __init__(self, rects: list[Rect] | None = None):
        self.rects: list[Rect] = rects or [Rect(0, 0, 1920, 1080)]

    # ---- containment -------------------------------------------------
    def contains(self, x, y, margin=0.0):
        if margin <= 0:
            return any(r.contains(x, y, margin) for r in self.rects)
        # Positive margin = the whole margin-box must be covered by the
        # monitor UNION. A box straddling a shared seam is legitimately
        # inside the region even though no single rect contains it; the
        # old per-rect check created a 2*margin dead band at every seam
        # that bounced the body back onto its current display.
        return self._box_covered(x - margin, y - margin,
                                 x + margin, y + margin)

    def _box_covered(self, left, top, right, bottom) -> bool:
        """Exact union-coverage test for an axis-aligned box: whittle the
        box down rect by rect — anything left over is void."""
        frags = [(left, top, right, bottom)]
        for r in self.rects:
            if not frags:
                return True
            nxt = []
            for (l, t, rr, b) in frags:
                if rr <= r.left or r.right <= l or b <= r.top or \
                        r.bottom <= t:
                    nxt.append((l, t, rr, b))      # rect misses fragment
                    continue
                # keep the uncovered strips around the overlap
                if l < r.left:
                    nxt.append((l, t, min(rr, r.left), b))
                if r.right < rr:
                    nxt.append((max(l, r.right), t, rr, b))
                il, ir = max(l, r.left), min(rr, r.right)
                if t < r.top:
                    nxt.append((il, t, ir, min(b, r.top)))
                if r.bottom < b:
                    nxt.append((il, max(t, r.bottom), ir, b))
            frags = nxt
        return not frags

    def host(self, x, y) -> Rect:
        """Rect containing the point; nearest rect by distance if outside."""
        for r in self.rects:
            if r.contains(x, y):
                return r
        return min(self.rects, key=lambda r: self._dist_to_rect(r, x, y))

    @staticmethod
    def _dist_to_rect(r: Rect, x, y):
        cx = min(max(x, r.left), r.right)
        cy = min(max(y, r.top), r.bottom)
        return math.hypot(x - cx, y - cy)

    # ---- edge semantics ----------------------------------------------
    def _beyond_is_void(self, x, y):
        """Is a probe point (already outside its host) covered by ANY
        monitor?  If not, the edge it crossed borders empty space."""
        return not self.contains(x, y)

    def soft_edge_force(self, x, y, radius, margin, strength):
        """Repulsive (fx,fy) near edges that border empty space.

        Edges shared with an adjacent monitor produce no force, so the
        creature can cross seamlessly between displays.
        """
        fx = fy = 0.0
        host = self.host(x, y)
        m = margin + radius
        probe = 24.0
        # (edge distance, outward normal) for each side of the host rect
        edges = ((x - host.left, -1.0, 0.0), (host.right - x, 1.0, 0.0),
                 (y - host.top, 0.0, -1.0), (host.bottom - y, 0.0, 1.0))
        for d, nx, ny in edges:
            if d < m and self._beyond_is_void(
                    x + nx * (d + probe), y + ny * (d + probe)):
                push = (m - max(d, 0.0)) / m  # 0..1
                f = strength * push * push
                fx += -nx * f
                fy += -ny * f
        return fx, fy

    def project_inside(self, x, y, radius=0.0):
        """Nearest valid point accounting for body radius."""
        if self.contains(x, y, radius):
            return x, y
        best = min(self.rects, key=lambda r: self._dist_to_rect(r, x, y))
        return best.clamp(x, y, radius)

    # ---- waypoints ---------------------------------------------------
    def random_point(self, rng, margin=120.0, near=None, radius=None):
        """Uniform-ish random valid point; optionally within `radius` of `near`.

        `near` samples a disc spanning the WHOLE region — monitor seams
        inside the radius are crossable. The old code sampled only inside
        `host(near)`, so a wander waypoint could never be placed on any
        display but the one the creature was already on.
        """
        if near is not None and radius:
            nx, ny = float(near[0]), float(near[1])
            for _ in range(40):
                x = rng.uniform(nx - radius, nx + radius)
                y = rng.uniform(ny - radius, ny + radius)
                if (x - nx) ** 2 + (y - ny) ** 2 > radius * radius:
                    continue
                if self.contains(x, y, margin * 0.5):
                    return x, y
            # disc mostly void — fall through to the host-rect sampler
        host = self.host(*near) if near is not None else None
        r = host or self.rects[rng.integers(len(self.rects))]
        for _ in range(24):
            x = rng.uniform(r.left + margin, r.right - margin)
            y = rng.uniform(r.top + margin, r.bottom - margin)
            if self.contains(x, y, margin * 0.5):
                return x, y
        return r.cx, r.cy
