"""Game commentary sessions: detection, pacing, prompt building.

The commentator owns no Win32 calls — the app hands it the foreground
app id the difference engine already observed (app-activity
permission), and it hands back one due Moment per tick. Priority facts
jump the queue; filler yields. Lines per match are capped and every
dismissal widens the gap.
"""
from __future__ import annotations

from collections import deque
import logging
import os
import time

from .knowledge import LEAGUE_BRIEF, GENERIC_BRIEF
from .lcu import LeagueClientFeed
from .league import LeagueLiveFeed, fmt_clock
from .moment import Moment
from .registry import game_for_app

log = logging.getLogger("diffy.games.commentator")


PACING = {
    #        gap between lines, gap before a priority line, per-match cap
    "quiet":   {"gap": 60.0, "major_gap": 20.0, "cap": 6},
    "normal":  {"gap": 35.0, "major_gap": 12.0, "cap": 14},
    "lively":  {"gap": 18.0, "major_gap": 8.0, "cap": 24},
}

# How long a queued moment stays speakable before it is stale news.
STALE_S = 90.0

_GENERIC_MARKS = (
    (1200.0, "Twenty minutes of {label} — a proper session underway."),
    (2700.0, "Forty-five minutes of {label} and still in it."),
    (3600.0, "An hour into {label} — deep in the world."),
)


def _pacing(chatty: str) -> dict:
    return PACING.get(str(chatty), PACING["normal"])


