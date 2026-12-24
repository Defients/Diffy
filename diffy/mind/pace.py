"""How many whole minutes to wait before the next initiative.

Fixed mode uses the saved minute count. Auto mode starts from that count
and moves it based on the hand and the foreground:

- The mouse is moving: this is the middle of something, wait longer.
- Several applications in the last two minutes: the screen is busy, wait longer.
- The hand has been still for a short while and the screen is calm: a pause, come sooner.
- A long silence while the person is still here: that is not enough, come back in.
- A dismissed message, or a long time with no input: back off.
"""
from __future__ import annotations


AUTO_FLOOR = 2
AUTO_CEILING = 30


def gap_minutes(
    center,
    *,
    auto: bool = False,
    idle_s: float = 0.0,
    mouse_speed: float = 0.0,
    switches: int = 0,
    since_spoke_s: float = 0.0,
    dismissed_s: float = 1.0e12,
) -> int:
    """Return the wait before the next message, in whole minutes."""
    try:
        base = int(center)
    except (TypeError, ValueError):
        base = 5
    base = max(1, min(1440, base))
    if not auto:
        return base

    try:
        idle_s = max(0.0, float(idle_s))
    except (TypeError, ValueError):
        idle_s = 0.0
    try:
        mouse_speed = max(0.0, float(mouse_speed))
    except (TypeError, ValueError):
        mouse_speed = 0.0
    try:
        switches = max(0, int(switches))
    except (TypeError, ValueError):
        switches = 0
    try:
        since_spoke_s = max(0.0, float(since_spoke_s))
    except (TypeError, ValueError):
        since_spoke_s = 0.0
    try:
        dismissed_s = max(0.0, float(dismissed_s))
    except (TypeError, ValueError):
        dismissed_s = 1.0e12

    mult = 1.0
    if idle_s < 4.0 and mouse_speed > 40.0:
        mult *= 2.4
    elif idle_s < 15.0 and mouse_speed > 8.0:
        mult *= 1.7
    elif 30.0 <= idle_s <= 180.0:
        mult *= 0.55
    elif idle_s >= 600.0:
        mult *= 3.2

    if switches >= 6:
        mult *= 2.2
    elif switches >= 3:
        mult *= 1.4
    elif switches == 0 and idle_s < 400.0 and since_spoke_s > base * 60.0 * 2.2:
        mult *= 0.6

    if dismissed_s < 20.0 * 60.0:
        mult *= 2.0

    minutes = int(round(base * mult))
    return max(AUTO_FLOOR, min(AUTO_CEILING, minutes))
