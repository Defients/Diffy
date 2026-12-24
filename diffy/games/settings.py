"""Game commentary defaults — off until the user opts in."""

DEFAULT_GAMES = {
    "enabled": False,
    "live_data": True,          # League loopback feed while a match is in front
    "hud": True,                # click-through ticker pinned to the game screen
    "chatty": "normal",         # quiet | normal | lively
}


def normalize_games(data):
    out = dict(DEFAULT_GAMES)
    if isinstance(data, dict):
        for key in ("enabled", "live_data", "hud"):
            if isinstance(data.get(key), bool):
                out[key] = data[key]
        if data.get("chatty") in ("quiet", "normal", "lively"):
            out["chatty"] = data["chatty"]
    return out
