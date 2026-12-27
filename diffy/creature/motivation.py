"""Motivation — when a creature wants to make, and why.

Not a scheduler and not a mood simulator: a small honest function of
the life actually lived. The making urge grows out of shared moments —
a duet, a discovery, a homecoming — never out of time passed or
neglect. There is no punishment here and no engagement mechanic: an
unlived life simply has nothing yet to say.

Everything is readable as data: the answer carries its reasons, so the
Trust surfaces can show the why and tests can pin the exact
boundaries.
"""

from __future__ import annotations

# Moments that feed the making urge — the shared, the discovered, the
# bonded. Own-life bookkeeping (placement, adopted) does not count
# toward creative pressure: the urge is what the life HELD, not that
# it technically happened.
MEANINGFUL_KINDS = ("duet", "echo", "discovery", "game_session",
                    "bond_deepened", "homecoming", "keepsake",
                    "dream_woven")

# the first making: adoption plus one genuinely shared moment is
# enough — the creature shows early what it is. Later makings pace
# out: each new object wants its own new life first.
FIRST_MAKING_MOMENTS = 1
NEXT_MAKING_NEW_MOMENTS = 4

# expedition pacing — the owner-away signal and the bounds around it.
MIN_OWNER_IDLE_S = 900.0         # fifteen minutes gone before it commutes
EXPEDITION_COOLDOWN_S = 5400.0   # and never more than one trip per ninety


def meaningful_moments(counts):
    """The census of a lived life, filtered to what creation feeds
    on. counts is the experience book's kind census."""
    return sum(int((counts or {}).get(k, 0)) for k in MEANINGFUL_KINDS)


def making_context(book, cfg, inventions):
    """A common census for the closed bench and the physical build.

    Counts are cumulative. Only the positive change *per permitted kind*
    since the latest design can be a new influence. An unavailable source
    must neither cancel another kind nor reappear in the creation story.
    """
    from .profile import permitted_kind
    from ..experience.model import KINDS
    counts = {}
    if book is not None and book.enabled:
        counts = {k: book.count(k) for k in KINDS if book.count(k) and permitted_kind(k, cfg)}
    records = [i.get("created", {}) if isinstance(i, dict) else i.created
               for i in inventions]
    previous = max(reversed(records), key=lambda r: r.get("t", 0.), default={})
    # A temporarily disabled source can be absent from the latest design.
    # Re-enabling it must not recycle moments already used on an older one.
    baseline = {}
    for record in records:
        for kind, total in (record.get("inspiration") or {}).items():
            baseline[kind] = max(total, baseline.get(kind, 0))
    changes = {k: counts[k] - baseline.get(k, 0) for k in MEANINGFUL_KINDS
               if counts.get(k, 0) > baseline.get(k, 0)}
    return counts, changes, previous.get("t", 0.)


def making_readiness(*, adopted, counts, materials, history,
                     moments_at_last_make=None):
    """Whether the urge to make is live, and the why as data.

    adopted:     an identity exists — creation follows identity
    counts:      the experience census
    materials:   loose pieces physically on the bench
    history:     count of inventions already standing
    moments_at_last_make: meaningful-moment census at the previous
                 making; None before the first. The gap between then
                 and now is the new life the next object asks for.
    """
    if not adopted:
        return {"ready": False, "urge": 0.0, "why": "no identity yet"}
    if materials < 3:
        return {"ready": False, "urge": 0.0,
                "why": "the bench is bare — nothing to build with"}
    moments = meaningful_moments(counts)
    if not history:
        need = FIRST_MAKING_MOMENTS
        have = moments
        if have >= need:
            return {"ready": True, "urge": 1.0,
                    "why": "a first thing waiting to exist",
                    "moments": moments}
        return {"ready": False, "urge": have / max(1, need),
                "why": "nothing shared yet", "moments": moments}
    # later makings: the gap since the last creation is what counts
    since = moments if moments_at_last_make is None else \
        max(0, moments - moments_at_last_make)
    if since >= NEXT_MAKING_NEW_MOMENTS:
        return {"ready": True, "urge": 1.0,
                "why": "enough new life gathered for another",
                "moments": moments, "since_last": since}
    return {"ready": False, "urge": since / NEXT_MAKING_NEW_MOMENTS,
            "why": "still gathering", "moments": moments,
            "since_last": since}


def expedition_ready(readiness, *, idle_s, since_last_expedition,
                     first_expedition=True):
    """The urge is live — is now the time? The owner is honestly away
    (idle past the threshold), and expeditions pace themselves: one
    trip, then a long quiet. First trips ignore the cooldown — there
    is no last trip to pace against."""
    if not readiness.get("ready"):
        return False
    if idle_s < MIN_OWNER_IDLE_S:
        return False
    if not first_expedition and \
            since_last_expedition < EXPEDITION_COOLDOWN_S:
        return False
    return True
