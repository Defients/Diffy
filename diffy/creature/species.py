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
  baseline     — behavior-parameter seeds applied UNDER the owner's
                 configuration. The precedence contract is load-bearing:

      species baseline  →  personality preset / user knobs
                        →  quick-mode overlay  →  den form overlay

                 The owner is always sovereign: a knob the user set
                 wins over a species seed. Species differences live
                 most strongly in the channels the knobs do not own —
                 timing, silhouette, voice, curiosity taste, maneuver
                 mix — so a playful Piv and a playful Glim remain
                 visibly different animals.
  curiosity    — per-signal taste weights for the curiosity engine
  motion       — anticipation-style seeds (read as motion overrides,
                 never written into the user's motion config)
  voice        — timbre seeds for the procedural voice
  crafting     — material/motif affinities that bias creation later

The numbers deliberately echo the Den form temperaments — form Que and
species Que must feel like the same animal, because they are. The Den
forms remain non-destructive presentation overlays; species baselines
are who the creature IS. (Phase 1 reconciles cast.py to derive from
this registry instead of duplicating the temperament table.)
"""

from __future__ import annotations

SPECIES = {
    "que": {
        "name": "Que",
        "blurb": "decisive — the first to move, and means to finish",
        "silhouette": {"n_outer": 10, "size_bias": 1.05},
        "reaction_s": 0.35,
        "theme": "crimson",
        "baseline": {
            "activity": 0.85, "expressiveness": 0.82,
            "maneuver_cooldown": 3.2,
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
        "silhouette": {"n_outer": 14, "size_bias": 0.9},
        "reaction_s": 1.1,
        "theme": "arctic",
        "baseline": {
            "curiosity": 0.95, "activity": 0.5,
            "maneuver_cooldown": 8.5, "preferred_distance": 200.0,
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
        "silhouette": {"n_outer": 12, "size_bias": 1.0},
        "reaction_s": 2.0,
        "theme": "verdant",
        "baseline": {
            "expressiveness": 0.95, "anticipation": 1.0,
            "activity": 0.6, "maneuver_cooldown": 11.0,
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
    """Apply a species' baseline seeds onto a Params-like object, in
    place. This is the BOTTOM layer of the precedence stack: call it
    before the owner's personality/config values are applied, so the
    owner always wins. Unknown keys are a no-op; a None species is the
    pre-adoption creature and changes nothing."""
    spec = species_spec(species_key)
    if spec is None:
        return p
    for k, v in spec.get("baseline", {}).items():
        try:
            setattr(p, k, float(v))
        except (TypeError, ValueError, AttributeError):
            pass
    return clamp_params(p)
