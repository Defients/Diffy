"""Eligibility — when a life has ripened toward transformation.

The ratified constraint: eligibility emerges from meaningful
accumulated experience — never XP grinding, never timers, never
repetition counting. How the engine honors it:

  * SUBSTRATE — the book's ever-lived `counts`, weighted by each
    kind's significance. Counts never decrease (episodes may fade
    from the record, but the life lived is the life lived), so
    ripeness is monotone: a creature never slides backward toward
    its own becoming. No wall-clock anywhere: time is not the
    mechanism, the life is.

  * SATURATION — every dimension ripens as 1 - exp(-mass/pivot).
    The first experiences of a kind matter enormously; beyond the
    pivot, additional repetition adds almost nothing. There is no
    dimension a user could farm.

  * DIMENSIONALITY — a branch demands SEVERAL independent dimensions
    ripen together: the species' character expressed across different
    kinds of living. Grinding one thing ripens at most one dimension;
    only a rounded life ripens the whole creature.

  * THE RELATIONSHIP GATE — evolution emerges from a life SHARED.
    No branch ripens without at least one genuinely relational
    moment: a traded line held in the treasury, or a keepsake
    pressed. A creature left alone forever does not evolve — not as
    punishment (nothing is ever taken), simply because becoming is
    something a shared life does.

  * DETERMINISM — a pure function of the experience book and the
    identity record. The same life replayed yields the same ripeness
    at the same moment, always. No rng, no wall-clock, no hidden
    state.

What ripeness is NOT: a score the user can see and optimize. The Nest
surfaces honest prose clues about the creature's development, never a
progress bar.
"""

from __future__ import annotations

import math

from ..experience.model import KINDS
from .forms import BRANCHES, branch_spec

# How much significance-weighted mass ripens a dimension to ~63%;
# two pivots reach ~86%, three ~95%. Tuned so a rich shared life of
# ordinary weeks ripens a creature — and a thin or one-note life
# never does.
#
# branch -> {dimension: (kinds, pivot)}
DIMENSIONS = {
    "que.edge": {
        # boldness: a world investigated, things worth noticing found
        "boldness":   (("discovery",), 2.2),
        # resolution: things conceived and finished — making, completed
        "resolution": (("den_build", "invention", "taught_zi"), 2.0),
        # fervor: play answered, lines traded — the decisive in motion
        "fervor":     (("duet", "echo"), 2.6),
    },
    "piv.lumen": {
        # wonder: novelty investigated, patterns noticed
        "wonder":     (("discovery", "dream_woven"), 2.4),
        # exchange: the lines themselves — piv's native tongue
        "exchange":   (("duet", "echo", "taught_zi"), 3.0),
        # tenderness: gentle contact, returns noticed
        "tenderness": (("pet", "homecoming"), 2.6),
    },
    "glim.crown": {
        # presence: shared quiet, contact, and the theatre of returning
        "presence":   (("homecoming", "game_session", "pet"), 2.8),
        # craft: things made for the room it performs in
        "craft":      (("den_build", "invention", "keepsake"), 2.6),
        # flourish: expression answered — the held beat landed
        "flourish":   (("duet", "echo", "taught_zi"), 2.4),
    },
}

RIPE = 0.80                   # every dimension must reach this
CLUE_STRONG = 0.55            # the strongest single clue becomes visible
CLUE_FIRST = 0.30             # the first whisper of development

# the relationship gate: kinds that prove a life genuinely shared.
# a traded line (treasury motif) or a pressed keepsake — either is
# sufficient; both are moments by construction, never grindable.
def _significance(kind):
    spec = KINDS.get(kind)
    return float(spec[1]) if spec else 0.3


def dimension_mass(counts, kinds):
    """Significance-weighted ever-lived mass of a set of kinds."""
    return sum(_significance(k) * max(0, int(counts.get(k, 0)))
               for k in kinds)


def ripeness(counts):
    """The full ripening picture, deterministic and pure.

    Returns {branch: {"dimensions": {dim: 0..1}, "ripe": bool,
    "mean": float}} for every branch. Saturating: 1-exp(-mass/pivot).
    """
    out = {}
    for branch, dims in DIMENSIONS.items():
        dvals = {}
        for dim, (kinds, pivot) in dims.items():
            mass = dimension_mass(counts, kinds)
            dvals[dim] = 1.0 - math.exp(-mass / max(0.1, pivot))
        ripe = all(v >= RIPE for v in dvals.values())
        out[branch] = {"dimensions": dvals, "ripe": ripe,
                       "mean": sum(dvals.values()) / max(1, len(dvals))}
    return out


def relationship_gate(counts, motif_count):
    """True when the life is genuinely shared: at least one traded
    line held in the treasury, or a keepsake pressed. Both are
    moments by construction — never grindable, never fakeable."""
    if motif_count > 0:
        return True
    return int(counts.get("keepsake", 0)) > 0


def evaluate(species, counts, motif_count):
    """The one honest answer for one creature: which branch (if any)
    is ripe for it, and how far along it is otherwise.

    Returns {"branch": key|None, "ripe": bool, "mean": 0..1,
             "dimensions": {...}, "gate": bool}. A species with no
    registered branches, or an unadopted creature, yields nothing."""
    empty = {"branch": None, "ripe": False, "mean": 0.0,
             "dimensions": {}, "gate": False}
    if not species:
        return empty
    candidates = [k for k, v in BRANCHES.items()
                  if v.get("species") == species]
    if not candidates:
        return empty
    gate = relationship_gate(counts, motif_count)
    rip = ripeness(counts)
    best = None
    best_mean = -1.0
    for key in candidates:
        r = rip.get(key)
        if r is None:
            continue
        if r["mean"] > best_mean:
            best_mean = r["mean"]
            best = (key, r)
    if best is None:
        return empty
    key, r = best
    return {"branch": key, "ripe": bool(r["ripe"] and gate),
            "mean": r["mean"], "dimensions": r["dimensions"],
            "gate": gate}


# Each hint describes the least developed part of the current form.
# Keep the thresholds in the assessment, never in a UI progress counter.
HINTS = {
    "boldness": "I’m curious about the little things we can discover.",
    "resolution": "Let’s make something in the Den or show Zi a new move.",
    "fervor": "I’d like to trade a line or answer a call.",
    "wonder": "A discovery or a dream could give me a new idea.",
    "exchange": "Let’s trade a line or show Zi a new move.",
    "tenderness": "I like a gentle touch when you come back.",
    "presence": "I’m getting used to your touch and your homecomings.",
    "craft": "I’d love to make something for our Den.",
    "flourish": "A shared line, a call or a lesson with Zi would give me a chance to play.",
}


def growth_hint(assessment):
    if not assessment or not assessment.get("dimensions"):
        return ""
    dims = assessment["dimensions"]
    if assessment["ripe"]:
        return "I feel ready to grow. You can decide when we’re together."
    if min(dims.values()) >= RIPE and not assessment["gate"]:
        return "I’d love a line we drew together or a keepsake of our own."
    return HINTS.get(min(dims, key=dims.get), "")


def clue_level(assessment):
    """How visible the development is, honestly tiered for the Nest.
    0 — nothing yet; 1 — first whisper; 2 — gathering; 3 — ripe,
    awaiting only consent. The gate is part of the honesty: a
    creature whose dimensions are ripe but whose life was never
    shared shows as gathering, not ripe."""
    if not assessment.get("branch"):
        return 0
    mean = assessment.get("mean", 0.0)
    if assessment.get("ripe"):
        return 3
    if mean >= CLUE_STRONG:
        return 2
    if mean >= CLUE_FIRST:
        return 1
    return 0
