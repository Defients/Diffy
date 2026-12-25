"""The branch registry — composable evolved forms as data.

Same architectural mathematics as the species registry: every branch
is a set of channels, each independently applied, composed OVER the
species base rather than replacing it. An evolved Que is a Que first —
deepened, sharpened, more itself — never a different animal wearing
its predecessor's name.

Channels mirror the species layer exactly:
  silhouette   — deltas/composition over the species' ring geometry
  theme        — palette shift (the species hue, deepened or enriched)
  baseline     — temperament multipliers, composed AFTER species and
                 BEFORE drift in the documented precedence:

      personality → species → evolution → drift → quick-mode → form

  motion       — anticipation-style seeds, same channel as species
  voice        — timbre shifts for the procedural voice
  curiosity    — per-signal taste weight shifts
  crafting     — material/motif/effect affinity shifts
  emergence    — scene data for the transformation ceremony: the
                 signature first gesture of the new form

Keys are semantic and stable — `<species>.<concept>` — because
creature records persist them forever. Display names are cosmetic
registry data: they never enter persistence, so they can be refined
without migration.

VITATRIX I ships one branch per starter. The registry shape admits
the full future trees, Evu and Priz without refactoring: another
branch is another entry, nothing more.
"""

from __future__ import annotations

BRANCHES = {
    # ---------------------------------------------------------------
    # Que, edged — the decisive deepened into the resolute. Fewer,
    # harder facets; the arrow that never doubts. First to move, now
    # first by a wider margin; what it makes, it means.
    "que.edge": {
        "species": "que",
        "stage": 1,
        "name": "Qir",
        "epithet": "the edge that never doubts",
        "silhouette": {"n_outer": -2, "ring_ratio": +0.18,
                       "size_bias": +0.06},
        # hue continuity is invariant across every branch: geometry and
        # scale carry the transformation — ember was tried and read as
        # a different animal (magenta vs crimson), corrected at the gate
        "theme": "crimson",
        "baseline": {"activity": 1.12, "maneuver_cooldown": 0.72,
                     "expressiveness": 1.08},
        "motion": {"anticipation_time": 0.85, "recovery_softness": 0.8},
        "voice": {"pitch": 0.95, "tempo": 1.1, "brightness": 0.85},
        "curiosity": {"motion": 1.15, "cursor": 1.05, "window": 1.0,
                      "novel": 0.95, "pattern": 0.9, "numbers": 0.8},
        "crafting": {"materials": {"ember": 1.25, "shard": 1.0, "silk": 0.75},
                     "motifs": {"arc": 1.25, "spiral": 0.8, "lattice": 0.9},
                     "effects": {"bold": 1.3, "subtle": 0.75}},
        "emergence": {"gesture": "dart", "hold_s": 0.4},
    },
    # ---------------------------------------------------------------
    # Piv, lumened — the curious deepened into the luminous. Finer,
    # more numerous rings, an unfurling quality; the question that
    # blooms. Interest widens past what a small body should hold.
    "piv.lumen": {
        "species": "piv",
        "stage": 1,
        "name": "Pyrel",
        "epithet": "the question that blooms",
        "silhouette": {"n_outer": +4, "ring_ratio": +0.10,
                       "size_bias": +0.05},
        "theme": "arctic",
        "baseline": {"curiosity": 1.15, "activity": 1.05,
                     "maneuver_cooldown": 0.9},
        "motion": {"interest_radius": 1.15},
        "voice": {"pitch": 1.1, "tempo": 1.0, "brightness": 1.1},
        "curiosity": {"motion": 1.0, "cursor": 1.05, "window": 1.1,
                      "novel": 1.15, "pattern": 1.15, "numbers": 1.1},
        "crafting": {"materials": {"ember": 0.85, "shard": 1.05, "silk": 1.2},
                     "motifs": {"arc": 0.9, "spiral": 1.25, "lattice": 1.1},
                     "effects": {"bold": 0.85, "subtle": 1.25}},
        "emergence": {"gesture": "spiral", "hold_s": 1.2},
    },
    # ---------------------------------------------------------------
    # Glim, crowned — the theatrical deepened into the resonant.
    # Grand layered rings; the performance that holds the room. The
    # beat it holds now holds you back.
    "glim.crown": {
        "species": "glim",
        "stage": 1,
        "name": "Gald",
        "epithet": "the performance that holds the room",
        "silhouette": {"n_outer": +3, "ring_ratio": +0.14,
                       "size_bias": +0.14},
        "theme": "verdant",
        "baseline": {"expressiveness": 1.15, "anticipation": 1.1,
                     "maneuver_cooldown": 0.9},
        "motion": {"anticipation_time": 1.2, "follow_through": 1.15},
        "voice": {"pitch": 0.82, "tempo": 0.85, "brightness": 0.9},
        "curiosity": {"motion": 1.05, "cursor": 1.1, "window": 1.0,
                      "novel": 1.0, "pattern": 1.1, "numbers": 0.85},
        "crafting": {"materials": {"ember": 1.05, "shard": 0.9, "silk": 1.1},
                     "motifs": {"arc": 1.1, "spiral": 1.05, "lattice": 1.2},
                     "effects": {"bold": 1.15, "subtle": 1.0}},
        "emergence": {"gesture": "flourish", "hold_s": 2.0},
    },
}

