"""Game detection + commentary.

`registry` knows which processes are games; `league` reads Riot's
loopback live feed during a match; `commentator` paces the moments and
builds the model prompt (or a template line when no model is on).
"""
from .commentator import GameCommentator
from .moment import Moment
from .registry import game_for_app, is_game_app

__all__ = ["GameCommentator", "Moment", "game_for_app", "is_game_app"]
