"""Audience event schema — finite validation, fail-closed.

Everything an audience member can ask the creature to do is in
EVENT_EFFECTS. There is no free text, no targeting, no intensity
curve, no memory write, no config path — an event is a name, and the
name maps to exactly one existing body gesture through the same
AnimationIntent validation the conversational behavior bridge uses.
The creature's own arbitration — cooldowns, priorities, whether it is
asleep or mid-carry — decides what actually happens, exactly as it
does for a model's gesture request. Audience input is a stimulus,
never a command.

Design rules enforced here:

  * exact key set — unknown keys reject, missing keys reject
  * values are typed and length-capped before any logic sees them
  * the event name must be in the finite table — one coercion, never
    a string compare against user input downstream
  * nothing in an accepted event carries content: no text, no sender
    identity. The optional tag is an opaque length-capped placeholder
    the contract reserves for future fairness/aggregation — v1 validates
    it and then discards it; nothing consumes it, nothing persists it

Vote aggregation is deliberately absent: a streaming bot tallies chat
votes client-side and posts the winning event. The interface stays
dumb, finite, and honest — there is no vote state inside the app to
manipulate.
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

MAX_BODY_BYTES = 1024
MAX_TAG_LEN = 32


def validate_event(obj):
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
        if not isinstance(name, str) or name not in EVENT_EFFECTS:
            return None
        tag = obj.get("tag", "")
        if not isinstance(tag, str) or len(tag) > MAX_TAG_LEN:
            return None
        gesture, priority, cooldown = EVENT_EFFECTS[name]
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
