"""League of Legends live feed — Riot's loopback Live Client Data API.

While a match is running, the game serves read-only JSON at
https://127.0.0.1:2999/liveclientdata — the same feed spectator overlays
use. It is loopback only; the certificate is Riot's self-signed one, so
TLS verification is disabled for this hardcoded host:port and nothing
else. Polling runs on a daemon thread — the render loop never waits on
sockets.

Moments carry champion and team names only. Summoner names are used
internally to relate events to the scoreboard and are never placed in
text, prompts, or the journal.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import http.client
import json
import logging
import ssl
import threading

from .moment import Moment

log = logging.getLogger("diffy.games.league")

LIVE_HOST = "127.0.0.1"
LIVE_PORT = 2999
LIVE_PATH = "/liveclientdata/allgamedata"

_TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
_TLS.check_hostname = False
_TLS.verify_mode = ssl.CERT_NONE      # Riot's cert is self-signed; loopback only


def fetch_allgamedata(timeout: float = 1.6) -> dict | None:
    """One GET of the live feed. None when no match is serving data."""
    conn = http.client.HTTPSConnection(
        LIVE_HOST, LIVE_PORT, timeout=max(0.5, min(8.0, float(timeout))),
        context=_TLS)
    try:
        conn.request("GET", LIVE_PATH)
        resp = conn.getresponse()
        if resp.status != 200:
            resp.read()
            return None
        raw = resp.read(4_000_000)
        data = json.loads(raw.decode("utf-8", "replace"))
        return data if isinstance(data, dict) else None
    except (OSError, http.client.HTTPException, ValueError, UnicodeError):
        return None
    finally:
        conn.close()


@dataclass(frozen=True)
class PlayerRow:
    champion: str
    team: str
    kills: int
    deaths: int
    assists: int
    level: int
    cs: int
    position: str
    is_dead: bool = False
    respawn: float = 0.0       # seconds until back on the map; 0 when alive
    items: tuple = ()          # (displayName, price) pairs, slots order
    ward: int = 0              # wardScore — vision effort

    @property
    def net_score(self) -> int:
        return self.kills - self.deaths


@dataclass(frozen=True)
class LeagueSnapshot:
    game_time: float
    map_name: str
    players: dict          # summoner name -> PlayerRow (internal only)
    events: tuple          # raw event dicts, full match history
    active_name: str
    active_champ: str

    def scores(self) -> tuple[int, int]:
        order = sum(int(p.kills) for p in self.players.values() if p.team == "ORDER")
        chaos = sum(int(p.kills) for p in self.players.values() if p.team == "CHAOS")
        return order, chaos

    def player_champ(self, summoner) -> str:
        row = self.players.get(summoner or "")
        return row.champion if row else ""

    def player_team(self, summoner) -> str:
        row = self.players.get(summoner or "")
        return row.team if row else ""

    def active_row(self) -> PlayerRow | None:
        row = self.players.get(self.active_name or "")
        return row

    def friendly(self, team) -> str:
        """'your team' / 'the enemy team' when the player is known."""
        me = self.active_row()
        if me is not None and me.team:
            return "your team" if team == me.team else "the enemy team"
        return str(team or "a team").title()


def parse_snapshot(data: dict) -> LeagueSnapshot | None:
    """Raw allgamedata -> snapshot. None when it is not a match payload."""
    if not isinstance(data, dict):
        return None
    gamedata = data.get("gameData") or {}
    events = (data.get("events") or {}).get("Events")
    players = data.get("allPlayers")
    if not isinstance(players, list) or not isinstance(events, list):
        return None
    rows = {}
    for p in players:
        if not isinstance(p, dict):
            continue
        name = str(p.get("summonerName") or "")
        if not name:
            continue
        scores = p.get("scores") or {}
        champ = str(p.get("championName") or "")
        items = tuple(
            (str(i.get("displayName") or ""), _as_int(i.get("price")))
            for i in (p.get("items") or ()) if isinstance(i, dict))
        rows[name] = PlayerRow(
            champion=champ if champ != "None" else "",
            team=str(p.get("team") or ""),
            kills=_as_int(scores.get("kills")), deaths=_as_int(scores.get("deaths")),
            assists=_as_int(scores.get("assists")),
            level=_as_int(p.get("level")), cs=_as_int(scores.get("creepScore")),
            position=str(p.get("position") or ""),
            is_dead=bool(p.get("isDead")),
            respawn=float(p.get("respawnTimer") or 0.0),
            items=items,
            ward=_as_int(scores.get("wardScore")),
        )
    active = data.get("activePlayer") or {}
    active_name = str(active.get("summonerName") or "")
    active_champ = rows.get(
        active_name,
        PlayerRow("", "", 0, 0, 0, 0, 0, "", items=())).champion
    return LeagueSnapshot(
        game_time=float(gamedata.get("gameTime") or 0.0),
        map_name=str(gamedata.get("mapName") or gamedata.get("mapNumber") or ""),
        players=rows,
        events=tuple(e for e in events if isinstance(e, dict)),
        active_name=active_name,
        active_champ=active_champ,
    )


def _as_int(value) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def fmt_clock(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def _event_key(ev: dict) -> tuple:
    return (
        str(ev.get("EventName") or "").lower(),
        _as_int(ev.get("EventID")),
        round(float(ev.get("EventTime") or 0.0), 1),
        str(ev.get("KillerName") or ""),
        str(ev.get("VictimName") or ""),
        str(ev.get("TurretKilled") or ev.get("InhibKilled") or ""),
    )


_DRAGON_NAMES = {
    "fire": "Infernal", "infernal": "Infernal",
    "earth": "Mountain", "mountain": "Mountain",
    "water": "Ocean", "ocean": "Ocean",
    "air": "Cloud", "cloud": "Cloud",
    "hextech": "Hextech", "chemtech": "Chemtech", "elder": "Elder",
}
_MULTI_NAMES = {2: "double kill", 3: "triple kill",
                4: "quadra kill", 5: "PENTAKILL"}
_EPIC_ALIASES = {
    "voidgrubkill": "the Voidgrubs", "grubskill": "the Voidgrubs",
    "hordekill": "the Voidgrubs", "atakhankill": "Atakhan",
}
_TURRET_LANE = {"C": "mid-lane", "L": "a side lane", "R": "a side lane",
                "T": "top-lane", "B": "bot-lane"}


def diff_snapshots(prev: LeagueSnapshot | None, cur: LeagueSnapshot,
                   since: float = 0.0) -> list[Moment]:
    """New events since the last snapshot, as speakable moments.

    `since` drops events older than a match-clock bound — a feed that
    attaches mid-match must not narrate the whole replay buffer."""
    if cur is None:
        return []
    prior = set()
    if prev is not None:
        prior = {_event_key(e) for e in prev.events}
    drakes = {}
    for e in cur.events:
        if str(e.get("EventName") or "").lower() == "dragonkill":
            team = cur.player_team(e.get("KillerName"))
            drakes[team] = drakes.get(team, 0) + 1
    out = []
    for ev in cur.events:
        if float(ev.get("EventTime") or 0.0) < since:
            continue
        key = _event_key(ev)
        if key in prior:
            continue
        prior.add(key)
        moment = _event_moment(cur, ev, drakes)
        if moment is not None:
            out.append(moment)
    # A first-blood line covers the kill it narrates — don't speak both.
    fresh_blood = [m for m in out if m.kind == "first_blood"]
    if fresh_blood:
        blood_t = fresh_blood[0].game_time
        out = [m for m in out
               if not (m.kind == "kill" and abs(m.game_time - blood_t) < 1.0)]
    return out


def _event_moment(cur: LeagueSnapshot, ev: dict, drakes: dict) -> Moment | None:
    name = str(ev.get("EventName") or "").lower()
    t = float(ev.get("EventTime") or cur.game_time)
    clock = fmt_clock(t)
    detail = _scoreline(cur)
    killer = cur.player_champ(ev.get("KillerName"))
    victim = cur.player_champ(ev.get("VictimName"))
    me = cur.active_champ
    active = cur.active_name

    if name == "gamestart":
        comps = _team_comp_line(cur)
        return Moment("game_start",
                      "A match has started on Summoner's Rift." + (f" {comps}" if comps else ""),
                      priority=1, mood="excited", game_time=t, detail=detail)
    if name == "minionsspawning":
        return Moment("phase", "Minions have spawned — the laning phase is on.",
                      priority=0, mood="curious", game_time=t, detail=detail)
    if name == "firstblood":
        scorer = ev.get("Recipient") or ev.get("KillerName")
        scorer_champ = cur.player_champ(scorer)
        text = (f"First blood — {scorer_champ or 'someone'} struck first"
                + (f" on {victim}." if victim else "."))
        return Moment("first_blood", text, priority=2, mood="excited",
                      game_time=t, detail=detail)
    if name == "championkill":
        if ev.get("VictimName") == active and me:
            text = f"{killer or 'They'} caught your {me}."
            mood = "thoughtful"
        elif ev.get("KillerName") == active and me:
            text = f"Your {me} brought down {victim or 'them'}!"
            mood = "excited"
        elif killer and victim:
            text = f"{killer} downed {victim}."
            mood = "curious"
        elif victim:
            text = f"{victim} fell — the feed credits no champion."
            mood = "curious"
        else:
            return None
        vrow = cur.players.get(ev.get("VictimName"))
        if vrow is not None and vrow.respawn >= 10:
            detail += (f" {victim or vrow.champion} respawns in "
                       f"{int(vrow.respawn)}s — numbers window.")
        return Moment("kill", text, priority=1, mood=mood, game_time=t,
                      detail=detail)
    if name == "multikill":
        streak = _as_int(ev.get("KillStreak"))
        label = _MULTI_NAMES.get(streak)
        if label is None:
            return None
        who = "Your " + me if ev.get("KillerName") == active and me else (killer or "Someone")
        return Moment("multikill", f"{who} landed a {label}!",
                      priority=2 if streak >= 4 else 1, mood="excited",
                      game_time=t, detail=detail)
    if name == "dragonkill":
        team = cur.player_team(ev.get("KillerName"))
        dragon = _DRAGON_NAMES.get(str(ev.get("DragonType") or "").lower(),
                                   str(ev.get("DragonType") or "a").title() or "a")
        count = drakes.get(team, 0)
        soul = " Soul point!" if dragon != "Elder" and count >= 4 else ""
        steal = " — stolen!" if ev.get("Stolen") else ""
        text = f"{cur.friendly(team)} secured the {dragon} Drake{steal}{soul}".strip()
        return Moment("dragon", text + ".", priority=2 if steal or soul or dragon == "Elder" else 1,
                      mood="excited", game_time=t, detail=detail)
    if name == "baronkill":
        team = cur.player_team(ev.get("KillerName"))
        steal = " — stolen!" if ev.get("Stolen") else ""
        return Moment("baron",
                      f"{cur.friendly(team)} claimed Baron Nashor{steal}.",
                      priority=2, mood="excited", game_time=t, detail=detail)
    if name == "heraldkill":
        team = cur.player_team(ev.get("KillerName"))
        return Moment("herald", f"{cur.friendly(team)} took the Rift Herald.",
                      priority=1, mood="curious", game_time=t, detail=detail)
    if name in _EPIC_ALIASES:
        team = cur.player_team(ev.get("KillerName"))
        return Moment("objective",
                      f"{cur.friendly(team)} killed {_EPIC_ALIASES[name]}.",
                      priority=1, mood="curious", game_time=t, detail=detail)
    if name == "turretkilled":
        turret = str(ev.get("TurretKilled") or "")
        team, lane = _turret_owner(turret)
        who = cur.friendly(team)
        if cur.active_row() is not None and team == cur.active_row().team:
            text = f"{who} lost {lane} turret."
        else:
            text = f"{who} had {lane} turret dropped."
        return Moment("turret", text, priority=0, mood="curious",
                      game_time=t, detail=detail)
    if name == "inhibkilled":
        team, lane = _turret_owner(str(ev.get("InhibKilled") or ""))
        who = cur.friendly(team)
        return Moment("inhibitor", f"{who} inhibitor is down{lane}.",
                      priority=2, mood="excited", game_time=t, detail=detail)
    if name == "firstbrick":
        team = cur.player_team(ev.get("KillerName"))
        return Moment("turret",
                      f"First turret gold for {cur.friendly(team)}.",
                      priority=0, mood="curious", game_time=t, detail=detail)
    if name == "ace":
        team = str(ev.get("AcingTeam") or "")
        return Moment("ace", f"ACE — {cur.friendly(team)} wiped the map!",
                      priority=2, mood="excited", game_time=t, detail=detail)
    if name == "gameend":
        result = str(ev.get("Result") or "").strip().title()
        text = {"Win": "Victory! The enemy Nexus fell.",
                "Lose": "Defeat — your Nexus fell."}.get(
            result, f"The match ended{f' ({result})' if result else ''}.")
        return Moment("game_end", text, priority=2,
                      mood="happy" if result == "Win" else "thoughtful",
                      game_time=t, detail=detail)
    return None


def _lane_opponent(cur: LeagueSnapshot) -> PlayerRow | None:
    """The enemy sharing the player's listed position, when the feed
    carries lane assignments (ranked games mostly do)."""
    me = cur.active_row()
    if me is None or not me.team:
        return None
    want = str(me.position or "").upper()
    if want in ("", "NONE", "FILL"):
        return None
    return next((p for p in cur.players.values()
                 if p.team != me.team and
                 str(p.position or "").upper() == want), None)


def _insight_tip(ins, champ) -> str:
    try:
        return ins.tip(champ, enemy=True) if ins is not None else ""
    except Exception:
        return ""


def _insight_blurb(ins, item) -> str:
    try:
        return ins.item_blurb(item) if ins is not None else ""
    except Exception:
        return ""


def _turret_owner(raw: str) -> tuple[str, str]:
    """'Turret_T2_R_03_A' / 'Barracks_T2_R1' -> (team, lane phrase)."""
    team = "ORDER" if "_T1" in raw else ("CHAOS" if "_T2" in raw else "")
    lane = ""
    parts = raw.split("_")
    if len(parts) >= 3 and parts[2]:
        lane = " on " + _TURRET_LANE.get(parts[2][0].upper(), "a lane")
    return team, lane


def _scoreline(cur: LeagueSnapshot) -> str:
    order, chaos = cur.scores()
    return f"Scoreboard at {fmt_clock(cur.game_time)}: ORDER {order} — CHAOS {chaos}."


def _team_comp_line(cur: LeagueSnapshot) -> str:
    sides = {"ORDER": [], "CHAOS": []}
    for row in cur.players.values():
        if row.team in sides and row.champion:
            sides[row.team].append(row.champion)
    if not sides["ORDER"] or not sides["CHAOS"]:
        return ""
    return ("Your team: " + ", ".join(sorted(sides["ORDER"])) +
            ". Enemy team: " + ", ".join(sorted(sides["CHAOS"])) + ".")


_PHASE_MARKS = (
    (840.0, "phase",
     "Turret plates have fallen — the mid game is starting."),
    (1200.0, "phase",
     "Baron Nashor is on the board. Vision fights get real now."),
    (1800.0, "phase",
     "Past thirty minutes — one team fight can end this."),
)


def phase_moments(cur: LeagueSnapshot, said: set) -> list[Moment]:
    """Time-crossed beats. `said` holds keys already announced."""
    out = []
    for mark, kind, text in _PHASE_MARKS:
        if cur.game_time >= mark and mark not in said:
            said.add(mark)
            out.append(Moment(kind, text, priority=0, mood="curious",
                              game_time=cur.game_time, detail=_scoreline(cur)))
    return out


def stat_moment(cur: LeagueSnapshot) -> Moment | None:
    """A scoreboard note about the player's own champion, when notable."""
    row = cur.active_row()
    if row is None or not row.champion or cur.game_time < 300:
        return None
    if row.deaths >= 5 and row.kills <= 1:
        text = f"Your {row.champion} is {row.kills}/{row.deaths}/{row.assists}. Rough lane — play for the comeback."
        mood = "thoughtful"
    elif row.kills >= 6 and row.deaths <= 1:
        text = f"Your {row.champion} is {row.kills}/{row.deaths}/{row.assists} — properly fed."
        mood = "excited"
    elif row.cs >= 220:
        text = f"{row.cs} CS on your {row.champion}. The farm is immaculate."
        mood = "curious"
    else:
        return None
    return Moment("scoreline", text, priority=0, mood=mood,
                  game_time=cur.game_time, detail=_scoreline(cur))


