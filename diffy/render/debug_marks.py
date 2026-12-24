"""Debug focus reticles — colored rings at whatever the creature is
attending on the desktop.

Opt-in (``debug_marks`` config / Debug Console / Nest toggle). Each
active focus source gets its own CosmoTech color so overlapping marks
stay readable:

- ``waypoint``  cyan    — where the body is traveling
- ``regard``    amber   — where the inner light's gaze is anchored
- ``curiosity`` violet  — the latched investigate-interest point
- ``ledge``     green   — a perch-walk goal along the held ledge
- ``contact``   red     — the cursor touching the skin

The layer owns the same contract as ``stardust.engine`` —
``points``/``bounds``/``render_into`` — so ``DiffyApp`` can slot it into
the shared trail-overlay surface verbatim. Platform-free numpy, no rng:
the pulse phase runs on sim time (``snap["t"]``), and every point it
draws is geometry the app already renders (stardust bursts, waypoint
dots) — nothing new crosses the privacy boundary.
"""

from __future__ import annotations

import math

import numpy as np

# Mirror of ui/nest_theme palette — the render layer keeps its own
# constants so it never imports the UI side.
KIND_RGB = {
    "waypoint":  (0x48, 0xCA, 0xE4),   # C_CYAN
    "regard":    (0xFF, 0xB7, 0x03),   # C_WARN
    "curiosity": (0xC7, 0x7D, 0xFF),   # C_ACCENT_HI
    "ledge":     (0x06, 0xD6, 0xA0),   # C_OK
    "contact":   (0xE5, 0x48, 0x4D),   # C_DANGER
}

# Per-kind pulse phase so reticles never blink in sync.
KIND_PHASE = {
    "waypoint": 0.0, "regard": 1.3, "curiosity": 2.6,
    "ledge": 4.0, "contact": 5.2,
}

_STAMP = 56                    # square stamp box (px)
_RING_R, _RING_W = 14.0, 1.7   # soft outer ring (radius, width)
_TICK_IN, _TICK_OUT = 19.0, 27.0   # crosshair tick extent
_DOT_R = 2.4                   # center dot
_BOUNDS_PAD = 34.0             # world-space pad per point


