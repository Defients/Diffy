"""Private playdate calendar. The only copyable value is a UTC minute."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import time

FIRST = int(datetime(1971, 1, 1, tzinfo=timezone.utc).timestamp() // 60)
LIMIT = int(datetime(3000, 1, 1, tzinfo=timezone.utc).timestamp() // 60)
LOCAL = "%Y-%m-%d %H:%M"
SHARED = LOCAL + " UTC"


def now_minute() -> int:
    return int(time.time() // 60)


def local_text(minute: int) -> str:
    return datetime.fromtimestamp(minute * 60).strftime(LOCAL)


def share_time(minute: int) -> str:
    return datetime.fromtimestamp(minute * 60, timezone.utc).strftime(SHARED)


def parse_time(text: str) -> int:
    """Reject gaps and ambiguous local times. UTC can select either fold."""
    text = text.strip()
    shared = text.endswith(" UTC")
    fmt = SHARED if shared else LOCAL
    try:
        date = datetime.strptime(text, fmt)
        if not 1971 <= date.year <= 2999 or date.strftime(fmt) != text:
            raise ValueError
        if shared:
            return int(date.replace(tzinfo=timezone.utc).timestamp() // 60)
        options = {int(date.replace(fold=i).timestamp() // 60) for i in (0, 1)}
        valid = [m for m in options if local_text(m) == text]
    except (OSError, OverflowError, ValueError):
        raise ValueError("Enter YYYY-MM-DD HH:MM or paste a UTC time.") from None
    if len(valid) != 1:
        raise ValueError("Clock change at this time. Choose another time or use UTC.")
    return valid[0]


@dataclass(frozen=True)
class Plan:
    minute: int
    zi: bool

    def __post_init__(self):
        if (type(self.minute) is not int or not FIRST <= self.minute < LIMIT
                or type(self.zi) is not bool):
            raise ValueError("Invalid plan")


@dataclass(frozen=True)
class Meeting:
    name: str
    local_form: str | None
    plan: Plan
    activity: str
    status: str
    when: str

    @classmethod
    def for_friend(cls, friend, now):
        from .friends import wish_for
        plan = friend.plan
        wish = wish_for(friend, plan.zi)
        delta = plan.minute - now
        status = ("Passed" if delta <= -60 else "Time to play" if delta <= 0
                  else "Starting soon" if delta <= 15 else "Planned")
        stamp = datetime.fromtimestamp(plan.minute*60).strftime("%a %d %b %Y  ·  %H:%M")
        return cls(friend.name, wish.local_form, plan, wish.activity, status, stamp)

    @property
    def message(self):
        who = "Zi and I" if self.plan.zi else "I"
        return f"{who} planned to {self.activity} with {self.name}. {self.when} local time."
