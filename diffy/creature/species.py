"""The species registry — what being a Que, a Piv or a Glim means.

Species are compositional, not presentational: each definition is a set
of channels, every one of them independently applied, so a species can
grow new expressions (evolution branches, forms, motifs) without the
definition shape changing.

Channels:
  silhouette   — body geometry seeds (ring count, size bias) that make
                 a species readable at arm's length before any colour
  reaction_s   — the species' signature latency before answering a
                 stimulus: decisive, curious or theatrical timing
  theme        — palette affinity (the owner can always override;
                 lock_colors stays sovereign)
  baseline     — behavior temperament as multipliers around neutral
                 1.0, composed ON TOP of the owner's configuration.
                 The precedence contract is load-bearing:

      owner settings → adopted species or preview → earned form
                     → experience drift → quick mode

                 The owner is always sovereign in the sense that
                 matters: multiplicative scaling preserves the owner's
                 ordering and extremes exactly (zero stays zero), while
                 species temperament stays visible in every channel —
                 so a playful Piv and a playful Glim remain visibly
                 different animals.
  curiosity    — per-signal taste weights for the curiosity engine
  motion       — anticipation-style seeds (read as motion overrides,
                 never written into the user's motion config)
  voice        — timbre seeds for the procedural voice
  crafting     — material/motif affinities that bias creation later

The Den cast, Nest demonstration and reversible desktop preview all
use these definitions. A trial never writes an adopted species.
"""

from __future__ import annotations

SPECIES = {
    "que": {
        "name": "Que",
        "blurb": "decisive — the first to move, and means to finish",
        "silhouette": {"n_outer": 8, "size_bias": 1.05, "ring_ratio": 1.35},
        "reaction_s": 0.35,
        "theme": "crimson",
        "baseline": {
            "activity": 1.25, "expressiveness": 1.1,
            "maneuver_cooldown": 0.55,
        },
        "curiosity": {"motion": 1.2, "cursor": 1.1, "window": 0.9,
                      "novel": 1.0, "pattern": 0.8, "numbers": 0.7},
        "motion": {"style": "natural", "anticipation_time": 0.72,
                   "recovery_softness": 0.8},
        "voice": {"pitch": 1.1, "tempo": 1.15, "brightness": 0.7},
        "crafting": {"materials": {"ember": 1.2, "shard": 1.0, "silk": 0.8},
                     "motifs": {"arc": 1.2, "spiral": 0.8, "lattice": 0.9},
                     "effects": {"bold": 1.2, "subtle": 0.8}},
    },
    "piv": {
        "name": "Piv",
        "blurb": "curious — follows the odd detail wherever it goes",
        "silhouette": {"n_outer": 15, "size_bias": 0.85, "ring_ratio": 1.06},
        "reaction_s": 1.1,
        "theme": "arctic",
        "baseline": {
            "curiosity": 1.3, "activity": 0.85,
            "maneuver_cooldown": 1.3, "preferred_distance": 1.25,
        },
        "curiosity": {"motion": 0.9, "cursor": 1.0, "window": 1.1,
                      "novel": 1.3, "pattern": 1.2, "numbers": 1.2},
        "motion": {"style": "expressive", "interest_radius": 1.25},
        "voice": {"pitch": 1.25, "tempo": 1.0, "brightness": 0.9},
        "crafting": {"materials": {"ember": 0.8, "shard": 1.1, "silk": 1.2},
                     "motifs": {"arc": 0.9, "spiral": 1.3, "lattice": 1.1},
                     "effects": {"bold": 0.8, "subtle": 1.3}},
    },
    "glim": {
        "name": "Glim",
        "blurb": "theatrical — holds the beat, then the flourish",
        "silhouette": {"n_outer": 13, "size_bias": 1.14, "ring_ratio": 1.22},
        "reaction_s": 2.0,
        "theme": "verdant",
        "baseline": {
            "expressiveness": 1.2, "anticipation": 1.2,
            "activity": 0.95, "maneuver_cooldown": 1.5,
        },
        "curiosity": {"motion": 1.0, "cursor": 1.1, "window": 1.0,
                      "novel": 1.0, "pattern": 1.1, "numbers": 0.8},
        "motion": {"style": "theatrical", "anticipation_time": 1.35,
                   "follow_through": 1.3},
        "voice": {"pitch": 0.9, "tempo": 0.85, "brightness": 0.8},
        "crafting": {"materials": {"ember": 1.0, "shard": 0.9, "silk": 1.1},
                     "motifs": {"arc": 1.1, "spiral": 1.0, "lattice": 1.2},
                     "effects": {"bold": 1.1, "subtle": 1.0}},
    },
}

