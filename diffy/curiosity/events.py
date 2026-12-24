"""Curiosity event contract — a bounded drain-queue, not pub/sub.

One frozen record flows from observation to expression. Privacy contract:
events carry categories, ratios, rects and scores — never screen text,
never raw numbers. `preview` events (the Playground) are never learned,
journaled, or attended.

Stage separation is enforced by topic: Observation=CANDIDATE,
Interpretation=NUMBER/DISCOVERY/ANTICIPATE_*, Decision=SELECTED/
INVESTIGATE_*, Expression=BURST/RESIDUE/CONSTELLATION/IMPULSE/EMOTION,
Memory=PREFERENCE.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

CANDIDATE = "curiosity.candidateDetected"
SELECTED = "curiosity.targetSelected"
INVESTIGATE_START = "curiosity.investigationStarted"
INVESTIGATE_END = "curiosity.investigationEnded"
NUMBER = "curiosity.numericalAnomaly"
DISCOVERY = "curiosity.discovery"
ANTICIPATE_START = "curiosity.anticipationStarted"
ANTICIPATE_END = "curiosity.anticipationResolved"
PREFERENCE = "curiosity.preferenceUpdated"
EMOTION = "creature.emotionalStateChanged"
IMPULSE = "creature.movementImpulse"
BURST = "stardust.burstRequested"
RESIDUE = "stardust.residueRequested"
CONSTELLATION = "stardust.constellationRequested"

EMOTIONS = ("wonder", "discovery", "investigation", "excitement",
            "anticipation", "satisfaction", "confusion", "rest")


@dataclass(frozen=True)
class CuriosityEvent:
    topic: str
    t: float                      # wall clock
    pos: tuple[float, float] | None = None
    rect: tuple[float, float, float, float] | None = None
    category: str = ""            # magnitude|novelty|prediction|pattern|motion|cursor|self|progress
    emotion: str = ""             # one of EMOTIONS or ""
    salience: float = 0.0         # 0..1
    confidence: float = 0.0       # 0..1
    cid: str = ""                 # candidate id (dedup / provenance)
    source: str = ""              # "window"|"focus"|"pixels"|"ocr"|"predict"|"cursor"|"self"|"preview"
    preview: bool = False         # Playground: never learned, journaled, or attended
    detail: dict = field(default_factory=dict)   # small, privacy-clean


class EventQueue:
    """Bounded deque with a short per-(topic, cid) dedup window."""

    MAX = 128
    DEDUP_S = 0.5

    def __init__(self):
        self._queue = deque(maxlen=self.MAX)
        self._recent = {}          # (topic, cid) -> last post time

    def post(self, ev: CuriosityEvent) -> bool:
        key = (ev.topic, ev.cid)
        last = self._recent.get(key)
        if last is not None and ev.t - last < self.DEDUP_S:
            return False
        self._recent[key] = ev.t
        if len(self._recent) > 512:
            cutoff = ev.t - self.DEDUP_S * 4
            self._recent = {k: v for k, v in self._recent.items() if v >= cutoff}
        self._queue.append(ev)
        return True

    def drain(self) -> list:
        out = list(self._queue)
        self._queue.clear()
        return out

    def __len__(self):
        return len(self._queue)
