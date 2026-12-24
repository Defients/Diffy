"""Finite conversational gestures layered onto existing body drive, never teleports."""
import math
import time
from .contracts import AnimationIntent


class DiffyBehaviorBridge:
    def __init__(self):
        self.active = None
        self.until = 0.0
        self.started = 0.0
        self.last = -100.0
        self.priority = 0
        self.reduced_motion = False
        self.attending = False
        self.attention = 0.0
        self.anchor = None
        self.gaze_target = None
        self.gain = 1.0
        self.preference_provider = None

    def request(self, intent, now, priority=1):
        try:
            intent = AnimationIntent(intent)
        except (ValueError, TypeError):
            return False
        if intent == AnimationIntent.RETURN_TO_IDLE:
            self.cancel()
            return True
        if (self.reduced_motion or (now - self.last < 3 and priority <= self.priority)
                or (now < self.until and priority < self.priority)):
            return False
        self.active, self.started, self.last = intent, now, now
        self.until, self.priority = now + 1.25, min(2, max(0, priority))
        return True

    def cancel(self):
        self.active = None
        self.until = 0
        self.priority = 0

    def drive(self, now):
        if self.reduced_motion or self.active is None or now >= self.until:
            self.active = None
            return (0.0, 0.0)
        phase = (now - self.started) / 1.25
        envelope = math.sin(math.pi * max(0, min(1, phase)))
        action = self.active.value
        if action in ("BOUNCE", "HAPPY_HOP", "STARTLED_REACT"):
            return self._scaled(0.0, -190 * math.sin(phase * math.tau) * envelope)
        if action in ("WIGGLE", "TILT"):
            return self._scaled(160 * math.sin(phase * math.tau * 2) * envelope, 0.0)
        if action in ("SLEEPY_DRIFT", "THOUGHTFUL_IDLE"):
            return self._scaled(25 * envelope, 30 * math.sin(phase * math.tau) * envelope)
        return self._scaled(45 * math.sin(phase * math.tau) * envelope, -40 * envelope)

    def _scaled(self, dx, dy):
        weight = self.preference_provider(self.active) if self.preference_provider else 1.0
        gain = max(0.0, min(1.0, float(getattr(self, "gain", 1.0)) * weight))
        return (dx * gain, dy * gain)

    def apply(self, out, body, dt, now=None, *, busy=False):
        if not self.attending and self.attention < 0.001 and self.active is None:
            self.anchor = None
            return
        import numpy as np
        now = time.perf_counter() if now is None else now
        target = 1.0 if self.attending else 0.0
        self.attention += (target - self.attention) * (1 - math.exp(-dt * 3))
        # Existing tactile safety reflexes always win — and so does any
        # embodied turn the brain is mid-way through (a duet flight, a
        # carry, an active circle, a point-out, a space boundary, a
        # ledge perch). Competing drive here would fight the motion the
        # brain already committed to.
        if out.state.name in ("EVADE", "STARTLE") or busy:
            self.cancel()
            self.anchor = None
            return
        if self.attending and self.anchor is None:
            self.anchor = body.center.copy()
        if self.anchor is not None and self.attention > 0.001:
            drift = np.array([math.sin(now * 1.4) * 5, math.cos(now * 1.8) * 5])
            if self.reduced_motion:
                drift *= 0
            spring = (self.anchor + drift - body.center) * 2 - body.vel[0] * 1.6
            spring = np.clip(spring, -120, 120)
            out.drive = out.drive * (1 - 0.92 * self.attention) + spring * self.attention
            out.extra_damping += 1.5 * self.attention
        elif not self.attending:
            self.anchor = None
        # Finite acceleration, max 190 px/s²; existing spring solver enforces
        # speed and desktop-region boundaries after this addition.
        out.drive = out.drive + np.asarray(self.drive(now))
