"""Conservative, independent learning consent and retention controls."""
import math

DEFAULT_LEARNING = {
    "enabled": False, "paused": False, "persist": False,
    "sources": {"interaction": False, "app_activity": False, "idle_state": False},
    "adaptation": True, "animations": True, "dreams": False, "reports": False,
    "streaming_safe": True, "curiosity": "minimal", "cooldown_minutes": 30,
    "session_questions": 2, "retention_days": 30, "max_records": 600,
    "suppressed": [], "behavior_overrides": {},
}


def normalize_learning(data):
    import copy
    out = copy.deepcopy(DEFAULT_LEARNING)
    data = data if isinstance(data, dict) else {}
    for key, default in out.items():
        if isinstance(default, bool) and isinstance(data.get(key), bool):
            out[key] = data[key]
    for key in out["sources"]:
        value = data.get("sources", {})
        if isinstance(value, dict) and isinstance(value.get(key), bool):
            out["sources"][key] = value[key]
    for key, lo, hi in (("cooldown_minutes", 1, 1440), ("session_questions", 0, 10),
                        ("retention_days", 1, 365), ("max_records", 20, 1000)):
        try:
            out[key] = max(lo, min(hi, int(data.get(key, out[key]))))
        except (TypeError, ValueError, OverflowError):
            pass
    if data.get("curiosity") in ("off", "minimal", "balanced", "curious"):
        out["curiosity"] = data["curiosity"]
    if isinstance(data.get("suppressed"), list):
        out["suppressed"] = sorted({s[:100] for s in data["suppressed"] if isinstance(s, str)})[:200]
    overrides = data.get("behavior_overrides")
    if isinstance(overrides, dict):
        for key in ("WIGGLE", "HAPPY_HOP", "CURIOUS_HOVER", "THOUGHTFUL_IDLE"):
            v = overrides.get(key)
            if isinstance(v, (int, float)) and math.isfinite(v):
                out["behavior_overrides"][key] = max(0.5, min(1.5, float(v)))
    return out
