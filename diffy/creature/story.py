"""Creation stories — why this thing exists, in plain words.

Every invention carries its creation record: when, by whom, at what
bond, fed by which kinds of moments. The story is deterministic
template prose over exactly that data — no invention of detail, no
false precision, no LLM required. Where the record is silent the
story says less; it never embellishes.

The templates are keyed by the invention's own data, so the same
object always tells the same story.
"""

from __future__ import annotations

# moment-kind phrasing — machine tokens become honest little phrases.
# Nothing here names content (game titles, what was discovered): the
# kinds themselves are all the story is allowed to know.
_KIND_PHRASES = {
    "duet": "the lines you traded back and forth",
    "echo": "the calls it answered",
    "discovery": "something it found worth noticing",
    "game_session": "the hours alongside your games",
    "bond_deepened": "how close you had grown",
    "homecoming": "the times you came back",
    "keepsake": "a moment it kept",
    "dream_woven": "a dream it wove",
    "pet": "the gentle hands",
}


def _inspiration_phrase(inspiration):
    """The dominant feed of the making, honestly ranked. Returns None
    when the record holds nothing — the story then simply skips the
    why."""
    if not inspiration:
        return None
    ranked = sorted(
        ((k, v) for k, v in inspiration.items()
         if k in _KIND_PHRASES and v),
        key=lambda kv: -kv[1])
    if not ranked:
        return None
    top = ranked[0][0]
    return _KIND_PHRASES[top]


def _material_phrase(materials):
    total = sum((materials or {}).values())
    if not total:
        return None
    parts = []
    for kind, count in sorted(materials.items(), key=lambda kv: -kv[1]):
        share = count / total
        # thresholds honest to the small-numbers reality: a triad is
        # 1/3 steps, so a third of the make is a real presence and a
        # half is a majority
        if kind == "ember" and share >= 0.3:
            parts.append("warm at the heart")
        elif kind == "silk" and share >= 0.3:
            parts.append("soft-edged")
        elif kind == "shard" and share >= 0.5:
            parts.append("mostly crystal")
    return ", ".join(parts) if parts else None


def _motif_phrase(motif):
    if not isinstance(motif, dict):
        return None
    if motif.get("type") == "traded" and motif.get("key"):
        return "carrying a line your hand once drew"
    primitive = motif.get("type")
    if primitive in ("arc", "spiral", "lattice"):
        return {"arc": "in the sweeping fashion",
                "spiral": "in the turning fashion",
                "lattice": "in the woven fashion"}[primitive]
    return None


def _time_phrase(created_t, adoption_t=None, now=None):
    """How long into the life the making happened — relative, never
    timestamps. Falls back gracefully when dates are missing."""
    if not created_t:
        return None
    if adoption_t:
        days = (created_t - adoption_t) / 86400.0
        if days < 1.0:
            return "on its first day"
        if days < 7:
            return "in its first week"
        if days < 30:
            return "in its first month"
        return "%d months into its life" % max(1, int(days / 30))
    return None


def creation_story(invention_row, *, creature_name=None, adoption_t=None):
    """One object's story as a short string, or None when there is no
    creation record at all (a pre-VITATRIX machine — its story predates
    memory, and the honest telling is silence).

    invention_row: the invention dict as persisted (created/materials/
    motif/blueprint).
    """
    created = invention_row.get("created") or {}
    if not created.get("t"):
        return None
    species = created.get("species")
    name = creature_name or "the creature"
    # "Wren the glim" when the owner has named it; just "Piv" when the
    # name IS the species — the creature hasn't been renamed, and the
    # doubling reads like a stutter
    if species and species.lower() not in (name or "").lower():
        who = "%s the %s" % (name, species)
    else:
        who = name
    when = _time_phrase(created.get("t"), adoption_t)
    why = _inspiration_phrase(created.get("inspiration"))
    material = _material_phrase(invention_row.get("materials"))
    motif = _motif_phrase(invention_row.get("motif"))

    # compose: every clause optional, none invented
    opening = "Made"
    if when:
        opening += " " + when
    opening += " by " + who
    if why:
        opening += ", after %s." % why
    else:
        opening += "."
    extras = []
    if material and motif:
        extras.append("%s, %s" % (material, motif))
    elif material:
        extras.append(material.capitalize())
    elif motif:
        extras.append(motif.capitalize())
    if extras:
        return opening + " " + extras[0][0].upper() + \
            extras[0][1:] + "."
    return opening


def age_phrase(created_t, now):
    """'three days old' — for the room's own telling of how long a
    thing has stood. Honest rounding, no false precision."""
    if not created_t or not now or now < created_t:
        return None
    days = int((now - created_t) / 86400.0)
    if days < 1:
        return "made today"
    if days == 1:
        return "a day old"
    if days < 30:
        return "%d days old" % days
    months = days // 30
    return "%d month%s old" % (months, "s" if months != 1 else "")
