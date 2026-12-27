"""Short movement lessons in the Den. Only completed movements are remembered.

The teacher stages a normal brain maneuver. Zi watches from the other
side, then steers his own body through a smaller version. Paths and
coordinates are session-local. Saved technique is a gesture and form.
"""
from __future__ import annotations

import math

import numpy as np

from ..sim.steering import Maneuver

GESTURES = {"hop": "Double hop", "loop": "Little orbit", "bow": "Play bow"}
# Preferred gesture, seconds per demonstration, size, flourish.
STYLES = {
    "que": ("hop", 2.65, .90, .0), "que.edge": ("hop", 2.45, 1.02, .18),
    "piv": ("loop", 3.45, .92, .0), "piv.lumen": ("loop", 3.85, 1.10, .26),
    "glim": ("bow", 3.75, 1.0, .0), "glim.crown": ("bow", 4.15, 1.12, .34),
}


def clean_development(raw):
    """Only known actions, bounded counters and registered styles survive."""
    dev = raw if isinstance(raw, dict) else {}

    def number(value, cap=1000000):
        if type(value) not in (int, float) or not 0 <= value <= cap:
            return 0
        return round(value, 3)

    out = {k: int(number(dev.get(k))) for k in ("imitations", "assists", "harvests", "fumbles")}
    for field, keys in (("observations", ("making", "pressing", "showing", "line-work", "gesture")),
                        ("skills", ("carry", "harvest", "gesture"))):
        data = dev.get(field)
        out[field] = {k: number(data[k], 1 if field == "skills" else 1000000)
                      for k in keys if isinstance(data, dict) and k in data}
    out["lessons"] = {}
    rows = dev.get("lessons")
    for key in GESTURES:
        row = rows.get(key) if isinstance(rows, dict) else None
        if not isinstance(row, dict):
            continue
        style = row.get("style")
        copies = int(number(row.get("copies")))
        if copies and isinstance(style, str) and style in STYLES:
            out["lessons"][key] = {"style": style, "copies": copies,
                                   "practice": int(number(row.get("practice")))}
    return out


def gesture_point(key, phase, flourish):
    """Motion in units of radius. Start and finish at rest on the same mark."""
    t = min(1., max(0., phase))
    a = math.tau * t
    if key == "loop":
        return math.sin(a) * (1 + flourish * math.sin(a)), .85 * math.cos(a)
    if key == "hop":
        return -.96 * math.cos(math.pi*t), .62 - (1.55 + flourish * math.sin(a)) * math.sin(a) ** 2
    # A long low bow with a little sideways lift on the way up.
    dip = math.sin(math.pi * min(1., t * 1.18)) ** 2
    return .72 * dip - .35 * math.sin(a), -.52 + 1.40 * dip + flourish * math.sin(2*a)


class Lesson:
    """One demonstration and answer, or a solo replay of a learned move."""

    def __init__(self, key, style, rect, *, solo=False, experience=0):
        self.key, self.style, self.solo = key, style, solo
        _, duration, size, self.flourish = STYLES[style]
        # A practiced mentor leaves a little more time for Zi to see the turn.
        self.duration = duration + .10 * min(4, experience)
        self.radius = min(70., .125 * rect.width, .163 * rect.height) * size
        self.watch_range = .82 * rect.width
        self.left = np.array([rect.left + .32 * rect.width, rect.top + .43 * rect.height])
        self.right = np.array([rect.left + .70 * rect.width, rect.top + .43 * rect.height])
        self.seat = self.left + np.array([-.045 * rect.width, .285 * rect.height])
        self.phase = "gather"
        self.elapsed = self.watched = self.flight = 0.
        self.move = None
        self.teacher_path, self.zi_path = [], []
        self.done = self.failed = False
        self.approach = 1.65
        self.span = self.approach + self.duration + .45
        self.requested = False

    def point(self, t, pupil=False):
        dx, dy = gesture_point(self.key, t, self.flourish)
        return (self.right if pupil else self.left) + np.array([dx, dy]) * self.radius * (.72 if pupil else 1.)

    def guidance(self, center):
        if self.phase == "copy":
            return self.point((self.elapsed - self.approach) / self.duration, True), None
        return self.point(0., True), center

    def _enough(self, path, pupil):
        # Real displacement and the return matter. A blocked or interrupted
        # body must never collect a skill just because the clock advanced.
        if len(path) < 8:
            return False
        scale = self.radius * (.72 if pupil else 1.)
        x, y = zip(*path)
        if self.key == "hop":
            if x[-1]-x[0] < scale:
                return False
            middle = len(y) // 2
            if any(max(segment)-min(segment) < .55*scale for segment in (y[:middle], y[middle:])):
                return False
        if self.key == "loop" and max(x) - min(x) < .95*scale:
            return False
        return (max(y) - min(y) > .8*scale
                and math.dist(path[0], self.point(0, pupil)) < .75*scale
                and math.dist(path[-1], self.point(1, pupil)) < .85*scale)

    def _target(self, t):
        if not self.solo and t < self.span:
            return self.point((t - self.approach) / self.duration)
        # Give Zi room for his turn. The mentor settles below the first trace.
        return self.seat

    def cancel(self, sim):
        if self.move is not None and sim is not None:
            sim.brain.cancel_stage(self.move)
        self.failed = True

    def step(self, dt, sim, ap):
        self.elapsed += dt
        brain = sim.brain
        if self.phase == "gather":
            if self.elapsed > 12.:
                self.failed = True
                return
            if math.dist(ap.body.center, self.point(0., True)) > 32.:
                return
            duration = self.span if self.solo else 2 * self.span
            move = Maneuver("lesson", duration, windup=.17, cruise=930., max_accel=5600.,
                            _fn=lambda t: self._target(t * duration))
            if brain.stage(move, source="den_lesson"):
                self.phase = "copy" if self.solo else "show"
                self.move, self.elapsed = move, 0.
            return
        if self.phase == "show":
            if brain.maneuver is not self.move or self.elapsed > self.move.duration + 3:
                self.failed = True
                return
            intent = brain.intent_arb.active
            if intent is None or intent.phase not in ("flight", "follow"):
                return
            self.flight += dt
            if self.flight < self.approach:
                return
            self.teacher_path.append(tuple(sim.body.center))
            if ap.mind.state == "observe" and math.dist(sim.body.center, ap.body.center) < self.watch_range:
                self.watched += dt
            if self.flight >= self.span - .05 or intent.phase == "follow":
                if self.watched < self.duration * .75 or not self._enough(self.teacher_path, False):
                    self.failed = True
                    return
                self.phase, self.elapsed = "copy", 0.
            return
        if self.elapsed < self.span - .25 and brain.maneuver is not self.move:
            self.failed = True
            return
        if self.elapsed > self.approach:
            self.zi_path.append(tuple(ap.body.center))
        if self.elapsed >= self.span:
            self.done = self._enough(self.zi_path, True)
            self.failed = not self.done

    def remember(self, ap):
        rows = ap.development.setdefault("lessons", {})
        if self.solo:
            row = rows[self.key]
            row["practice"] += 1
        else:
            row = rows.setdefault(self.key, {"copies": 0, "practice": 0})
            row["copies"] += 1
            row["style"] = self.style
            ap.development["imitations"] += 1
        ap.note_skill("gesture", .12)
        ap.sync_stage()