BRANCH_KEYS = tuple(BRANCHES)


def branch_spec(key):
    """The branch definition, or None. Validates the key shape so a
    corrupt or hand-edited record degrades to base form, never crashes."""
    spec = BRANCHES.get(str(key))
    if spec is None:
        return None
    return spec


def branches_for(species_key):
    """All branches of one species, in registry order — the future
    tree of one starter. VITATRIX I: exactly one each."""
    return {k: v for k, v in BRANCHES.items()
            if v.get("species") == species_key}


def compose_silhouette(species_sil, branch_key):
    """Species ring geometry with the branch's composition applied.
    n_outer is a discrete delta (bounded to the body's stability
    envelope); the ratios compose multiplicatively. Unknown branch —
    the species silhouette unchanged."""
    out = dict(species_sil or {})
    spec = branch_spec(branch_key)
    if spec is None:
        return out
    sil = spec.get("silhouette") or {}
    try:
        out["n_outer"] = max(6, min(24, int(out.get("n_outer", 12))
                                    + int(sil.get("n_outer", 0))))
    except (TypeError, ValueError):
        pass
    for k in ("ring_ratio", "size_bias"):
        try:
            out[k] = float(out.get(k, 1.0)) + float(sil.get(k, 0.0))
            out[k] = max(0.5, min(2.2, out[k]))
        except (TypeError, ValueError):
            pass
    return out


def apply_branch_baseline(p, branch_key):
    """The evolution temperament layer — same multiplicative
    mathematics as the species layer, composed after it. Neutral for
    an unknown or unexpressed branch. Clamped into the same shared
    envelope, so evolution deepens a creature without ever breaking
    the owner's guarantees."""
    spec = branch_spec(branch_key)
    if spec is None:
        return p
    from ..creature.species import clamp_params
    for channel in ("baseline", "motion"):
        for k, m in spec.get(channel, {}).items():
            if k == "style":
                continue
            try:
                setattr(p, k, float(getattr(p, k)) * float(m))
            except (TypeError, ValueError, AttributeError):
                pass
    return clamp_params(p)


def composed_taste(species_taste, branch_key):
    """Curiosity taste: species signal weights with the branch's
    multiplicative shift — the evolved animal's lean deepens in the
    direction of its character rather than being replaced."""
    out = dict(species_taste or {})
    spec = branch_spec(branch_key)
    if spec is None:
        return out
    for k, m in (spec.get("curiosity") or {}).items():
        try:
            out[k] = max(0.25, min(2.5, float(out.get(k, 1.0)) * float(m)))
        except (TypeError, ValueError):
            pass
    return out


def composed_voice(base, branch_key):
    """Voice timbre seeds with the branch shift applied
    multiplicatively (pitch/tempo/brightness are all positive)."""
    out = dict(base or {})
    spec = branch_spec(branch_key)
    if spec is None:
        return out
    for k, m in (spec.get("voice") or {}).items():
        try:
            out[k] = max(0.4, min(2.0, float(out.get(k, 1.0)) * float(m)))
        except (TypeError, ValueError):
            pass
    return out


def composed_crafting(species_crafting, branch_key):
    """Crafting affinities: multiplicative deepening, clamped sane.
    A branch never zeroes a material the species could use — it
    leans, always."""
    out = {channel: dict(weights)
           for channel, weights in (species_crafting or {}).items()}
    spec = branch_spec(branch_key)
    if spec is None:
        return out
    for channel, weights in (spec.get("crafting") or {}).items():
        target = out.setdefault(channel, {})
        for k, m in weights.items():
            try:
                target[k] = max(0.25, min(2.5,
                                float(target.get(k, 1.0)) * float(m)))
            except (TypeError, ValueError):
                pass
    return out
