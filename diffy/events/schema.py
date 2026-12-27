"""Audience event schema — finite validation, fail-closed.

EVENT_EFFECTS defines the original body gestures for local integrations.
STAGE_EFFECTS adds the public stage's reactions. A stage request carries
a finite name and can never select a private memory, setting or target.

Design rules enforced here:

  * exact key set — unknown keys reject, missing keys reject
  * values are typed and length-capped before any logic sees them
  * the event name must be in the finite table — one coercion, never
    a string compare against user input downstream
  * nothing in an accepted event carries content: no text, no sender
    identity. The optional tag is an opaque length-capped placeholder
    the contract reserves for future fairness/aggregation — v1 validates
    it and then discards it; nothing consumes it, nothing persists it

The public stage also accepts an ember and three anonymous dance
choices. Neither the private companion nor the generic event bridge
receives those extensions.
"""

from __future__ import annotations

from ..mind.contracts import AnimationIntent

# event name -> (gesture, bridge priority, per-event cooldown seconds)
# Priorities follow the ears precedent: 1 — it can lose to anything
# already playing. Cooldowns are floor values; the bridge's own
# 3-second arbitration still applies on top.
EVENT_EFFECTS = {
    "cheer":   (AnimationIntent.HAPPY_HOP, 1, 4.0),
    "treat":   (AnimationIntent.WIGGLE, 1, 6.0),
    "pat":     (AnimationIntent.TILT, 1, 3.0),
    "wave":    (AnimationIntent.LOOK_AT_USER, 1, 3.0),
    "startle": (AnimationIntent.STARTLED_REACT, 1, 8.0),
}

VOTES = {"hop": "hop", "orbit": "loop", "bow": "bow"}
# The wire vocabulary remains finite even on stage. No user strings
# survive validation. A stage request never goes to the private sim.
STAGE_EFFECTS = {
    **EVENT_EFFECTS,
    "ember": (AnimationIntent.LOOK_AT_USER, 1, 2.),
    "hop": (AnimationIntent.HAPPY_HOP, 1, .2),
    "orbit": (AnimationIntent.WIGGLE, 1, .2),
    "bow": (AnimationIntent.TILT, 1, .2),
}

MAX_BODY_BYTES = 1024
MAX_TAG_LEN = 32


def validate_event(obj, *, stage=False):
    """One coercion, fail-closed: returns (event, gesture, priority,
    cooldown, tag) for a well-formed request, None for anything else.
    Never raises — malformed input is a routine rejection, not an
    exception."""
    try:
        if not isinstance(obj, dict):
            return None
        if set(obj.keys()) - {"event", "tag"}:
            return None
        name = obj.get("event")
        effects = STAGE_EFFECTS if stage else EVENT_EFFECTS
        if not isinstance(name, str) or name not in effects:
            return None
        tag = obj.get("tag", "")
        if not isinstance(tag, str) or len(tag) > MAX_TAG_LEN:
            return None
        gesture, priority, cooldown = effects[name]
        return (name, gesture, priority, cooldown, tag)
    except Exception:
        return None


class RateLimiter:
    """Token bucket + per-event cooldowns. Cheap, deterministic,
    injectable clock for tests.

    Global bucket: `rate` tokens per second up to `burst` — sustained
    audience spam degrades to a trickle rather than a wall, because a
    stream raid is a legitimate shape of enthusiasm; the bridge's own
    arbitration is what actually bounds visible motion.
    """

    def __init__(self, rate=0.5, burst=4, clock=None):
        self.rate = float(rate)
        self.burst = float(burst)
        self._tokens = float(burst)
        self._last = None
        self._event_last = {}
        self._clock = clock or (lambda: 0.0)

    def allow(self, event: str, cooldown: float, now=None) -> bool:
        now = self._clock() if now is None else now
        if self._last is None:
            self._last = now
        # refill
        elapsed = max(0.0, now - self._last)
        self._last = now
        self._tokens = min(self.burst, self._tokens + elapsed * self.rate)
        if self._tokens < 1.0:
            return False
        last = self._event_last.get(event, -1e9)
        if now - last < cooldown:
            return False
        self._tokens -= 1.0
        self._event_last[event] = now
        return True

    def reset(self):
        self._tokens = self.burst
        self._last = None
        self._event_last.clear()
