"""Diffy configuration: defaults, persistence, personality presets, and migration.

Config lives at %APPDATA%\\Diffy\\config.json (fallback: ~/.diffy/config.json).
A one-time copy can bring an older companion folder forward. The original is kept.
Deep-merged over DEFAULTS — never mutates the defaults (legacy bug §4.11).
Saves atomically via temp-file replacement to prevent corruption on crash.
"""

import copy
import json
import logging
import os
import tempfile

from .identity import SCHEMA_VERSION
from .render.theme import normalize_hex_palette
from .trails.schema import default_trails_config, migrate_legacy_config
from .mind.settings import DEFAULT_MIND, normalize_mind
from .difference.settings import DEFAULT_DIFFY, normalize_diffy
from .learning.settings import DEFAULT_LEARNING, normalize_learning
from .games.settings import DEFAULT_GAMES, normalize_games
from .curiosity.settings import DEFAULT_CURIOSITY, normalize_curiosity
from .stardust.settings import DEFAULT_STARDUST, normalize_stardust
from .sim.home import DEFAULT_HOME, normalize_home
from .experience.settings import DEFAULT_EXPERIENCE, normalize_experience
from .den.settings import DEFAULT_DEN, normalize_den
from .difference.migrate import data_root, migrate_legacy

log = logging.getLogger("diffy.config")

