"""Color identity — the Cosmotech palette family.

Each theme: deep base, luminous core, rim glow, accent.
RGB 0..1 tuples.

``THEMES["custom"]`` is a runtime-registered slot: it starts as a copy of
cosmos and is rewritten by ``set_custom_palette`` whenever the user's
custom palette is applied (startup, Studio preview, commit). Because every
consumer — the creature rasterizer and theme-synced trail layers alike —
resolves colors through ``THEMES``, one registration repaints all of them.
"""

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
    "custom": {},  # populated at startup / by set_custom_palette
}
THEMES["custom"] = dict(THEMES["cosmos"])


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
