"""Awareness, journal, and commentary defaults. Off until the user opts in."""

DEFAULT_DIFFY = {
    "schema": 1,
    "onboarded": False,
    "speech": False,
    "journal_enabled": False,
    "journal_days": 14,
    "commentary": "occasional",  # rare | occasional | often
    "reaction": 0.65,            # 0..1 gesture strength
    "intrusion": "normal",       # quiet | normal | lively
    "paused": False,
    "permissions": {
        "app_activity": False,
        "idle_state": False,
    },
    "tuning": {
        "curiosity": 0,
        "mischief": 0,
        "playfulness": 0,
        "chattiness": 0,
        "helpfulness": 0,
        "caution": 0,
        "assertiveness": 0,
    },
    "dismissals": {},
    "share_observations_remote": False,
    "glass": True,
    "home": True,               # master switch for the home map
}


def normalize_diffy(data):
    out = {
        "schema": 1,
        "onboarded": False,
        "speech": False,
        "journal_enabled": False,
        "journal_days": 14,
        "commentary": "occasional",
        "reaction": 0.65,
        "intrusion": "normal",
        "paused": False,
        "permissions": dict(DEFAULT_DIFFY["permissions"]),
        "tuning": dict(DEFAULT_DIFFY["tuning"]),
        "dismissals": {},
        "share_observations_remote": False,
        "glass": True,
        "home": True,
    }
    if isinstance(data, dict):
        for key in ("onboarded", "speech", "journal_enabled", "paused",
                    "share_observations_remote", "glass", "home"):
            if isinstance(data.get(key), bool):
                out[key] = data[key]
        if data.get("commentary") in ("rare", "occasional", "often"):
            out["commentary"] = data["commentary"]
        if data.get("intrusion") in ("quiet", "normal", "lively"):
            out["intrusion"] = data["intrusion"]
        try:
            days = int(data.get("journal_days", 14))
            out["journal_days"] = max(1, min(90, days))
        except (TypeError, ValueError):
            pass
        try:
            reaction = float(data.get("reaction", 0.65))
            if reaction == reaction:
                out["reaction"] = max(0.0, min(1.0, reaction))
        except (TypeError, ValueError):
            pass
        perms = data.get("permissions")
        if isinstance(perms, dict):
            for key in out["permissions"]:
                if isinstance(perms.get(key), bool):
                    out["permissions"][key] = perms[key]
        tuning = data.get("tuning")
        if isinstance(tuning, dict):
            for key in out["tuning"]:
                try:
                    value = float(tuning.get(key, 0))
                except (TypeError, ValueError):
                    continue
                if value == value:
                    out["tuning"][key] = max(-20.0, min(20.0, value))
        dismissals = data.get("dismissals")
        if isinstance(dismissals, dict):
            clean = {}
            for key, value in list(dismissals.items())[:40]:
                if not isinstance(key, str) or not key.replace("_", "").isalnum():
                    continue
                try:
                    clean[key[:40]] = max(0, min(100, int(value)))
                except (TypeError, ValueError):
                    continue
            out["dismissals"] = clean
    return out
