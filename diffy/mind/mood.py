"""Short-lived expression state with dwell time and decay."""
from dataclasses import dataclass
from .contracts import MOODS, AnimationIntent

MOOD_GESTURES = {
    "curious": AnimationIntent.CURIOUS_HOVER, "happy": AnimationIntent.HAPPY_HOP,
    "playful": AnimationIntent.WIGGLE, "mischievous": AnimationIntent.WIGGLE,
    "sleepy": AnimationIntent.SLEEPY_DRIFT, "confused": AnimationIntent.TILT,
    "thoughtful": AnimationIntent.THOUGHTFUL_IDLE, "excited": AnimationIntent.BOUNCE,
}


@dataclass(frozen=True)
class MoodState:
    name: str = "neutral"
    intensity: float = 0.0
    until: float = 0.0


class DiffyMoodEngine:
    def __init__(self):
        self.state = MoodState()
        self.changed = -100.0

    def suggest(self, name, now, intensity=0.65):
        if name not in MOODS or now - self.changed < 4:
            return False
        self.state = MoodState(name, min(0.85, max(0.0, intensity)), now + 14)
        self.changed = now
        return True

    def tick(self, now):
        if now >= self.state.until:
            self.state = MoodState()
        elif self.state.name != "neutral":
            self.state = MoodState(self.state.name, min(self.state.intensity, (self.state.until - now) / 14), self.state.until)
        return self.state
