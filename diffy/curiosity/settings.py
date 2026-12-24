"""Curiosity settings: defaults, normalization, presets.

Privacy contract: exclusions hold sanitized executable ids and desktop
rects only — never titles, text, or paths. The pixel tiers (watch,
numbers, in_games) are opt-in and normalized here so a hand-edited file
cannot quietly turn them on together.
"""

from __future__ import annotations

import math

from ..difference.model import sanitize_app_id

DEFAULT_CURIOSITY = {
    "schema": 1,
    "enabled": True,              # Tier-1 (window geometry, focus, cursor) needs no new permission
    "preset": "companion",        # companion|explorer|focused|observer|custom
    "intensity": 0.6,             # 0..1 global interest gain
    "balance": 0.5,               # 0 = independent curiosity .. 1 = shared attention
    "weights": {"novelty": .25, "magnitude": .25, "context": .20, "predicted": .20, "cursor": .10},
    "sensitivity": {"numbers": .6, "novelty": .6, "prediction": .5},   # 0..1 each
    "frequency": 0.5,             # investigation frequency 0..1
    "cooldown_s": 10.0,           # 2..120 min seconds between investigations
    "investigate": True,          # False => glance/study only (Observer)
    "learning": True,             # affinities adapt (session) from evidence + feedback
    "persist": False,             # keep affinities across restarts (curiosity.json)
    "journal": True,              # may write rare curiosity entries IF diffy.journal_enabled is on
    "screen": {"watch": False, "numbers": False, "in_games": False},  # opt-in pixel tiers
    "exclusions": {"apps": [], "regions": []},  # apps: sanitized exe ids (<=40); regions: [l,t,r,b] (<=24)
}

CURIOSITY_PRESETS = {
    "companion": {"intensity": .60, "balance": .50, "frequency": .50, "cooldown_s": 10.0, "investigate": True},
    "explorer":  {"intensity": .85, "balance": .30, "frequency": .80, "cooldown_s": 6.0,  "investigate": True},
    "focused":   {"intensity": .35, "balance": .70, "frequency": .20, "cooldown_s": 30.0, "investigate": True},
    "observer":  {"intensity": .60, "balance": .50, "frequency": .50, "cooldown_s": 12.0, "investigate": False},
}

WEIGHT_KEYS = ("novelty", "magnitude", "context", "predicted", "cursor")
SENSITIVITY_KEYS = ("numbers", "novelty", "prediction")
PRESET_KNOBS = ("intensity", "balance", "frequency", "cooldown_s", "investigate")
MAX_EXCLUDED_APPS = 40
MAX_EXCLUDED_REGIONS = 24


def _clamp(value, lo, hi, default):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return min(max(v, lo), hi)


def _clean_region(value):
    """One exclusion rect [l, t, r, b]; None when malformed."""
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        l, t, r, b = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (l, t, r, b)):
        return None
    if max(abs(l), abs(t), abs(r), abs(b)) > 100000:
        return None
    if r - l < 16 or b - t < 16:
        return None
    return [l, t, r, b]


def normalize_curiosity(data) -> dict:
    out = {
        "schema": 1,
        "enabled": DEFAULT_CURIOSITY["enabled"],
        "preset": "companion",
        "intensity": DEFAULT_CURIOSITY["intensity"],
        "balance": DEFAULT_CURIOSITY["balance"],
        "weights": dict(DEFAULT_CURIOSITY["weights"]),
        "sensitivity": dict(DEFAULT_CURIOSITY["sensitivity"]),
        "frequency": DEFAULT_CURIOSITY["frequency"],
        "cooldown_s": DEFAULT_CURIOSITY["cooldown_s"],
        "investigate": DEFAULT_CURIOSITY["investigate"],
        "learning": DEFAULT_CURIOSITY["learning"],
        "persist": DEFAULT_CURIOSITY["persist"],
        "journal": DEFAULT_CURIOSITY["journal"],
        "screen": dict(DEFAULT_CURIOSITY["screen"]),
        "exclusions": {"apps": [], "regions": []},
    }
    if isinstance(data, dict):
        for key in ("enabled", "investigate", "learning", "persist", "journal"):
            if isinstance(data.get(key), bool):
                out[key] = data[key]
        if data.get("preset") in CURIOSITY_PRESETS or data.get("preset") == "custom":
            out["preset"] = data["preset"]
        for key, lo, hi in (("intensity", 0.0, 1.0), ("balance", 0.0, 1.0),
                            ("frequency", 0.0, 1.0), ("cooldown_s", 2.0, 120.0)):
            out[key] = _clamp(data.get(key), lo, hi, out[key])
        weights = data.get("weights")
        if isinstance(weights, dict):
            for key in WEIGHT_KEYS:
                # stored un-renormalized; normalization happens at scoring time
                out["weights"][key] = _clamp(weights.get(key), 0.0, 1.0,
                                             out["weights"][key])
        sens = data.get("sensitivity")
        if isinstance(sens, dict):
            for key in SENSITIVITY_KEYS:
                out["sensitivity"][key] = _clamp(sens.get(key), 0.0, 1.0,
                                                 out["sensitivity"][key])
        screen = data.get("screen")
        if isinstance(screen, dict):
            for key in ("watch", "numbers", "in_games"):
                if isinstance(screen.get(key), bool):
                    out["screen"][key] = screen[key]
        exclusions = data.get("exclusions")
        if isinstance(exclusions, dict):
            apps = []
            for value in exclusions.get("apps") or []:
                app_id = sanitize_app_id(value)
                if app_id and app_id not in apps:
                    apps.append(app_id)
                if len(apps) >= MAX_EXCLUDED_APPS:
                    break
            regions = []
            for value in exclusions.get("regions") or []:
                rect = _clean_region(value)
                if rect:
                    regions.append(rect)
                if len(regions) >= MAX_EXCLUDED_REGIONS:
                    break
            out["exclusions"] = {"apps": apps, "regions": regions}
    if not out["screen"]["watch"]:
        out["screen"]["numbers"] = False
    return out


def apply_curiosity_preset(data, name) -> dict:
    """Write a preset's knobs + the preset name. Unknown names normalize
    the input unchanged so a typo can never wipe settings."""
    out = normalize_curiosity(data)
    spec = CURIOSITY_PRESETS.get(name)
    if spec is None:
        return out
    out.update(spec)
    out["preset"] = name
    return normalize_curiosity(out)
