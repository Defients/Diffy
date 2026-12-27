"""The creative grammar — what making things is made of.

Amendment 4's contract, made literal: a bounded compositional space of
materials, structures, motifs, effects and interactions. Blueprints are
coherent construction RULES — a structure class, an effect class, an
interaction, and the composition they admit — never scripts for a
fixed outcome. What any particular creature actually makes inside a
blueprint depends on who it is (species affinities), what it has lived
(motif treasury, milestone kinds), and what it has made before — so two
creatures at the same blueprint produce perceptibly different objects,
and the same creature never repeats itself.

The weather machine is one point in this space — the reference, not
the ceiling. It validates the grammar: everything it was, it still is,
expressed as data.

Determinism discipline: selection functions are pure — same life in,
same creation out. Nothing here consumes rng anywhere; the creature's
own seed and history supply all the variation that exists.
"""

from __future__ import annotations

# ------------------------------------------------------------ materials
# What things are made of. Visual identity (hue), a physical grain the
# renderer honors, and a nature word the story templates use. Species
# affinities for these live in the species registry's crafting channel.
MATERIALS = {
    "shard": {"rgb": (0.62, 0.78, 1.0), "nature": "crystal",
              "grain": "hard"},
    "ember": {"rgb": (1.0, 0.60, 0.28), "nature": "warmth",
              "grain": "hard"},
    "silk":  {"rgb": (0.85, 0.76, 1.0), "nature": "softness",
              "grain": "soft"},
}
MATERIAL_KEYS = tuple(MATERIALS)

# -------------------------------------------------------------- motifs
# The pattern language. Geometric primitives are always available; a
# "traded" motif is a contour the owner's hand once drew, filed in the
# experience treasury — the direct memory-to-creation channel. Motifs
# shape both surface texture and effect behavior.
MOTIF_PRIMITIVES = ("arc", "spiral", "lattice")
MAX_INVENTIONS = 8  # shared limit for planning, assembly and persistence
MOTIF_TRADED = "traded"

# ---------------------------------------------------------- structures
# How pieces compose into wholes: member count and formation geometry
# (unit offsets the builder scales). The geometry is what the snap
# capture preserves — the object holds the shape it was built in.
STRUCTURES = {
    # the triangle the weather machine stands in
    "triad": {"members": 3,
              "formation": ((0.0, -1.0), (-0.87, 0.5), (0.87, 0.5))},
    # the circle the constellation vessel turns in
    "ring":  {"members": 4,
              "formation": ((0.0, -1.0), (1.0, 0.0), (0.0, 1.0), (-1.0, 0.0))},
    # the stacked totem the chime column hangs in
    "column": {"members": 3,
               "formation": ((0.0, -1.0), (0.0, 0.0), (0.0, 1.0))},
}

# ------------------------------------------------------------ effects
# What a finished object does. Effects are parameter-bearing: the same
# effect class reads different material/motif compositions into
# visibly different behavior. Presentation channels are the contract
# with the renderer — each effect declares the channels it emits.
EFFECTS = {
    # the reference: a little weather machine. Tap it once: the cloud
    # gathers overhead and one flash answers. Channels: cloud, flash.
    "weather": {"channels": ("cloud", "flash"),
                "interaction": "tap",
                "cooldown_s": 5.0},
    # the memory made visible: a vessel that replays its motif as
    # drifting points of light overhead — slowly, quietly, whenever
    # someone close by is moving around it. Channels: drift, glow.
    "constellation": {"channels": ("drift", "glow"),
                      "interaction": "proximity",
                      "cooldown_s": 0.0},
    # the answer in tone-light: a column that rings outward in soft
    # pulses when touched. Channels: ripple.
    "chime": {"channels": ("ripple",),
              "interaction": "tap",
              "cooldown_s": 2.5},
}