# ---------------------------------------------------------------------------
# Analyst layer — derived intel for an experienced player.
#
# The loopback feed carries no positions and no fog-of-war data, so true
# "they're MIA" detection is impossible here. What it does carry is exact:
# who is dead and for how long, what they built, what level they hit, and
# when each epic monster was killed. That is the honest — and arguably
# more useful — version of map awareness.
# ---------------------------------------------------------------------------

_SPIKE_PRICE = 2600          # finished legendaries sit at/above this
_SPIKE_LEVELS = (16, 11)     # third and second ultimate ranks
_EPIC_RESPAWN = {"dragon": 300.0, "elder": 360.0, "baron": 360.0}
_EPIC_LABEL = {"dragon": "Dragon", "elder": "the Elder", "baron": "Baron"}
_BARON_BASE = 1200.0         # first Baron spawn, 20:00


def _alive_counts(cur: LeagueSnapshot) -> tuple[int, int]:
    order = sum(1 for p in cur.players.values()
                if p.team == "ORDER" and not p.is_dead)
    chaos = sum(1 for p in cur.players.values()
                if p.team == "CHAOS" and not p.is_dead)
    return order, chaos


def window_moment(cur: LeagueSnapshot,
                  last_sign: int) -> tuple[Moment | None, int]:
    """Numbers-advantage windows: fires once when a side opens a ≥2-body
    edge. Returns (moment, new_sign) — sign is the team currently ahead
    (+1 ORDER, -1 CHAOS, 0 even), used to re-arm the edge."""
    order, chaos = _alive_counts(cur)
    diff = order - chaos
    sign = 0 if abs(diff) < 2 else (1 if diff > 0 else -1)
    if sign == 0 or sign == last_sign:
        return None, sign
    losing = "CHAOS" if sign > 0 else "ORDER"
    longest = max((p.respawn for p in cur.players.values()
                   if p.team == losing and p.is_dead), default=0.0)
    secs = int(round(longest / 5.0) * 5) or 20
    me = cur.active_row()
    mine = (me.team == "ORDER" and sign > 0) or \
           (me.team == "CHAOS" and sign < 0) if me else None
    if mine is True:
        text = (f"{order}v{chaos} on the map — ~{secs}s before they're "
                f"whole. Spend the window.")
        mood = "excited"
    elif mine is False:
        text = (f"{order}v{chaos} against you — a body down for ~{secs}s. "
                f"Give the ground.")
        mood = "thoughtful"
    else:
        text = f"{order}v{chaos} on the map — ~{secs}s of lopsided math."
        mood = "curious"
    return Moment("window", text, priority=1, mood=mood,
                  game_time=cur.game_time, detail=_scoreline(cur)), sign


