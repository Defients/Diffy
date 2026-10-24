"""Zwoop configuration: defaults, persistence, personality presets, and migration.

Config lives at %APPDATA%\\Zwoop\\config.json (fallback: ~/.zwoop/config.json).
Deep-merged over DEFAULTS — never mutates the defaults (legacy bug §4.11).
Saves atomically via temp-file replacement to prevent corruption on crash.
"""

import copy
import json
import logging
import os
import tempfile

from .render.theme import normalize_hex_palette
from .trails.schema import default_trails_config, migrate_legacy_config

log = logging.getLogger("zwoop.config")

DEFAULTS = {
    "version": "1.5.0",
    "personality": "playful",          # chill | playful | hyper | shy | custom
    "creature": {
        "size": 1.0,                   # live body scale (0.5–2.0 normal)
        "particle_count": 13,          # 1 core + ring
        "base_radius": 31.0,           # px, creature body radius at size=1
        "match_trails": True,          # trails follow body scale
    },
    "behavior": {
        "activity": 0.6,               # autonomous activity level 0..1
        "curiosity": 0.6,              # interest in the cursor 0..1
        "shyness": 0.3,                # avoidance strength 0..1
        "expressiveness": 0.7,         # maneuver frequency/drama 0..1
        "preferred_distance": 160.0,   # px stand-off when curious
        "interest_radius": 460.0,      # px; beyond this the cursor is boring
        "scare_radius": 170.0,         # px; inside this with fast cursor -> shy
        "rest_after_idle": 240.0,      # s of user idleness -> rest
        "maneuver_cooldown": 6.0,      # s minimum between big maneuvers
        "adaptive": True,              # V1.3 context layer (energy/comfort/
                                       # arousal/engagement/habituation)
    },
    "render": {
        "fps": 60,                     # 30 | 60 | 120
        "effects_level": 2,            # 0 flat, 1 +gradient/rim, 2 +inner glow/trail
        "theme": "cosmos",             # key into render.theme.THEMES
        "custom_theme": {              # used when theme == "custom"
            "deep": "#4C149E", "mid": "#9E2EF2", "core": "#ED8CFF",
            "rim": "#B8CCFF", "spark": "#4CF2FF",
        },
        "opacity": 0.92,
        "trail": True,
        "window_size": 320,            # overlay box; must comfortably hold the body
        "interpolate": True,           # lerp render pose between sim steps
        "trails": default_trails_config(),
    },
    "sim": {
        "hz": 120,                     # fixed simulation step
    },
    "platform": {
        "monitor": "auto",             # "auto" (roam) or index like 0, 1, ...
        "roam_monitors": True,         # may cross to other displays
        "hide_on_fullscreen": True,
        "start_minimized_log": False,
    },
    "spatial": {
        "enabled": True,               # V1.3 desktop awareness (geometry only)
        "poll_interval": 0.5,          # s between window observations
        "avoid_windows": True,         # prefer uncovered desktop for roaming
    },
    "interaction": {
        # V1.4.1: tactile/gesture playground — orthogonal to `behavior.
        # adaptive` (felt-state modulation). Off => pokes, gestures and
        # near-touch priming produce no response; the skin still dimples
        # on contact (a physical reflex, not a decision).
        "enabled": True,
        "level": "playful",            # passive|gentle|playful|interactive
    },
    "motion": {
        # V1.5 Motion Anticipation (PRELUDE §9.1) — readable intent.
        "style": "expressive",         # minimal|natural|expressive|theatrical
        "anticipation": 0.7,           # lean/gather strength 0..1
        "anticipation_time": 1.0,      # prepare-phase duration scale
        "follow_through": 0.7,         # after-action wobble 0..1
        "elasticity": 0.7,             # in-flight elongation 0..1
        "recovery_softness": 0.5,      # extra settle damping 0..1
        "per_maneuver": {},            # optional per-kind overrides
    },
    "studio": {
        "expert_mode": True,           # False hides Advanced/Manage tabs
    },
    "autostart": False,                # launch on login — strictly opt-in
    "debug": False,
}

