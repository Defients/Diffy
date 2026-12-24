"""Mind defaults are conservative and can be migrated without a running provider."""
import math

DEFAULT_MIND = {
    "enabled": False, "persist": False,
    "endpoint": "http://127.0.0.1:11434", "model": "", "timeout": 120,
    "structured": True, "response_length": "short", "creativity": 0.75,
    "performance": "balanced", "retention_days": 30,
    "proactive": False, "quiet": False, "quiet_start": 22, "quiet_end": 9,
    "proactive_minutes": 5, "proactive_auto": True, "screen_awareness": False, "shortcut": "Ctrl+Alt+Z",
    "provider": "ollama", "allow_remote": False,
}


def normalize_mind(data):
    out = dict(DEFAULT_MIND)
    if isinstance(data, dict):
        out.update({k: v for k, v in data.items() if k in out})
    for key in ("enabled", "persist", "structured", "proactive", "proactive_auto", "screen_awareness", "quiet", "allow_remote"):
        out[key] = out[key] if isinstance(out[key], bool) else DEFAULT_MIND[key]
    if out.get("provider") not in ("ollama", "openai"):
        out["provider"] = "ollama"
    for key, lo, hi in (("timeout", 5, 600), ("retention_days", 1, 3650),
                        ("quiet_start", 0, 23), ("quiet_end", 0, 23), ("proactive_minutes", 1, 1440)):
        try:
            out[key] = max(lo, min(hi, int(out[key])))
        except (TypeError, ValueError, OverflowError):
            out[key] = DEFAULT_MIND[key]
    try:
        value = float(out["creativity"])
        out["creativity"] = max(0, min(1.5, value)) if math.isfinite(value) else 0.75
    except (TypeError, ValueError):
        out["creativity"] = 0.75
    for key, values in (("performance", ("eco", "balanced")), ("response_length", ("short", "balanced", "long")),
                        ("shortcut", ("Ctrl+Alt+Z", "Ctrl+Shift+Space", "None"))):
        if out[key] not in values:
            out[key] = DEFAULT_MIND[key]
    for key in ("endpoint", "model"):
        if not isinstance(out[key], str):
            out[key] = DEFAULT_MIND[key]
    return out
