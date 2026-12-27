"""The experience model — kinds, tiers, permissions, validation.

Privacy contract (load-bearing, tested):
  * entries carry a kind, a timestamp, a significance and a bounded
    refs dict. Refs values are booleans, finite numbers, or short enum-
    like strings (`^[a-z0-9_:.-]{1,64}$`) — never free text, never a
    coordinate, never a title, never anything a user typed or showed.
  * permission inheritance (VITATRIX amendment 3): a kind whose
    `permissions` list is non-empty may only be recorded while EVERY
    dotted config key in that list is enabled. The creature's own life
    events (a duet traded, a homecoming noticed) need nothing beyond
    the creature existing; observations of the user's world inherit
    the exact gates of the subsystem that perceived them.
  * motifs — the creature's creative treasury — are normalized
    unit-square contours of traded lines. They encode a shape, not a
    place: quantized to two decimals in [0,1], bounded to 49 points,
    referenced by hash. They are the closest thing the memory has to
    creative material, and they are still not user content in any
    meaningful sense: no screen, no text, no position on any desktop.

Two tiers (VITATRIX amendment 1): episodes fade; milestones do not.
The first occurrence of any kind is always a milestone — the
developmental history of an individual is exactly the set of things
that must never be silently evicted.
"""

from __future__ import annotations

import math
import re

# kind -> (tier, significance, permissions, summary)
# permissions: dotted config keys that must ALL be enabled to record.
KINDS = {
    # --- the creature's own life: always permitted -------------------
    "duet":         ("episode", 0.55, (), "traded a line with the hand"),
    "echo":         ("episode", 0.60, (), "heard its own line back"),
    "pet":          ("episode", 0.35, (), "sustained gentle contact"),
    "homecoming":   ("episode", 0.40, (), "the owner returned after a long away"),
    "placement":    ("episode", 0.30, (), "carried and set down somewhere new"),
    "adopted":      ("milestone", 1.00, (), "an identity was chosen"),
    "bond_deepened": ("milestone", 0.70, (), "the attachment deepened"),
    "den_build":    ("milestone", 0.85, (), "built something in the den"),
    "invention":    ("milestone", 0.90, (), "conceived and made something new"),
    "keepsake":     ("milestone", 0.80, (), "a shared moment became a keepsake"),
    "evolution":    ("milestone", 1.00, (), "became something more"),
    "apprentice_arrived": ("milestone", 0.75, (),
                           "a little one came to live in the den"),
    "taught_zi":   ("milestone", 0.65, (),
                     "taught Zi a new gesture"),
    "build_assisted": ("episode", 0.60, (),
                       "built something together with the little one"),
    # --- permission-inherited observations of the shared world -------
    "discovery":    ("episode", 0.45, ("curiosity.enabled",),
                     "investigated something worth noticing"),
    "dream_woven":  ("episode", 0.50, ("learning.enabled",),
                     "imagined a constellation while asleep"),
    "game_session": ("episode", 0.45, ("games.enabled", "diffy.permissions.app_activity"),
                     "shared time in a game"),
}

# ----------------------------------------------------------- drift
# The continuous individuality layer: how a life lived so far shades
# the embodied behavior of the one who lived it. Data-driven and
# compositional — every channel is a bounded multiplier around neutral
# 1.0, computed from experience counts above a resettable baseline.
#
#   param -> (source kinds, pivot, strength, sign)
#
# tanh(count / pivot) saturates smoothly: early experiences shape the
# most, nothing ever runs away, and the maximum lean is ±strength.
# Directions are growth, never punishment — a creature can become more
# itself, never worse.
DRIFT = {
    # shared play makes a creature more expressive
    "expressiveness": (("duet", "echo"), 10.0, 0.15, 1.0),
    # a world full of things worth noticing makes a creature more curious
    "curiosity": (("discovery",), 8.0, 0.15, 1.0),
    # gentle contact and homecomings teach it the hand is safe —
    # shyness drains (sign negative: the multiplier shrinks the knob)
    "shyness": (("pet", "homecoming"), 12.0, 0.25, -1.0),
    # a creature often played with answers play more readily — its
    # maneuver cooldown shortens toward the expressive end
    "maneuver_cooldown": (("duet", "echo"), 14.0, 0.15, -1.0),
    # shared time in games keeps the ember warm — activity rises a touch
    "activity": (("game_session",), 6.0, 0.10, 1.0),
}
DRIFT_MAX_LEAN = 1.0         # tanh's own ceiling — strength bounds it


EPISODE_CAP = 500
EPISODE_MAX_AGE = 90.0 * 86400.0
MILESTONE_CAP = 256       # safety valve only — years of life to fill
MAX_REFS = 6
MAX_MOTIFS = 24
MOTIF_POINTS = 49