PERSONALITIES = {
    "chill":    {"activity": 0.35, "curiosity": 0.35, "shyness": 0.35,
                 "expressiveness": 0.35, "maneuver_cooldown": 14.0},
    "playful":  {"activity": 0.6, "curiosity": 0.65, "shyness": 0.3,
                 "expressiveness": 0.7, "maneuver_cooldown": 7.0},
    "hyper":    {"activity": 0.9, "curiosity": 0.7, "shyness": 0.15,
                 "expressiveness": 0.95, "maneuver_cooldown": 3.5},
    "shy":      {"activity": 0.45, "curiosity": 0.4, "shyness": 0.8,
                 "expressiveness": 0.4, "maneuver_cooldown": 12.0,
                 "preferred_distance": 230.0, "scare_radius": 230.0},
}

# Every key a personality preset can set — the union of PERSONALITIES
# keys. Used by apply_personality to leave untouched keys alone.
_PERS_KNOBS = frozenset(k for pers in PERSONALITIES.values() for k in pers)

# Motion expressiveness presets (PRELUDE §9.1) — style names map onto
# the five anticipation knobs; custom knob edits set style="custom".
MOTION_STYLES = {
    "minimal":    {"anticipation": 0.15, "anticipation_time": 0.65,
                   "follow_through": 0.20, "elasticity": 0.30,
                   "recovery_softness": 0.65},
    "natural":    {"anticipation": 0.50, "anticipation_time": 0.90,
                   "follow_through": 0.50, "elasticity": 0.60,
                   "recovery_softness": 0.60},
    "expressive": {"anticipation": 0.70, "anticipation_time": 1.00,
                   "follow_through": 0.70, "elasticity": 0.70,
                   "recovery_softness": 0.50},
    "theatrical": {"anticipation": 1.00, "anticipation_time": 1.35,
                   "follow_through": 1.00, "elasticity": 0.90,
                   "recovery_softness": 0.30},
}

DEFAULT_PATH = None


def default_config_path() -> str:
    global DEFAULT_PATH
    if DEFAULT_PATH is None:
        appdata = os.environ.get("APPDATA")
        root = os.path.join(appdata, "Zwoop") if appdata else \
            os.path.join(os.path.expanduser("~"), ".zwoop")
        DEFAULT_PATH = os.path.join(root, "config.json")
    return DEFAULT_PATH


def _deep_merge(base: dict, overlay: dict) -> dict:
    out = {}
    for k, v in base.items():
        if k in overlay and isinstance(v, dict) and isinstance(overlay[k], dict):
            out[k] = _deep_merge(v, overlay[k])
        elif k in overlay:
            out[k] = copy.deepcopy(overlay[k])
        else:
            out[k] = copy.deepcopy(v)
    for k, v in overlay.items():
        if k not in out:
            out[k] = copy.deepcopy(v)
    return out


