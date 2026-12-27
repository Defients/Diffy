"""Local friendship and play history. No free text, addresses or owner profiles."""
from __future__ import annotations

from base64 import b64decode, b64encode
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import secrets
import time

from ..difference.store import atomic_json
from ..platform_win.friend_storage import protect
from .pairing import CONTACTS, FORMS, MOVES
from .charms import Design
from . import plans

# Local nicknames make two friends of the same species distinguishable.
NAMES = ("Clover", "Pebble", "Nova", "Pip", "Moss", "Sunny", "Bee", "Berry",
         "Poppy", "Fern", "Comet", "Basil")
RECENT = 6
MAX_BYTES = 65536
SLOTS = 6
RETURN_HOURS = 48


def current_hour():
    return int(time.time() // 3600)


@dataclass(frozen=True)
class PlayWish:
    name: str
    local_form: str | None
    zi: bool
    activity: str

    @property
    def message(self):
        who = "Zi and I miss" if self.zi else "I miss"
        return f"{who} {self.name}. Could we {self.activity} together again?"


def wish_for(friend, include_zi):
    from .traditions import favorites
    row = friend.describe()
    zi = include_zi and bool(friend.zi_visits)
    games = favorites(row, zi=zi)
    move = games[0].move if games else next(
        (m for moves, joined in row["recent"] if not zi or joined
         for m in reversed(moves) if m != "wave"), None)
    activity = {"hop": "do a double hop", "loop": "do a little orbit",
                "bow": "take a play bow", "star": "pass the star"}.get(move, "play")
    return PlayWish(friend.name, friend.form if row["local"] else None, zi, activity)


@dataclass(frozen=True)
class Memory:
    moves: tuple[str, ...]
    zi: bool

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict) or set(value) != {"moves", "zi"}:
            raise ValueError
        moves = value["moves"]
        if (type(value["zi"]) is not bool or not isinstance(moves, list)
                or not 1 <= len(moves) <= len(MOVES)
                or any(m not in MOVES for m in moves) or len(set(moves)) != len(moves)):
            raise ValueError
        return cls(tuple(moves), value["zi"])


@dataclass(frozen=True)
class Keepsake:
    design: Design
    visit: int
    zi: bool
    hanging: bool = False

    @classmethod
    def parse(cls, row, form, count, zi_count, memories):
        item = cls(**dict(row, design=Design(**row["design"])))
        if (type(item.visit) is not int or not 1 <= item.visit <= count
                or type(item.zi) is not bool or type(item.hanging) is not bool
                or item.zi and (not item.design.trio or not zi_count)
                or form.split(".")[0] not in (item.design.left.split(".")[0],
                                              item.design.right.split(".")[0])):
            raise ValueError
        if count-item.visit < len(memories):
            visit = memories[count-item.visit]
            if "star" not in visit.moves or item.zi != visit.zi:
                raise ValueError
        return item


@dataclass(frozen=True)
class Friend:
    name: str
    form: str
    visits: int = 0
    zi_visits: int = 0
    recent: tuple[Memory, ...] = ()
    keepsakes: tuple[Keepsake, ...] = ()
    # Coarse local deadline. Zero means no request until another visit.
    ask_hour: int = 0
    plan: plans.Plan | None = None

    @classmethod
    def parse(cls, key, row):
        if not isinstance(row, dict) or set(row) - {"keepsakes", "ask_hour", "plan"} != {"name", "form", "visits", "zi_visits", "recent"}:
            raise ValueError
        name, form, count, zi, recent = (row[k] for k in ("name", "form", "visits", "zi_visits", "recent"))
        if not isinstance(key, str) or form not in FORMS:
            raise ValueError
        if key in FORMS[:3]:
            if key != form or name != key.title():
                raise ValueError
        elif len(key) != 64 or bytes.fromhex(key).hex() != key or name not in NAMES:
            raise ValueError
        if (type(count) is not int or type(zi) is not int or not 0 <= zi <= count <= 1_000_000
                or not isinstance(recent, list) or not 1 <= len(recent) == min(count, RECENT)):
            raise ValueError
        memories = tuple(Memory.parse(m) for m in recent)
        if not 0 <= zi - sum(m.zi for m in memories) <= count - len(memories):
            raise ValueError
        shelf = row.get("keepsakes", [])
        if not isinstance(shelf, list) or len(shelf) > SLOTS:
            raise ValueError
        items = tuple(Keepsake.parse(k, form, count, zi, memories) for k in shelf)
        if len({(k.visit, k.design.motif) for k in items}) != len(items):
            raise ValueError
        hour = row.get("ask_hour", 0)
        if type(hour) is not int or not 0 <= hour <= 70_000_000:
            raise ValueError
        plan = row.get("plan")
        if plan is not None:
            if not isinstance(plan, dict) or set(plan) != {"minute", "zi"}:
                raise ValueError
            plan = plans.Plan(**plan)
        return cls(name, form, count, zi, memories, items, hour, plan)

    def describe(self):
        # Only this projection is available to the owner UI and private replies.
        return {"name": self.name, "form": self.form, "local": self.name not in NAMES,
                "visits": self.visits, "zi_visits": self.zi_visits,
                "recent": tuple((m.moves, m.zi) for m in self.recent)}