class GameCommentator:
    def __init__(self, cfg, feed_factory=None, client_feed_factory=None):
        self.cfg = cfg
        self._feed_factory = feed_factory or LeagueLiveFeed
        self._client_feed_factory = client_feed_factory or LeagueClientFeed
        self.feed = None
        self.game = None              # active GameSpec | None
        self.phase = "idle"           # idle | client | match
        self._pending = deque(maxlen=8)
        self._last_line = 0.0
        self._lines = 0
        self._dismissals = 0
        self._said = deque(maxlen=16)
        self._milestones = set()
        self._greeted = set()
        self._since = 0.0             # when this game became foreground
        self._insights = None         # DataDragon book, built on first feed
        self.status_text = "Game mode is off."

    # ----------------------------------------------------------- state
    def _settings(self):
        g = self.cfg.get("games") or {}
        return {
            "enabled": bool(g.get("enabled", False)),
            "live_data": bool(g.get("live_data", True)),
            "chatty": str(g.get("chatty", "normal")),
        }

    def covers_game(self) -> bool:
        """True while the foreground app is a known game process."""
        return self.phase in ("client", "match") and self.game is not None

    def _leave(self):
        self._stop_feed()
        self.game = None
        self.phase = "idle"
        self._pending.clear()
        self._milestones.clear()
        self._greeted.clear()
        self._since = 0.0
        self.status_text = "Watching for a game."

    def _enter(self, spec, role: str, now: float):
        self._stop_feed()
        self.game = spec
        self.phase = role
        self._pending.clear()
        self._milestones.clear()
        self._since = now
        if role == "match":
            self._lines = 0
            self._dismissals = 0
            self._said.clear()
            if spec.live and self._settings()["live_data"]:
                self._start_feed()
            elif "start" not in self._greeted:
                self._greeted.add("start")
                self._pending.append((now, Moment(
                    "game_start", f"{spec.label} is in front — a session is live.",
                    priority=1, mood="excited")))
        elif role == "client":
            if getattr(spec, "client_live", False) and \
                    self._settings()["live_data"]:
                self._start_feed()
            # The generic hello is deferred to tick(): an attached client
            # feed speaks the actual phase instead, so "client" is only
            # marked greeted there — by the feed's attach line or the
            # fallback hello once the feed has proven unreachable.

    def _start_feed(self):
        if self.feed is None or not self.feed.running:
            factory = (self._client_feed_factory if self.phase == "client"
                       else self._feed_factory)
            self.feed = factory()
            try:
                # The stats seam — feeds that don't use it ignore it.
                self.feed.insights = self._insight_book()
            except Exception:
                pass
            self.feed.start()

    def _insight_book(self):
        """The static fact book — built once, only when a match feed
        actually starts, and only then does any network ever happen."""
        if self._insights is None:
            try:
                from .datadragon import DataDragon
                self._insights = DataDragon(
                    os.path.dirname(os.path.abspath(self.cfg.path)))
            except Exception:
                self._insights = False     # unavailable; don't retry-storm
        return self._insights or None

    def _stop_feed(self):
        if self.feed is not None:
            try:
                self.feed.stop()
            except Exception:
                pass
            self.feed = None

    # ------------------------------------------------------------ tick
    def tick(self, now: float, app_id, blocked: bool = False) -> Moment | None:
        settings = self._settings()
        if not settings["enabled"]:
            if self.phase != "idle":
                self._leave()
            self.status_text = "Game mode is off."
            return None
        hit = game_for_app(app_id)
        if hit is None:
            if self.phase != "idle":
                self._leave()
            else:
                self.status_text = "Watching for a game."
        else:
            spec, role = hit
            if spec is not self.game or role != self.phase:
                self._enter(spec, role, now)
            if self.feed is not None and not settings["live_data"]:
                self._stop_feed()
            self._observe_session(now)
            self._collect_feed()
            self._status()
            if self.phase == "client" and "client" not in self._greeted:
                if self.feed is not None and self.feed.reachable:
                    # The attached feed names real phases; no generic line.
                    self._greeted.add("client")
                elif self.feed is None or self.feed.reachable is False:
                    self._greeted.add("client")
                    self._pending.append((now, Moment(
                        "client",
                        f"{spec.label} is up — lobby, queue, or champ select.",
                        priority=0, mood="curious")))
        if blocked or self.phase == "idle":
            return None
        return self._due(now)

    def _observe_session(self, now: float):
        """Elapsed check-ins for games without a live feed."""
        if self.phase != "match" or not self._since or self.feed is not None:
            return
        elapsed = now - self._since
        for mark, template in _GENERIC_MARKS:
            if elapsed >= mark and mark not in self._milestones:
                self._milestones.add(mark)
                self._pending.append((now, Moment(
                    "session", template.format(label=self.game.label),
                    priority=0, mood="curious", game_time=elapsed)))

    def _collect_feed(self):
        if self.feed is None:
            return
        for moment in self.feed.moments():
            self._pending.append((time.perf_counter(), moment))

    def _status(self):
        if self.phase == "client":
            label = getattr(self.feed, "phase_label", "") if self.feed else ""
            self.status_text = (f"{self.game.label} — {label}."
                                if label else
                                f"{self.game.label} — in the client.")
        elif self.phase == "match" and self.game is not None:
            if self.feed is not None:
                if self.feed.reachable:
                    clock = fmt_clock(self.feed.last_time)
                    self.status_text = f"{self.game.label} — live feed, {clock}."
                elif self.feed.reachable is False:
                    self.status_text = f"{self.game.label} — live feed unreachable."
                else:
                    self.status_text = f"{self.game.label} — listening for the live feed."
            else:
                self.status_text = f"Watching {self.game.label}."

    # --------------------------------------------------------- pacing
    def _due(self, now: float) -> Moment | None:
        pace = _pacing(self._settings()["chatty"])
        if self._lines >= pace["cap"]:
            return None
        # Drop stale news and repeats, then pick the most important beat.
        kept = []
        while self._pending:
            at, moment = self._pending.popleft()
            if now - at > STALE_S or moment.text.casefold() in self._said:
                continue
            kept.append((at, moment))
        best_i = -1
        for i, (_at, moment) in enumerate(kept):
            if best_i < 0 or moment.priority > kept[best_i][1].priority:
                best_i = i
        if best_i < 0:
            self._pending.extend(kept)
            return None
        gap = pace["major_gap"] if kept[best_i][1].priority >= 2 else pace["gap"]
        gap *= (1.0 + 0.5 * self._dismissals)
        if now - self._last_line < gap:
            self._pending.extend(kept)
            return None
        _at, moment = kept.pop(best_i)
        self._pending.extend(kept)
        self._last_line = now
        self._lines += 1
        self._said.append(moment.text.casefold())
        return moment

    def note_dismiss(self):
        self._dismissals += 1

    # --------------------------------------------------------- wording
    def brief(self) -> str:
        if self.game is not None and self.game.id == "league_of_legends":
            return LEAGUE_BRIEF
        return GENERIC_BRIEF

    def build_prompt(self, moment: Moment) -> str:
        clock = fmt_clock(moment.game_time) if moment.game_time else "live"
        parts = [f"Live feed fact ({clock}): {moment.text}"]
        if moment.detail:
            parts.append(f"Context: {moment.detail}")
        parts.append("One commentator line. Speak the fact; add flavor, not fiction.")
        return "\n".join(parts)[:900]

    def fallback_line(self, moment: Moment) -> str:
        """Deterministic line in the creature's voice — the fact plus a
        small flavor tail, no invented detail."""
        fact = moment.text
        kind = moment.kind
        idx = (int(moment.game_time) + len(fact)) % 3
        tails = {
            "game_start": ("Taking my seat on your desk edge.",
                           "I brought snacks.", "Broadcast booth: occupied."),
            "tune_in": ("I'll pick it up from here.",
                        "Pretend I was watching the whole time.",
                        "Joining mid-broadcast, as is tradition."),
            "kill": ("Nice one.", "The crowd of one goes wild.",
                     "Worth a hop, honestly."),
            "first_blood": ("That sets a tone.", "Early pressure, noted.",
                            "A bold opening statement."),
            "multikill": ("Somebody clip that.", "I felt that one from here.",
                          "Chaotic and beautiful."),
            "dragon": ("Objective secured.", "The pit delivers again.",
                       "Maps have memory; that one mattered."),
            "baron": ("Hand of Baron. Big lever energy.",
                      "That buff ends games — or starts throws.",
                      "Baron dances are contagious."),
            "herald": ("Shelly joins the cause.", "Eyeball collected.",
                       "Someone's pushing for plates."),
            "turret": ("The map opens up.", "Structures are temporary.",
                       "First one is always the loudest."),
            "inhibitor": ("Super minions inbound.", "That lane is now a river.",
                          "A crack in the base."),
            "ace": ("A clean sweep.", "Teamfight over, quickly.",
                    "The desk is impressed."),
            "game_end": ("GG.", "Shake it off, queue it up.",
                         "Worth the watch."),
            "scoreline": ("The scoreboard keeps its opinions.",
                          "Numbers, for what they're worth.",
                          "Reading the room via the scoreboard."),
            "client": ("Pre-game rituals.", "Draft wisely.",
                       "The calm before the queue."),
            "session": ("Still going.", "Settled in for the long haul.",
                        "A marathon, not a sprint."),
            "phase": ("Noted for the record.", "Phase shift.",
                      "The clock says so."),
            "objective": ("Objectives are how games end.",
                          "A neutral falls.", "The map remembers."),
            "window": ("The math favors the bold.",
                       "Windows like this don't reopen.",
                       "Count the bodies, take the map."),
            "objective_due": ("Set the table before guests arrive.",
                              "Vision first, fight second.",
                              "The pit doesn't wait."),
            "spike": ("Power has a price — and it's paid.",
                      "New item, new math.",
                      "The build just leveled up."),
            "scout": ("Homework done.", "The dossier says hello.",
                      "Intel before bullets."),
            "queue": ("Dodge or destiny.", "Finger hovering over accept.",
                      "Matchmaking delivers."),
            "draft": ("Ban the obvious, hover the spicy.",
                      "The chess before the match.",
                      "Draft won is half won."),
            "loading": ("Stretch your fingers.", "Hydrate; the pit awaits.",
                        "The calm before lane one."),
            "threat": ("Worth a bounty and then some.",
                       "Someone's been eating well.",
                       "Focus fire writes the ending."),
        }
        options = tails.get(kind, tails["phase"])
        return f"{fact} {options[idx]}"[:300]

    def shutdown(self):
        self._stop_feed()
