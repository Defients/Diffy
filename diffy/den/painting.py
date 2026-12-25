"""Memory painting v1 — what a crystallized moment looks like.

The texture of a keepsake is derived, never invented: the same moment
always paints the same small composition. Two sources of geometry, in
priority order:

1. the traded contour itself, when the moment carries one — the line
   the owner's hand drew, compressed into the object's small frame.
   This is the treasury made visible a second time (the constellation
   vessel was the first), and it is the emotional center of the
   feature: the keepsake of a duet literally bears the duet.
2. a sigil-form arrangement seeded by the entry's signature for every
   other kind — rings for homecomings, a scatter constellation for
   discoveries, a sundial arc for game sessions — kin to the glass
   impressions vocabulary, but physical, persistent, and small.

Color is the moment's own warmth: each kind carries a base hue, and
the entry signature nudges it within a bounded band so two rings are
never quite the same rings. No randomness anywhere — the entry id and
signature are the entire seed.
"""

from __future__ import annotations

import hashlib
import math


# kind -> (form, base hue rgb, warmth)
_FORMS = {
    "duet": ("contour", (0.62, 0.58, 1.00), 0.55),
    "homecoming": ("rings", (1.00, 0.78, 0.45), 0.65),
    "discovery": ("scatter", (0.55, 0.80, 0.95), 0.40),
    "game_session": ("sundial", (0.95, 0.65, 0.35), 0.50),
}
_FALLBACK = ("rings", (0.65, 0.60, 1.00), 0.45)


def _seed_of(entry):
    """A stable integer from the entry's own identity — the whole of
    the deterministic variation budget."""
    try:
        basis = "%s:%s" % (entry.get("id"), entry.get("sig"))
    except Exception:
        basis = "keepsake"
    digest = hashlib.sha256(basis.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "little")


def _nudge_hue(base, seed):
    """Bounded hue variation — the family resemblance holds, the
    individual differs. Rotation in a small band, channels pinned to
    the unit interval."""
    shift = ((seed % 100) / 100.0 - 0.5) * 0.14     # ±0.07 per channel
    out = []
    for i, c in enumerate(base):
        wobble = shift * (1.0 if i != 1 else -0.6)  # green counter-moves
        out.append(round(min(1.0, max(0.15, c + wobble)), 3))
    return out


def _compress_contour(pts, extent=0.7):
    """The traded line fitted into the object's frame — unit-square
    points scaled to the keepsake's small extent, centered. Already
    normalized by the treasury; this is pure scaling."""
    if not pts:
        return None
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    span = max(max(abs(p[0] - cx), abs(p[1] - cy)) for p in pts) or 1.0
    scale = (extent * 0.5) / span
    return [[round((p[0] - cx) * scale, 3),
             round((p[1] - cy) * scale, 3)] for p in pts]


def _arrangement(form, seed, count=7):
    """Sigil-form point arrangements for moments without a contour —
    deterministic constellations in miniature. Seven points, a number
    small enough to read as one gesture."""
    pts = []
    if form == "rings":
        # two concentric broken rings — the shape of returning
        for i in range(count):
            inner = i < count // 2
            idx = i if inner else i - count // 2
            n = (count // 2) if inner else (count - count // 2)
            ang = (idx / max(1, n)) * 6.2832 + (seed % 7) * 0.11
            r = 0.16 if inner else 0.30
            pts.append([round(r * math.cos(ang), 3), round(r * math.sin(ang), 3)])
    elif form == "scatter":
        # a little constellation — the shape of noticing
        for i in range(count):
            h = (seed >> (i * 3)) & 0x3FF
            ang = (h / 1024.0) * 6.2832
            r = 0.08 + 0.22 * (((seed >> (i * 2)) & 0xF) / 15.0)
            pts.append([round(r * math.cos(ang), 3), round(r * math.sin(ang), 3)])
    else:
        # sundial — an arc with a center, the shape of time shared
        pts.append([0.0, 0.0])
        for i in range(count - 1):
            ang = -0.5 + (i / max(1, count - 2)) * 4.0 + (seed % 5) * 0.05
            pts.append([round(0.28 * math.cos(ang), 3),
                        round(0.28 * math.sin(ang), 3)])
    return pts


def paint(entry, treasury_pts=None):
    """The texture descriptor for one moment's keepsake.

    entry: the experience row (kind/id/sig/refs).
    treasury_pts: the normalized contour points when the entry's motif
    key resolves in the treasury, else None — the caller does the
    lookup because the treasury is the book's, not the painting's.

    Returns the composition dict that persists on the keepsake:
    form/hue/warmth plus points in the object's local frame. Pure —
    same entry, same painting, forever."""
    if not isinstance(entry, dict):
        return {}
    kind = entry.get("kind")
    form, hue, warmth = _FORMS.get(kind, _FALLBACK)
    seed = _seed_of(entry)
    # a traded line always paints as itself, whatever the form table
    # says — the contour form only exists for moments that carry one
    pts = None
    if treasury_pts:
        form = "contour"
        pts = _compress_contour(treasury_pts)
    if pts is None:
        pts = _arrangement(form, seed)
    return {"form": form,
            "hue": _nudge_hue(hue, seed),
            "warmth": round(warmth + ((seed % 40) / 40.0 - 0.5) * 0.1, 3),
            "points": pts}