SPECIES_KEYS = tuple(SPECIES)


def species_spec(key):
    return SPECIES.get(str(key))


def active_species(cfg, creature):
    """The chosen resident wins over any surviving costume in an old save."""
    chosen = getattr(creature, "species", None)
    if chosen in SPECIES:
        return chosen
    if cfg.get("den.enabled", False):
        preview = cfg.get("den.form")
        if preview in SPECIES_KEYS:
            return preview
    return None


def body_params(key, branch=None, *, count=13, radius=31.):
    """Shared starter silhouette. Explicit particle counts retain precedence."""
    from ..evolution.forms import compose_silhouette
    from ..sim.body import BodyParams
    spec = species_spec(key)
    sil = compose_silhouette(spec["silhouette"], branch) if spec else {}
    base = radius * float(sil.get("size_bias", 1.0))
    return BodyParams(
        n_outer=max(6, int(sil.get("n_outer", 12)) if count == 13 else count - 1),
        ring_radius=base * (float(sil.get("ring_ratio", 1.13)) if count == 13 else 1.13),
        core_radius=base * .65, outer_radius=base * .48)


def channels(key, branch=None):
    """Fresh sound and attention weights. Never mutate the registries."""
    from ..evolution.forms import branch_spec, composed_taste, composed_voice
    spec = species_spec(key)
    if not spec:
        return {}, {}
    if (branch_spec(branch) or {}).get("species") != key:
        branch = None
    return (composed_voice(spec["voice"], branch),
            composed_taste(spec["curiosity"], branch))


# Bounds mirrored from config.apply_quick_mode_overlay — every overlay
# layer clamps into the same documented envelope.
_CLAMPS = (("activity", 0.0, 1.0), ("curiosity", 0.0, 1.0),
           ("shyness", 0.0, 1.0), ("expressiveness", 0.0, 1.0),
           ("maneuver_cooldown", 0.5, 600.0),
           ("interest_radius", 40.0, 2000.0),
           ("scare_radius", 20.0, 1000.0),
           ("preferred_distance", 20.0, 1000.0),
           ("rest_after_idle", 2.0, 3600.0),
           ("anticipation", 0.0, 1.0),
           ("anticipation_time", 0.3, 2.5),
           ("follow_through", 0.0, 1.5),
           ("recovery_softness", 0.0, 1.0))


def clamp_params(p):
    for k, lo, hi in _CLAMPS:
        try:
            v = float(getattr(p, k))
            setattr(p, k, min(max(v, lo), hi))
        except (TypeError, ValueError, AttributeError):
            pass
    return p


def apply_species_baseline(p, species_key):
    """Apply a species' temperament onto a Params-like object, in place.

    Multiplicative composition, neutral 1.0: the species layer scales
    what the owner configured rather than replacing it, so a playful Piv
    and a playful Glim remain visibly different animals while the
    owner's ordering survives intact — low stays low, zero stays zero,
    and the shared clamp envelope can never be exceeded. Both the
    `baseline` and `motion` channels apply here; voice, curiosity taste
    and crafting wire to their own subsystems. Unknown keys and a None
    species are a no-op — the pre-adoption creature is exactly the
    neutral animal it always was."""
    spec = species_spec(species_key)
    if spec is None:
        return p
    for channel in ("baseline", "motion"):
        for k, m in spec.get(channel, {}).items():
            if k == "style":
                continue        # style is a label, not a scalar
            try:
                setattr(p, k, float(getattr(p, k)) * float(m))
            except (TypeError, ValueError, AttributeError):
                pass
    return clamp_params(p)