# ---------------------------------------------------------- blueprints
# Coherent construction rules. `requires` is the material budget a
# build consumes; affinity weights how the species' taste, the
# creature's history and the moment's inspiration steer the choice.
BLUEPRINTS = {
    "weather_machine": {
        "structure": "triad", "effect": "weather",
        "blurb": "a little weather machine",
        "materials": {"shard": 2, "ember": 1},   # base recipe — varies
        "motif_influence": 0.3,      # motif tilts the cloud's temper
    },
    "constellation_vessel": {
        "structure": "ring", "effect": "constellation",
        "blurb": "a vessel that remembers in light",
        "materials": {"shard": 2, "silk": 2},
        "motif_influence": 1.0,      # the motif IS the show
    },
    "chime_column": {
        "structure": "column", "effect": "chime",
        "blurb": "a column that answers in rings of light",
        "materials": {"ember": 2, "shard": 1},
        "motif_influence": 0.5,
    },
}
BLUEPRINT_KEYS = tuple(BLUEPRINTS)


def blueprint(key):
    return BLUEPRINTS.get(str(key))


# ------------------------------------------------------- composition
def compose_materials(base_recipe, species_affinities, seed_shift=0):
    """Vary a blueprint's base recipe inside its structure's member
    count — compositionally, never randomly. Species affinities pull
    materials toward the creature's taste; seed_shift (a small integer
    derived from the creature's history) rotates the variation so a
    creature's later makings differ from its earlier ones. The total
    count is invariant: the structure's geometry is the coherence."""
    total = sum(base_recipe.values())
    counts = dict(base_recipe)
    keys = sorted(MATERIALS, key=lambda m: -species_affinities.get(m, 1.0))
    # shift one or two members toward the species' preferred materials
    shifts = 1 + (seed_shift % 2)
    for i in range(shifts):
        donor = None
        for m in reversed(keys):
            if counts.get(m, 0) > 0 and m != keys[i % len(keys)]:
                donor = m
                break
        if donor is None:
            break
        counts[donor] -= 1
        counts[keys[i % len(keys)]] = counts.get(keys[i % len(keys)], 0) + 1
    # conservation is structural: every shift moves one unit, so the
    # structure's member count can never drift
    return {m: c for m, c in counts.items() if c > 0}


def choose_motif(species_motifs, treasury_keys, seed):
    """The pattern the making carries. A traded contour from the
    creature's own treasury outranks the primitives when one exists —
    a shared moment made physical beats a shape out of a book. Among
    primitives, species affinity leads; seed rotation keeps a prolific
    maker from repeating itself. Pure: same inputs, same motif."""
    if treasury_keys:
        idx = int(seed) % len(treasury_keys)
        return {"type": MOTIF_TRADED, "key": treasury_keys[idx]}
    weighted = sorted(MOTIF_PRIMITIVES,
                      key=lambda m: -species_motifs.get(m, 1.0))
    return {"type": weighted[int(seed) % len(weighted)], "key": None}


def select_blueprint(available, species_effects, history, seed):
    """Which thing to make, when several are known. Unmade blueprints
    outrank repeats — the directive's catalog-of-surprises failure mode
    is repetition, not novelty. Among unmade, species effect affinity
    leads; the seed breaks ties deterministically. `available` is the
    caller's gate (materials in reach, unlock state)."""
    unmade = [b for b in available if b not in history]
    pool = unmade or list(available)
    if not pool:
        return None
    ranked = sorted(pool,
                    key=lambda b: (-species_effects.get(
                        BLUEPRINTS[b]["effect"], 1.0), b))
    # the species' taste leads — always. Variety across a life comes
    # from history banning repeats and composition shifting, never
    # from a die roll: the choice is who the creature is.
    return ranked[0]


