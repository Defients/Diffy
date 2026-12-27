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

from ..creature.species import SPECIES

# The miniature actors have their own calibrated geometry and seeds.
# Changing their particle counts also changes the simulated spark contact.
# Palette and response timing follow the same registry as the comparison.
def _form(key, count, scale, seed):
    spec = SPECIES[key]
    return {
        "name": spec["name"], "theme": spec["theme"], "blurb": spec["blurb"],
        "size": spec["silhouette"]["size_bias"], "reaction_s": spec["reaction_s"],
        "actor": {"n_outer": count, "size": scale, "seed": seed},
    }


FORMS = {
    "que": _form("que", 10, .66, 71),
    "piv": _form("piv", 14, .58, 73),
    "glim": _form("glim", 12, .62, 79),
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
