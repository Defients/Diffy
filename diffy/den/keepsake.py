"""Keepsakes — shared moments made physical.

A keepsake is not built and not designed. When a moment between the
creature and its owner is strong enough, the memory of it can
crystallize into a small persistent object in the den — pressed out
of the moment the next time the creature is home and quiet.

Ontology, kept honest:

- inventions are conceived and constructed from materials; keepsakes
  precipitate from experience. They consume nothing and are never
  planned.
- one moment yields at most one keepsake, ever — the experience
  entry's id is the uniqueness key, so duplication is structurally
  impossible rather than merely unlikely.
- crystallization is rare by construction: a cooldown between
  pressings, a bounded total, and eligibility thresholds that most
  moments honestly fail.

Eligibility is a pure function of the entry itself — the same entry
always answers the same way, so replays are deterministic and the
logic is testable without a creature, a den, or a clock.
"""

from __future__ import annotations

import math

# ------------------------------------------------------------- bounds
# Rare and precious, never a crowd. The cooldown is long enough that
# even a rich shared life produces keepsakes at the pace of small
# anniversaries, not loot drops. The first keepsake of a life is
# exempt from the cooldown — the first time memory becomes physical
# should not wait for a timer that has never run.
KEEPSAKE_CD_S = 20.0 * 3600.0       # at most one pressing per 20 h
MAX_KEEPSAKES = 12                  # the shelf is finite
GAME_MIN_MINUTES = 45.0             # a real shared evening, not a login


# ------------------------------------------------------- eligibility
def qualifies(entry):
    """Whether one experience entry can crystallize. Pure: same entry,
    same answer, no clock, no rng.

    The thresholds are the meaning filter. A duet qualifies only when
    a line was actually traded — the contour is the keepsake's texture
    and a duet without one was proximity, not exchange. Discoveries
    qualify only as firsts (already milestone tier by the book's own
    rule), so routine noticings stay episodic. Homecomings qualify
    unconditionally — the latch upstream already makes them rare.
    Game sessions need the length of a shared evening.
    """
    if not isinstance(entry, dict):
        return False
    kind = entry.get("kind")
    refs = entry.get("refs") or {}
    if kind == "duet":
        return bool(refs.get("motif"))
    if kind == "homecoming":
        return True
    if kind == "discovery":
        return entry.get("tier") == "milestone" or bool(refs.get("first"))
    if kind == "game_session":
        try:
            return float(refs.get("minutes", 0.0)) >= GAME_MIN_MINUTES
        except (TypeError, ValueError):
            return False
    return False


def crystallized_ids(keepsakes):
    """The set of experience entry ids already crystallized — the
    duplication guard, derived rather than stored separately."""
    out = set()
    for k in keepsakes or ():
        origin = getattr(k, "origin", None) or (
            k.get("origin") if isinstance(k, dict) else None) or {}
        eid = origin.get("entry_id")
        if eid is not None:
            out.add(int(eid))
    return out


def next_candidate(entries, keepsakes, *, now, last_born=None,
                   released=()):
    """The oldest eligible moment not yet crystallized, or None.

    entries: the experience book's entry rows (dicts with id/kind/
    tier/refs/t). Honors the total cap, the one-per-moment rule, and
    the cooldown — with the life's-first-keepsake exemption. Pure
    selection: no mutation, no randomness; ties impossible because
    entry ids are monotonic.
    """
    if len(keepsakes or ()) >= MAX_KEEPSAKES:
        return None
    done = crystallized_ids(keepsakes)
    # released moments never crystallize again — the owner let the
    # object go, and re-pressing what was let go is not memory,
    # it is a haunting
    try:
        done |= {int(x) for x in released or ()}
    except (TypeError, ValueError):
        pass
    if done and last_born is not None:
        try:
            if float(now) - float(last_born) < KEEPSAKE_CD_S:
                return None
        except (TypeError, ValueError):
            return None
    eligible = []
    for e in entries or ():
        if not isinstance(e, dict):
            continue
        try:
            eid = int(e.get("id"))
        except (TypeError, ValueError):
            continue
        if eid in done:
            continue
        if qualifies(e):
            eligible.append((eid, float(e.get("t") or 0.0), e))
    if not eligible:
        return None
    eligible.sort(key=lambda row: (row[1], row[0]))   # oldest first
    return eligible[0][2]


# ------------------------------------------------------- the object
class Keepsake:
    """One crystallized moment — small, heavy, still. It does not
    scoot like a toy piece: memory objects rest where they are set.
    Interaction is proximity-fed glow, like the constellation vessel —
    company warms it; nothing else is needed."""

    __slots__ = ("kid", "origin", "texture", "x", "y", "born",
                 "glow", "shown")

    def __init__(self, kid, origin, texture, x, y, born):
        self.kid = str(kid)
        self.origin = dict(origin or {})      # kind/entry_id/t — the moment
        self.texture = dict(texture or {})    # memory-painted composition
        self.x = float(x)
        self.y = float(y)
        self.born = float(born or 0.0)
        self.glow = 0.0                       # session warmth, never persisted
        self.shown = False                    # pointed out yet? persisted

    def fx(self, now):
        """Renderer channels — the same descriptor convention the
        inventions use, so the renderer never needs the den's clock."""
        tex = self.texture
        return {"glow": min(1.0, self.glow),
                "drift": (now % 1000.0),
                "warmth": float(tex.get("warmth", 0.4)),
                "form": tex.get("form", "rings"),
                "hue": list(tex.get("hue") or (0.65, 0.6, 1.0)),
                "points": tex.get("points")}

    def to_dict(self):
        return {"kid": self.kid, "origin": dict(self.origin),
                "texture": dict(self.texture),
                "x": round(self.x, 1), "y": round(self.y, 1),
                "born": round(self.born, 1),
                "shown": bool(self.shown)}

    @classmethod
    def from_row(cls, row):
        clean = clean_keepsake(row)
        if clean is None:
            return None
        k = cls(clean["kid"], clean["origin"], clean["texture"],
                clean["x"], clean["y"], clean["born"])
        k.shown = bool(clean.get("shown"))
        return k


def clean_keepsake(row):
    """Defensive reader — a hand-edited or corrupt row degrades to
    None rather than poisoning the world. Positions clamp into the
    room at load time by the caller, which knows the dimensions."""
    if not isinstance(row, dict):
        return None
    origin = row.get("origin")
    if not isinstance(origin, dict) or origin.get("entry_id") is None:
        return None
    try:
        x = float(row.get("x"))
        y = float(row.get("y"))
        born = float(row.get("born", 0.0))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(born)):
        return None
    texture = row.get("texture")
    if not isinstance(texture, dict):
        texture = {}
    return {"kid": str(row.get("kid") or "keepsake"),
            "origin": dict(origin), "texture": texture,
            "x": x, "y": y, "born": born,
            "shown": bool(row.get("shown"))}
