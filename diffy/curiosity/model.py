"""Interest model: candidates, effective weights, scoring, bounded map.

Pure. Rects are plain (l, t, r, b) tuples in virtual-desktop pixels.
Hard gates are applied here (before scoring); a score can never undo
a gate.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

COMPONENTS = ("novelty", "magnitude", "context", "predicted", "cursor")
INDEPENDENT = ("novelty", "magnitude")
SHARED = ("context", "predicted", "cursor")
MAX_CANDIDATES = 48
SCREEN_SOURCES = ("pixels", "ocr")


def clamp01(v: float) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(v):
        return 0.0
    return min(1.0, max(0.0, v))


def rect_area(r) -> float:
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def rect_center(r) -> tuple[float, float]:
    return ((r[0] + r[2]) / 2.0, (r[1] + r[3]) / 2.0)


def rect_intersects(a, b) -> bool:
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def rect_contains(r, x, y, margin: float = 0.0) -> bool:
    return (r[0] - margin <= x <= r[2] + margin and
            r[1] - margin <= y <= r[3] + margin)


def rect_inflate(r, m: float):
    return (r[0] - m, r[1] - m, r[2] + m, r[3] + m)


def point_dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def rects_match(a, b, *, tol_px: float = 24.0, tol_size: float = 0.10) -> bool:
    """Same window geometry within position + size tolerance."""
    if max(abs(a[0] - b[0]), abs(a[1] - b[1]),
           abs(a[2] - b[2]), abs(a[3] - b[3])) > tol_px:
        return False
    wa, ha = a[2] - a[0], a[3] - a[1]
    wb, hb = b[2] - b[0], b[3] - b[1]
    return (abs(wa - wb) <= tol_size * max(1.0, wa) and
            abs(ha - hb) <= tol_size * max(1.0, ha))


@dataclass
class Candidate:
    cid: str                      # stable signature: f"{category}:{key}"
    category: str
    rect: tuple                   # (l, t, r, b)
    source: str
    t: float                      # first seen
    seen: float                   # last refreshed
    ttl: float                    # seconds after `seen` before expiry
    novelty: float = 0.
    magnitude: float = 0.
    context: float = 0.
    predicted: float = 0.
    cursor: float = 0.
    confidence: float = 0.5
    affinity_keys: tuple = ()
    emotion: str = ""
    monitor: int = -1
    window: tuple | None = None
    eligible: bool = True
    reason: str = ""
    score: float = 0.

    @property
    def center(self):
        return rect_center(self.rect)


def effective_weights(weights: dict, balance: float) -> dict:
    """Blend independent (novelty, magnitude) vs shared (context,
    predicted, cursor) components by balance, then renormalize."""
    balance = clamp01(balance)
    gain = {k: (2.0 * (1.0 - balance) if k in INDEPENDENT else 2.0 * balance)
            for k in COMPONENTS}
    out = {}
    for k in COMPONENTS:
        try:
            w = float((weights or {}).get(k, 0.0))
        except (TypeError, ValueError):
            w = 0.0
        out[k] = clamp01(w) * gain[k]
    total = sum(out.values())
    if total <= 0:
        return {k: 1.0 / len(COMPONENTS) for k in COMPONENTS}
    return {k: v / total for k, v in out.items()}


def signal_kind(c: Candidate) -> str:
    """Translate only the permitted signal class, never the sensed content."""
    if c.source == "ocr":
        return "numbers"
    if c.source in ("window", "focus"):
        return "window"
    return {"cursor": "cursor", "prediction": "pattern", "pattern": "pattern",
            "motion": "motion", "novelty": "novel"}.get(c.category, "")


def score(c: Candidate, w_eff: dict, *, affinity_mult: float,
          habituation: float, repetition: float, intensity: float, taste=None) -> float:
    base = sum(w_eff.get(k, 0.0) * clamp01(getattr(c, k)) for k in COMPONENTS)
    # Normalize by the strongest weight: a perfect signal of the top-
    # weighted type scores ~1.0 before confidence/intensity, so a
    # single strong anomaly can clear the director's thresholds. The
    # transform is monotone — candidate ranking is unchanged — and the
    # weights keep their per-type ceiling: a low-weighted type (cursor)
    # can never outscore a perfect high-weighted one on its own.
    w_peak = max(w_eff.values(), default=0.0)
    if w_peak > 0.0:
        base /= w_peak
    if taste and c.eligible:
        base *= taste.get(signal_kind(c), 1.0)
    return clamp01(base * affinity_mult * habituation
                   * (1.0 - clamp01(repetition))
                   * clamp01(c.confidence) ** 0.5
                   * (0.4 + 0.6 * clamp01(intensity)))


class InterestMap:
    """cid -> Candidate, bounded; merges refreshes, evicts the weakest."""

    MAX = MAX_CANDIDATES

    def __init__(self):
        self.candidates: dict[str, Candidate] = {}

    def upsert(self, c: Candidate) -> Candidate:
        old = self.candidates.get(c.cid)
        if old is not None:
            for k in COMPONENTS:
                setattr(old, k, max(getattr(old, k), getattr(c, k)))
            old.confidence = max(old.confidence, c.confidence)
            old.rect = c.rect
            old.window = c.window or old.window
            old.seen = c.seen
            old.ttl = max(old.ttl, c.ttl)
            if c.affinity_keys:
                old.affinity_keys = c.affinity_keys
            if c.emotion:
                old.emotion = c.emotion
            return old
        if len(self.candidates) >= self.MAX:
            worst = min(self.candidates.values(),
                        key=lambda x: (x.score, -x.seen))
            del self.candidates[worst.cid]
        self.candidates[c.cid] = c
        return c

    def expire(self, now: float) -> list:
        gone = [c for c in self.candidates.values() if now - c.seen > c.ttl]
        for c in gone:
            del self.candidates[c.cid]
        return gone

    def eligible(self) -> list:
        return [c for c in self.candidates.values() if c.eligible]

    def top(self, n: int) -> list:
        return sorted(self.candidates.values(),
                      key=lambda c: c.score, reverse=True)[:max(0, n)]

    def get(self, cid: str) -> Candidate | None:
        return self.candidates.get(cid)

    def __len__(self):
        return len(self.candidates)


def gate_candidate(c: Candidate, *, own_rects=(), excluded_rects=(),
                   foreground_app: str = "", excluded_apps=(),
                   watch: bool = True, session_blocked: bool = False) -> Candidate:
    """Hard gates. First failing gate wins; sets eligible=False + reason."""
    if not c.eligible:
        return c
    if session_blocked:
        c.eligible, c.reason = False, "session"
    elif c.source in SCREEN_SOURCES and not watch:
        c.eligible, c.reason = False, "screen off"
    elif foreground_app and foreground_app in excluded_apps:
        c.eligible, c.reason = False, "excluded app"
    else:
        for r in own_rects:
            if rect_intersects(c.rect, r):
                c.eligible, c.reason = False, "own window"
                break
        else:
            for r in excluded_rects:
                if rect_intersects(c.rect, r):
                    c.eligible, c.reason = False, "excluded region"
                    break
    if c.eligible:
        c.reason = ""
    return c
