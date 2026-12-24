"""Stardust settings: defaults and normalization.

Pure settings only — the particle engine lives elsewhere. Palettes are
validated #RRGGBB hex colors, at most three per activity.
"""

from __future__ import annotations

import math
import re

DEFAULT_STARDUST = {
    "schema": 1,
    "enabled": True,
    "density": .6, "size": 1.0, "lifetime": 1.0, "glow": .6,
    "trail": .35, "bursts": .7,
    "color_mapping": True,        # activity palettes; False => theme colors
    "residue": True, "constellations": True, "self_curiosity": True,
    "quality": "balanced",        # low|balanced|high -> caps 160 / 320 / 520
    "suppress_focus": True,       # mute bursts/residue/constellations in Focus, games, fullscreen covers
    "palettes": {},               # activity -> [hex, hex] overrides
}

QUALITY_CAPS = {"low": 160, "balanced": 320, "high": 520}
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_PALETTES = 16


def _clamp(value, lo, hi, default):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return min(max(v, lo), hi)


def normalize_stardust(data) -> dict:
    out = dict(DEFAULT_STARDUST)
    out["palettes"] = {}
    if isinstance(data, dict):
        for key in ("enabled", "color_mapping", "residue",
                    "constellations", "self_curiosity", "suppress_focus"):
            if isinstance(data.get(key), bool):
                out[key] = data[key]
        for key, lo, hi in (("density", 0.0, 1.0), ("size", 0.5, 2.0),
                            ("lifetime", 0.4, 2.0), ("glow", 0.0, 1.0),
                            ("trail", 0.0, 1.0), ("bursts", 0.0, 1.0)):
            out[key] = _clamp(data.get(key), lo, hi, out[key])
        if data.get("quality") in QUALITY_CAPS:
            out["quality"] = data["quality"]
        palettes = data.get("palettes")
        if isinstance(palettes, dict):
            clean = {}
            for name, colors in palettes.items():
                if not isinstance(name, str) or not isinstance(colors, (list, tuple)):
                    continue
                valid = [str(c) for c in colors[:3]
                         if isinstance(c, str) and _HEX_RE.match(c)]
                if valid:
                    clean[name[:32]] = valid
                if len(clean) >= MAX_PALETTES:
                    break
            out["palettes"] = clean
    return out
