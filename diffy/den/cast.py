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
        "params_set": {
            "activity": 0.85,
            "expressiveness": 0.82,
            "maneuver_cooldown": 3.2,
        },
        "params_mult": {
            # decisive reads as minimal wind-up: the lean is short, the
            # commit is quick — the same knobs the motion styles use
            "anticipation_time": 0.72,
            "recovery_softness": 0.8,
        },
        "actor": {"n_outer": 10, "size": 0.66, "seed": 71},
    },
    "piv": {
        "name": "Piv",
        "theme": "arctic",
        "blurb": "curious — follows the odd detail wherever it goes",
        "size": 0.9,
        "reaction_s": 1.1,
        "params_set": {
            "curiosity": 0.95,
            "activity": 0.5,
            "maneuver_cooldown": 8.5,
            "preferred_distance": 200.0,
        },
        "params_mult": {
            "interest_radius": 1.25,
        },
        "actor": {"n_outer": 14, "size": 0.58, "seed": 73},
    },
    "glim": {
        "name": "Glim",
        "theme": "verdant",
        "blurb": "theatrical — holds the beat, then the flourish",
        "size": 1.0,
        "reaction_s": 2.0,
        "params_set": {
            "expressiveness": 0.95,
            "anticipation": 1.0,
            "activity": 0.6,
            "maneuver_cooldown": 11.0,
        },
        "params_mult": {
            "anticipation_time": 1.35,
            "follow_through": 1.3,
        },
        "actor": {"n_outer": 12, "size": 0.62, "seed": 79},
    },
}

FORM_KEYS = tuple(FORMS)

# Bounds mirrored from config.apply_quick_mode_overlay so a stacked
# personality x quick-mode x form combination clamps into the same
# documented envelope instead of producing nonsense.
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


def apply_form_overlay(p, form_key):
    """Apply a form's temperament overlay onto a live Params object, in
    place. Pure attribute access — the persisted config keeps the
    user's real personality/motion values untouched, so clearing the
    form restores them verbatim. Unknown keys are a no-op."""
    spec = FORMS.get(str(form_key))
    if spec is None:
        return p
    for k, m in spec.get("params_mult", {}).items():
        try:
            setattr(p, k, float(getattr(p, k)) * float(m))
        except (TypeError, ValueError, AttributeError):
            pass
    for k, v in spec.get("params_set", {}).items():
        try:
            setattr(p, k, v)
        except AttributeError:
            pass
    for k, lo, hi in _CLAMPS:
        try:
            v = float(getattr(p, k))
            setattr(p, k, min(max(v, lo), hi))
        except (TypeError, ValueError, AttributeError):
            pass
    return p


def form_motion_style(form_key):
    """The motion-style label a form reads as — used for the style
    field only; the live knobs above are what actually drive motion."""
    return {"que": "natural", "piv": "expressive",
            "glim": "theatrical"}.get(str(form_key), "expressive")