def recollect(rows, *, zi=False, list_friends=False):
    """One local-only reply. A guest's Zi never fills in for our own."""
    from .playroom import MOVE_NAMES

    friends = [row for row in rows if not zi or row["zi_visits"]]
    if not friends:
        return ("I don’t have a playdate with Zi on record." if zi
                else "I don’t have a playdate to recall. You can turn on Remember friends in the Den.")
    if list_friends:
        names = [r["name"] for r in friends]
        return ("Zi remembers playing with " if zi else "I remember playing with ") + ", ".join(names) + "."
    row = friends[0]
    name = row["name"]
    count = row["zi_visits"] if zi else row["visits"]
    joined = next((m for m in row["recent"] if not zi or m[1]), None)
    who = "Zi remembers" if zi else "I remember"
    line = f"{who} {count} playdate{'s' if count != 1 else ''} with {name}."
    if joined:
        moves, together = joined
        if "star" in moves:
            line += (" Zi caught the little star between us." if together
                     else " We passed a little star back and forth.")
        else:
            subject = "Zi and I" if together else "We"
            if moves[-1] == "wave":
                line += f" {subject} waved hello."
            else:
                line += f" {subject} did a {MOVE_NAMES[moves[-1]].lower()} together."
    return line


def remember_charms(items, *, zi=False, name=None):
    """Only completed, retained pieces. Never tell the other owner's story."""
    groups = {}
    for friend, item in items:
        if (not name or friend.casefold() == name) and (not zi or item.zi):
            groups.setdefault((friend, item.zi), []).append(item.design.title)
    if not groups:
        return "I don’t have a playdate keepsake like that on my shelf."
    lines = []
    for (friend, together), titles in groups.items():
        who = "Zi and I" if together else "I"
        pieces = ", ".join(dict.fromkeys(titles))
        lines.append(f"{who} made {pieces} with {friend} when we passed the star.")
    return " ".join(lines)