_REF_STR = re.compile(r"^[a-z0-9_:.\-]{1,64}$")
_REF_KEY = re.compile(r"^[a-z][a-z0-9_]{0,23}$")


def kind_spec(kind):
    return KINDS.get(kind)


def drift_multipliers(counts, baseline):
    """The individuality lean, computed. `counts` is the book's
    ever-lived totals, `baseline` the snapshot at last reset — drift
    counts only the life lived SINCE. Returns {param: multiplier}.
    Deterministic, rng-free, wall-clock-free."""
    out = {}
    for param, (kinds, pivot, strength, sign) in DRIFT.items():
        n = 0
        for kind in kinds:
            n += max(0, int(counts.get(kind, 0)) -
                     int((baseline or {}).get(kind, 0)))
        lean = math.tanh(n / float(pivot)) if n > 0 else 0.0
        out[param] = 1.0 + sign * strength * lean
    return out


def drift_evidence(counts, baseline):
    """Inspectable evidence per channel — for the Trust rows: how much
    lived experience feeds each lean right now."""
    out = {}
    for param, (kinds, pivot, strength, sign) in DRIFT.items():
        n = 0
        for kind in kinds:
            n += max(0, int(counts.get(kind, 0)) -
                     int((baseline or {}).get(kind, 0)))
        out[param] = {"count": n, "kinds": list(kinds)}
    return out


def clean_refs(refs):
    """Whitelist filter — invalid entries are dropped one by one, so a
    hand-edited or buggy feed can never smuggle content into the record.
    Returns the cleaned refs dict (possibly empty)."""
    out = {}
    if not isinstance(refs, dict):
        return out
    for key, value in list(refs.items())[:MAX_REFS * 2]:
        if len(out) >= MAX_REFS:
            break
        if not isinstance(key, str) or not _REF_KEY.match(key):
            continue
        if isinstance(value, bool):
            out[key] = value
        elif isinstance(value, (int, float)) and math.isfinite(value):
            out[key] = max(-1e6, min(1e6, value))
        elif isinstance(value, str) and _REF_STR.match(value):
            out[key] = value
        # everything else — text, lists, dicts, None — never enters
    return out


def clean_motif(points):
    """Quantize a contour into the treasury form: at most MOTIF_POINTS
    [x, y] pairs in the unit square, two-decimal precision. None when
    the input is not contour-shaped."""
    if not hasattr(points, "__len__"):
        return None
    try:
        pts = []
        for pair in list(points)[:MOTIF_POINTS]:
            x, y = float(pair[0]), float(pair[1])
            if not (math.isfinite(x) and math.isfinite(y)):
                return None
            pts.append([round(min(1.0, max(0.0, x)), 2),
                        round(min(1.0, max(0.0, y)), 2)])
        if len(pts) < 8:
            return None
        return pts
    except (TypeError, ValueError, IndexError):
        return None


def normalize_contour(points):
    """Aspect-preserving normalization into the unit square: translate
    to the bounding-box origin, scale uniformly by the longest span.
    Position and scale are stripped entirely — what remains is the
    qualitative shape of a traded line and nothing else. This is the
    deliberate privacy-reviewed form in which motifs may persist
    (the duet module's session-only posture covers raw desktop-space
    contours; a shape with neither place nor scale is neither)."""
    pts = clean_motif_input(points)
    if pts is None:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, y0 = min(xs), min(ys)
    span = max(max(xs) - x0, max(ys) - y0)
    if span <= 1e-9:
        return None
    return [[(x - x0) / span, (y - y0) / span] for x, y in pts]


def clean_motif_input(points):
    """Structural validation without unit-square assumptions — finite
    [x, y] pairs, bounded count. Internal: the public cleaning path is
    normalize_contour + clean_motif."""
    if not hasattr(points, "__len__"):
        return None
    try:
        pts = []
        for pair in list(points)[:MOTIF_POINTS]:
            x, y = float(pair[0]), float(pair[1])
            if not (math.isfinite(x) and math.isfinite(y)):
                return None
            pts.append((x, y))
        if len(pts) < 8:
            return None
        return pts
    except (TypeError, ValueError, IndexError):
        return None


def motif_key(points):
    """A short stable hash of a cleaned motif — the reference entries
    carry. Not reversible, not meaningful, just a name for a shape."""
    pts = clean_motif(points)
    if pts is None:
        return None
    # FNV-1a over the quantized bytes — deterministic across runs,
    # no randomness, no dependency.
    h = 1469598103934665603
    for x, y in pts:
        for v in (x, y):
            for ch in ("%.2f" % v).encode("ascii"):
                h = ((h ^ ch) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return "m%x" % h
