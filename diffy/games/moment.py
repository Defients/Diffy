"""A commentatable beat — one fact worth a line."""
from __future__ import annotations

from dataclasses import dataclass


# priority levels: 0 filler (phases, turrets, check-ins),
# 1 real play (kills, objectives), 2 must-interrupt (penta, steals,
# baron/elder, ace, game end).
@dataclass(frozen=True)
class Moment:
    kind: str
    text: str                       # the fact — champion/team names only
    priority: int = 0
    mood: str = "excited"
    game_time: float = 0.0          # match clock seconds, when known
    detail: str = ""                # extra context for the model prompt