DEFAULTS = {
    "version": SCHEMA_VERSION,
    "diffy": copy.deepcopy(DEFAULT_DIFFY),
    "mind": copy.deepcopy(DEFAULT_MIND),
    "learning": copy.deepcopy(DEFAULT_LEARNING),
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
        "theme_selected": False,       # explicitly chosen, including the default
        "theme": "cosmos",             # key into render.theme.THEMES
        "custom_theme": {              # used when theme == "custom"
            "deep": "#4C149E", "mid": "#9E2EF2", "core": "#ED8CFF",
            "rim": "#B8CCFF", "spark": "#4CF2FF",
        },
        "opacity": 0.92,
        "trail": True,
        # opt-in: let felt state + sentiment word-cues recolor the orb,
        # overriding `theme`/`custom_theme` while enabled. Restored on off.
        "mood_coloring": False,
        # opt-in: the theme/custom palette chosen in Body & Appearance
        # always wins — mood coloring, glass stains, and any other
        # recoloring is ignored while locked.
        "lock_colors": False,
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
    "voice": {
        # The Voice — soft synthesized calls for greetings and traded
        # lines. Off by default; opt-in, quiet-hours aware, and paced by
        # cooldowns so it answers moments rather than chattering.
        "enabled": False,
        "volume": 0.45,                # 0..1 call loudness
    },
    "ears": {
        # The Ears — opt-in ambient hearing. Prosody and vocal gestures
        # (whistle / clap / shush / hum / laughter) shape felt state and
        # mood; optional local keyword cues need a Vosk model dropped
        # in the data folder. Nothing is recorded, transcribed wholesale,
        # or kept: ~1.5 s of features in memory, then gone. Capture
        # suspends on pause, hide, lock, and quiet hours.
        "enabled": False,
        "sensitivity": 0.5,            # 0..1 mic trigger scale
        "keywords": True,              # use a Vosk model when present
        "device": -1,                  # input index, name, or -1 = default
        # The music ear — listens along on a chosen line (Stereo Mix,
        # a virtual cable, VoiceMeeter, a mic near the speakers). It
        # hears tempo, loudness and groove — never which song — and
        # answers with a sway, a bob, sometimes a dance. Same holds,
        # same nothing-is-recorded rule.
        "music": False,
        "music_device": -1,            # line index, name, or -1 = default
    },
    # Game commentary mode — when a known game holds the foreground,
    # Dïffy commentates from the game's loopback live feed (League of
    # Legends) or from session milestones. Off by default; needs the
    # "Application in front" permission to see the game at all.
    "games": copy.deepcopy(DEFAULT_GAMES),
    "curiosity": copy.deepcopy(DEFAULT_CURIOSITY),
    "stardust": copy.deepcopy(DEFAULT_STARDUST),
    # PROJECT HOME — the creature's own map of familiar places.
    # Own-body memory (perches/haunts) defaults on; window familiarity
    # is a separate opt-in; `persist` gates the file, not the memory.
    "home": copy.deepcopy(DEFAULT_HOME),
    "experience": copy.deepcopy(DEFAULT_EXPERIENCE),
    # THE DEN — the creature's physical home on the desktop. Strictly
    # opt-in: enabled=false means zero cost — no actors, no surface,
    # no tick work. `open` is the persisted intent to reopen on launch.
    "den": copy.deepcopy(DEFAULT_DEN),
    "studio": {
        "expert_mode": True,           # False hides Advanced/Manage tabs
    },
    "nest": {
        # V1.6 The Nest — persistent tray control center.
        "quick_mode": "roam",          # roam | play | focus | rest
        "pinned": False,               # pin disables click-away dismissal
        "reduce_motion": "auto",       # auto | on | off (decorative anim)
    },
    "autostart": False,                # launch on login — strictly opt-in
    # PRESENTATION MODE — privacy scrubbing for streaming/recording.
    # While active: private windows (chat, journals, inspectors, the
    # Nest) are closed and barred; composited private content (glass
    # sigils, asides, commentary, proactive text) is suppressed at the
    # source. The creature itself performs on — that is the point.
    # Not a permission: it grants nothing and forgets nothing.
    "presentation": {
        "enabled": False,
    },
    # CAPTURE SURFACE — a separate public performance,
    # sized and placed for streaming layouts, capturable by OBS window
    # capture and virtual cameras where the layered desktop overlay is
    # not. Off means zero cost — no window, no frame work.
    "capture": {
        "enabled": False,
        "background": "opaque",        # chroma | opaque
        "duo": True,                   # include Zi when resident
        "size": 480,                   # 320 | 480 | 640 px square
        "position": "bottom-right",    # corner presets + free
    },
    # AUDIENCE EVENTS — opt-in local event interface. Loopback-only,
    # token-authorized, schema-validated against a finite effect enum,
    # rate-limited, fail-closed. Off by default: no socket, no thread,
    # zero cost. Enabled flags never restore a live session.
    "events": {
        "enabled": False,
        "port": 8471,                  # loopback bind only, always
        "token": "",                   # obsolete, no credentials saved here
    },
    "debug": False,
    "debug_marks": False,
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

# V1.6 creature experience modes (The Nest) — temporary behavioral
# profiles applied as a LIVE overlay on top of the configured Params.
# They never rewrite `behavior.*` or `motion.*`: rebuilding params from
# config + dropping the overlay restores the user's personality exactly.
#
#   mult — multiplies the Params attribute (clamped afterward)
#   set  — replaces the Params attribute on the live object only
QUICK_MODES = {
    "roam": {
        "label": "Roam",
        "desc": "Your personality, roaming free.",
        "mult": {},
        "set": {},
    },
    "play": {
        "label": "Play",
        "desc": "Bolder, curious, more responsive to you.",
        "mult": {"activity": 1.30, "curiosity": 1.40,
                 "expressiveness": 1.25, "maneuver_cooldown": 0.5,
                 "interest_radius": 1.15},
        "set": {"interaction_level": "interactive"},
    },
    "focus": {
        "label": "Focus",
        "desc": "Quieter while you work — fewer interruptions.",
        "mult": {"activity": 0.60, "curiosity": 0.45,
                 "expressiveness": 0.50, "maneuver_cooldown": 2.2,
                 "interest_radius": 0.65, "rest_after_idle": 0.60},
        "set": {},
    },
    "rest": {
        "label": "Rest",
        "desc": "Settles down for a nap. Simulation keeps breathing.",
        "mult": {"activity": 0.30, "curiosity": 0.20,
                 "expressiveness": 0.20, "maneuver_cooldown": 3.0,
                 "interest_radius": 0.50},
        "set": {"rest_after_idle": 15.0},
    },
}
QUICK_MODE_NAMES = list(QUICK_MODES)

DEFAULT_PATH = None


def default_config_path() -> str:
    global DEFAULT_PATH
    if DEFAULT_PATH is None:
        try:
            migrate_legacy()
        except Exception as exc:
            log.warning("legacy migration skipped: %s", exc)
        DEFAULT_PATH = os.path.join(data_root(), "config.json")
    return DEFAULT_PATH


def apply_quick_mode_overlay(p, mode: str):
    """Apply a quick-mode overlay onto a Params-like object, in place.

    Pure function over attribute access — config stays dependency-free.
    The overlay touches the LIVE Params only; the persisted config keeps
    the user's real personality/motion values untouched.
    """
    spec = QUICK_MODES.get(str(mode))
    if spec is None:
        return p
    for k, m in spec.get("mult", {}).items():
        try:
            setattr(p, k, float(getattr(p, k)) * float(m))
        except (TypeError, ValueError, AttributeError):
            pass
    for k, v in spec.get("set", {}).items():
        try:
            setattr(p, k, v)
        except AttributeError:
            pass
    # clamp the scaled knobs back into their documented bounds so a
    # stacked personality x mode combination can never produce nonsense
    for k, lo, hi in (("activity", 0.0, 1.0), ("curiosity", 0.0, 1.0),
                      ("shyness", 0.0, 1.0), ("expressiveness", 0.0, 1.0),
                      ("maneuver_cooldown", 0.5, 600.0),
                      ("interest_radius", 40.0, 2000.0),
                      ("scare_radius", 20.0, 1000.0),
                      ("preferred_distance", 20.0, 1000.0),
                      ("rest_after_idle", 2.0, 3600.0)):
        try:
            v = float(getattr(p, k))
            setattr(p, k, min(max(v, lo), hi))
        except (TypeError, ValueError, AttributeError):
            pass
    return p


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
        self.default_profile = not path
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
        self.data["learning"] = normalize_learning(self.data.get("learning"))
        """Coerce migrated/corrupt values into safe ranges."""
        self.data["mind"] = normalize_mind(self.data.get("mind"))
        self.data["diffy"] = normalize_diffy(self.data.get("diffy"))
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
        vo = self.data.setdefault("voice", {})
        if not isinstance(vo, dict):
            vo = {}
            self.data["voice"] = vo
        vo["enabled"] = bool(vo.get("enabled", False))
        try:
            vo["volume"] = min(max(float(vo.get("volume", 0.45)),
                                   0.0), 1.0)
        except (TypeError, ValueError):
            vo["volume"] = 0.45
        ea = self.data.setdefault("ears", {})
        if not isinstance(ea, dict):
            ea = {}
            self.data["ears"] = ea
        ea["enabled"] = bool(ea.get("enabled", False))
        ea["keywords"] = bool(ea.get("keywords", True))
        try:
            ea["sensitivity"] = min(max(float(ea.get("sensitivity", 0.5)),
                                        0.0), 1.0)
        except (TypeError, ValueError):
            ea["sensitivity"] = 0.5
        dev = ea.get("device", -1)
        if isinstance(dev, str):
            try:
                ea["device"] = int(dev)
            except (TypeError, ValueError):
                ea["device"] = dev.strip() or -1
        else:
            try:
                ea["device"] = int(dev)
            except (TypeError, ValueError):
                ea["device"] = -1
        ea["music"] = bool(ea.get("music", False))
        mdev = ea.get("music_device", -1)
        if isinstance(mdev, str):
            try:
                ea["music_device"] = int(mdev)
            except (TypeError, ValueError):
                ea["music_device"] = mdev.strip() or -1
        else:
            try:
                ea["music_device"] = int(mdev)
            except (TypeError, ValueError):
                ea["music_device"] = -1
        self.data["games"] = normalize_games(self.data.get("games"))
        self.data["curiosity"] = normalize_curiosity(self.data.get("curiosity"))
        self.data["stardust"] = normalize_stardust(self.data.get("stardust"))
        self.data["home"] = normalize_home(self.data.get("home"))
        self.data["experience"] = normalize_experience(self.data.get("experience"))
        self.data["den"] = normalize_den(self.data.get("den"))
        # presentation / capture / events — Connected Readiness surfaces.
        # Hand-edited junk degrades to off-and-safe, never to open.
        pr = self.data.setdefault("presentation", {})
        if not isinstance(pr, dict):
            pr = {}
            self.data["presentation"] = pr
        pr["enabled"] = bool(pr.get("enabled", False))
        ca = self.data.setdefault("capture", {})
        if not isinstance(ca, dict):
            ca = {}
            self.data["capture"] = ca
        ca["enabled"] = False
        ca["duo"] = ca.get("duo") is True
        if ca.get("background") not in ("chroma", "opaque"):
            ca["background"] = "chroma"
        try:
            ca["size"] = int(ca.get("size", 480))
        except (TypeError, ValueError):
            ca["size"] = 480
        if ca["size"] not in (320, 480, 640):
            ca["size"] = 480
        if ca.get("position") not in ("bottom-right", "bottom-left",
                                      "top-right", "top-left", "free"):
            ca["position"] = "bottom-right"
        ev = self.data.setdefault("events", {})
        if not isinstance(ev, dict):
            ev = {}
            self.data["events"] = ev
        ev["enabled"] = False
        try:
            ev["port"] = min(max(int(ev.get("port", 8471)), 1024), 65535)
        except (TypeError, ValueError):
            ev["port"] = 8471
        ev["token"] = ""
        st = self.data.setdefault("studio", {})
        if not isinstance(st, dict):
            st = {}
            self.data["studio"] = st
        st["expert_mode"] = bool(st.get("expert_mode", True))
        ne = self.data.setdefault("nest", {})
        if not isinstance(ne, dict):
            ne = {}
            self.data["nest"] = ne
        if ne.get("quick_mode") not in QUICK_MODES:
            ne["quick_mode"] = "roam"
        ne["pinned"] = bool(ne.get("pinned", False))
        if ne.get("reduce_motion") not in ("auto", "on", "off"):
            ne["reduce_motion"] = "auto"
        r = self.data.setdefault("render", {})
        if isinstance(r, dict):
            r["custom_theme"] = normalize_hex_palette(r.get("custom_theme"))
            r["mood_coloring"] = bool(r.get("mood_coloring", False))
            r["lock_colors"] = bool(r.get("lock_colors", False))
            r["theme_selected"] = r.get("theme_selected") is True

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
            fd, tmp_path = tempfile.mkstemp(prefix=".diffy_cfg_", suffix=".tmp", dir=folder)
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
