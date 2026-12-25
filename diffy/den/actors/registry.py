"""Apprentice identities — data, never code.

Same registry discipline as species and evolution forms: an apprentice
is channels composed by the shared systems — silhouette (young
geometry: small, round, few ring particles), palette, temperament
weights for the utility loop, and the fallibility signature that makes
him himself. Adding a second apprentice one day is adding an entry —
the substrate built around Zi is identity-agnostic by construction.

The selection record lives in docs/VITATRIX_P5_DECISION.md: Zi is the
reference apprentice because his fallibility is a single physical
parameter and his eagerness is legible to a passive observer — the
directive's own criteria. Lu and Bo remain documented candidates, not
entries: a name in this table is a promise to ship him.
"""

from __future__ import annotations

APPRENTICES = {
    # Zi — the eager one. Quick, excitable, vibrating with wanting to
    # help. His fallibility is physical: he overshoots (small slow
    # radius at high cruise), grabs too fast, and sometimes a piece
    # slips — the fumble rate that development slowly tames but never
    # removes, because the comedy is the man himself.
    "zi": {
        "name": "Zi",
        # young geometry — distinctly smaller than any starter, round,
        # simple. No owner should ever wonder which creature is theirs:
        # the apprentice reads as a little one at a glance.
        "actor": {"n_outer": 8, "size": 0.46, "seed": 313,
                  "ring_ratio": 1.22},
        "theme": "lagoon",
        # utility-loop temperament — weights, never scripts. High on
        # everything that means helping; low on patience.
        "temperament": {
            "eagerness": 1.0,        # scales observe/follow/assist urges
            "boldness": 0.85,        # how near he dares the companion
            "restlessness": 0.8,     # idle hop frequency, watch fidgeting
            "care": 0.3,             # inverse fumble pressure
        },
        # the physical signature: steering numbers that produce comedy
        # for free — fast cruise, tight slow radius, small overshoot
        "motion": {"cruise": 430.0, "slow_radius": 70.0,
                   "gain": 8.5, "max_accel": 5200.0,
                   "carry_cruise": 300.0},
        # carry stability: fumble chance per second at full speed on a
        # hard turn, before skill softens it. A dropped piece is never
        # an obstruction — the world already holds loose pieces — it is
        # a small disaster in a small life, immediately scrambled after.
        "fumble_rate": 0.22,
        # what he carries: a little pickaxe, too big for him, his own.
        "tool": "pickaxe",
        # development thresholds — observation mass units (seconds of
        # quality attention). Newcomer watches; the observer imitates;
        # the imitator assists.
        "stages": {"imitate_at": 20.0, "assist_at": 45.0},
    },
}


def apprentice(key):
    """The registry entry, or None for a name the future hasn't kept yet."""
    return APPRENTICES.get(key)


def species_size(key):
    """Body scale helper — the actor dict's size, defensively."""
    a = APPRENTICES[key]["actor"]
    return float(a.get("size", 0.5))