def _epic_due(cur: LeagueSnapshot) -> dict:
    """Next respawn time per epic objective, from the kill log."""
    due = {}
    for e in cur.events:
        name = str(e.get("EventName") or "").lower()
        t = float(e.get("EventTime") or 0.0)
        if name == "dragonkill":
            kind = ("elder" if "elder" in
                    str(e.get("DragonType") or "").lower() else "dragon")
            due[kind] = max(due.get(kind, 0.0), t + _EPIC_RESPAWN[kind])
        elif name == "baronkill":
            due["baron"] = max(due.get("baron", 0.0),
                               t + _EPIC_RESPAWN["baron"])
    if cur.game_time >= _BARON_BASE - 90:
        due["baron"] = max(due.get("baron", 0.0), _BARON_BASE)
    return due


def objective_due_moments(cur: LeagueSnapshot, warned: set) -> list[Moment]:
    """"Objective in ~a minute" calls — upgraded to a priority push when
    the enemy jungler (the Smite) is dead past the window."""
    out = []
    me = cur.active_row()
    foe_jg = None
    if me is not None:
        foe_jg = next((p for p in cur.players.values()
                       if p.team != me.team
                       and p.position.upper() == "JUNGLE"), None)
    for kind, t in _epic_due(cur).items():
        key = f"{kind}:{int(t)}"
        if not (t - 60.0 <= cur.game_time <= t + 15.0) or key in warned:
            continue
        warned.add(key)
        label = _EPIC_LABEL[kind]
        if foe_jg is not None and foe_jg.is_dead and foe_jg.respawn >= 15:
            text = (f"{label} is up inside a minute and their "
                    f"{foe_jg.champion} is down for "
                    f"{int(foe_jg.respawn)}s — that objective is yours.")
            pri = 2
        else:
            text = (f"{label} spawns in about a minute — reset, ward, "
                    f"posture first.")
            pri = 1
        out.append(Moment("objective_due", text, priority=pri,
                          mood="curious", game_time=cur.game_time,
                          detail=_scoreline(cur)))
    return out


