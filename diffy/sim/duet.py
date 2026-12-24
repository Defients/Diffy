"""A circle opens a turn: listen, wait for the hand, answer its contour.

Only the existing cursor stream is used. The rolling buffer and one pending
shape are bounded, session-only, never exposed to a model or written to disk.
Body-relative contours follow an invitation drawn around a drifting creature;
world-space travel must corroborate them so body motion cannot invent a drawing.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math

import numpy as np

from .steering import Maneuver


@dataclass(frozen=True)
class Phrase:
    points: np.ndarray             # 49 arc-length samples, relative to first
    seconds: float

    def maneuver(self, start, region, scale=1.0, shrink=1.0):
        """Fit a translated, uniformly scaled answer; never clip its shape.

        Every segment is checked against the monitor union with body clearance.
        A cramped stage returns None instead of projecting individual points.
        """
        start = np.asarray(start, dtype=float).copy()
        reach = float(np.linalg.norm(self.points, axis=1).max())
        if reach < 1.0:
            return None
        extent = 185.0 * np.clip(scale, 0.5, 1.65) * shrink
        offsets = self.points * (extent / reach)
        margin = 62.0 * np.clip(scale, 0.35, 3.0)
        for fit in (1.0, 0.78, 0.60, 0.45):
            path = start + offsets * fit
            if not all(region.contains(*p, margin) for p in path):
                continue
            # Linear interpolation cannot bow past the validated polyline.
            # Sample within each segment, including very narrow monitor gaps.
            safe = True
            for a, b in zip(path[:-1], path[1:]):
                n = max(2, int(np.linalg.norm(b - a) / 3.0) + 1)
                if not all(region.contains(*(a + (b - a) * u), margin)
                           for u in np.linspace(0.0, 1.0, n)):
                    safe = False
                    break
            if safe:
                knots = np.linspace(0.0, 1.0, len(path))
                length = float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum())
                duration = float(np.clip(max(self.seconds, length / 290.0), 1.6, 4.5))

                def target(t):
                    # Ease the clock at both ends, preserving the contour.
                    u = t * t * (3.0 - 2.0 * t)
                    return np.array([np.interp(u, knots, path[:, axis])
                                     for axis in (0, 1)])

                return Maneuver("duet", duration, 0.18, 620.0, 4600.0, target)
        return None


def read_phrase(samples) -> Phrase | None:
    """Extract the most recent closed, substantial loop from (t,x,y) samples.

    Arc-length resampling removes hand jitter and sampling-rate dependence.
    Winding and area reject straight passes and waggles. Signed shape,
    orientation and aspect ratio survive.
    """
    if len(samples) < 12:
        return None
    data = np.asarray(samples, dtype=float)
    if data.ndim != 2 or data.shape[1] != 3 or not np.isfinite(data).all():
        return None
    if np.any(np.diff(data[:, 0]) <= 0):
        return None
    # Discard subpixel stationary tails, including the pause that yielded a turn.
    moved = np.linalg.norm(np.diff(data[:, 1:], axis=0), axis=1)
    moving = np.flatnonzero(moved > 0.7)
    if len(moving) < 10:
        return None
    data = data[:moving[-1] + 2]
    end = data[-1, 1:]
    for i in range(len(data) - 11):
        segment = data[i:]
        seconds = float(segment[-1, 0] - segment[0, 0])
        if not 0.65 <= seconds <= 3.5:
            continue
        points = segment[:, 1:]
        span = float(np.linalg.norm(np.ptp(points, axis=0)))
        if span < 95.0 or np.linalg.norm(points[0] - end) > max(16.0, span * 0.14):
            continue
        center = (points.min(axis=0) + points.max(axis=0)) * 0.5
        rel = points - center
        angles = np.unwrap(np.arctan2(rel[:, 1], rel[:, 0]))
        sweep = float(angles[-1] - angles[0])
        if not 1.75 * math.pi <= abs(sweep) <= 2.65 * math.pi:
            continue
        following = np.roll(points, -1, axis=0)
        area = abs(float(np.sum(points[:, 0] * following[:, 1] -
                                following[:, 0] * points[:, 1]))) * 0.5
        if area < span * span * 0.10:
            continue
        # Close only a small gap; a partial circle is not a finished phrase.
        points = np.vstack((points, points[0]))
        lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
        keep = np.r_[True, lengths > 0.2]
        points = points[keep]
        arc = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
        if arc[-1] < 220.0 or arc[-1] > 2400.0:
            continue
        knots = np.linspace(0.0, arc[-1], 49)
        shape = np.column_stack([np.interp(knots, arc, points[:, axis]) for axis in (0, 1)])
        shape -= shape[0].copy()
        shape[-1] = 0.0
        shape.setflags(write=False)
        return Phrase(shape, seconds)
    return None


def invent_phrase(rng) -> Phrase:
    """A fresh, readable line to offer the hand; only the brain owns rng.

    A tilted asymmetric loop varies its width, height, curl and handedness.
    It uses the same fitting and force-driven player as a human contour.
    """
    width = float(rng.uniform(110, 170))
    height = width * float(rng.uniform(0.55, 0.85))
    tilt = float(rng.uniform(-0.8, 0.8))
    sign = int(rng.choice([-1, 1]))
    curl = float(rng.uniform(-0.16, 0.16))
    a = np.linspace(0, sign * 2 * math.pi, 121)
    x = width * (np.cos(a) + curl * np.sin(2 * a))
    y = height * np.sin(a) * (1 + 0.12 * np.cos(a))
    co, si = math.cos(tilt), math.sin(tilt)
    samples = np.column_stack((np.linspace(0, 2.6, len(a)), x * co - y * si, x * si + y * co))
    phrase = read_phrase(samples)
    # Analytic construction stays within the reader's loop constraints.
    if phrase is None:
        raise ValueError("generated duet did not form a loop")
    return phrase


def vary_phrase(rng, phrase: Phrase, *, tempo=1.0, faithful=0.0) -> Phrase | None:
    """Riff on a contour just exchanged: a variation, not an invention.

    Modest tilt, stretch and a traveling wobble keep the lineage
    readable — the new line should feel related to the last, the way a
    traded phrase answers the one before it. `tempo` stretches the
    flight toward the pace the hand actually drew; `faithful` in [0, 1]
    eases every range toward identity, so an old recalled line returns
    truer than a fresh riff. Re-reads through the same reader so a
    degenerate variation cannot be offered.
    """
    keep = float(np.clip(faithful, 0.0, 1.0))
    slack = 1.0 - 0.68 * keep
    pts = np.asarray(phrase.points, dtype=float)
    tilt = float(rng.uniform(-0.55, 0.55)) * slack
    sx = 1.0 + float(rng.uniform(0.78, 1.28) - 1.0) * slack
    sy = 1.0 + float(rng.uniform(0.78, 1.28) - 1.0) * slack
    curl = float(rng.uniform(-0.24, 0.24)) * slack
    u = np.linspace(0.0, 1.0, len(pts))
    x, y = pts[:, 0] * sx, pts[:, 1] * sy
    dx, dy = np.gradient(x), np.gradient(y)
    n = np.hypot(dx, dy)
    n[n < 1e-6] = 1.0
    reach = float(np.linalg.norm(pts, axis=1).max())
    wob = curl * np.sin(2 * math.pi * u) * reach
    x += (-dy / n) * wob
    y += (dx / n) * wob
    co, si = math.cos(tilt), math.sin(tilt)
    tx, ty = x * co - y * si, x * si + y * co
    pace = float(np.clip(tempo, 0.7, 1.4))
    seconds = float(np.clip(
        phrase.seconds * rng.uniform(0.85, 1.2) * pace, 0.65, 3.5))
    samples = np.column_stack((np.linspace(0, seconds, len(tx)), tx, ty))
    return read_phrase(samples)


def shape_score(offered: Phrase, answer: Phrase) -> float:
    """Ordered Chamfer distance between two contours; 0.0 = identical.

    Normalizing reach removes translation and scale; trying every start
    in both directions makes the loop's start point and handedness of
    travel free. Each point matches the nearest sample within a small
    index window, so hand wobble and resampling drift slide instead of
    compounding — while a rotated or unrelated contour still maps far
    away. Pure geometry, no rng.
    """
    window = 6                     # ~±12% of the loop: drift, not reorder
    def normed(points):
        reach = float(np.linalg.norm(points, axis=1).max())
        return points if reach < 1.0 else points / reach
    a, b = normed(offered.points), normed(answer.points)
    n = len(a)
    dist = np.sqrt(((a[:, None, :] - b[None, :, :]) ** 2).sum(-1))
    best = np.inf
    for cand in (np.arange(n), np.arange(n)[::-1]):
        for shift in range(n):
            idx = (cand + shift) % n
            total = 0.0
            for i in range(n):
                total += dist[i, idx[max(0, i - window):i + window + 1]].min()
            if total / n < best:
                best = total / n
    return float(best)


class Duet:
    HISTORY_S = 4.0
    MAX_SAMPLES = 164
    SAMPLE_S = 1.0 / 40.0
    LISTEN_S = 2.2
    PAUSE_S = 0.38
    COOLDOWN_S = 7.0
    REPLY_S = 6.0

    def __init__(self):
        self.samples = deque(maxlen=self.MAX_SAMPLES)
        self.listening = False
        self.until = -1.0
        self.cooldown = -1.0
        self.ready = None
        self._quiet_at = None
        self._quiet_since = 0.0
        self._ready_until = -1.0
        self.confirmed = False
        self.lead_ready = False
        self._closed_at = None
        self._closed_center = None
        self._closed_t = -1.0
        self.offered = None          # contour flown for the hand to echo
        self.offered_riff = False    # offered line varies the last answer
        self.offered_motif = False   # offered line recalls the session motif
        self.last_answer = None      # the hand's contour, held for a riff
        self.last_reading = None     # score, tempo and smoothness of it
        self._offered_until = -1.0

    def cancel(self):
        self.listening = False
        self.samples.clear()
        self.ready = None
        self._quiet_at = None
        self.confirmed = False
        self.lead_ready = False
        self._closed_at = None
        # `offered` is NOT dropped here: cancel runs every step outside
        # idle states — including the lead answer's PERFORM flight — and
        # the contour must live until the your-turn window reads it. The
        # window gates reads; `invite`, `note_offered` and expiry bound it.

    def invite(self, t, confirmed=True):
        if self.listening:
            self.confirmed = self.confirmed or confirmed
            return True
        if self.ready is not None or self.lead_ready or t < self.cooldown:
            return False
        if len(self.samples) < 12:
            return False
        self.listening = True
        self.until = t + self.LISTEN_S
        self.cooldown = t + self.COOLDOWN_S
        self._quiet_at = None
        self.confirmed = confirmed
        self._closed_at = None
        self.drop_offer()
        return True

    def note_offered(self, phrase, t, riff=False, motif=False):
        """Remember the contour flown so the hand's answer can be read."""
        self.offered = phrase
        self.offered_riff = riff
        self.offered_motif = motif
        self.last_answer = None          # a new offer supersedes the old
        self._offered_until = t + 8.0    # bound; the wait window refines it
        self._quiet_at = None

    def drop_offer(self):
        """End the exchange: forget the offer and any answer it earned."""
        self.offered = None
        self.offered_riff = False
        self.offered_motif = False
        self.last_answer = None

    def open_reply(self, t):
        """Yield a fresh six-second turn for an already offered line.

        Clear the preceding gesture so it cannot count as its own echo.
        Returns the shared deadline, or None when no line was offered.
        """
        if self.offered is None:
            return None
        self.cancel()
        self._offered_until = float(t) + self.REPLY_S
        self.cooldown = min(self.cooldown, float(t))
        return self._offered_until

    def update_echo(self, t, cursor, center):
        """While the hand's turn is owed, read its answering contour.

        Runs only while the brain holds the your-turn window. The pause
        closing a readable loop yields the echo score — 0.0 is the offered
        line exactly — once, then the offer is spent. The offer expires
        with the window or when the hand leaves.
        """
        if self.offered is None:
            return None
        if t > self._offered_until or cursor is None:
            self.drop_offer()
            return None
        point = np.asarray(cursor, dtype=float)
        if point.shape != (2,) or not np.isfinite(point).all():
            self.drop_offer()
            return None
        if not self.samples or t - self.samples[-1][0] >= self.SAMPLE_S - 1e-8:
            rel = point - np.asarray(center, dtype=float)
            self.samples.append((t, float(rel[0]), float(rel[1]),
                                 float(point[0]), float(point[1])))
        while self.samples and self.samples[0][0] < t - self.HISTORY_S:
            self.samples.popleft()
        if self._quiet_at is None or np.linalg.norm(point - self._quiet_at) > 8.0:
            self._quiet_at = point.copy()
            self._quiet_since = t
            return None
        if t - self._quiet_since < self.PAUSE_S:
            return None
        data = np.asarray(self.samples)
        data = data[data[:, 0] <= self._quiet_since + self.SAMPLE_S]
        if len(data) < 12:
            return None
        # World columns, not body-relative: the offered line was flown on
        # the desktop, and a creature drifting mid-wait must not bend the
        # answer. A still hand yields no phrase here, drift or none.
        answer = read_phrase(data[:, (0, 3, 4)])
        if answer is None:
            return None
        score = shape_score(self.offered, answer)
        # Prosody: how the answer was drawn matters as much as its shape.
        # `tempo` is the draw's pace against the flown offer (< 1 quicker,
        # > 1 slower); `smooth` reads the raw stroke's speed steadiness
        # before arc-resampling irons it flat. A faithful, graceful return
        # earns a riff flown at the hand's own pace.
        offered_s = max(0.2, float(self.offered.seconds))
        tempo = float(np.clip(answer.seconds / offered_s, 0.4, 2.5))
        seg = np.hypot(np.diff(data[:, 3]), np.diff(data[:, 4]))
        dt = np.diff(data[:, 0])
        ok = np.isfinite(seg) & np.isfinite(dt) & (dt > 1e-3) & (seg > 0.4)
        spd = seg[ok] / np.maximum(dt[ok], 1e-3)
        if len(spd) >= 8 and float(spd.mean()) > 1e-3:
            smooth = float(np.clip(1.15 - spd.std() / spd.mean(), 0.1, 1.0))
        else:
            smooth = 0.5
        self.last_reading = {"score": score, "tempo": tempo,
                             "smooth": smooth, "t": t,
                             "motif": self.offered_motif,
                             "riff": self.offered_riff}
        # The answer outlives the offer just long enough for the brain to
        # riff on it; the next offer, expiry or refusal clears it again.
        self.offered = None
        self.offered_riff = False
        self.offered_motif = False
        self.last_answer = answer
        self.samples.clear()
        self._quiet_at = None
        return score

    def update(self, t, cursor, *, eligible, center=(0.0, 0.0)):
        """Return 'ready', 'fallback', or None. Cancellation never dances."""
        if self.offered is not None and t > self._offered_until:
            self.drop_offer()
        if not eligible or cursor is None:
            self.cancel()
            return None
        point = np.asarray(cursor, dtype=float)
        if point.shape != (2,) or not np.isfinite(point).all():
            self.cancel()
            return None
        if self.ready is not None and t > self._ready_until:
            self.ready = None
        if self.lead_ready and t > self._ready_until:
            self.lead_ready = False
        sampled = False
        if not self.samples or t - self.samples[-1][0] >= self.SAMPLE_S - 1e-8:
            rel = point - np.asarray(center, dtype=float)
            self.samples.append((t, float(rel[0]), float(rel[1]),
                                 float(point[0]), float(point[1])))
            sampled = True
        while self.samples and self.samples[0][0] < t - self.HISTORY_S:
            self.samples.popleft()
        if not self.listening:
            return None
        if self.confirmed and self._closed_at is not None:
            axis = self._closed_at - self._closed_center
            radius = float(np.linalg.norm(axis))
            if radius > 1 and t - self._closed_t <= 1.2:
                axis /= radius
                motion = point - self._closed_at
                outward = float(np.dot(motion, axis))
                sideways = abs(float(motion[0] * axis[1] - motion[1] * axis[0]))
                if outward >= max(80, min(130, radius * 0.40)) and sideways < 45:
                    self.lead_ready = True
                    self._ready_until = t + 0.65
                    self.listening = False
                    self.samples.clear()
                    self._closed_at = None
                    return "lead"
        if self.confirmed and self._closed_at is None and sampled:
            data = np.asarray(self.samples)
            relative_travel = np.linalg.norm(np.diff(data[:, 1:3], axis=0), axis=1).sum()
            hand_travel = np.linalg.norm(np.diff(data[:, 3:5], axis=0), axis=1).sum()
            # Retreat belongs to a finished loop, not its last unfinished
            # arc. A tight closure also gives retreat a stable outward axis.
            closure = np.linalg.norm(data[:, 1:3] - data[-1, 1:3], axis=1)
            closed = np.any((data[-1, 0] - data[:, 0] >= 0.65) & (closure <= 18))
            if closed and hand_travel >= relative_travel * 0.60 and \
                    read_phrase(data[:, :3]) is not None:
                self._closed_at = point.copy()
                self._closed_center = np.asarray(center, dtype=float).copy()
                self._closed_t = t
        if self._quiet_at is None or np.linalg.norm(point - self._quiet_at) > 8.0:
            self._quiet_at = point.copy()
            self._quiet_since = t
        elif self.confirmed and t - self._quiet_since >= self.PAUSE_S:
            data = np.asarray(self.samples)
            # Exclude the pause: a settling body must not bend the hand's line.
            data = data[data[:, 0] <= self._quiet_since + self.SAMPLE_S]
            relative_travel = np.linalg.norm(np.diff(data[:, 1:3], axis=0), axis=1).sum()
            hand_travel = np.linalg.norm(np.diff(data[:, 3:5], axis=0), axis=1).sum()
            phrase = read_phrase(data[:, :3]) if hand_travel >= relative_travel * 0.60 else None
            if phrase is not None:
                self.ready = phrase
                self._ready_until = t + 0.65
                self.listening = False
                self.samples.clear()
                return "ready"
        if t >= self.until:
            confirmed = self.confirmed
            self.listening = False
            self.samples.clear()
            return "fallback" if confirmed else None
        return None

    def take(self, t):
        phrase = self.ready if t <= self._ready_until else None
        self.ready = None
        return phrase

    def take_lead(self, t):
        ready = self.lead_ready and t <= self._ready_until
        self.lead_ready = False
        return ready
