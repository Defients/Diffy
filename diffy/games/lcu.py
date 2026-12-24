"""League client intel — the LCU loopback feed.

While the League client owns the foreground — lobby, queue, ready
check, champ select, the hand-off into loading — it serves a local API
on 127.0.0.1 with a per-session password. The credentials live in the
install's `lockfile` (or the running process's own arguments), TLS is
Riot's self-signed cert, and everything is read-only. This is the same
channel every overlay and draft tool uses; the render loop never waits
on it, and a client that won't answer simply means generic greetings.

What it buys over the single static hello: real draft facts. Which
champions were banned, who locked what, and which position the local
player drew — champion ids resolved through the Data Dragon book when
it's warm, "champion #id" when it isn't.
"""
from __future__ import annotations

import base64
from collections import deque
from dataclasses import dataclass
import http.client
import json
import logging
import os
import re
import subprocess
import threading

from .league import _TLS          # the same loopback TLS carve-out
from .moment import Moment

log = logging.getLogger("diffy.games.lcu")


def _lockfile_candidates() -> list[str]:
    """Possible locations of the client's `lockfile`."""
    out = []
    try:
        import winreg
        for hive, subkey in (
            (winreg.HKEY_LOCAL_MACHINE,
             r"SOFTWARE\WOW6432Node\Riot Games, Inc\League of Legends"),
            (winreg.HKEY_CURRENT_USER,
             r"SOFTWARE\Riot Games, Inc\League of Legends"),
        ):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    loc, _type = winreg.QueryValueEx(key, "Location")
                if loc:
                    out.append(os.path.join(loc, "lockfile"))
            except OSError:
                pass
    except ImportError:
        pass
    local = os.environ.get("LOCALAPPDATA")
    if local:
        out.append(os.path.join(
            local, "Riot Games", "League of Legends", "lockfile"))
    for drive in ("C", "D", "E", "F"):
        out.append(os.path.join(
            f"{drive}:\\", "Riot Games", "League of Legends", "lockfile"))
    return out


def _read_lockfile(path) -> tuple[int, str] | None:
    """`LeagueClient:pid:port:password:protocol` -> (port, password)."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            parts = fh.read().strip().split(":")
    except OSError:
        return None
    if len(parts) >= 5 and parts[2].isdigit() and parts[3]:
        return int(parts[2]), parts[3]
    return None


def _process_args() -> tuple[int, str] | None:
    """Read --app-port/--remoting-auth-token off the running client.

    Works from any install layout and any drive — the cost is one
    PowerShell process query, paid only while discovery is needed."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "(Get-CimInstance Win32_Process -Filter "
             "\"Name='LeagueClientUx.exe'\" | Select-Object -First 1 "
             "-ExpandProperty CommandLine)"],
            capture_output=True, text=True, timeout=4)
        cmd = out.stdout or ""
    except Exception:
        return None
    port = re.search(r"--app-port=(\d+)", cmd)
    token = re.search(r"--remoting-auth-token=([\w\-]+)", cmd)
    if port and token:
        return int(port.group(1)), token.group(1)
    return None


class LcuClient:
    """Loopback session with the League client: port + token, then GETs."""

    def __init__(self, port=None, token=None):
        self.port = port
        self.token = token

    def connect(self) -> bool:
        if self.port and self.token:
            return True
        for path in _lockfile_candidates():
            pair = _read_lockfile(path)
            if pair:
                self.port, self.token = pair
                return True
        pair = _process_args()
        if pair:
            self.port, self.token = pair
            return True
        return False

    def get(self, path):
        conn = http.client.HTTPSConnection(
            "127.0.0.1", self.port, timeout=2.0, context=_TLS)
        try:
            conn.request("GET", path, headers={
                "Authorization": "Basic " + base64.b64encode(
                    f"riot:{self.token}".encode()).decode(),
                "Accept": "application/json"})
            resp = conn.getresponse()
            if resp.status != 200:
                resp.read()
                return None
            return json.loads(resp.read(2_000_000).decode(
                "utf-8", "replace"))
        except (OSError, http.client.HTTPException, ValueError,
                UnicodeError):
            return None
        finally:
            conn.close()

    def phase(self) -> str | None:
        """gameflow phase string ('Lobby', 'ChampSelect', ...), or None."""
        data = self.get("/lol-gameflow/v1/gameflow-phase")
        return str(data) if isinstance(data, str) else None

    def draft(self):
        return parse_draft(self.get("/lol-champ-select/v1/session"))


