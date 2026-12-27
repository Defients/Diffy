"""The creative mind — what this creature would make, and why.

Not a catalog and not dice: a deterministic function of who the
creature is (species crafting affinities), what it has lived (the
treasury's traded contours, the kinds of moments it has collected),
what it has already made (history), and what physically lies on the
bench (materials are the pieces actually there — the atomic snap
consumes them, so the object's composition is the truth of the bench).

Every output traces to an input. Two creatures with different lives
never plan the same object; the same creature at the same life state
always plans the same one.
"""

from __future__ import annotations

from ..den.craft import (BLUEPRINTS, EFFECTS, STRUCTURES, blueprint,
                         choose_motif, effect_params, select_blueprint)
from .species import species_spec

# How bold each effect reads — the bridge between the species
# registry's bold/subtle dimension and the grammar's effect classes.
# The weather machine's flash is the boldest answer in the room; the
# constellation's lamp is the subtlest; the chime rings between.
# Character calibration, honestly read: the weather machine gathers a
# little cloud and answers ONCE, then rests — a contemplative object,
# gentler than a column that rings outward. The constellation is the
# quietest thing in the room.
EFFECT_BOLDNESS = {"weather": 0.45, "constellation": 0.2, "chime": 0.6}


def effect_scores(species_key, branch=None):
    """species key -> {effect name: affinity}, blending the registry's
    bold/subtle taste across each effect's character. An expressed
    evolution branch deepens the taste multiplicatively — never
    replaces it."""
    spec = species_spec(species_key) or {}
    crafting = spec.get("crafting") or {}
    if branch:
        try:
            from ..evolution.forms import composed_crafting
            crafting = composed_crafting(crafting, branch)
        except Exception:
            pass
    fx_aff = crafting.get("effects") or {"bold": 1.0, "subtle": 1.0}
    bold = float(fx_aff.get("bold", 1.0))
    subtle = float(fx_aff.get("subtle", 1.0))
    out = {}
    for name, eff in EFFECTS.items():
        b = EFFECT_BOLDNESS.get(name, 0.5)
        out[name] = bold * b + subtle * (1.0 - b)
    return out


def available_blueprints(piece_count):
    """What the bench can physically become: the structure's members
    must be present. The starter bench of three builds the triad but
    not the ring — the first making is the weather machine not because
    a script says so, but because that is what three pieces can be."""
    return tuple(key for key, bp in BLUEPRINTS.items()
                 if STRUCTURES[bp["structure"]]["members"] <= piece_count)


def plan_creation(species_key, *, bench_kinds, treasury_keys=(),
                  history=(), inspiration=None, seed=0, bond=0.0,
                  creature_name=None, wall_t=None, branch=None, influences=None):
    """One build plan, or None when there is nothing to make.

    bench_kinds: the material kinds physically on the bench (one per
    piece) — the object's composition is their exact census.
    treasury_keys: motif keys the experience book holds — a traded
    contour outranks book-learned geometry when one exists.
    history: blueprints already built — unmade always outranks.
    inspiration: experience census {kind: count} — recorded into the
    creation metadata so the story can answer 'why' honestly later.
    seed/wall_t/bond/creature_name: creation metadata and deterministic
    variation only — never randomness.
    """
    avail = available_blueprints(len(bench_kinds))
    if not avail:
        return None
    scores = effect_scores(species_key, branch)
    # A new dream favors a lamp when the bench has enough members.
    # The grammar still favors an unmade invention over a repeat.
    dreaming = bool((influences or {}).get("dream_woven"))
    if dreaming:
        scores["constellation"] = max(scores.values()) + 1.
    bp_key = select_blueprint(avail, scores, set(history), seed)
    if bp_key is None:
        return None
    spec = species_spec(species_key) or {}
    crafting = spec.get("crafting") or {}
    if branch:
        try:
            from ..evolution.forms import composed_crafting
            crafting = composed_crafting(crafting, branch)
        except Exception:
            pass
    motif_affs = crafting.get("motifs") or {}
    motif = choose_motif(motif_affs, list(treasury_keys), seed)
    if dreaming and not treasury_keys:
        motif = {"type": "lattice", "key": None}
    # the composition is the bench's truth — the snap consumes every
    # piece, so the object is exactly what lay there
    materials = {}
    for k in bench_kinds:
        if k == "spark":
            k = "ember"          # the caught spark builds as warm heartwood
        materials[k] = materials.get(k, 0) + 1
    fx_aff = crafting.get("effects") or {}
    params = effect_params(bp_key, materials, motif,
                           species_affinity_bold=float(
                               fx_aff.get("bold", 1.0)))
    created = {"species": str(species_key) if species_key else None,
               "bond": float(bond),
               "inspiration": dict(inspiration or {})}
    if influences is not None:
        created["influences"] = dict(influences)
    if wall_t:
        created["t"] = float(wall_t)
    return {"blueprint": bp_key, "materials": materials, "motif": motif,
            "params": params, "created": created}


def buildable(plan, piece_count):
    """Final gate at snap time: the bench still supports the plan."""
    if plan is None:
        return False
    bp = blueprint(plan["blueprint"])
    if bp is None:
        return False
    return STRUCTURES[bp["structure"]]["members"] <= piece_count
