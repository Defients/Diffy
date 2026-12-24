"""Color identity — the Cosmotech palette family.

Each theme: deep base, luminous core, rim glow, accent.
RGB 0..1 tuples.

``THEMES["custom"]`` is a runtime-registered slot: it starts as a copy of
cosmos and is rewritten by ``set_custom_palette`` whenever the user's
custom palette is applied (startup, Studio preview, commit). Because every
consumer — the creature rasterizer and theme-synced trail layers alike —
resolves colors through ``THEMES``, one registration repaints all of them.
"""

import colorsys
import random as _random

THEME_KEYS = ("deep", "mid", "core", "rim", "spark")

THEMES = {
    "cosmos": {   # default: violet -> magenta core, lavender rim, cyan spark
        "deep":    (0.30, 0.08, 0.62),
        "mid":     (0.62, 0.18, 0.95),
        "core":    (0.93, 0.55, 1.00),
        "rim":     (0.72, 0.80, 1.00),
        "spark":   (0.30, 0.95, 1.00),
    },
    "orchid": {   # warmer, magenta-forward
        "deep":    (0.42, 0.07, 0.55),
        "mid":     (0.85, 0.22, 0.85),
        "core":    (1.00, 0.66, 0.98),
        "rim":     (1.00, 0.75, 0.90),
        "spark":   (0.55, 0.85, 1.00),
    },
    "lagoon": {   # teal/cyan variant
        "deep":    (0.05, 0.32, 0.55),
        "mid":     (0.15, 0.65, 0.90),
        "core":    (0.60, 0.98, 1.00),
        "rim":     (0.65, 0.90, 1.00),
        "spark":   (0.75, 0.60, 1.00),
    },
    "ember": {    # magenta->warm accent
        "deep":    (0.48, 0.10, 0.40),
        "mid":     (0.92, 0.30, 0.62),
        "core":    (1.00, 0.70, 0.80),
        "rim":     (1.00, 0.82, 0.65),
        "spark":   (0.40, 0.90, 1.00),
    },
    "solar": {    # amber sun-gold
        "deep":    (0.50, 0.20, 0.02),
        "mid":     (0.95, 0.55, 0.10),
        "core":    (1.00, 0.85, 0.45),
        "rim":     (1.00, 0.90, 0.60),
        "spark":   (1.00, 0.95, 0.40),
    },
    "verdant": {  # lush green
        "deep":    (0.04, 0.28, 0.10),
        "mid":     (0.15, 0.72, 0.30),
        "core":    (0.65, 1.00, 0.60),
        "rim":     (0.55, 0.95, 0.70),
        "spark":   (0.55, 1.00, 0.80),
    },
    "crimson": {  # deep red
        "deep":    (0.38, 0.03, 0.08),
        "mid":     (0.82, 0.10, 0.20),
        "core":    (1.00, 0.55, 0.60),
        "rim":     (1.00, 0.68, 0.70),
        "spark":   (1.00, 0.75, 0.35),
    },
    "arctic": {   # ice blue -> white
        "deep":    (0.05, 0.16, 0.45),
        "mid":     (0.35, 0.65, 1.00),
        "core":    (0.85, 0.97, 1.00),
        "rim":     (0.80, 0.95, 1.00),
        "spark":   (0.55, 0.90, 1.00),
    },
    "sakura": {   # cherry pink
        "deep":    (0.48, 0.10, 0.28),
        "mid":     (0.95, 0.40, 0.58),
        "core":    (1.00, 0.80, 0.88),
        "rim":     (1.00, 0.85, 0.92),
        "spark":   (0.85, 0.65, 1.00),
    },
    "prism": {    # violet base, rainbow accents
        "deep":    (0.15, 0.08, 0.42),
        "mid":     (0.55, 0.25, 0.95),
        "core":    (1.00, 0.85, 0.95),
        "rim":     (1.00, 0.80, 0.50),
        "spark":   (0.35, 1.00, 0.75),
    },
}
THEMES["custom"] = dict(THEMES["cosmos"])   # runtime slot, registered last


def hex_to_rgb01(s) -> tuple[float, float, float]:
    """'#RRGGBB' (or 'RRGGBB') -> (r, g, b) floats in 0..1."""
    s = str(s).strip().lstrip("#")
    if len(s) != 6:
        raise ValueError(f"bad hex color {s!r}")
    return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0,
            int(s[4:6], 16) / 255.0)


def rgb01_to_hex(rgb) -> str:
    return "#{:02X}{:02X}{:02X}".format(
        *(int(round(max(0.0, min(1.0, float(c))) * 255)) for c in rgb[:3]))


def normalize_hex_palette(pal, base: str = "cosmos") -> dict[str, str]:
    """Coerce a user/config palette into {role: '#RRGGBB'} over all five
    roles; missing/unparseable roles fall back to `base`'s colors."""
    out = {}
    for k in THEME_KEYS:
        v = pal.get(k) if isinstance(pal, dict) else None
        try:
            out[k] = rgb01_to_hex(hex_to_rgb01(v))
        except (TypeError, ValueError):
            out[k] = rgb01_to_hex(THEMES[base][k])
    return out


def palette01_from_hexes(pal) -> dict[str, tuple[float, float, float]]:
    """Hex palette -> {role: (r,g,b) 0..1}, normalized over all roles."""
    return {k: hex_to_rgb01(v) for k, v in normalize_hex_palette(pal).items()}


def set_custom_palette(pal) -> dict:
    """Register the user palette into THEMES['custom'].

    Accepts hex strings or 0..1 tuples; missing keys keep the current
    custom value (or cosmos when the slot is pristine). Returns the
    resolved palette so callers can stash it."""
    resolved = {}
    for k in THEME_KEYS:
        v = pal.get(k) if isinstance(pal, dict) else None
        if v is None:
            resolved[k] = THEMES["custom"][k]
            continue
        try:
            t = hex_to_rgb01(v) if isinstance(v, str) else \
                tuple(float(c) for c in v[:3])
        except (TypeError, ValueError):
            t = THEMES["custom"][k]
        resolved[k] = tuple(max(0.0, min(1.0, float(c))) for c in t)
    THEMES["custom"] = resolved
    return resolved


def random_palette(rng=None) -> dict[str, str]:
    """Roll a coherent custom palette as {role: '#RRGGBB'}.

    All roles share one hue family with a small inter-role drift — deep is
    dark/saturated, mid brighter, core/rim pale-luminous — while spark jumps
    to a near-complementary accent. Structured like the bundled themes, so
    results read as *a* palette instead of five unrelated colors."""
    r = rng or _random
    h = r.random()
    tilt = r.uniform(-0.06, 0.06)

    def _l(hh, ll, ss):
        return rgb01_to_hex(colorsys.hls_to_rgb(
            hh % 1.0, min(max(ll, 0.0), 1.0), min(max(ss, 0.0), 1.0)))

    return {
        "deep":  _l(h,            r.uniform(0.18, 0.30), r.uniform(0.70, 0.90)),
        "mid":   _l(h + tilt,     r.uniform(0.45, 0.60), r.uniform(0.75, 0.95)),
        "core":  _l(h + 2 * tilt, r.uniform(0.80, 0.92), r.uniform(0.35, 0.60)),
        "rim":   _l(h + 3 * tilt, r.uniform(0.80, 0.90), r.uniform(0.30, 0.50)),
        "spark": _l(h + r.uniform(0.35, 0.55),
                    r.uniform(0.65, 0.80), r.uniform(0.75, 1.00)),
    }
