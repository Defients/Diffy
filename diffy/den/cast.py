"""The cast — Que, Piv and Glim as form definitions and meet-scene actors.

A *form* is presentation and temperament, never identity: palette key,
non-destructive Params overlay (the quick-mode pattern — config never
sees it), size scale and a reaction-timing signature. Applying or
clearing a form rewrites nothing the user configured.

An *actor* is a lightweight preview creature used only inside the meet
scene: distinct silhouette (ring count/scale), theme and motion rhythm.
Actors are never the companion and never persist.
"""

from __future__ import annotations

FORMS = {
    "que": {
        "name": "Que",
        "theme": "crimson",
        "blurb": "decisive — the first to move, and means to finish",
        "size": 1.05,
        "reaction_s": 0.35,
        "actor": {"n_outer": 10, "size": 0.66, "seed": 71},
    },
    "piv": {
        "name": "Piv",
        "theme": "arctic",
        "blurb": "curious — follows the odd detail wherever it goes",
        "size": 0.9,
        "reaction_s": 1.1,
        "actor": {"n_outer": 14, "size": 0.58, "seed": 73},
    },
    "glim": {
        "name": "Glim",
        "theme": "verdant",
        "blurb": "theatrical — holds the beat, then the flourish",
        "size": 1.0,
        "reaction_s": 2.0,
        "actor": {"n_outer": 12, "size": 0.62, "seed": 79},
    },
}

FORM_KEYS = tuple(FORMS)

def apply_form_overlay(p, form_key):
    """Apply a form's temperament overlay onto a live Params object, in
    place. Since VITATRIX Phase 1 this is an adapter onto the species
    registry — form Que and species Que are the same animal because they
    are the same numbers. Multiplicative composition: the overlay scales
    the owner's configured personality rather than replacing it, and
    clearing the form restores every configured value verbatim.
    Unknown keys are a no-op."""
    if str(form_key) not in FORMS:
        return p
    from ..creature.species import apply_species_baseline
    return apply_species_baseline(p, form_key)


def form_motion_style(form_key):
    """The motion-style label a form reads as — used for the style
    field only; the live knobs above are what actually drive motion."""
    return {"que": "natural", "piv": "expressive",
            "glim": "theatrical"}.get(str(form_key), "expressive")
