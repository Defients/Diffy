"""Known games, keyed by foreground process basename.

Detection reuses the app-activity permission: the difference engine
already tracks the foreground executable, so game mode adds no new
sensor — only a reading of a signal the user already granted.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GameSpec:
    id: str
    label: str
    # Processes that mean "a match/session is being played right now".
    match: tuple = ()
    # Companion processes: the game is running but no match is in front
    # (lobby, champ select, menus).
    client: tuple = ()
    live: bool = False          # has a loopback live-data provider
    client_live: bool = False   # has a loopback client-feed provider
    genre: str = "game"


_GAMES = (
    GameSpec(
        id="league_of_legends",
        label="League of Legends",
        match=("league of legends.exe",),
        # LeagueClientUx.exe owns the lobby/draft window that actually
        # takes foreground — without it client role never fires.
        client=("leagueclient.exe", "leagueclientux.exe"),
        live=True,
        client_live=True,
        genre="moba",
    ),
    GameSpec(
        id="valorant",
        label="VALORANT",
        match=("valorant-win64-shipping.exe", "valorant.exe"),
        genre="tactical shooter",
    ),
    GameSpec(
        id="counter_strike_2",
        label="Counter-Strike 2",
        match=("cs2.exe",),
        genre="tactical shooter",
    ),
    GameSpec(
        id="dota_2",
        label="Dota 2",
        match=("dota2.exe",),
        genre="moba",
    ),
    GameSpec(
        id="overwatch_2",
        label="Overwatch 2",
        match=("overwatch.exe",),
        genre="hero shooter",
    ),
    GameSpec(
        id="apex_legends",
        label="Apex Legends",
        match=("r5apex.exe",),
        genre="battle royale",
    ),
    GameSpec(
        id="fortnite",
        label="Fortnite",
        match=("fortniteclient-win64-shipping.exe",),
        genre="battle royale",
    ),
    GameSpec(
        id="helldivers_2",
        label="Helldivers 2",
        match=("helldivers2.exe",),
        genre="co-op shooter",
    ),
    GameSpec(
        id="minecraft",
        label="Minecraft",
        match=("javaw.exe", "minecraft.windows.exe"),
        genre="sandbox",
    ),
    GameSpec(
        id="elden_ring",
        label="Elden Ring",
        match=("eldenring.exe",),
        genre="soulslike",
    ),
    GameSpec(
        id="baldurs_gate_3",
        label="Baldur's Gate 3",
        match=("bg3.exe", "bg3_dx11.exe"),
        genre="rpg",
    ),
    GameSpec(
        id="cyberpunk_2077",
        label="Cyberpunk 2077",
        match=("cyberpunk2077.exe",),
        genre="rpg",
    ),
    GameSpec(
        id="hades_2",
        label="Hades II",
        match=("hades2.exe",),
        genre="roguelike",
    ),
    GameSpec(
        id="hollow_knight",
        label="Hollow Knight",
        match=("hollow_knight.exe",),
        genre="metroidvania",
    ),
)

_BY_EXE = {}
for _spec in _GAMES:
    for _exe in _spec.match:
        _BY_EXE[_exe] = (_spec, "match")
    for _exe in _spec.client:
        _BY_EXE[_exe] = (_spec, "client")


def game_for_app(app_id):
    """(GameSpec, 'match'|'client') for a sanitized foreground id, or None."""
    if not app_id:
        return None
    return _BY_EXE.get(str(app_id).strip().lower())


def is_game_app(app_id) -> bool:
    return game_for_app(app_id) is not None