@dataclass(frozen=True)
class DraftState:
    mine: int | None               # localPlayerCellId
    my_cells: frozenset
    their_cells: frozenset
    positions: dict                # cellId -> assignedPosition
    bans_mine: tuple               # my team's banned championIds
    bans_theirs: tuple             # enemy team's banned championIds
    picks: dict                    # cellId -> locked championId
    hovers: dict                   # cellId -> hovered championId


def parse_draft(session) -> DraftState | None:
    if not isinstance(session, dict):
        return None

    def _cells(team):
        cells = {}
        for cell in session.get(team) or []:
            if not isinstance(cell, dict):
                continue
            try:
                cid = int(cell.get("cellId"))
            except (TypeError, ValueError):
                continue
            cells[cid] = cell
        return cells

    mine_cells, foe_cells = _cells("myTeam"), _cells("theirTeam")
    positions = {}
    for cid, cell in {**mine_cells, **foe_cells}.items():
        pos = str(cell.get("assignedPosition") or "")
        if pos:
            positions[cid] = pos
    try:
        mine = int(session.get("localPlayerCellId"))
    except (TypeError, ValueError):
        mine = None
    bans = session.get("bans") or {}

    def _ban_list(key):
        out = []
        for cid in bans.get(key) or ():
            try:
                cid = int(cid)
            except (TypeError, ValueError):
                continue
            if cid:
                out.append(cid)
        return tuple(out)

    picks, hovers = {}, {}
    for rnd in session.get("actions") or []:
        if not isinstance(rnd, list):
            continue
        for act in rnd:
            if not isinstance(act, dict) or act.get("type") != "pick":
                continue
            try:
                cell = int(act.get("actorCellId"))
                cid = int(act.get("championId") or 0)
            except (TypeError, ValueError):
                continue
            if not cid:
                continue
            if act.get("completed"):
                picks[cell] = cid
            else:
                hovers[cell] = cid
    return DraftState(
        mine=mine, my_cells=frozenset(mine_cells),
        their_cells=frozenset(foe_cells), positions=positions,
        bans_mine=_ban_list("myTeamBans"),
        bans_theirs=_ban_list("theirTeamBans"),
        picks=picks, hovers=hovers)


_PHASE_LABELS = {
    "Lobby": "in the lobby", "Matchmaking": "in queue",
    "ReadyCheck": "match found", "ChampSelect": "in champ select",
    "InProgress": "in a match", "EndOfGame": "post-game",
    "WaitingForStats": "post-game", "Reconnect": "reconnecting",
    "None": "idle",
}

# phase -> (moment kind, line, priority) for client-side transitions.
_PHASE_MOMENTS = {
    "ReadyCheck": ("queue", "The queue popped — accept when ready.", 1),
    "ChampSelect": ("draft", "Champ select is live — draft wisely.", 1),
    # Same text as the match feed's loading call — whichever side speaks
    # first wins; the commentator's recent-line dedup drops the other.
    "InProgress": ("loading", "Locked in — the loading screen is up.", 1),
    "EndOfGame": ("client", "Match wrapped — the post-game lobby is up.", 0),
    "WaitingForStats": ("client", "Match wrapped — the post-game lobby is up.", 0),
    "Reconnect": ("loading", "The match wants you back — reconnecting.", 1),
}

_POS_LABEL = {"top": "top", "jungle": "in the jungle", "middle": "mid",
              "bottom": "bot", "utility": "support"}


