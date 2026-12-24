"""Stardust — expressive particles answering the creature's attention."""
from .engine import StardustEngine
from .profiles import EMOTION_IDS, PROFILES, SHAPE_IDS, Profile

__all__ = ["StardustEngine", "PROFILES", "Profile", "EMOTION_IDS",
           "SHAPE_IDS"]
