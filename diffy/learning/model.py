"""Small immutable inputs; prose never grants authority to act."""
from dataclasses import dataclass
import math

INTERACTIONS = frozenset({"poke", "gesture_pet", "gesture_scoop", "gesture_drag",
    "gesture_release", "gesture_circle", "gesture_wave", "gesture_beckon",
    "gesture_throw", "gesture_echo", "gesture_duet", "gesture_after_you",
    "gesture_remember", "gesture_space", "gesture_place",
    # Deliberate audible cues (opt-in ears): kind and event id only —
    # no audio features or words ever cross into learning.
    "heard_laugh", "heard_whistle", "heard_clap", "heard_call",
    "heard_dance", "heard_praise", "heard_shh", "heard_hum"})
GESTURES = frozenset({"WIGGLE", "HAPPY_HOP", "CURIOUS_HOVER", "THOUGHTFUL_IDLE"})
CATEGORIES = ("episodic", "semantic", "hypothesis", "behavioral", "dream")


@dataclass(frozen=True)
class LearningObservation:
    id: str
    timestamp: float
    source: str
    subject: str
    summary: str
    scope: str
    origin: str = "environment"  # user | environment | creature | imagination
    interpretation: str = ""

    def validate(self):
        if (not isinstance(self.timestamp, (int, float)) or not math.isfinite(self.timestamp)
                or self.timestamp < 0):
            raise ValueError("Invalid event timestamp")
        for value, limit in ((self.id, 120), (self.source, 60), (self.subject, 100),
                             (self.summary, 800), (self.interpretation, 800)):
            if not isinstance(value, str) or len(value) > limit:
                raise ValueError("Invalid observation field")
        if not self.id or not self.subject or not self.summary.strip():
            raise ValueError("An observation needs an id, subject and actual observation")
        if self.scope not in ("interaction", "app_activity", "idle_state", "teaching"):
            raise ValueError("Unrecognized consent scope")
        if self.origin not in ("user", "environment", "creature", "imagination"):
            raise ValueError("Unrecognized origin")


def graph_nodes(records, limit=80):
    """Deterministic O(n log n) bounded map; no force simulation or randomness."""
    rows = sorted(records, key=lambda r: (-r["updated"], r["id"]))
    cap = max(1, min(100, int(limit)))
    shown = rows[:cap]
    positions = {}
    for i, row in enumerate(shown):
        # Golden-angle packing fills both small and large collections.
        radius = 0.37 * math.sqrt((i + 0.5) / max(1, len(shown)))
        angle = i * 2.399963229728653
        positions[row["id"]] = (0.5 + radius * math.cos(angle),
                                 0.5 + radius * math.sin(angle))
    return shown, positions, max(0, len(rows) - len(shown))
