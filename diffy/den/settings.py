"""Den settings: defaults and normalization.

The config `den` section holds gates and the chosen form only — world
state (placement, toy, meet-scene completion) lives in den.json beside
config.json. `enabled=false` must mean zero cost: no actors, no surface,
no tick work.
"""

from __future__ import annotations

DEFAULT_DEN = {
    "enabled": False,        # master gate — off means zero cost
    "open": False,           # reopen the Den on launch (persisted intent)
    "form": None,            # None | "que" | "piv" | "glim"
}

FORM_KEYS = ("que", "piv", "glim")


def normalize_den(data):
    """Coerce a loaded/hand-edited `den` section into safe values."""
    out = dict(DEFAULT_DEN)
    if not isinstance(data, dict):
        return out
    for key in ("enabled", "open"):
        if isinstance(data.get(key), bool):
            out[key] = data[key]
    form = data.get("form")
    if form in FORM_KEYS:
        out["form"] = form
    return out