class DebugMarks:
    """Reticle point extraction + stamping. Stateful only in
    ``last_points`` — the most recent extraction, kept so
    ``render_into`` matches the stardust call shape."""

    def __init__(self):
        self.last_points = []
        half = _STAMP // 2
        yy, xx = np.mgrid[0:_STAMP, 0:_STAMP].astype(np.float32) - half
        r = np.hypot(xx, yy)
        ring = np.exp(-((r - _RING_R) / _RING_W) ** 2)
        tick = (((np.abs(xx) <= 1.4) | (np.abs(yy) <= 1.4))
                & (r >= _TICK_IN) & (r <= _TICK_OUT)).astype(np.float32)
        dot = (r <= _DOT_R).astype(np.float32)
        self._mask = np.clip(ring + tick + dot, 0.0, 1.0)

    # ------------------------------------------------------------- input

    def points(self, snap: dict, sim=None) -> list:
        """Active focus targets as ``{kind, x, y, rgb}`` dicts — empty
        when nothing is focused. Reads snapshot values plus the two
        internals the snapshot doesn't carry (ledge goal, contact pos);
        a plain stub works for ``sim`` in tests."""
        pts = []

        def add(kind, xy):
            if xy is None:
                return
            try:
                x, y = float(xy[0]), float(xy[1])
            except (TypeError, IndexError, ValueError):
                return
            if math.isfinite(x) and math.isfinite(y):
                pts.append({"kind": kind, "x": x, "y": y,
                            "rgb": KIND_RGB[kind]})

        add("waypoint", snap.get("waypoint"))
        add("regard", (snap.get("regard") or {}).get("focus"))
        add("curiosity", (snap.get("curiosity") or {}).get("point"))

        brain = getattr(sim, "brain", None) if sim is not None else None
        if brain is not None:
            goal = getattr(brain, "_ledge_goal", None)
            if goal is not None:
                # (gx, until, kind) — the y lives on the held ledge
                gy = getattr(brain, "_perch_y", None)
                if gy is None and getattr(brain, "_ledge", None):
                    gy = brain._ledge.get("top")
                if gy is not None:
                    add("ledge", (goal[0], gy))

        perc = getattr(sim, "last_percept", None) \
            if sim is not None else None
        if perc is not None and getattr(perc, "contact", None) == "touch":
            add("contact", getattr(perc, "contact_pos", None))

        self.last_points = pts
        return pts

    # ------------------------------------------------------------ bounds

    def bounds(self, points, center, max_w, max_h, union_with=None):
        """(x, y, w, h) quantized to 16 px covering every reticle —
        anchored on the creature center, clipped to the surface caps,
        unioned with an existing bbox. ``union_with`` unchanged when no
        points are active."""
        if not points:
            return union_with
        xs, ys = [], []
        for p in points:
            xs += [p["x"] - _BOUNDS_PAD, p["x"] + _BOUNDS_PAD]
            ys += [p["y"] - _BOUNDS_PAD, p["y"] + _BOUNDS_PAD]
        if union_with is not None:
            x0, y0, w, h = union_with
            xs += [x0, x0 + w]
            ys += [y0, y0 + h]
        if center is not None:
            xs.append(float(center[0]))
            ys.append(float(center[1]))
        q = 16
        qx0 = int(math.floor(min(xs) / q) * q)
        qy0 = int(math.floor(min(ys) / q) * q)
        qx1 = int(math.ceil(max(xs) / q) * q)
        qy1 = int(math.ceil(max(ys) / q) * q)
        w = max(q * 4, qx1 - qx0)
        h = max(q * 4, qy1 - qy0)
        cx, cy = (float(center[0]), float(center[1])) \
            if center is not None else \
            ((qx0 + qx1) * 0.5, (qy0 + qy1) * 0.5)
        if w > max_w:
            qx0 = int(math.floor((cx - max_w * 0.5) / q) * q)
            w = int(max_w)
        if h > max_h:
            qy0 = int(math.floor((cy - max_h * 0.5) / q) * q)
            h = int(max_h)
        return (qx0, qy0, int(w), int(h))

    # ------------------------------------------------------------- stamp

    def render_into(self, frame, origin, t: float = 0.0,
                    points=None) -> bool:
        """Composite each reticle into the premultiplied BGRA ``frame``
        whose top-left is world ``origin``. Stamps are masked soft rings
        + crosshair ticks + a center dot, alpha pulsing on sim time.
        Writes nothing outside footprints; returns True if any pixel
        changed."""
        pts = self.last_points if points is None else points
        if frame is None or not pts:
            return False
        h, w = frame.shape[:2]
        ox, oy = float(origin[0]), float(origin[1])
        half = _STAMP // 2
        drew = False
        for p in pts:
            fx = int(round(p["x"] - ox)) - half
            fy = int(round(p["y"] - oy)) - half
            x0, x1 = max(0, fx), min(w, fx + _STAMP)
            y0, y1 = max(0, fy), min(h, fy + _STAMP)
            if x1 <= x0 or y1 <= y0:
                continue
            mx0, my0 = x0 - fx, y0 - fy
            a = (self._mask[my0:my0 + (y1 - y0), mx0:mx0 + (x1 - x0)]
                 * (0.55 + 0.45 * math.sin(
                     t * 3.0 + KIND_PHASE.get(p["kind"], 0.0))))
            af = a[:, :, None]
            ia = 1.0 - af
            r, g, b = p["rgb"]
            sub = frame[y0:y1, x0:x1].astype(np.float32)
            sub[:, :, :3] = \
                np.array([b, g, r], np.float32) * af + sub[:, :, :3] * ia
            sub[:, :, 3] = 255.0 * a + sub[:, :, 3] * ia[:, :, 0]
            frame[y0:y1, x0:x1] = np.clip(sub, 0, 255).astype(np.uint8)
            drew = True
        return drew