def item_spikes(prev: LeagueSnapshot | None,
                cur: LeagueSnapshot, ins=None) -> list[Moment]:
    """Completed-item power spikes (price ≥ legendary floor). `ins` is
    the optional Data Dragon book — a real item blurb rides the detail."""
    if prev is None:
        return []
    me = cur.active_row()
    out = []
    for name, row in cur.players.items():
        old = prev.players.get(name)
        have = {i[0] for i in old.items} if old is not None else set()
        new = [i[0] for i in row.items
               if i[0] and i[1] >= _SPIKE_PRICE and i[0] not in have]
        if not new:
            continue
        enemy = me is not None and row.team != me.team
        for item in new[:3]:
            if enemy:
                text = (f"Their {row.champion} completed {item} — "
                        f"respect the spike.")
                pri = 1
            else:
                text = f"Your {row.champion} finished {item}."
                pri = 0
            blurb = _insight_blurb(ins, item)
            detail = _scoreline(cur) + \
                (f" {item}: {blurb}" if blurb else "")
            out.append(Moment("spike", text, priority=pri, mood="curious",
                              game_time=cur.game_time, detail=detail))
    return out


def level_spikes(prev: LeagueSnapshot | None,
                 cur: LeagueSnapshot) -> list[Moment]:
    """Ultimate-rank power spikes: enemies at 11/16, the player at 16."""
    if prev is None:
        return []
    me = cur.active_row()
    out = []
    for name, row in cur.players.items():
        old = prev.players.get(name)
        if old is None or old.level >= row.level:
            continue
        hit = next((lvl for lvl in _SPIKE_LEVELS
                    if old.level < lvl <= row.level), None)
        if hit is None:
            continue
        enemy = me is not None and row.team != me.team
        if enemy and hit == 16:
            text = (f"Their {row.champion} hit 16 — third ult rank is "
                    f"live. Watch the engage.")
            pri = 1
        elif enemy:
            text = f"Their {row.champion} hit 11 — ult rank two."
            pri = 0
        elif name == cur.active_name and hit == 16:
            text = f"Level 16 on your {row.champion} — fully online."
            pri = 0
        else:
            continue
        out.append(Moment("spike", text, priority=pri, mood="curious",
                          game_time=cur.game_time, detail=_scoreline(cur)))
    return out