class FriendBook:
    """Atomic snapshots. A failed save leaves both the old file and old view intact."""

    def __init__(self, path, companion):
        self.path = Path(path)
        self._owner = companion
        self._rows: dict[str, Friend] = {}
        self.blocked = False
        try:
            try:
                with self.path.open("rb") as stream:
                    raw = stream.read(MAX_BYTES + 1)
            except FileNotFoundError:
                return
            if len(raw) > MAX_BYTES:
                raise ValueError
            wrapper = json.loads(raw)
            if not isinstance(wrapper, dict) or wrapper.get("schema") != 1:
                raise ValueError
            rows = json.loads(protect(b64decode(wrapper["sealed"], validate=True), companion, opening=True))
            if not isinstance(rows, dict) or len(rows) > CONTACTS + 3:
                raise ValueError
            clean = {k: Friend.parse(k, v) for k, v in rows.items()}
            if len({r.name for r in clean.values()}) != len(clean):
                raise ValueError
            if sum(item.hanging for r in clean.values() for item in r.keepsakes) > 1:
                raise ValueError
            self._rows = clean
        except (OSError, ValueError, KeyError, TypeError, RecursionError, AttributeError):
            # Never replace an unreadable file with a new book on the next visit.
            self.blocked = True

    def _commit(self, rows):
        try:
            if rows:
                raw = json.dumps({k: asdict(v) for k, v in rows.items()}).encode()
                sealed = b64encode(protect(raw, self._owner)).decode("ascii")
                if len(sealed) > MAX_BYTES - 64:
                    return False
                atomic_json(str(self.path), {"schema": 1, "sealed": sealed})
            else:
                self.path.unlink(missing_ok=True)
        except (OSError, ValueError, AttributeError):
            return False
        self._rows = rows
        self.blocked = False
        return True

    def forget(self, name=None):
        if name is None:
            return self._commit({})
        rows = {k: v for k, v in self._rows.items() if v.name != name}
        return len(rows) < len(self._rows) and self._commit(rows)

    def meetings(self):
        now = plans.now_minute()
        rows = [plans.Meeting.for_friend(f, now) for f in self._rows.values() if f.plan]
        return tuple(sorted(rows, key=lambda m: (m.status == "Passed", m.plan.minute)))

    def schedule(self, name, plan):
        if self.blocked or (plan is not None and not isinstance(plan, plans.Plan)):
            return False
        key = next((k for k, f in self._rows.items() if f.name == name), None)
        if key is None:
            return False
        friend = self._rows[key]
        if plan:
            if plan.minute <= plans.now_minute() or any(
                    k != key and f.plan and f.plan.minute == plan.minute for k, f in self._rows.items()):
                return False
        elif not friend.plan:
            return False
        rows = self._rows.copy()
        rows[key] = replace(friend, plan=plan, ask_hour=0)
        return self._commit(rows)

    def wish(self, include_zi, *, zi_only=False, name=None):
        if self.blocked or (zi_only and not include_zi):
            return None
        now = current_hour()
        due = (f for f in self._rows.values() if not f.plan and 0 < f.ask_hour <= now
               and (not zi_only or f.zi_visits) and (not name or f.name.casefold() == name))
        friend = min(due, key=lambda f: f.ask_hour, default=None)
        return wish_for(friend, include_zi) if friend else None

    def respond(self, name, action):
        # Don't immediately replace a declined request with a different one.
        wish = self.wish(False)
        if not wish or wish.name != name or action not in ("later", "skip"):
            return False
        tomorrow = current_hour() + 24
        rows = self._rows.copy()
        for key, friend in rows.items():
            if friend.name == name and action == "skip":
                rows[key] = replace(friend, ask_hour=0)
            elif 0 < friend.ask_hour < tomorrow:
                rows[key] = replace(friend, ask_hour=tomorrow)
        return self._commit(rows)

    def shelf(self):
        return tuple((r.name, item) for r in reversed(self._rows.values()) for item in r.keepsakes)

    def hanging(self):
        return next((item.design for r in self._rows.values()
                     for item in r.keepsakes if item.hanging), None)

    def edit_keepsake(self, name, item, action):
        if action not in ("hang", "remove") or (name, item) not in self.shelf():
            return False
        rows = {}
        for key, friend in self._rows.items():
            items = []
            for old in friend.keepsakes:
                chosen = friend.name == name and item == old
                if action == "remove":
                    if not chosen:
                        items.append(old)
                else:
                    items.append(replace(old, hanging=chosen and not old.hanging))
            rows[key] = replace(friend, keepsakes=tuple(items))
        return self._commit(rows)

    def contacts(self):
        if self.blocked:
            return None
        return tuple(bytes.fromhex(k) for k in self._rows if k not in FORMS)

    def describe(self):
        return tuple(r.describe() for r in reversed(self._rows.values()))

    def meet(self, form: str, zi: bool, *, pair: bytes | None = None):
        if self.blocked or form not in FORMS:
            return None
        if pair is None:
            if form not in FORMS[:3]:
                return None
            key = form
            friend = self._rows.get(key) or Friend(form.title(), form)
        else:
            if not isinstance(pair, bytes) or len(pair) != 32:
                return None
            key = pair.hex()
            friend = self._rows.get(key)
            if friend is None:
                available = sorted(set(NAMES) - {r.name for r in self._rows.values()})
                if not available:
                    return None
                friend = Friend(secrets.choice(available), form)
        return Visit(self, key, replace(friend, form=form), zi)


class Visit:
    """One count per visit, even when multiple different moves finish."""

    def __init__(self, book, key, friend, zi):
        self._book = book
        self._key = key
        self.before = friend
        # A casual visit before the agreed time does not consume a future plan.
        self.reunion = bool(friend.plan and friend.plan.minute <= plans.now_minute())
        self.zi = zi
        self.moves = ()
        self.failed = False
        self.kept = ()
        self.full = False

    def complete(self, move, design=None):
        if self.failed or move not in MOVES:
            return
        prior = self.before
        number = min(1_000_000, prior.visits + 1)
        kept = self.kept
        if move == "star" and isinstance(design, Design):
            if (prior.form not in (design.left, design.right) or self.zi and not design.trio):
                return
            if not any(k.design.motif == design.motif for k in kept):
                if len(kept) + len(prior.keepsakes) < SLOTS:
                    kept = (Keepsake(design, number, self.zi), *kept)
                else:
                    self.full = True
        if move in self.moves and kept == self.kept:
            return
        moves = self.moves if move in self.moves else self.moves + (move,)
        record = replace(prior, visits=number, keepsakes=kept + prior.keepsakes,
                         plan=None if self.reunion else prior.plan,
                         ask_hour=current_hour() + RETURN_HOURS,
                         zi_visits=min(1_000_000, prior.zi_visits + int(self.zi)),
                         recent=(Memory(moves, self.zi), *prior.recent[:RECENT-1]))
        rows = self._book._rows.copy()
        rows.pop(self._key, None)
        rows[self._key] = record
        if self._book._commit(rows):
            self.moves = moves
            self.kept = kept
        else:
            self.failed = True