class LeagueClientFeed:
    """Background poller for the LCU: phases and draft facts in, moments
    out. Same shape as LeagueLiveFeed — the commentator drains it while
    the client owns the foreground."""

    def __init__(self, interval: float = 2.0, client_factory=None):
        self.interval = max(1.0, float(interval))
        self._factory = client_factory or LcuClient
        self._client = None
        self._out = deque(maxlen=32)
        self._phase = None
        self._announced = False
        self._seen_bans = set()
        self._seen_picks = {}      # cellId -> locked championId
        self._stop = threading.Event()
        self._thread = None
        self._fails = 0
        self.reachable = None      # None unknown | True | False
        self.phase_label = ""      # status-line phrase for the client
        self.insights = None       # DataDragon book; app-injected, optional
        self._lock = threading.Lock()

    # ---------------------------------------------------------- polling
    def poll_once(self) -> list[Moment]:
        client = self._client
        if client is None:
            try:
                client = self._factory()
            except Exception:
                client = None
            if client is None or not client.connect():
                self._client = None
                self._fails += 1
                if self._fails >= 3:
                    self.reachable = False
                return []
            self._client = client
        try:
            phase = client.phase()
        except Exception:
            phase = None
        draft = None
        if phase == "ChampSelect":
            try:
                draft = client.draft()
            except Exception:
                draft = None
        if phase is None:
            self._fails += 1
            if self._fails >= 3:
                self.reachable = False
            self._client = None
            return []
        self._fails = 0
        self.reachable = True
        out = []
        if not self._announced:
            self._announced = True
            label = _PHASE_LABELS.get(phase)
            out.append(Moment(
                "client",
                "In the client" + (f" — {label}." if label and
                                   label != "idle" else "."),
                priority=0, mood="curious"))
        if self._phase is not None and phase != self._phase:
            spec = _PHASE_MOMENTS.get(phase)
            # InProgress is loading only when the draft just handed off;
            # alt-tabbing to the client mid-match is not a loading screen.
            if phase == "InProgress" and \
                    self._phase not in ("ChampSelect", "ReadyCheck"):
                spec = None
            if spec is not None:
                out.append(Moment(spec[0], spec[1], priority=spec[2],
                                  mood="excited" if spec[2] else "curious"))
        self._phase = phase
        self.phase_label = _PHASE_LABELS.get(phase, "")
        if draft is not None:
            out.extend(self._draft_moments(draft))
        with self._lock:
            self._out.extend(out)
        return out

    def _draft_moments(self, draft: DraftState) -> list[Moment]:
        out = []
        for cid in draft.bans_mine:
            key = ("my", int(cid))
            if key not in self._seen_bans:
                self._seen_bans.add(key)
                out.append(Moment("draft",
                                  f"Your team banned {self._champ(cid)}.",
                                  priority=0, mood="curious"))
        for cid in draft.bans_theirs:
            key = ("foe", int(cid))
            if key not in self._seen_bans:
                self._seen_bans.add(key)
                out.append(Moment("draft",
                                  f"They banned {self._champ(cid)}.",
                                  priority=0, mood="curious"))
        for cell in sorted(draft.picks):
            cid = draft.picks[cell]
            if not cid or self._seen_picks.get(cell) == cid:
                continue
            self._seen_picks[cell] = cid
            name = self._champ(cid)
            tail = _POS_LABEL.get(draft.positions.get(cell, ""))
            if cell == draft.mine:
                text = (f"You locked in {name}" +
                        (f" — {tail}." if tail else "."))
                pri, mood = 2, "excited"
            elif cell in draft.my_cells:
                text = (f"Your team locked {name}" +
                        (f" — {tail}." if tail else "."))
                pri, mood = 0, "curious"
            else:
                text = f"They locked in {name}."
                pri, mood = 1, "curious"
            out.append(Moment("draft", text, priority=pri, mood=mood))
        return out

    def _champ(self, cid) -> str:
        ins = self.insights
        if ins is not None:
            try:
                if ins.ensure():
                    fact = ins.fact_key(int(cid))
                    if fact is not None:
                        return fact.name
            except Exception:
                pass
        return f"champion #{cid}"

    def _run(self):
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception:
                log.exception("league client feed poll failed")
            self._stop.wait(self.interval)

    # ------------------------------------------------------- lifecycle
    def start(self):
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="DiffyClientFeed", daemon=True)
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
        self._phase = None
        self._announced = False
        self._seen_bans.clear()
        self._seen_picks.clear()
        self._fails = 0
        self.reachable = None
        self.phase_label = ""