def threat_moments(cur: LeagueSnapshot, warned: dict,
                   ins=None) -> list[Moment]:
    """Fed-enemy callouts — a streaky kill score is a bounty on the
    board. `ins` is the optional Data Dragon book — the fed champion's
    counter-tip rides the model context."""
    me = cur.active_row()
    out = []
    for name, row in cur.players.items():
        if me is not None and row.team == me.team:
            continue
        if row.kills >= 5 and row.deaths <= 2:
            bucket = row.kills // 3      # re-alert as the streak grows
            if warned.get(name) == bucket:
                continue
            warned[name] = bucket
            tip = _insight_tip(ins, row.champion)
            detail = _scoreline(cur) + (f" Scout: {tip}" if tip else "")
            out.append(Moment(
                "threat",
                f"Their {row.champion} is "
                f"{row.kills}/{row.deaths}/{row.assists} — a bounty "
                f"rides on that shutdown.",
                priority=1, mood="curious", game_time=cur.game_time,
                detail=detail))
    return out


class LeagueLiveFeed:
    """Background poller: snapshots in, moments out.

    The thread only exists while a match process is in front; the
    commentator drains `moments()` on the main loop. `poll_once` is
    separate so tests can drive it with an injected fetcher.
    """

    def __init__(self, interval: float = 3.5, fetch=None, insights=None):
        self.interval = max(1.5, float(interval))
        self._fetch = fetch or fetch_allgamedata
        self.insights = insights   # DataDragon book; app-injected, optional
        self._out = deque(maxlen=48)
        self._prev = None
        self._said_phases = set()
        self._adv = 0                # alive-advantage sign last spoken
        self._obj_warned = set()     # "objective:due_time" keys announced
        self._threats = {}           # summoner -> kill-bucket already called
        self._stop = threading.Event()
        self._thread = None
        self._fails = 0
        self.reachable = None        # None unknown | True serving | False down
        self.last_time = 0.0         # last seen match clock
        self._next_stat = 0.0
        self._loading_said = False   # one loading-screen call per attach
        self._lock = threading.Lock()

    # ---------------------------------------------------------- polling
    def poll_once(self) -> list[Moment]:
        data = None
        try:
            data = self._fetch()
        except Exception:
            data = None
        snap = parse_snapshot(data) if data else None
        if snap is None:
            self._fails += 1
            if self._fails >= 3:
                self.reachable = False
            # Match process in front + feed not serving = the loading
            # screen (or champ-select hand-off). One line, then quiet.
            if self._prev is None and self._fails >= 2 and \
                    not self._loading_said:
                self._loading_said = True
                out = [Moment(
                    "loading",
                    "Locked in — the loading screen is up.",
                    priority=1, mood="curious")]
                with self._lock:
                    self._out.extend(out)
                return out
            return []
        self._fails = 0
        self.reachable = True
        self.last_time = snap.game_time
        out = []
        if self._prev is None and snap.game_time > 90:
            # Attached mid-match: say hello, report the scoreboard, then
            # only narrate what happens from here on.
            out.append(Moment(
                "tune_in",
                f"Tuned into a match already {fmt_clock(snap.game_time)} in.",
                priority=1, mood="curious", game_time=snap.game_time,
                detail=_scoreline(snap)))
            out.extend(diff_snapshots(None, snap, since=snap.game_time - 45))
        else:
            out.extend(diff_snapshots(self._prev, snap))
        if self._prev is None:
            scout = self._scout(snap)
            if scout is not None:
                out.append(scout)
        # Analyst layer — the useful intel the scoreboard hides.
        wm, self._adv = window_moment(snap, self._adv)
        if wm is not None:
            out.append(wm)
        out.extend(objective_due_moments(snap, self._obj_warned))
        out.extend(item_spikes(self._prev, snap, ins=self.insights))
        out.extend(level_spikes(self._prev, snap))
        out.extend(threat_moments(snap, self._threats, ins=self.insights))
        self._prev = snap
        out.extend(phase_moments(snap, self._said_phases))
        stat_at = self._next_stat
        if snap.game_time >= stat_at:
            self._next_stat = snap.game_time + 150.0
            extra = stat_moment(snap)
            if extra is not None:
                out.append(extra)
        with self._lock:
            self._out.extend(out)
        return out

    def _scout(self, snap: LeagueSnapshot) -> Moment | None:
        """Attach-time knowledge: who the player pilots, plus the
        client-authored counter-tip for the lane opponent when the feed
        carried positions. One moment per attach, after the hello."""
        ins = self.insights
        if ins is None:
            return None
        try:
            if not ins.ensure():
                return None
        except Exception:
            return None
        me = snap.active_row()
        if me is None or not me.champion:
            return None
        mine = ins.fact(me.champion)
        if mine is None:
            return None
        text = f"Scout: your {mine.tagline()}"
        foe = _lane_opponent(snap)
        if foe is not None:
            tip = _insight_tip(ins, foe.champion)
            if tip:
                text += f" Watch {foe.champion}: {tip}"
        return Moment("scout", text[:300], priority=1, mood="curious",
                      game_time=snap.game_time, detail=_scoreline(snap))

    def _run(self):
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception:
                log.exception("league feed poll failed")
            self._stop.wait(self.interval)

    # ------------------------------------------------------- lifecycle
    def start(self):
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="DiffyGameFeed", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def moments(self) -> list[Moment]:
        with self._lock:
            out = list(self._out)
            self._out.clear()
        return out

    def reset(self):
        with self._lock:
            self._out.clear()
        self._prev = None
        self._said_phases.clear()
        self._adv = 0
        self._obj_warned.clear()
        self._threats.clear()
        self._next_stat = 0.0
        self._fails = 0
        self._loading_said = False
        self.reachable = None
