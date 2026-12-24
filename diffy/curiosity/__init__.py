"""DCE — Diffy Curiosity Engine. Observation is not interpretation.

Pure, platform-free core: candidates, habituation, scoring, attention.
Everything it emits is privacy-clean — categories, ratios and scores,
never screen text or raw numbers.
"""

from .engine import CuriosityEngine

__all__ = ["CuriosityEngine"]