# ------------------------------------------------------- effect params
def effect_params(bp_key, materials, motif, species_affinity_bold=1.0):
    """The instance-level tuning that makes two objects at the same
    blueprint perceptibly different. Computed from composition only —
    this is where 'meaningful variation' is honest: every parameter
    traces to a material, a motif, or the species' hand."""
    effect = BLUEPRINTS[bp_key]["effect"]
    counts = materials
    total = max(1, sum(counts.values()))
    ember_share = counts.get("ember", 0) / total
    silk_share = counts.get("silk", 0) / total
    out = {}
    if effect == "weather":
        # ember-warm bolts vs silk-pale clouds: the mix is the temper
        out = {"warmth": 0.35 + 0.6 * ember_share,
               "pale": 0.4 + 0.5 * silk_share,
               "temper": {"arc": 1.0, "spiral": 1.25, "lattice": 0.8,
                          "traded": 1.1}.get(
                          motif.get("type"), 1.0) * species_affinity_bold}
    elif effect == "constellation":
        # a bold maker's constellation turns faster and reaches wider;
        # a subtle hand keeps it small and slow — the species is in
        # the light itself, not just the choice of machine
        out = {"warmth": 0.3 + 0.5 * ember_share,
               "speed": {"arc": 0.8, "spiral": 1.2, "lattice": 0.7,
                         "traded": 1.0}.get(motif.get("type"), 1.0)
               * (0.5 + 0.5 * species_affinity_bold),
               "size": (1.0 + 0.3 * silk_share)
               * (0.7 + 0.3 * species_affinity_bold)}
    elif effect == "chime":
        out = {"warmth": 0.4 + 0.55 * ember_share,
               "decay": 1.0 + 0.6 * silk_share,
               "tempo": {"arc": 1.0, "spiral": 0.85, "lattice": 1.2,
                         "traded": 1.0}.get(motif.get("type"), 1.0)
               * (0.6 + 0.4 * species_affinity_bold)}
    return out


# ------------------------------------------------------- defensiveness
def clean_invention(row, w, h):
    """One invention row from disk, trusted nothing. Returns None when
    the row is unsalvageable — hand-edited files lose inventions one at
    a time, never the world."""
    if not isinstance(row, dict):
        return None
    bp = blueprint(row.get("blueprint"))
    if bp is None:
        return None
    try:
        x = float(row.get("x"))
        y = float(row.get("y"))
    except (TypeError, ValueError):
        return None
    if not (0.0 <= x <= float(w)) or not (0.0 <= y <= float(h)):
        return None
    materials = {}
    raw_mats = row.get("materials")
    if isinstance(raw_mats, dict):
        for m, c in raw_mats.items():
            if m in MATERIALS:
                try:
                    materials[m] = max(0, min(8, int(c)))
                except (TypeError, ValueError):
                    pass
    if not materials:
        materials = dict(BLUEPRINTS[row["blueprint"]]["materials"])
    motif = row.get("motif")
    if not isinstance(motif, dict) or \
            (motif.get("type") not in MOTIF_PRIMITIVES + (MOTIF_TRADED,)):
        motif = {"type": "arc", "key": None}
    if motif.get("key") is not None and \
            not isinstance(motif.get("key"), str):
        motif = {"type": motif["type"], "key": None}
    params = row.get("params")
    if not isinstance(params, dict):
        params = {}
    clean_params = {}
    for k, v in params.items():
        if isinstance(k, str) and len(k) <= 24:
            try:
                fv = float(v)
                if fv == fv and abs(fv) < 100.0:   # finite, sane
                    clean_params[k[:24]] = fv
            except (TypeError, ValueError):
                pass
    created = row.get("created")
    if not isinstance(created, dict):
        created = {}
    clean_created = {}
    try:
        ct = float(created.get("t", 0.0))
        if 0.0 < ct < float("inf"):
            clean_created["t"] = ct
    except (TypeError, ValueError):
        pass
    from ..creature.species import SPECIES_KEYS
    from ..experience.model import KINDS
    from .actors.registry import APPRENTICES
    if created.get("species") in SPECIES_KEYS:
        clean_created["species"] = created["species"]
    helper = created.get("assisted_by")
    if isinstance(helper, str) and helper in APPRENTICES:
        clean_created["assisted_by"] = helper
    for field in ("inspiration", "influences"):
        insp = created.get(field)
        if not isinstance(insp, dict):
            continue
        counts = {}
        for key in KINDS:
            if key in insp:
                try:
                    counts[key] = max(0, min(100000, int(insp[key])))
                except (ValueError, TypeError, OverflowError):
                    continue
        clean_created[field] = counts
    try:
        clean_created["bond"] = max(0.0, min(1.0,
                                    float(created.get("bond", 0.0))))
    except (TypeError, ValueError):
        pass
    iid = row.get("iid")
    if not isinstance(iid, str) or not 1 <= len(iid) <= 24:
        return None
    return {"iid": iid, "blueprint": row["blueprint"],
            "x": x, "y": y,
            "rot": float(row.get("rot", 0.0)) if
            isinstance(row.get("rot"), (int, float)) else 0.0,
            "materials": materials, "motif": motif,
            "params": clean_params, "created": clean_created}
