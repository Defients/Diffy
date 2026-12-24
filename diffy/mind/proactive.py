"""Schedule opportunities; the local model decides whether to speak."""
from datetime import datetime

from .pace import gap_minutes


class ProactiveScheduler:
    def __init__(self, now=0):
        self.last = now
        self.last_check = now
        self.silenced = False
        self.dismissed_at = None
        self.gap_minutes = 5

    def tick(self, now, settings, *, blocked=True, chatting=False, wall=None, activity=None):
        if not settings.get("proactive") or settings.get("quiet") or self.silenced:
            self.last = now
            self.last_check = now
            return None
        auto = bool(settings.get("proactive_auto"))
        activity = activity or {}
        dismissed_s = 1.0e12 if self.dismissed_at is None else max(0.0, now - self.dismissed_at)
        self.gap_minutes = gap_minutes(
            settings.get("proactive_minutes", 5),
            auto=auto,
            idle_s=activity.get("idle_s", 0.0),
            mouse_speed=activity.get("mouse_speed", 0.0),
            switches=activity.get("switches", 0),
            since_spoke_s=max(0.0, now - self.last),
            dismissed_s=dismissed_s,
        )
        cooldown = self.gap_minutes * 60
        recheck = 20 if auto else 60
        if blocked or chatting or not self.allowed(settings, wall) or now - self.last < cooldown or now - self.last_check < recheck:
            return None
        self.last_check = now
        return True

    def spoke(self, now):
        self.last = now

    def note_dismiss(self, now):
        self.dismissed_at = now
        self.last = now

    def allowed(self, settings, wall=None):
        wall = wall or datetime.now().astimezone()
        start, end = settings.get("quiet_start", 22), settings.get("quiet_end", 9)
        quiet_hours = (start <= wall.hour < end) if start < end else (wall.hour >= start or wall.hour < end)
        return bool(settings.get("proactive") and not settings.get("quiet") and not self.silenced and not quiet_hours)