class Config:
    """Dict-backed settings with dotted access, migration, and atomic JSON persistence."""

    def __init__(self, path: str | None = None, overrides: dict | None = None):
        self.path = path or default_config_path()
        raw_loaded: dict = {}
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    raw_loaded = loaded
                log.info("config loaded: %s", self.path)
            except Exception as e:
                log.warning("config load failed (%s); using defaults", e)

        if overrides and isinstance(overrides, dict):
            raw_loaded = _deep_merge(raw_loaded, overrides)

        migrated_input = migrate_legacy_config(raw_loaded) if raw_loaded else {}
        self.data = _deep_merge(DEFAULTS, migrated_input)
        self.data = migrate_legacy_config(self.data)
        # Migration stamp: the in-memory/persisted version always reflects
        # the running schema, regardless of what the loaded file said.
        self.data["version"] = DEFAULTS["version"]

        # A hand-edited file can replace a whole section with a scalar
        # ({"creature": 5}); coerce non-dict top-level sections back to
        # defaults instead of crashing on downstream subscripts.
        for key, default in DEFAULTS.items():
            if isinstance(default, dict) and \
                    not isinstance(self.data.get(key), dict):
                self.data[key] = copy.deepcopy(default)

        preset = PERSONALITIES.get(self.get("personality", "playful"), {})
        self.data["behavior"] = _deep_merge(self.data["behavior"], preset)
        self._normalize()

    # Body-size bounds (mirrors SoftBody.SIZE_MIN/MAX; kept local so config
    # stays dependency-free).
    _SIZE_MIN, _SIZE_MAX = 0.35, 3.0

    def _normalize(self):
        """Coerce migrated/corrupt values into safe ranges."""
        try:
            s = float(self.data["creature"]["size"])
        except (TypeError, ValueError):
            s = 1.0
        if not (s == s):  # NaN
            s = 1.0
        self.data["creature"]["size"] = min(max(s, self._SIZE_MIN),
                                            self._SIZE_MAX)

        # V1.3 additions — clamp/coerce so hand-edited values stay sane.
        sp = self.data.setdefault("spatial", {})
        if not isinstance(sp, dict):
            sp = {}
            self.data["spatial"] = sp
        try:
            sp["poll_interval"] = min(
                max(float(sp.get("poll_interval", 0.5)), 0.2), 5.0)
        except (TypeError, ValueError):
            sp["poll_interval"] = 0.5
        for k in ("enabled", "avoid_windows"):
            sp[k] = bool(sp.get(k, True))
        b = self.data.get("behavior", {})
        if isinstance(b, dict) and "adaptive" in b:
            b["adaptive"] = bool(b["adaptive"])
        it = self.data.setdefault("interaction", {})
        if not isinstance(it, dict):
            it = {}
            self.data["interaction"] = it
        it["enabled"] = bool(it.get("enabled", True))
        if it.get("level") not in ("passive", "gentle", "playful",
                                   "interactive"):
            it["level"] = "playful"
        mo = self.data.setdefault("motion", {})
        if not isinstance(mo, dict):
            mo = {}
            self.data["motion"] = mo
        if mo.get("style") not in MOTION_STYLES and \
                mo.get("style") != "custom":
            mo["style"] = "expressive"
        for k, lo, hi in (("anticipation", 0.0, 1.0),
                          ("anticipation_time", 0.4, 2.0),
                          ("follow_through", 0.0, 1.0),
                          ("elasticity", 0.0, 1.0),
                          ("recovery_softness", 0.0, 1.0)):
            try:
                mo[k] = min(max(float(mo.get(k, DEFAULTS["motion"][k])),
                                lo), hi)
            except (TypeError, ValueError):
                mo[k] = DEFAULTS["motion"][k]
        if not isinstance(mo.get("per_maneuver"), dict):
            mo["per_maneuver"] = {}
        st = self.data.setdefault("studio", {})
        if not isinstance(st, dict):
            st = {}
            self.data["studio"] = st
        st["expert_mode"] = bool(st.get("expert_mode", True))
        r = self.data.setdefault("render", {})
        if isinstance(r, dict):
            r["custom_theme"] = normalize_hex_palette(r.get("custom_theme"))

    def get(self, dotted: str, default=None):
        node = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value):
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
        if dotted == "render.trail":
            self.data.setdefault("render", {}).setdefault("trails", {})["enabled"] = bool(value)
        elif dotted == "render.trails.enabled":
            self.data.setdefault("render", {})["trail"] = bool(value)

    def apply_motion_style(self, name: str) -> bool:
        """Apply a motion expressiveness preset (PRELUDE §9.1). Writes the
        five anticipation knobs and records the style name; per-maneuver
        overrides are preserved."""
        if name not in MOTION_STYLES:
            return False
        mo = self.data.setdefault("motion", {})
        mo.update(MOTION_STYLES[name])
        mo["style"] = name
        self._normalize()
        return True

    def apply_personality(self, name: str):
        if name not in PERSONALITIES:
            return
        self.set("personality", name)
        merged = _deep_merge(
            copy.deepcopy(DEFAULTS["behavior"]), PERSONALITIES[name])
        # Keys no preset owns (feature toggles like `adaptive`, tunables
        # like `interest_radius`) survive the switch — a personality
        # preset only rewrites the knobs it actually defines.
        prev = self.data.get("behavior")
        if isinstance(prev, dict):
            for k, v in prev.items():
                if k in DEFAULTS["behavior"] and k not in _PERS_KNOBS:
                    merged[k] = copy.deepcopy(v)
        self.data["behavior"] = merged

    def save(self):
        try:
            folder = os.path.dirname(os.path.abspath(self.path))
            os.makedirs(folder, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(prefix=".zwoop_cfg_", suffix=".tmp", dir=folder)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(self.data, f, indent=2)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, self.path)
            finally:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
            log.info("config saved: %s", self.path)
        except Exception as e:
            log.warning("config save failed: %s", e)
