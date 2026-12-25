"""Experience memory defaults — on, because it is the creature's own
memory of its own life. It never widens what the creature may observe:
every permission-inherited kind is gated both at the feed site and
again inside the book itself (VITATRIX amendment 3)."""

DEFAULT_EXPERIENCE = {
    "enabled": True,         # the autobiographical record itself
    "persist": True,         # experience.json writes; off = session-only
}


def normalize_experience(data):
    out = dict(DEFAULT_EXPERIENCE)
    if isinstance(data, dict):
        for key in out:
            if isinstance(data.get(key), bool):
                out[key] = data[key]
    return out
