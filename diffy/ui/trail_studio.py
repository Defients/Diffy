"""Trail Studio V2 — Full CosmoTech Configuration & Live Preview Editor.

Provides:
  - Preset Gallery with cached real-engine thumbnails, search, category filter,
    performance badges, and favorites
  - Basic Mode (quick style, colors, intensity, length, width, glow, quality)
  - Advanced Mode (4-layer manager, multi-stop Gradient Editor, 8 grouped
    family-aware parameter tabs covering 80+ validated parameters)
  - Persistent Live Preview Dock + Preview tab using the real TrailEngine and
    creature Rasterizer across 8 deterministic demonstration flight paths
  - Management & Controlled Randomizer tab (Save As, Duplicate, Rename, Delete,
    Import/Export JSON, 5 randomizer modes, 8 lock categories, recipe codes)
  - Full session Undo / Redo, Apply, Revert, and Unsaved-change tracking
"""

from __future__ import annotations

import copy
import logging
import math
import os
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
from typing import Any, Callable

import numpy as np

from ..icons import icon_path
from ..render.rasterizer import Rasterizer
from ..render.theme import (THEME_KEYS, THEMES, normalize_hex_palette,
                            random_palette, rgb01_to_hex, set_custom_palette)
from ..trails.engine import TrailEngine
from ..trails.presets import BUNDLED_PRESETS, PresetStore
from ..trails.randomizer import LOCK_KEYS, RANDOMIZER_MODES, TrailRandomizer
from ..sim.intent import PROFILES
from ..config import MOTION_STYLES
from ..trails.schema import (
    BLEND_MODES,
    FADE_CURVES,
    GEOMETRY_FAMILIES,
    GRADIENT_DIRS,
    GRADIENT_INTERPS,
    MAX_LAYERS,
    PARAM_SCHEMA,
    QUALITY_LEVELS,
    ValidationError,
    default_layer,
    sample_gradient,
    validate_preset_dict,
)

log = logging.getLogger("diffy.ui.studio")

# CosmoTech UI Palette — shared with The Nest via nest_theme so both
# surfaces speak the same visual language. Re-exported here under the
# historical C_* names; every existing reference keeps working.
from .nest_theme import (    # noqa: F401  (re-exported palette)
    C_BG, C_PANEL, C_CARD, C_CARD_HI, C_CARD_SEL, C_RAISED, C_BORDER,
    C_ACCENT, C_ACCENT_HI, C_CYAN, C_TEXT, C_MUTED, C_WARN, C_OK,
    FONT_MAIN, FONT_SEMI, FONT_MONO, readable_fg)

DEMO_PATHS = (
    "figure_eight",
    "gentle_drift",
    "fast_dash",
    "swoop",
    "dive",
    "circular_orbit",
    "erratic_startle",
    "rest_hover",
)

DEMO_PATH_LABELS = {
    "figure_eight": "Figure-Eight",
    "gentle_drift": "Gentle Drift",
    "fast_dash": "Fast Straight Dash",
    "swoop": "Swoop Arc",
    "dive": "High-Speed Dive",
    "circular_orbit": "Circular Orbit",
    "erratic_startle": "Erratic / Startle",
    "rest_hover": "Rest / Slow Hover",
}

# Short descriptions fit beside their labels even at the smallest window size.
LAYER_TOGGLE_HINTS = {
    "gradient_enabled": "Blend colors along the trail",
    "theme_sync": "Match Dïffy’s current theme",
    "glow.enabled": "Draw a soft halo around this layer",
    "quality.auto_quality": "Lower resolution when frames take too long",
    "quality.reduced_motion": "Dampen waves, spins, jitter and bursts",
    "quality.reduced_flashing": "Soften pulses, flashes and flicker",
}

BACKGROUND_LABELS = {
    "deep_space": "Deep space",
    "desktop_dark": "Dark desktop",
    "grid": "Grid",
    "light_slate": "Light slate",
}

PRESET_PALETTES = {
    "CosmoTech Violet": [
        {"position": 0.0, "color": "#D896FF", "opacity": 1.0},
        {"position": 0.55, "color": "#7B2CBF", "opacity": 0.85},
        {"position": 1.0, "color": "#48CAE4", "opacity": 0.0},
    ],
    "Solar Prominence": [
        {"position": 0.0, "color": "#FFF3B0", "opacity": 1.0},
        {"position": 0.45, "color": "#FF7B00", "opacity": 0.90},
        {"position": 1.0, "color": "#9D0208", "opacity": 0.0},
    ],
    "Aurora Borealis": [
        {"position": 0.0, "color": "#80FFDB", "opacity": 1.0},
        {"position": 0.5, "color": "#48BFE3", "opacity": 0.85},
        {"position": 1.0, "color": "#7209B7", "opacity": 0.0},
    ],
    "Cyber Magenta": [
        {"position": 0.0, "color": "#FFFFFF", "opacity": 1.0},
        {"position": 0.35, "color": "#F72585", "opacity": 0.95},
        {"position": 1.0, "color": "#3A0CA3", "opacity": 0.0},
    ],
    "Glacial Cyan": [
        {"position": 0.0, "color": "#E0FBFC", "opacity": 1.0},
        {"position": 0.5, "color": "#00B4D8", "opacity": 0.85},
        {"position": 1.0, "color": "#03045E", "opacity": 0.0},
    ],
}


def _demo_behavior(path_name: str, t: float) -> dict[str, float]:
    """Path-appropriate continuous behavioral context (V1.4).

    Gives the Studio preview a believable inner state so Motion Composer
    links (arousal->glow, energy->dim, engagement->swell, habituation->
    fade) and the somatic shader visibly respond — dynamic paths sweep
    their context so every slider has an unmistakable effect."""
    if path_name == "rest_hover":
        return {"energy": 0.22, "comfort": 0.85, "arousal": 0.15,
                "engagement": 0.05, "habit_approach": 0.35}
    if path_name == "erratic_startle":
        return {"energy": 0.75, "comfort": 0.20, "arousal": 0.92,
                "engagement": 0.35, "habit_approach": 0.90}
    if path_name == "circular_orbit":
        return {"energy": 0.80, "comfort": 0.82, "arousal": 0.78,
                "engagement": 0.90, "habit_approach": 0.55}
    if path_name == "gentle_drift":
        return {"energy": 0.65, "comfort": 0.70, "arousal": 0.35,
                "engagement": 0.30, "habit_approach": 0.80}
    # performative paths: context breathes on slow phases so every
    # context-linked slider visibly sweeps during the preview loop
    e = 0.35 + 0.60 * (0.5 + 0.5 * math.sin(t * 1.4))
    a = 0.40 + 0.50 * (0.5 + 0.5 * math.sin(t * 1.1 + 0.7))
    g = 0.30 + 0.60 * (0.5 + 0.5 * math.sin(t * 0.9 + 1.9))
    return {"energy": e, "comfort": 0.60 + 0.20 * math.sin(t * 0.6),
            "arousal": a, "engagement": g,
            "habit_approach": 0.50 + 0.40 * math.sin(t * 0.5)}


def _demo_regard(state: str, dirx: float, diry: float, wind: float) -> dict:
    """Preview gaze so the dock creature isn't a lamp with no attention."""
    if state == "REST":
        return {"mode": "doze", "dir": (0.0, 1.0), "openness": 0.30,
                "interest": 0.12, "hold": 0.8}
    if state in ("STARTLE", "EVADE"):
        return {"mode": "watch", "dir": (dirx, diry), "openness": 1.0,
                "interest": 0.95, "hold": 0.9}
    if state == "CURIOUS":
        return {"mode": "pursuit", "dir": (dirx, diry), "openness": 0.90,
                "interest": 0.70, "hold": 0.85}
    if state == "PERFORM":
        return {"mode": "intent", "dir": (dirx, diry), "openness": 0.94,
                "interest": 0.80 if wind > 0.15 else 0.60, "hold": 0.9}
    return {"mode": "drift", "dir": (dirx, diry), "openness": 0.72,
            "interest": 0.30, "hold": 0.5}


def generate_demo_snapshot(
    path_name: str,
    t: float,
    w: int = 360,
    h: int = 260,
    body_radius: float = 18.0,
    size_scale: float = 1.0,
    behavior_ctx: dict[str, float] | None = None,
    motion_ctx: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Generate a deterministic synthetic simulation snapshot for previewing."""
    cx0, cy0 = w * 0.5, h * 0.5
    rx, ry = w * 0.34, h * 0.32
    dt = 1.0 / 60.0

    def _eval_pos(tau: float) -> tuple[float, float, str, str]:
        if path_name == "gentle_drift":
            x = cx0 + rx * 0.75 * math.sin(tau * 1.1)
            y = cy0 + ry * 0.55 * math.cos(tau * 0.85)
            return x, y, "WANDER", ""
        if path_name == "fast_dash":
            cycle = (tau * 0.85) % 1.0
            u = cycle * cycle * (3.0 - 2.0 * cycle)
            x = w * 0.14 + (w * 0.72) * u
            y = cy0 + math.sin(u * math.pi) * (-18.0)
            return x, y, "PERFORM", "dart"
        if path_name == "swoop":
            a = tau * 1.8
            x = cx0 + rx * math.cos(a)
            y = cy0 - ry * 0.5 + ry * 0.9 * abs(math.sin(a))
            return x, y, "PERFORM", "swoop"
        if path_name == "dive":
            cycle = (tau * 0.75) % 1.0
            x = cx0 + rx * 0.65 * math.sin(cycle * 2.0 * math.pi)
            y = h * 0.18 + (h * 0.64) * (math.sin(cycle * math.pi) ** 1.6)
            return x, y, "PERFORM", "dive"
        if path_name == "circular_orbit":
            a = tau * 2.3
            x = cx0 + rx * 0.75 * math.cos(a)
            y = cy0 + ry * 0.75 * math.sin(a)
            return x, y, "CURIOUS", "orbit"
        if path_name == "erratic_startle":
            a = tau * 2.6
            x = cx0 + rx * 0.75 * math.sin(a) + 18.0 * math.sin(a * 4.3)
            y = cy0 + ry * 0.70 * math.cos(a * 1.3) + 16.0 * math.cos(a * 3.7)
            st = "STARTLE" if int(tau * 2.0) % 4 == 0 else "EVADE"
            return x, y, st, ""
        if path_name == "rest_hover":
            x = cx0 + 14.0 * math.sin(tau * 0.9)
            y = cy0 + 10.0 * math.cos(tau * 1.1)
            return x, y, "REST", ""
        # Default: figure_eight
        a = tau * 1.9
        x = cx0 + rx * math.sin(a)
        y = cy0 + ry * 0.85 * math.sin(2.0 * a)
        return x, y, "PERFORM", "figure8"

    x0, y0, _, _ = _eval_pos(t - dt)
    x1, y1, state, maneuver = _eval_pos(t)
    vx = (x1 - x0) / dt
    vy = (y1 - y0) / dt
    # Scale apparent speed to match desktop world-space speeds (0..850 px/s)
    speed = math.hypot(vx, vy) * 2.1
    bctx = behavior_ctx if behavior_ctx is not None else \
        _demo_behavior(path_name, t)

    n_outer = 12
    pos = np.zeros((n_outer + 1, 2), dtype=np.float32)
    vel = np.zeros((n_outer + 1, 2), dtype=np.float32)
    rad = np.full(n_outer + 1, body_radius * 0.48, dtype=np.float32)
    rad[0] = body_radius * 0.65

    pos[0] = (x1, y1)
    vel[:] = (vx * 2.1, vy * 2.1)
    ring_r = body_radius * 1.13
    hdg = math.atan2(vy, vx) if speed > 5.0 else 0.0
    mo = motion_ctx or {}
    anticipation = float(mo.get("anticipation", 0.7))
    elasticity = float(mo.get("elasticity", 0.7))
    follow = float(mo.get("follow_through", 0.7))
    stretch = min(0.35, speed / 1800.0) * (0.7 + 0.5 * elasticity)

    # V1.5 Motion parity: the demo creature visibly prepares before
    # bursts. `prep` is a 0..1 windup envelope: leading ring particles
    # reach forward along the heading while the ring gathers smaller —
    # the studio-side mirror of SomaticState.anticipate/gather.
    if path_name in ("fast_dash", "dive"):
        u = (t * (0.85 if path_name == "fast_dash" else 0.75)) % 1.0
        prep = math.sin(math.pi * max(0.0, (u - 0.72) / 0.28)) if u > 0.72 \
            else 0.0
    else:
        u = (t * 0.45) % 1.0
        prep = math.sin(math.pi * min(u / 0.28, 1.0)) ** 1.5 \
            if u < 0.28 else 0.0
    wind = prep * anticipation
    dirx, diry = math.cos(hdg), math.sin(hdg)

    for i in range(1, n_outer + 1):
        ang = (i - 1) * 2.0 * math.pi / n_outer
        da = ang - hdg
        r_i = ring_r * (1.0 + stretch * math.cos(2.0 * da))
        r_i *= (1.0 - 0.30 * wind)                     # gather
        px = x1 + r_i * math.cos(ang)
        py = y1 + r_i * math.sin(ang)
        lead = max(0.0, math.cos(da))                  # leading reach
        px += dirx * ring_r * 0.85 * wind * lead
        py += diry * ring_r * 0.85 * wind * lead
        # follow-through wobble right after a burst
        wob = follow * 0.10 * ring_r * math.sin(t * 9.0 + i) * \
            max(0.0, 1.0 - prep - min(1.0, speed / 800.0))
        px += wob * math.cos(ang)
        py += wob * math.sin(ang)
        pos[i, 0] = px
        pos[i, 1] = py

    return {
        "pos": pos,
        "radius": rad,
        "vel": vel,
        "center": np.array([x1, y1], dtype=np.float32),
        "speed": float(speed),
        "deform": float(stretch * 0.6),
        "energy": float(0.5 * speed * speed),
        "state": state,
        "maneuver": maneuver,
        "waypoint": None,
        "edge_hit": None,
        "t": float(t),
        # V1.4: preview parity — live size + inner state so Motion
        # Composer links and the somatic shader respond in the dock.
        "size_scale": float(size_scale),
        "intent": {
            "phase": "anticipate" if wind > 0.15 else
                     ("flight" if speed > 400.0 else "orient"),
            "dir": (dirx, diry),
            "anticipation": float(wind),
        },
        "behavior": dict(bctx),
        "somatic": {
            "breath_rate": 1.1 + 1.8 * float(bctx.get("arousal", 0.3)) +
            0.7 * float(bctx.get("energy", 0.85)),
            "tactile": 0.0,
            "perched": state == "REST",
            "cursor_pos": None,
        },
        # Regard parity: the preview creature looks along what it's doing,
        # and a rest closes the inner light.
        "regard": _demo_regard(state, dirx, diry, wind),
    }


def render_preview_rgba(
    engine: TrailEngine,
    creature_rast: Rasterizer,
    snap: dict[str, Any],
    w: int = 360,
    h: int = 260,
    bg_mode: str = "deep_space",
    theme_name: str = "cosmos",
) -> np.ndarray:
    """Composite background + TrailEngine + Creature into an (H, W, 3) uint8 RGB image."""
    # 1. Background
    rgb = np.zeros((h, w, 3), dtype=np.float32)
    if bg_mode == "light_slate":
        rgb[:] = (0.86, 0.88, 0.92)
    elif bg_mode == "desktop_dark":
        rgb[:] = (0.11, 0.12, 0.15)
    else:  # deep_space or grid
        y_grad = np.linspace(0.04, 0.10, h, dtype=np.float32)[:, None]
        rgb[..., 0] = y_grad * 0.9
        rgb[..., 1] = y_grad
        rgb[..., 2] = y_grad * 1.95
        if bg_mode == "grid":
            rgb[::24, :, :] += 0.05
            rgb[:, ::24, :] += 0.05

    # 2. Trail frame (premultiplied BGRA)
    t_frame = np.zeros((h, w, 4), dtype=np.uint8)
    engine.render_into(t_frame, (0.0, 0.0), snap, theme_name=theme_name, res_scale_override=2)
    ta = t_frame[..., 3:4].astype(np.float32) / 255.0
    t_rgb_pre = t_frame[..., [2, 1, 0]].astype(np.float32) / 255.0
    rgb = t_rgb_pre + rgb * (1.0 - ta)

    # 3. Creature silhouette on top
    csz = creature_rast.size
    c_frame = np.zeros((csz, csz, 4), dtype=np.uint8)
    cx, cy = float(snap["center"][0]), float(snap["center"][1])
    ox, oy = int(round(cx - csz * 0.5)), int(round(cy - csz * 0.5))
    creature_rast.render(c_frame, snap, (ox, oy), dt=1 / 60, debug=False)

    # Clip creature box to preview (w, h)
    x0 = max(0, ox)
    y0 = max(0, oy)
    x1 = min(w, ox + csz)
    y1 = min(h, oy + csz)
    if x1 > x0 and y1 > y0:
        sub_c = c_frame[y0 - oy : y1 - oy, x0 - ox : x1 - ox]
        ca = sub_c[..., 3:4].astype(np.float32) / 255.0
        c_rgb_pre = sub_c[..., [2, 1, 0]].astype(np.float32) / 255.0
        rgb[y0:y1, x0:x1] = c_rgb_pre + rgb[y0:y1, x0:x1] * (1.0 - ca)

    return (np.clip(rgb, 0.0, 1.0) * 255.0).astype(np.uint8)


def _rgb_to_photoimage(rgb_arr: np.ndarray) -> tk.PhotoImage:
    """Convert an (H, W, 3) uint8 numpy array to a Tkinter PhotoImage via binary PPM."""
    h, w = rgb_arr.shape[:2]
    header = f"P6 {w} {h} 255\n".encode("ascii")
    ppm_bytes = header + np.ascontiguousarray(rgb_arr, dtype=np.uint8).tobytes()
    return tk.PhotoImage(width=w, height=h, data=ppm_bytes, format="PPM")


class TrailStudio:
    """Full Trail Studio configuration editor & live preview controller."""

    def __init__(
        self,
        trails_cfg: dict[str, Any],
        preset_store: PresetStore | None = None,
        on_apply: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
        on_clear_trails: Callable[[], None] | None = None,
        theme_name: str = "cosmos",
        on_commit: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
        body_state: dict[str, Any] | None = None,
        on_body_apply: Callable[[dict[str, Any]], None] | None = None,
        on_body_commit: Callable[[dict[str, Any]], None] | None = None,
        stats_provider: Callable[[], dict[str, Any]] | None = None,
        expert_mode: bool = True,
        on_mode_change: Callable[[bool], None] | None = None,
        motion_state: dict[str, Any] | None = None,
        on_motion_apply: Callable[[dict[str, Any]], None] | None = None,
        on_motion_commit: Callable[[dict[str, Any]], None] | None = None,
        host: Any | None = None,
    ):
        # V1.6: the shared UI host owns the single app Tk root. When
        # absent (tests / standalone use) we keep the legacy behaviour
        # and create a private root on first open.
        self.host = host
        self.store = preset_store or PresetStore()
        # on_apply  -> live preview only: update the running desktop engine.
        # on_commit -> apply + persist to disk (explicit Apply/Revert/select).
        self.on_apply = on_apply or (lambda cfg, preset: None)
        self.on_commit = on_commit or self.on_apply
        self.on_clear_trails = on_clear_trails or (lambda: None)
        self.theme_name = theme_name
        # Body/appearance callbacks mirror the same preview-vs-commit split.
        self.on_body_apply = on_body_apply or (lambda body: None)
        self.on_body_commit = on_body_commit or self.on_body_apply
        self.stats_provider = stats_provider
        # Simple/Expert: Simple hides the Advanced & Manage tabs so casual
        # editing stays uncluttered. Persisted via on_mode_change callback.
        self.expert_mode: bool = bool(expert_mode)
        self.on_mode_change = on_mode_change or (lambda expert: None)

        # Creature appearance state — same working/committed transaction as
        # trail state: edits preview live, Apply persists, Revert restores.
        self.working_body: dict[str, Any] = {
            "size": 1.0, "match_trails": True,
            "theme": theme_name, "opacity": 0.92,
            "palette": normalize_hex_palette(None),
        }
        if isinstance(body_state, dict):
            self.working_body.update(
                {k: v for k, v in body_state.items() if k in self.working_body})
        self.committed_body = copy.deepcopy(self.working_body)
        self._body_syncing = False

        # Motion Anticipation state (V1.5): the five expressiveness
        # knobs + per-maneuver overrides — same working/committed
        # transaction and same live-preview-vs-Apply split as body.
        self.on_motion_apply = on_motion_apply or (lambda mo: None)
        self.on_motion_commit = on_motion_commit or self.on_motion_apply
        self.working_motion: dict[str, Any] = {
            "style": "expressive", "anticipation": 0.7,
            "anticipation_time": 1.0, "follow_through": 0.7,
            "elasticity": 0.7, "recovery_softness": 0.5,
            "per_maneuver": {},
        }
        if isinstance(motion_state, dict):
            for k, v in motion_state.items():
                if k == "per_maneuver" and isinstance(v, dict):
                    self.working_motion["per_maneuver"] = copy.deepcopy(v)
                elif k in self.working_motion:
                    self.working_motion[k] = v
        self.committed_motion = copy.deepcopy(self.working_motion)
        self._motion_syncing = False

        # Committed state (for Revert) vs Working state
        self.committed_cfg = copy.deepcopy(trails_cfg)
        self.working_cfg = copy.deepcopy(trails_cfg)

        init_preset = self._load_initial_preset()
        self.committed_preset = copy.deepcopy(init_preset)
        self.working_preset = copy.deepcopy(init_preset)

        self.selected_layer_idx: int = 0
        self.selected_stop_idx: int = 0
        self.clipboard_layer: dict[str, Any] | None = None
        self.unsaved_changes: bool = False

        # Session Undo / Redo stacks — unified snapshots of the FULL editor
        # transaction state (trails config, preset, appearance/body) so a
        # single undo restores the whole editing surface consistently.
        self.undo_stack: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
        self.redo_stack: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
        # Continuous-gesture coalescing: slider drags fire mutation
        # callbacks per tick; one gesture key = one undo step.
        self._gesture_key: str | None = None
        self._gesture_ts: float = 0.0
        self.randomizer = TrailRandomizer()

        # Dedicated preview engine & creature rasterizer
        self.preview_engine = TrailEngine(copy.deepcopy(self.working_cfg), self.store, seed=77)
        self.preview_engine.load_preset(copy.deepcopy(self.working_preset), clear_existing=True)
        self.preview_creature = Rasterizer(
            240, theme=self.theme_name, effects=2, trail=False,
            res_scale=2)

        self.preview_path: str = "figure_eight"
        self.preview_speed: float = 1.0
        self.preview_paused: bool = False
        self.preview_bg: str = "deep_space"
        self.preview_t: float = 0.0
        self.live_desktop_apply: bool = True

        # Cached thumbnail PhotoImages by preset_id
        self._thumb_cache: dict[str, tk.PhotoImage] = {}
        self._thumb_theme = None
        self._preview_photo: tk.PhotoImage | None = None
        self._grad_photo: tk.PhotoImage | None = None

        # Tk widgets (created lazily on open_window)
        self.root: tk.Misc | None = None
        self.win: tk.Toplevel | tk.Tk | None = None
        self._is_open: bool = False
        self._suppress_callbacks: bool = False
        self._last_preview_tick: float = 0.0
        # Adaptive preview scheduling: EMA of frame cost; a slow preview
        # self-throttles instead of starving the desktop loop.
        self._preview_cost_ms: float = 8.0
        self._preview_dirty: bool = True
        self._last_stats_tick: float = 0.0

    def _load_initial_preset(self) -> dict[str, Any]:
        cw = self.working_cfg.get("custom_working")
        if isinstance(cw, dict):
            try:
                return validate_preset_dict(cw, strict=False)
            except Exception:
                pass
        pid = self.working_cfg.get("active_preset", "nebula_silk")
        return self.store.get(pid) or copy.deepcopy(BUNDLED_PRESETS["nebula_silk"])

    # ========================================================================
    # Programmatic State Manipulation (used by both UI callbacks and tests)
    # ========================================================================
    @property
    def active_layer(self) -> dict[str, Any]:
        layers = self.working_preset.get("layers", [])
        if not layers:
            layers.append(default_layer("layer_1", "Layer 1", "ribbon"))
        self.selected_layer_idx = max(0, min(len(layers) - 1, self.selected_layer_idx))
        return layers[self.selected_layer_idx]

    def _record_undo(self) -> None:
        self.undo_stack.append((
            copy.deepcopy(self.working_cfg),
            copy.deepcopy(self.working_preset),
            copy.deepcopy(self.working_body),
            copy.deepcopy(self.working_motion),
        ))
        if len(self.undo_stack) > 40:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        # A discrete edit ends any in-flight gesture so the next
        # continuous burst starts a fresh undo step.
        self._gesture_key = None

    def _record_undo_coalesced(self, key: str, window_s: float = 0.6) -> None:
        """Record one undo step per continuous gesture.

        Slider drags fire mutation callbacks per tick; snapshots are
        coalesced per `key` within `window_s` so a drag = one undo step
        while distinct edits still stack normally.
        """
        now = time.monotonic()
        if self._gesture_key != key or now - self._gesture_ts > window_s:
            self._record_undo()
        self._gesture_key = key
        self._gesture_ts = now

    def _mark_modified(self, sync_desktop: bool = True) -> None:
        self.unsaved_changes = True
        self._preview_dirty = True
        self.working_cfg["custom_working"] = copy.deepcopy(self.working_preset)
        self.preview_engine.cfg = copy.deepcopy(self.working_cfg)
        self.preview_engine.load_preset(copy.deepcopy(self.working_preset), clear_existing=False)
        if sync_desktop and self.live_desktop_apply:
            self.on_apply(copy.deepcopy(self.working_cfg), copy.deepcopy(self.working_preset))
        self._refresh_status_bar()

    def select_preset(self, preset_id: str) -> dict[str, Any]:
        """Choosing a preset is an explicit committed action (applies + saves)."""
        p = self.store.get(preset_id)
        if p is None:
            raise ValidationError(f"Preset '{preset_id}' not found")
        self._record_undo()
        self.working_preset = copy.deepcopy(p)
        self.working_cfg["active_preset"] = p["id"]
        self.working_cfg["custom_working"] = None
        self.selected_layer_idx = 0
        self.selected_stop_idx = 0
        self.committed_cfg = copy.deepcopy(self.working_cfg)
        self.committed_preset = copy.deepcopy(self.working_preset)
        # A preset commits trails. Keep pending appearance and motion edits
        # visible in the footer and protected by the close prompt.
        self.unsaved_changes = self._compute_unsaved()
        self._preview_dirty = True
        self.preview_engine.load_preset(copy.deepcopy(p), clear_existing=True)
        self._warm_preview_engine()
        self.on_commit(copy.deepcopy(self.working_cfg), copy.deepcopy(self.working_preset))
        self._sync_all_widgets()
        return copy.deepcopy(self.working_preset)

    def _preview_body_radius(self) -> float:
        """Preview-canvas body radius from working_body['size'].

        Soft-clamped so the largest UI size still reads cleanly inside
        the preview dock (200% maps to ~162% display)."""
        size = float(np.clip(self.working_body.get("size", 1.0), 0.5, 2.0))
        pv = size if size <= 1.5 else 1.5 + (size - 1.5) * 0.25
        return 17.0 * pv

    def _warm_preview_engine(self, steps: int = 32, w: int = 340, h: int = 230) -> None:
        """Pre-step preview engine so a rich trail is immediately visible."""
        dt = 1.0 / 30.0
        br = self._preview_body_radius()
        ss = float(np.clip(self.working_body.get("size", 1.0), 0.5, 2.0))
        for _ in range(steps):
            self.preview_t += dt * self.preview_speed
            snap = generate_demo_snapshot(self.preview_path, self.preview_t, w=w, h=h,
                                          body_radius=br, size_scale=ss,
                                          motion_ctx=self._motion_ctx())
            self.preview_engine.step(dt * self.preview_speed, snap)

    def _restore_snapshot(self, snap: tuple[dict[str, Any], dict[str, Any], dict[str, Any]]) -> None:
        self.working_cfg, self.working_preset, self.working_body = (
            copy.deepcopy(snap[0]), copy.deepcopy(snap[1]), copy.deepcopy(snap[2]))
        motion_changed = len(snap) > 3 and snap[3] != self.working_motion
        if motion_changed:
            self.working_motion = copy.deepcopy(snap[3])
        self.preview_engine.cfg = copy.deepcopy(self.working_cfg)
        self.preview_engine.load_preset(
            copy.deepcopy(self.working_preset), clear_existing=False)
        self._refresh_preview_theme()
        self.unsaved_changes = self._compute_unsaved()
        if self.live_desktop_apply:
            self.on_apply(copy.deepcopy(self.working_cfg),
                          copy.deepcopy(self.working_preset))
            self.on_body_apply(copy.deepcopy(self.working_body))
            if motion_changed:
                self.on_motion_apply(copy.deepcopy(self.working_motion))
        self._sync_all_widgets()

    def _refresh_preview_theme(self) -> None:
        self.theme_name = self.working_body.get("theme", self.theme_name)
        if self.theme_name == "custom":
            set_custom_palette(self.working_body.get("palette"))
        self.preview_creature.set_theme(self.theme_name)
        self._preview_dirty = True

    def _compute_unsaved(self) -> bool:
        """True when any working transaction diverges from committed.

        Recomputed honestly (not merely OR-ed) after external syncs so a
        value the app committed from elsewhere (tray/Nest) can neither
        leave a phantom dirty flag nor be reverted later on close."""
        return (
            self.working_cfg != self.committed_cfg
            or self.working_preset != self.committed_preset
            or self.working_body != self.committed_body
            or self.working_motion != self.committed_motion)

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        self.redo_stack.append((
            copy.deepcopy(self.working_cfg),
            copy.deepcopy(self.working_preset),
            copy.deepcopy(self.working_body),
            copy.deepcopy(self.working_motion)))
        self._restore_snapshot(self.undo_stack.pop())
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        self.undo_stack.append((
            copy.deepcopy(self.working_cfg),
            copy.deepcopy(self.working_preset),
            copy.deepcopy(self.working_body),
            copy.deepcopy(self.working_motion)))
        self._restore_snapshot(self.redo_stack.pop())
        return True

    def apply_changes(self) -> None:
        """Commit working state: adopt as committed + persist to disk."""
        self.committed_cfg = copy.deepcopy(self.working_cfg)
        self.committed_preset = copy.deepcopy(self.working_preset)
        self.committed_body = copy.deepcopy(self.working_body)
        self.committed_motion = copy.deepcopy(self.working_motion)
        self.unsaved_changes = False
        self._gesture_key = None        # commit is a gesture boundary
        self.on_commit(copy.deepcopy(self.working_cfg), copy.deepcopy(self.working_preset))
        self.on_body_commit(copy.deepcopy(self.committed_body))
        self.on_motion_commit(copy.deepcopy(self.committed_motion))
        self._refresh_status_bar()

    def revert_changes(self) -> None:
        """Restore last committed state into the editor and the desktop."""
        self._record_undo()
        self.working_cfg = copy.deepcopy(self.committed_cfg)
        self.working_preset = copy.deepcopy(self.committed_preset)
        self.working_body = copy.deepcopy(self.committed_body)
        self.working_motion = copy.deepcopy(self.committed_motion)
        self.unsaved_changes = False
        self.preview_engine.cfg = copy.deepcopy(self.working_cfg)
        self.preview_engine.load_preset(copy.deepcopy(self.working_preset), clear_existing=True)
        self._refresh_preview_theme()
        # Commit path so the desktop engine AND disk return to committed state
        self.on_commit(copy.deepcopy(self.committed_cfg), copy.deepcopy(self.committed_preset))
        self.on_body_commit(copy.deepcopy(self.committed_body))
        self.on_motion_commit(copy.deepcopy(self.committed_motion))
        self._sync_all_widgets()

    def reset_to_bundled(self) -> None:
        pid = self.working_preset.get("id", "nebula_silk")
        if pid in BUNDLED_PRESETS:
            self.select_preset(pid)
        else:
            self.select_preset("nebula_silk")

    def toggle_favorite(self, preset_id: str | None = None) -> bool:
        pid = preset_id or self.working_preset["id"]
        favs = list(self.working_cfg.get("favorites", []))
        if pid in favs:
            favs.remove(pid)
            is_fav = False
        else:
            favs.append(pid)
            is_fav = True
        self.working_cfg["favorites"] = favs
        self.committed_cfg["favorites"] = list(favs)
        self.on_commit(copy.deepcopy(self.working_cfg), copy.deepcopy(self.working_preset))
        self._rebuild_gallery_cards()
        return is_fav

    def sync_from_app(self, trails_cfg: dict[str, Any],
                      preset: dict[str, Any] | None = None) -> None:
        """Fold an externally-committed change (e.g. tray menu) into state.

        Scalar changes merge into both committed and working config while
        preserving in-flight preset edits. A preset hand-off replaces both
        committed and working presets outright.
        """
        if preset is not None:
            self.committed_preset = copy.deepcopy(preset)
            self.working_preset = copy.deepcopy(preset)
            self.unsaved_changes = False
            self.selected_layer_idx = 0
            self.preview_engine.load_preset(
                copy.deepcopy(preset), clear_existing=True)

        self.committed_cfg = copy.deepcopy(trails_cfg)
        self.working_cfg = copy.deepcopy(trails_cfg)

        # Committed preset pointers must always reflect committed_preset
        self.committed_cfg["active_preset"] = self.committed_preset["id"]
        bundled = BUNDLED_PRESETS.get(self.committed_preset["id"])
        self.committed_cfg["custom_working"] = (
            None if bundled == self.committed_preset
            else copy.deepcopy(self.committed_preset))

        if self.unsaved_changes:
            # in-flight preset edits stay attached to the working config
            self.working_cfg["custom_working"] = copy.deepcopy(self.working_preset)
            self.working_cfg["active_preset"] = self.working_preset["id"]

        if self.is_open:
            self._sync_all_widgets()

    # ---- Creature body / appearance ----------------------------------------
    BODY_PRESETS = (("Tiny", 0.5), ("Small", 0.75), ("Normal", 1.0),
                    ("Large", 1.5), ("Giant", 2.0))
    BODY_SLIDER_MIN, BODY_SLIDER_MAX = 0.5, 2.0
    # name -> (min, max): the five expressiveness knobs + UI ranges.
    # anticipation_time is a duration multiplier (0.5 = snappy,
    # 2.0 = long deliberate windups); the rest are 0..1 intensities.
    MOTION_KNOBS: dict[str, tuple[float, float]] = {
        "anticipation": (0.0, 1.0),
        "anticipation_time": (0.5, 2.0),
        "follow_through": (0.0, 1.0),
        "elasticity": (0.0, 1.0),
        "recovery_softness": (0.0, 1.0),
    }
    MOTION_KNOB_LABELS = {
        "anticipation": "Anticipation (windup reach)",
        "anticipation_time": "Windup duration",
        "follow_through": "Follow-through overshoot",
        "elasticity": "Elasticity (launch recoil)",
        "recovery_softness": "Recovery softness",
    }

    def _record_body_undo(self) -> None:
        """Snapshot editor state BEFORE a body mutation — MUST be called
        before working_body is mutated so the snapshot captures the
        pre-edit state. Drags coalesce to one undo step per gesture."""
        self._record_undo_coalesced("body")

    def _body_changed(self, sync_desktop: bool = True) -> None:
        """A working_body field changed: preview live, flag unsaved state."""
        self.unsaved_changes = True
        self._preview_dirty = True
        if self._is_open:
            self._sync_body_widgets()
            self._gallery_dirty = True
            self._refresh_status_bar()
        self._sync_motion_widgets()
        if sync_desktop and self.live_desktop_apply:
            self.on_body_apply(copy.deepcopy(self.working_body))

    def set_body_size_ui(self, scale: float, preview: bool = True) -> None:
        """Slider/preset path — clamps to the UI range and previews."""
        s = float(np.clip(scale, self.BODY_SLIDER_MIN, self.BODY_SLIDER_MAX))
        if self._body_syncing or abs(s - float(self.working_body["size"])) < 1e-4:
            return
        self._record_body_undo()
        self.working_body["size"] = s
        self._body_changed(sync_desktop=preview)

    def set_body_preset(self, name: str) -> None:
        for label, val in self.BODY_PRESETS:
            if label == name:
                self.set_body_size_ui(val)
                return

    def set_match_trails(self, on: bool) -> None:
        if bool(self.working_body["match_trails"]) == bool(on):
            return
        self._record_body_undo()
        self.working_body["match_trails"] = bool(on)
        self._body_changed()

    def set_body_theme(self, name: str) -> None:
        if name == self.working_body.get("theme"):
            return
        self._record_body_undo()
        self.working_body["theme"] = name
        self._refresh_preview_theme()
        self._body_changed()

    def _apply_custom_palette(self, pal: dict) -> None:
        """One undo step: write the normalized palette AND switch the
        working theme to 'custom' so the edit is immediately visible."""
        norm = normalize_hex_palette(pal)
        if norm == self.working_body.get("palette") and \
                self.working_body.get("theme") == "custom":
            return
        self._record_undo()   # discrete action — one undo step per pick
        self.working_body["palette"] = norm
        self.working_body["theme"] = "custom"
        self._refresh_preview_theme()
        self._body_changed()

    def set_palette_color(self, role: str, hexstr: str) -> None:
        if role not in THEME_KEYS:
            return
        pal = dict(self.working_body.get("palette") or {})
        pal[role] = hexstr
        self._apply_custom_palette(pal)

    def seed_palette_from_theme(self, name: str) -> None:
        """Copy a bundled theme's colors into the custom palette."""
        if name not in THEMES or name == "custom":
            return
        self._apply_custom_palette({k: rgb01_to_hex(THEMES[name][k])
                                    for k in THEME_KEYS})

    def randomize_body_colors(self) -> None:
        """Roll a coherent random palette and switch to custom."""
        self._apply_custom_palette(random_palette())

    def pick_palette_color(self, role: str) -> None:
        cur = (self.working_body.get("palette") or {}).get(role, "#FFFFFF")
        try:
            _rgb, hexcol = colorchooser.askcolor(color=cur, parent=self.win)
        except Exception:
            return
        if hexcol:
            self.set_palette_color(role, hexcol)

    def set_body_opacity(self, opacity: float) -> None:
        o = float(np.clip(opacity, 0.25, 1.0))
        if abs(o - float(self.working_body["opacity"])) < 1e-4:
            return
        self._record_body_undo()
        self.working_body["opacity"] = o
        self._body_changed()

    def sync_body_size(self, scale: float) -> None:
        """Adopt an externally-committed size (tray menu) — no dirty flag."""
        self.working_body["size"] = float(scale)
        self.committed_body["size"] = float(scale)
        if self._is_open:
            self._sync_body_widgets()

    def _sync_body_widgets(self) -> None:
        """Push working_body into the Appearance tab widgets."""
        if not self._is_open or self.win is None or \
                not hasattr(self, "var_body_size"):
            return
        self._body_syncing = True
        try:
            s = float(self.working_body["size"])
            self.var_body_size.set(s)
            self.lbl_body_size_val.configure(
                text=f"{int(round(s * 100))}%")
            # ~150px silhouette diameter at 100% (measured at radius ~20)
            self.lbl_body_diameter.configure(
                text=f"≈ {int(round(150 * s))} px body")
            self.var_match_trails.set(bool(self.working_body["match_trails"]))
            self.var_body_theme.set(str(self.working_body["theme"]))
            self.var_body_opacity.set(float(self.working_body["opacity"]))
            self.lbl_body_opacity.configure(
                text=f"{self.var_body_opacity.get():.0%}")
            for name, btn in self._theme_buttons.items():
                selected = name == self.var_body_theme.get()
                btn.configure(bg=C_CARD_SEL if selected else C_CARD,
                              fg=C_ACCENT_HI if selected else C_TEXT,
                              highlightbackground=C_ACCENT_HI if selected else C_CARD)
            for scale, btn in self._size_buttons.items():
                btn.configure(style="Accent.TButton" if abs(s - scale) < 1e-4
                              else "Studio.TButton")
            self._sync_palette_swatches()
        finally:
            self._body_syncing = False

    def _sync_palette_swatches(self) -> None:
        pal = self.working_body.get("palette") or {}
        for role, btn in getattr(self, "_swatch_btns", {}).items():
            c = pal.get(role, "#FFFFFF")
            fg = readable_fg(c)
            btn.configure(bg=c, fg=fg, text=c.upper(),
                          activeforeground=fg, activebackground=c)

    def _on_body_slider(self, *_args) -> None:
        self.set_body_size_ui(self.var_body_size.get())

    def _on_seed_theme_changed(self, *_args) -> None:
        # Restore the prompt so selecting the same theme still fires an event.
        if not self._body_syncing:
            name = self.var_seed_theme.get()
            self.var_seed_theme.set("Choose theme")
            self.seed_palette_from_theme(name)

    def _on_body_opacity_slider(self, *_args) -> None:
        if not self._body_syncing:
            self.set_body_opacity(self.var_body_opacity.get())

    # ---- Motion Anticipation API (V1.5, Motion tab) ----------------------
    def _motion_changed(self, sync_desktop: bool = True) -> None:
        self.unsaved_changes = True
        self._preview_dirty = True
        if sync_desktop and self.live_desktop_apply:
            self.on_motion_apply(copy.deepcopy(self.working_motion))
        self._refresh_status_bar()

    def set_motion_knob(self, name: str, value: float) -> None:
        if name not in self.MOTION_KNOBS:
            return
        lo, hi = self.MOTION_KNOBS[name]
        v = float(np.clip(value, lo, hi))
        if self._motion_syncing or \
                abs(v - float(self.working_motion[name])) < 1e-4:
            return
        self._record_undo_coalesced(f"motion:{name}")
        self.working_motion[name] = v
        if name == "anticipation" and v < 1e-4:
            # Master gate at zero is the documented "custom/off" floor
            pass
        self._motion_changed()

    def set_motion_style(self, name: str) -> None:
        if name == self.working_motion.get("style"):
            return
        self._record_undo()
        self.working_motion["style"] = name
        if name in MOTION_STYLES:          # preset writes the five knobs
            self.working_motion.update(
                {k: float(MOTION_STYLES[name][k]) for k in self.MOTION_KNOBS})
        self._motion_changed()
        self._sync_motion_widgets()

    def set_maneuver_override(self, kind: str, field: str,
                              value: float) -> None:
        """Per-maneuver anticipation override (lean/gather/elongate)."""
        if kind not in PROFILES or field not in (
                "lean_gain", "gather_gain", "elongate"):
            return
        self._record_undo_coalesced(f"motion:{kind}:{field}")
        ov = self.working_motion["per_maneuver"].setdefault(kind, {})
        ov[field] = float(np.clip(value, 0.0, 2.5))
        self._motion_changed()

    def clear_maneuver_override(self, kind: str) -> None:
        if kind in self.working_motion["per_maneuver"]:
            self._record_undo()
            del self.working_motion["per_maneuver"][kind]
            self._motion_changed()
            self._sync_motion_widgets()

    def _motion_ctx(self) -> dict[str, float]:
        return {k: float(self.working_motion[k]) for k in self.MOTION_KNOBS}

    def sync_motion(self, mo: dict[str, Any]) -> None:
        """Adopt an externally-committed motion config (tray) — no dirty."""
        for k in self.MOTION_KNOBS:
            if k in mo:
                self.working_motion[k] = self.committed_motion[k] = float(mo[k])
        if "style" in mo:
            self.working_motion["style"] = self.committed_motion["style"] = \
                str(mo["style"])
        if isinstance(mo.get("per_maneuver"), dict):
            pm = copy.deepcopy(mo["per_maneuver"])
            self.working_motion["per_maneuver"] = pm
            self.committed_motion["per_maneuver"] = copy.deepcopy(pm)
        self.unsaved_changes = self._compute_unsaved()
        self._preview_dirty = True
        if self._is_open:
            self._sync_motion_widgets()
            self._refresh_status_bar()

    def _sync_motion_widgets(self) -> None:
        if not self._is_open or self.win is None or \
                not hasattr(self, "var_motion_style"):
            return
        self._motion_syncing = True
        try:
            self.var_motion_style.set(str(self.working_motion["style"]))
            for name, var in self._motion_vars.items():
                var.set(float(self.working_motion[name]))
            kind = self.var_mv_kind.get() if hasattr(
                self, "var_mv_kind") else "swoop"
            ov = self.working_motion["per_maneuver"].get(kind, {})
            self._mv_vars["lean_gain"].set(float(ov.get(
                "lean_gain", PROFILES[kind].lean_gain)))
            self._mv_vars["gather_gain"].set(float(ov.get(
                "gather_gain", PROFILES[kind].gather_gain)))
            self._mv_vars["elongate"].set(float(ov.get(
                "elongate", PROFILES[kind].elongate)))
        finally:
            self._motion_syncing = False

    def _on_motion_style_changed(self, *_args) -> None:
        if not self._motion_syncing:
            self.set_motion_style(self.var_motion_style.get())

    def _on_mv_kind_changed(self, *_args) -> None:
        self._sync_motion_widgets()

    def _on_motion_slider(self, name: str, *_args) -> None:
        if not self._motion_syncing:
            self.set_motion_knob(name, self._motion_vars[name].get())

    def _on_mv_slider(self, field: str, *_args) -> None:
        if not self._motion_syncing:
            self.set_maneuver_override(
                self.var_mv_kind.get(), field, self._mv_vars[field].get())

    # ---- Layer operations (Section 5.1) ------------------------------------
    def add_layer(self, family: str = "particles") -> dict[str, Any]:
        layers = self.working_preset["layers"]
        if len(layers) >= MAX_LAYERS:
            raise ValidationError(f"Maximum of {MAX_LAYERS} layers reached")
        self._record_undo()
        idx = len(layers) + 1
        lid = f"layer_{idx}"
        existing_ids = {l["id"] for l in layers}
        while lid in existing_ids:
            idx += 1
            lid = f"layer_{idx}"
        new_lyr = default_layer(lid, f"Layer {len(layers) + 1} ({family})", family)
        layers.append(new_lyr)
        self.selected_layer_idx = len(layers) - 1
        self._mark_modified()
        self._sync_all_widgets()
        return new_lyr

    def delete_layer(self, index: int | None = None) -> bool:
        layers = self.working_preset["layers"]
        if len(layers) <= 1:
            return False
        idx = self.selected_layer_idx if index is None else int(index)
        if not (0 <= idx < len(layers)):
            return False
        self._record_undo()
        layers.pop(idx)
        self.selected_layer_idx = max(0, min(len(layers) - 1, idx))
        self._mark_modified()
        self._sync_all_widgets()
        return True

    def duplicate_layer(self, index: int | None = None) -> dict[str, Any]:
        layers = self.working_preset["layers"]
        if len(layers) >= MAX_LAYERS:
            raise ValidationError(f"Maximum of {MAX_LAYERS} layers reached")
        idx = self.selected_layer_idx if index is None else int(index)
        src = copy.deepcopy(layers[idx])
        self._record_undo()
        n = len(layers) + 1
        existing_ids = {l["id"] for l in layers}
        lid = f"{src['id']}_copy"
        while lid in existing_ids:
            lid = f"{src['id']}_{n}"
            n += 1
        src["id"] = lid
        src["name"] = f"{src['name']} Copy"
        layers.insert(idx + 1, src)
        self.selected_layer_idx = idx + 1
        self._mark_modified()
        self._sync_all_widgets()
        return src

    def reorder_layer(self, delta: int) -> bool:
        layers = self.working_preset["layers"]
        i = self.selected_layer_idx
        j = i + int(delta)
        if not (0 <= j < len(layers)):
            return False
        self._record_undo()
        layers[i], layers[j] = layers[j], layers[i]
        self.selected_layer_idx = j
        self._mark_modified()
        self._sync_all_widgets()
        return True

    def rename_layer(self, new_name: str, index: int | None = None) -> None:
        idx = self.selected_layer_idx if index is None else int(index)
        if new_name.strip():
            self._record_undo()
            self.working_preset["layers"][idx]["name"] = new_name.strip()[:48]
            self._mark_modified()
            self._sync_all_widgets()

    def reset_layer(self, index: int | None = None) -> None:
        idx = self.selected_layer_idx if index is None else int(index)
        old = self.working_preset["layers"][idx]
        self._record_undo()
        self.working_preset["layers"][idx] = default_layer(old["id"], old["name"], old["family"])
        self._mark_modified()
        self._sync_all_widgets()

    def toggle_solo_layer(self, index: int | None = None) -> bool:
        idx = self.selected_layer_idx if index is None else int(index)
        lyr = self.working_preset["layers"][idx]
        self._record_undo()
        new_solo = not bool(lyr.get("solo", False))
        for i, l in enumerate(self.working_preset["layers"]):
            l["solo"] = new_solo if i == idx else False
        self._mark_modified()
        self._sync_all_widgets()
        return new_solo

    def copy_layer_settings(self) -> None:
        self.clipboard_layer = copy.deepcopy(self.active_layer)

    def paste_layer_settings(self) -> bool:
        if self.clipboard_layer is None:
            return False
        self._record_undo()
        cur = self.active_layer
        lid, lname = cur["id"], cur["name"]
        pasted = copy.deepcopy(self.clipboard_layer)
        pasted["id"] = lid
        pasted["name"] = lname
        self.working_preset["layers"][self.selected_layer_idx] = pasted
        self._mark_modified()
        self._sync_all_widgets()
        return True

    # ---- Gradient stop operations (Section 9.6) ----------------------------
    def add_gradient_stop(self, position: float = 0.5, color: str = "#48CAE4", opacity: float = 0.9) -> None:
        stops = self.active_layer.setdefault("gradient_stops", [])
        if len(stops) >= 12:
            return
        self._record_undo()
        stops.append({
            "position": float(np.clip(position, 0.0, 1.0)),
            "color": color.upper(),
            "opacity": float(np.clip(opacity, 0.0, 1.0)),
        })
        stops.sort(key=lambda s: s["position"])
        self.selected_stop_idx = min(len(stops) - 1, max(0, self.selected_stop_idx))
        self._mark_modified()
        self._sync_all_widgets()

    def remove_gradient_stop(self, index: int | None = None) -> bool:
        stops = self.active_layer.get("gradient_stops", [])
        if len(stops) <= 2:
            return False
        idx = self.selected_stop_idx if index is None else int(index)
        if not (0 <= idx < len(stops)):
            return False
        self._record_undo()
        stops.pop(idx)
        self.selected_stop_idx = max(0, min(len(stops) - 1, idx))
        self._mark_modified()
        self._sync_all_widgets()
        return True

    def update_gradient_stop(self, index: int, position: float | None = None, color: str | None = None, opacity: float | None = None) -> None:
        stops = self.active_layer.get("gradient_stops", [])
        if not (0 <= index < len(stops)):
            return
        self._record_undo()
        st = stops[index]
        if position is not None:
            st["position"] = float(np.clip(position, 0.0, 1.0))
        if color is not None:
            c = color.strip().upper()
            if not c.startswith("#"):
                c = "#" + c
            if len(c) == 7:
                st["color"] = c
        if opacity is not None:
            st["opacity"] = float(np.clip(opacity, 0.0, 1.0))
        stops.sort(key=lambda s: s["position"])
        self.active_layer["base_color"] = stops[0]["color"]
        self.active_layer["secondary_color"] = stops[-1]["color"]
        self._mark_modified()
        self._sync_all_widgets()

    def set_layer_param(self, key: str, value: Any) -> None:
        """Set a parameter on the active layer (or behavior/quality block)."""
        self._record_undo()
        self._set_layer_param(key, value)

    def _set_layer_param(self, key: str, value: Any) -> None:
        """Mutation half of set_layer_param — callers that already recorded
        (coalesced gestures) use this to avoid double undo entries."""
        if key.startswith("behavior."):
            subk = key.split(".", 1)[1]
            self.working_preset.setdefault("behavior", {})[subk] = value
        elif key.startswith("quality."):
            subk = key.split(".", 1)[1]
            self.working_cfg.setdefault("quality", {})[subk] = value
        elif "." in key:
            grp, subk = key.split(".", 1)
            self.active_layer.setdefault(grp, {})[subk] = value
        else:
            self.active_layer[key] = value
        self._mark_modified()

    # ========================================================================
    # Thumbnail & Preview Rendering
    # ========================================================================
    def render_preset_thumbnail_array(self, preset_id: str, w: int = 136, h: int = 68) -> np.ndarray:
        """Render a deterministic preview thumbnail array (H, W, 3) for `preset_id`."""
        eng = TrailEngine(copy.deepcopy(self.working_cfg), self.store, seed=19)
        p = self.store.get(preset_id) or copy.deepcopy(BUNDLED_PRESETS["nebula_silk"])
        eng.load_preset(p, clear_existing=True)
        eng.cfg["quality"]["res_scale"] = 2
        rast = Rasterizer(88, theme=self.theme_name, effects=2, trail=False, res_scale=2)

        for step_i in range(28):
            t = step_i * (1.0 / 30.0)
            snap = generate_demo_snapshot("swoop", t, w=w, h=h, body_radius=10.0)
            snap["speed"] = 440.0
            eng.step(1.0 / 30.0, snap)
        return render_preview_rgba(eng, rast, snap, w=w, h=h, bg_mode="deep_space", theme_name=self.theme_name)

    def step_preview_frame(self, dt: float = 1 / 30, w: int = 340, h: int = 230) -> np.ndarray:
        """Advance the studio's live preview simulation and return (H, W, 3) RGB uint8."""
        # V1.4 parity: the preview creature & engine track the live
        # working appearance — size, opacity, match_trails — so every
        # Appearance and Motion Composer edit is visible in the dock.
        size = float(np.clip(self.working_body.get("size", 1.0), 0.5, 2.0))
        self.preview_engine.match_body = bool(
            self.working_body.get("match_trails", True))
        self.preview_creature.opacity = float(
            self.working_body.get("opacity", 0.92))
        br = self._preview_body_radius()
        if not self.preview_paused:
            self.preview_t += dt * self.preview_speed
        snap = generate_demo_snapshot(self.preview_path, self.preview_t,
                                      w=w, h=h, body_radius=br,
                                      size_scale=size,
                                      motion_ctx=self._motion_ctx())
        if not self.preview_paused:
            self.preview_engine.step(dt * self.preview_speed, snap)
        return render_preview_rgba(
            self.preview_engine,
            self.preview_creature,
            snap,
            w=w,
            h=h,
            bg_mode=self.preview_bg,
            theme_name=self.theme_name,
        )

    # ========================================================================
    # Tkinter Window Lifecycle & Non-Blocking Main-Thread Pump
    # ========================================================================
    @property
    def is_open(self) -> bool:
        return bool(self._is_open and self.win is not None)

    def open_window(self, focus_tab: str | None = None) -> None:
        """Open or bring Trail Studio to front without blocking Diffy's loop."""
        if self.is_open:
            try:
                self.win.deiconify()
                self.win.lift()
                self._focus_named_tab(focus_tab)
                return
            except tk.TclError:
                self._is_open = False

        if self.root is None:
            if self.host is not None:
                self.root = self.host.acquire_root()
            else:
                self.root = tk.Tk()
                self.root.withdraw()

        from .cosmotech import toplevel, titlebar, size_grip, appwindow
        self.win, self._body = toplevel(
            self.root, title="Dïffy Trail Studio", borderless=True,
            topmost=False, toolwindow=False,
            on_close=self.close_window, on_escape=self.close_window)
        # Leave the taskbar reachable even on a short secondary display.
        from ..platform_win.nest_window import monitor_work_area
        _, (x, y, right, bottom) = monitor_work_area(*self.win.winfo_pointerxy())
        scale = self._scale = max(1., self.win.winfo_fpixels("1i") / 96.)
        width = min(right - x, round(780 * scale) + 380)
        height = min(bottom - y, round(780 * scale))
        min_w, min_h = min(width, round(600 * scale) + 380), min(height, 610)
        self.win.geometry(f"{width}x{height}+{(x + right - width) // 2}"
                          f"+{(y + bottom - height) // 2}")
        self.win.minsize(min_w, min_h)
        titlebar(self.win, self._body, title="Dïffy",
                 on_close=self.close_window,
                 on_minimize=self.win.iconify, maximizable=True)
        self._appwindow = appwindow

        self._configure_ttk_styles()
        self._build_ui()
        size_grip(self.win, self._body, min_w=min_w, min_h=min_h)
        self._is_open = True
        self._focus_named_tab(focus_tab)
        self._warm_preview_engine()
        self.win.update_idletasks()
        self._sync_all_widgets()
        self._update_preview_canvas()
        self.win.deiconify()
        self._appwindow(self.win)
        log.info("Trail Studio window opened")

    def _focus_named_tab(self, focus_tab: str | None) -> None:
        """Select the tab matching ``tab_<focus_tab>`` if it is present
        (expert-only tabs may be forgotten in simple mode)."""
        tab = getattr(self, f"tab_{focus_tab}", None) if focus_tab else None
        if tab is None:
            return
        try:
            if str(tab) in set(self.notebook.tabs()):
                self.notebook.select(tab)
        except tk.TclError:
            pass

    def close_window(self, interact: bool = True) -> None:
        """Close the editor. interact=True prompts on unsaved changes;
        interact=False (app shutdown) silently restores committed state."""
        if not self._is_open:
            return
        if self.unsaved_changes:
            if interact:
                res = messagebox.askyesnocancel(
                    "Unapplied changes",
                    "You have unapplied changes in Trail Studio.\n\n"
                    "Yes — Apply and save them.\n"
                    "No — Discard and restore the last applied settings.",
                    parent=self.win,
                )
                if res is None:
                    return  # cancel: keep the editor open
                if res:
                    self.apply_changes()
                else:
                    self._restore_committed_to_desktop()
            else:
                self._restore_committed_to_desktop()
        self._is_open = False
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None
        log.info("Trail Studio window closed")

    def _restore_committed_to_desktop(self) -> None:
        """Push committed state back onto the desktop engine (no disk write —
        disk already holds committed state)."""
        motion_changed = self.working_motion != self.committed_motion
        self.working_cfg = copy.deepcopy(self.committed_cfg)
        self.working_preset = copy.deepcopy(self.committed_preset)
        self.working_body = copy.deepcopy(self.committed_body)
        self.working_motion = copy.deepcopy(self.committed_motion)
        self.unsaved_changes = False
        self.on_apply(
            copy.deepcopy(self.committed_cfg),
            copy.deepcopy(self.committed_preset))
        self.on_body_apply(copy.deepcopy(self.committed_body))
        if motion_changed:
            self.on_motion_apply(copy.deepcopy(self.committed_motion))
        self.preview_engine.cfg = copy.deepcopy(self.working_cfg)
        self.preview_engine.load_preset(copy.deepcopy(self.working_preset), clear_existing=True)
        self._refresh_preview_theme()

    def hwnd(self) -> int:
        from .cosmotech import frame_hwnd
        return frame_hwnd(self.win)

    def _tk_died(self) -> None:
        """Called by UIHost when our Tk surface vanished mid-pump."""
        self._is_open = False
        self.win = None

    def _ui_tick(self, now: float) -> None:
        """Host-driven periodic work — preview + stats only.

        The UIHost performs the single shared root.update(); this hook
        just keeps content fresh beforehand. Same cadence logic as the
        legacy standalone pump: ~28 fps adaptive preview, 0.5 s stats.
        """
        if not self._is_open or self.win is None:
            return
        t_now = time.perf_counter() if now is None else now
        # Adaptive preview: aim ~28fps, but never schedule the next frame
        # sooner than ~1.7x measured render cost — a heavy preset preview
        # degrades to ~12-18fps rather than stalling the whole GUI/loop.
        interval = max(1.0 / 28.0, self._preview_cost_ms * 0.0017)
        if (not self.preview_paused or self._preview_dirty) and \
                t_now - self._last_preview_tick >= interval:
            self._last_preview_tick = t_now
            self._update_preview_canvas()
        if t_now - self._last_stats_tick >= 0.5:
            self._last_stats_tick = t_now
            self._update_live_stats()
        if self.tab_presets.winfo_ismapped():
            self._load_visible_thumbnail()

    def pump(self, now: float | None = None) -> None:
        """Standalone non-blocking pump (used when no UIHost is present)."""
        if not self._is_open or self.win is None:
            return
        try:
            self._ui_tick(now)
            self.root.update_idletasks()
            self.root.update()
        except tk.TclError:
            self._tk_died()
        except Exception as e:
            log.warning("Trail Studio pump error: %s", e)

    # ========================================================================
    # UI Construction
    # ========================================================================
    def _configure_ttk_styles(self) -> None:
        # One CosmoTech theme lives in cosmotech.install — applied once on
        # the shared UIHost root before any surface exists; re-asserting
        # here covers the studio's standalone-root fallback path.
        from .cosmotech import install
        install(self.root)
        style = ttk.Style(self.win)
        for name, padding in (("Studio", (12, 9)), ("Layers", (5, 6))):
            base = f"{name}.TNotebook"
            style.configure(base, tabmargins=0, background=C_BG,
                            bordercolor=C_PANEL, lightcolor=C_PANEL,
                            darkcolor=C_PANEL, borderwidth=0)
            style.configure(base + ".Tab", background=C_BG, padding=padding,
                            foreground=C_MUTED, font=(FONT_SEMI, 9),
                            borderwidth=0, lightcolor=C_BG, darkcolor=C_BG,
                            bordercolor=C_BG, expand=0)
            colors = [("selected", C_PANEL), ("active", C_CARD)]
            style.map(base + ".Tab", background=colors, bordercolor=colors,
                      lightcolor=colors, darkcolor=colors, expand=[("selected", 0)],
                      padding=[("selected", padding)],
                      foreground=[("selected", C_ACCENT_HI), ("active", C_TEXT)])
        style.configure("Studio.TButton", width=0, padding=[10, 6])
        style.configure("Layer.TButton", width=0, padding=[6, 5])
        style.map("Studio.TButton", foreground=[("disabled", C_MUTED)])

    # ---- Shared UI polish helpers ------------------------------------------
    def _section(self, parent: tk.Widget, text: str,
                 bg: str = C_PANEL, fg: str = C_ACCENT_HI) -> tk.Frame:
        """Section header: small accent tick + label for consistent hierarchy."""
        from .cosmotech import section
        return section(parent, text, bg=bg, fg=fg)

    def _mk_entry(self, parent: tk.Widget, var: tk.Variable, width: int,
                  **kw: Any) -> tk.Entry:
        """Styled flat entry: subtle border, accent focus ring, dark selection."""
        from .cosmotech import mk_entry
        return mk_entry(parent, var, width, **kw)

    @staticmethod
    def _descendants(widget: tk.Widget) -> list[tk.Widget]:
        out: list[tk.Widget] = []
        stack = [widget]
        while stack:
            w = stack.pop()
            out.append(w)
            stack.extend(w.winfo_children())
        return out

    def _apply_card_bg(self, card: tk.Widget, color: str) -> None:
        for w in self._descendants(card):
            for opt in ("bg", "activebackground"):
                try:
                    w.configure(**{opt: color})
                except tk.TclError:
                    pass

    def _card_hover(self, card: tk.Widget, is_sel: bool, on: bool) -> None:
        if is_sel:
            return
        if on:
            self._apply_card_bg(card, C_CARD_HI)
            return
        # Defer: Enter/Leave fires per-child, so confirm the pointer really
        # left the whole card before restoring the resting background.
        card.after(15, lambda: self._card_hover_settle(card))

    def _card_hover_settle(self, card: tk.Widget) -> None:
        try:
            px, py = card.winfo_pointerxy()
            w = card.winfo_containing(px, py)
            while w is not None:
                if str(w) == str(card):
                    return
                w = w.master
            self._apply_card_bg(card, C_CARD)
        except tk.TclError:
            pass

    def _wire_card(self, card: tk.Widget, preset_id: str, is_sel: bool,
                   no_select: tuple[tk.Widget, ...] = ()) -> None:
        """Pointer affordances on a preset card + its children: hand cursor,
        hover lift, click-to-select, and mouse-wheel scroll of the gallery.
        Widgets in `no_select` keep their own click handler."""
        def _wheel(e: tk.Event) -> str:
            self.gal_canvas.yview_scroll(int(-e.delta / 120), "units")
            return "break"

        card.configure(takefocus=True, highlightcolor=C_CYAN)
        card.bind("<Return>", lambda e: self.select_preset(preset_id))
        card.bind("<space>", lambda e: self.select_preset(preset_id))
        excluded = {str(w) for w in no_select}
        for w in self._descendants(card):
            w.configure(cursor="hand2")
            w.bind("<Enter>", lambda _e, c=card, s=is_sel: self._card_hover(c, s, True))
            w.bind("<Leave>", lambda _e, c=card, s=is_sel: self._card_hover(c, s, False))
            w.bind("<MouseWheel>", _wheel)
            if str(w) not in excluded:
                w.bind("<Button-1>", lambda _e, x=preset_id: self.select_preset(x))

    def _bind_scroll_wheel(self, canvas: tk.Canvas,
                           container: tk.Widget | None = None) -> None:
        """Mouse-wheel scrolling for a canvas and all children of `container`.

        On Windows <MouseWheel> reaches the widget under the pointer, so the
        embedded content widgets each need the binding too.
        """
        def _wheel(e: tk.Event) -> str:
            canvas.yview_scroll(int(-e.delta / 120), "units")
            return "break"

        canvas.bind("<MouseWheel>", _wheel)
        if container is not None:
            for w in self._descendants(container):
                w.bind("<MouseWheel>", _wheel)

    def _scroll_page(self, parent: tk.Widget, padx: int = 20,
                     pady: int = 16) -> tk.Frame:
        """Let controls keep their natural size on short or high-DPI displays."""
        wrap = tk.Frame(parent, bg=C_PANEL)
        wrap.pack(fill="both", expand=True)
        wrap.columnconfigure(0, weight=1)
        wrap.rowconfigure(0, weight=1)
        canvas = tk.Canvas(wrap, bg=C_PANEL, bd=0, highlightthickness=0,
                           width=128, height=96)
        canvas.grid(row=0, column=0, sticky="nsew")
        vert = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview)
        horiz = ttk.Scrollbar(wrap, orient="horizontal", command=canvas.xview)
        canvas.configure(yscrollcommand=vert.set, xscrollcommand=horiz.set)
        inner = tk.Frame(canvas, bg=C_PANEL, padx=padx, pady=pady)
        self._pages.append((canvas, inner))
        item = canvas.create_window(0, 0, window=inner, anchor="nw")

        def fit(_event):
            w, h = wrap.winfo_width(), wrap.winfo_height()
            cw, ch = inner.winfo_reqwidth(), inner.winfo_reqheight()
            if ch > h:
                w -= vert.winfo_reqwidth()
            if cw > w:
                horiz.grid(row=1, column=0, sticky="ew")
                h -= horiz.winfo_reqheight()
            else:
                horiz.grid_remove()
            if ch > h:
                vert.grid(row=0, column=1, sticky="ns")
            else:
                vert.grid_remove()
            canvas.itemconfigure(item, width=max(cw, canvas.winfo_width()))
            canvas.configure(scrollregion=canvas.bbox(item))

        canvas.bind("<Configure>", fit)
        inner.bind("<Configure>", fit)
        return inner

    def _build_ui(self) -> None:
        self._pages: list[tuple[tk.Canvas, tk.Frame]] = []
        hdr = tk.Frame(self._body, bg=C_BG, padx=20, pady=12)
        hdr.pack(fill="x")
        tk.Label(hdr, text="Trail Studio", bg=C_BG, fg=C_TEXT,
                 font=(FONT_SEMI, 17)).pack(side="left")

        from .cosmotech import toggle
        from .nest_controls import Action

        def header_switch(label, value, command):
            row, switch = toggle(hdr, label, value, command, scale=self._scale)
            row.pack(side="right", padx=(18, 0))
            return switch

        self.var_expert = header_switch("Expert mode", self.expert_mode, self.set_mode)
        self.var_live_apply = header_switch("Preview on desktop", self.live_desktop_apply,
                                            lambda _: self._on_toggle_live_apply())
        self.var_adaptive_tail = header_switch(
            "Adaptive tail", self.working_cfg.get("adaptive", False),
            lambda _: self._on_toggle_adaptive())
        self.var_enabled = header_switch(
            "Show trails", self.working_cfg.get("enabled", True),
            lambda _: self._on_toggle_enabled())

        # Reserve the action bar before packing the expanding editor.
        bar = tk.Frame(self._body, bg=C_PANEL, padx=18, pady=12)
        bar.pack(fill="x", side="bottom")
        body = tk.Frame(self._body, bg=C_BG, padx=14, pady=6)
        body.pack(fill="both", expand=True)
        right_col = tk.Frame(body, bg=C_PANEL, width=376)
        right_col.pack(side="right", fill="y")
        right_col.pack_propagate(False)
        self.notebook = ttk.Notebook(body, style="Studio.TNotebook")
        self.notebook.pack(side="left", fill="both", expand=True, padx=(0, 12))

        self.tab_appearance = ttk.Frame(self.notebook, style="Panel.TFrame")
        self.tab_motion = ttk.Frame(self.notebook, style="Panel.TFrame")
        self.tab_presets = ttk.Frame(self.notebook, style="Panel.TFrame")
        self.tab_basic = ttk.Frame(self.notebook, style="Panel.TFrame")
        self.tab_advanced = ttk.Frame(self.notebook, style="Panel.TFrame")
        self.tab_preview = ttk.Frame(self.notebook, style="Panel.TFrame")
        self.tab_manage = ttk.Frame(self.notebook, style="Panel.TFrame")

        self.notebook.add(self.tab_appearance, text="Appearance")
        self.notebook.add(self.tab_motion, text="Motion")
        self.notebook.add(self.tab_presets, text="Presets")
        self.notebook.add(self.tab_basic, text="Trails")
        self.notebook.add(self.tab_advanced, text="Layers")
        self.notebook.add(self.tab_preview, text="Preview")
        self.notebook.add(self.tab_manage, text="Manage")

        self._build_appearance_tab()
        self._build_motion_tab()
        self._build_presets_tab()
        self._build_basic_tab()
        self._build_advanced_tab()
        self._build_preview_tab()
        self._build_manage_tab()
        self._build_right_preview_dock(right_col)
        if not self.expert_mode:
            self._apply_mode_to_notebook()

        for canvas, inner in self._pages:
            self._bind_scroll_wheel(canvas, inner)
        self.win.bind("<FocusIn>", self._reveal_focus, add="+")

        self.btn_undo = ttk.Button(bar, text="Undo", style="Studio.TButton", command=self.undo)
        self.btn_redo = ttk.Button(bar, text="Redo", style="Studio.TButton", command=self.redo)
        self.btn_undo.pack(side="left", padx=(0, 6))
        self.btn_redo.pack(side="left")
        ttk.Button(bar, text="Clear trails", style="Studio.TButton",
                   command=self._on_clear_clicked).pack(side="left", padx=14)
        Action(bar, "Apply", self.apply_changes, scale=self._scale,
               kind="primary", icon="check", width=108).pack(side="right", padx=(8, 16))
        for label, action in (("Save as preset…", self._prompt_save_as),
                              ("Revert", self.revert_changes),
                              ("Reset preset", self.reset_to_bundled)):
            ttk.Button(bar, text=label, style="Studio.TButton",
                       command=action).pack(side="right", padx=3)
        self.lbl_status = tk.Label(bar, bg=C_PANEL, fg=C_OK, font=(FONT_SEMI, 9))
        self.lbl_status.pack(side="left", padx=4)

    def _reveal_focus(self, event: tk.Event) -> None:
        """Tabbing to an off-screen option scrolls it into view."""
        widget = event.widget
        if not isinstance(widget, tk.Widget):
            return
        for canvas, inner in self._pages:
            if not str(widget).startswith(str(inner) + "."):
                continue
            for axis, dimension in (("x", "width"), ("y", "height")):
                start = (getattr(widget, f"winfo_root{axis}")()
                         - getattr(inner, f"winfo_root{axis}")())
                end = start + getattr(widget, f"winfo_{dimension}")()
                total = getattr(inner, f"winfo_{dimension}")()
                visible = getattr(canvas, f"winfo_{dimension}")()
                offset = getattr(canvas, f"canvas{axis}")(0)
                if start < offset or end > offset + visible:
                    target = start - 8 if start < offset else end + 8 - visible
                    getattr(canvas, f"{axis}view_moveto")(target / total)
            break

    # ------------------------------------------------- Simple/Expert mode
    # (attr name, tab label, position when restored)
    _EXPERT_TABS = (("tab_advanced", "Layers", 4),
                    ("tab_manage", "Manage", 6))

    def set_mode(self, expert: bool) -> None:
        expert = bool(expert)
        if expert == self.expert_mode:
            return
        self.expert_mode = expert
        if self._is_open and self.win is not None:
            self.var_expert.set(expert)
            self._apply_mode_to_notebook()
            self._sync_all_widgets()
        self.on_mode_change(expert)

    def _apply_mode_to_notebook(self) -> None:
        nb = self.notebook
        present = set(nb.tabs())
        for attr, text, idx in self._EXPERT_TABS:
            tab = getattr(self, attr)
            if self.expert_mode:
                if str(tab) not in present:
                    nb.insert(idx if idx < len(nb.tabs()) else "end", tab, text=text)
            elif str(tab) in present:
                nb.forget(tab)

    # ------------------------------------------------------- 0. Appearance
    def _build_appearance_tab(self) -> None:
        f = self._scroll_page(self.tab_appearance)
        self.var_body_theme = tk.StringVar(value=self.working_body["theme"])
        self._section(f, "Color theme").pack(anchor="w")
        themes = tk.Frame(f, bg=C_PANEL)
        themes.pack(fill="x", pady=(8, 12))
        self._theme_buttons: dict[str, tk.Button] = {}
        for i, (name, palette) in enumerate(THEMES.items()):
            if name == "custom":
                continue
            # Show each theme's actual deep, mid, core, rim and spark colors.
            rgb = np.array([palette[k] for k in THEME_KEYS])
            strip = np.repeat((rgb * 255).astype(np.uint8), 14, axis=0)
            img = _rgb_to_photoimage(np.repeat(strip[None, :, :], 9, axis=0))
            btn = tk.Button(themes, text=name.title(), image=img, compound="top",
                            bg=C_CARD, fg=C_TEXT, highlightthickness=1,
                            highlightcolor=C_CYAN, activebackground=C_CARD_HI,
                            activeforeground=C_TEXT, relief="flat", cursor="hand2",
                            font=(FONT_SEMI, 9), bd=0, pady=7,
                            command=lambda n=name: self.set_body_theme(n))
            btn.image = img
            self._theme_buttons[name] = btn
            themes.columnconfigure(i % 5, weight=1, uniform="theme")
            btn.grid(row=i // 5, column=i % 5, sticky="ew", padx=3, pady=3)

        tk.Frame(f, height=1, bg=C_BORDER).pack(fill="x", pady=(0, 12))
        title = tk.Frame(f, bg=C_PANEL)
        title.pack(fill="x")
        self._section(title, "Custom palette").pack(side="left")
        custom = tk.Button(title, text="Use custom", relief="flat", cursor="hand2",
                           highlightthickness=1, highlightcolor=C_CYAN, bd=0,
                           activebackground=C_CARD_HI, activeforeground=C_TEXT,
                           font=(FONT_SEMI, 9), padx=10, pady=4,
                           command=lambda: self.set_body_theme("custom"))
        self._theme_buttons["custom"] = custom
        custom.pack(side="right")
        swatches = tk.Frame(f, bg=C_PANEL)
        swatches.pack(fill="x", pady=(4, 12))
        self._swatch_btns = {}
        for i, role in enumerate(THEME_KEYS):
            swatches.columnconfigure(i, weight=1, uniform="color")
            tk.Label(swatches, text=role.title(), bg=C_PANEL, fg=C_MUTED,
                     font=(FONT_MAIN, 9)).grid(row=0, column=i, pady=2)
            btn = tk.Button(swatches, text="#FFFFFF", cursor="hand2",
                            font=(FONT_MONO, 10), relief="flat", bd=0, pady=6,
                            command=lambda r=role: self.pick_palette_color(r))
            btn.grid(row=1, column=i, sticky="ew", padx=3)
            self._swatch_btns[role] = btn

        seed = tk.Frame(f, bg=C_PANEL)
        seed.pack(fill="x")
        ttk.Label(seed, text="Copy colors from", style="Panel.TLabel").pack(side="left")
        self.var_seed_theme = tk.StringVar(value="Choose theme")
        cb_seed = ttk.Combobox(seed, textvariable=self.var_seed_theme, state="readonly",
                               values=[n for n in THEMES if n != "custom"], width=13)
        cb_seed.pack(side="left", padx=9)
        cb_seed.bind("<<ComboboxSelected>>", self._on_seed_theme_changed)
        ttk.Button(seed, text="Randomize colors", style="Studio.TButton",
                   command=self.randomize_body_colors).pack(side="right")

        tk.Frame(f, height=1, bg=C_BORDER).pack(fill="x", pady=(18, 12))
        self._section(f, "Size and visibility").pack(anchor="w")
        sizing = tk.Frame(f, bg=C_PANEL)
        sizing.pack(fill="x", pady=(8, 0))
        sizing.columnconfigure(1, weight=1)
        self.var_body_size = tk.DoubleVar(value=self.working_body["size"])
        self.var_body_opacity = tk.DoubleVar(value=self.working_body["opacity"])
        for i, (label, lo, hi, var, change) in enumerate((
            ("Body size", self.BODY_SLIDER_MIN, self.BODY_SLIDER_MAX,
             self.var_body_size, self._on_body_slider),
            ("Opacity", .25, 1., self.var_body_opacity, self._on_body_opacity_slider)
        )):
            ttk.Label(sizing, text=label, style="Panel.TLabel").grid(
                row=i, column=0, sticky="w", pady=5, padx=(0, 18))
            ttk.Scale(sizing, from_=lo, to=hi, variable=var, command=change,
                      orient="horizontal").grid(row=i, column=1, sticky="ew")
        self.lbl_body_size_val = ttk.Label(sizing, style="Value.TLabel", width=6)
        self.lbl_body_size_val.grid(row=0, column=2, sticky="e", padx=(10, 0))
        self.lbl_body_opacity = ttk.Label(sizing, style="Value.TLabel", width=6)
        self.lbl_body_opacity.grid(row=1, column=2, sticky="e", padx=(10, 0))

        presets = tk.Frame(f, bg=C_PANEL)
        presets.pack(fill="x", pady=(10, 8))
        self._size_buttons: dict[float, ttk.Button] = {}
        for i, (label, scale) in enumerate(self.BODY_PRESETS):
            presets.columnconfigure(i, weight=1, uniform="size")
            btn = ttk.Button(presets, text=label, width=6, cursor="hand2",
                             command=lambda n=label: self.set_body_preset(n))
            btn.grid(row=0, column=i, padx=3, sticky="ew")
            self._size_buttons[scale] = btn
        from .cosmotech import toggle
        match, self.var_match_trails = toggle(
            f, "Scale trails with body size", self.working_body["match_trails"],
            self.set_match_trails, scale=self._scale, bg=C_PANEL)
        match.pack(side="left", pady=(5, 0))
        self.lbl_body_diameter = ttk.Label(f, style="Muted.TLabel")
        self.lbl_body_diameter.pack(side="right")

    # --------------------------------------------------- 1b. Motion Tab
    def _build_motion_tab(self) -> None:
        f = self._scroll_page(self.tab_motion)

        f.columnconfigure(2, weight=1)
        self._section(f, "Movement style").grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 10))

        ttk.Label(f, text="Style:", style="Panel.TLabel").grid(
            row=1, column=0, sticky="w", pady=5)
        self.var_motion_style = tk.StringVar(
            value=str(self.working_motion["style"]))
        cb_style = ttk.Combobox(
            f, textvariable=self.var_motion_style, state="readonly",
            values=list(MOTION_STYLES) + ["custom"], width=16)
        cb_style.grid(row=1, column=1, sticky="w", pady=5)
        cb_style.bind("<<ComboboxSelected>>", self._on_motion_style_changed)
        ttk.Label(
            f, text="Sets all five sliders.",
            style="Muted.TLabel").grid(
            row=1, column=2, columnspan=2, sticky="w", padx=8)

        self._motion_vars: dict[str, tk.DoubleVar] = {}
        for i, (name, (lo, hi)) in enumerate(self.MOTION_KNOBS.items()):
            row = 2 + i
            ttk.Label(f, text=self.MOTION_KNOB_LABELS[name] + ":",
                      style="Panel.TLabel").grid(
                row=row, column=0, sticky="w", pady=4)
            var = tk.DoubleVar(value=float(self.working_motion[name]))
            self._motion_vars[name] = var
            ttk.Scale(
                f, from_=lo, to=hi, variable=var, orient="horizontal",
                length=240,
                command=lambda *_a, n=name: self._on_motion_slider(n),
            ).grid(row=row, column=1, columnspan=2, sticky="ew", pady=4)
            ttk.Label(
                f, text=f"{lo:.2g} – {hi:.2g}",
                style="Muted.TLabel").grid(row=row, column=3, sticky="w",
                                          padx=6)

        tk.Frame(f, bg=C_BORDER, height=1).grid(
            row=8, column=0, columnspan=4, sticky="ew", pady=12)
        self._section(f, "Individual maneuvers").grid(
            row=9, column=0, columnspan=4, sticky="w", pady=(0, 8))
        ttk.Label(
            f, text="Fine-tune how Dïffy prepares for one motion.",
            style="Muted.TLabel").grid(
            row=10, column=0, columnspan=4, sticky="w", pady=(0, 6))

        ttk.Label(f, text="Maneuver:", style="Panel.TLabel").grid(
            row=11, column=0, sticky="w", pady=4)
        self.var_mv_kind = tk.StringVar(value="swoop")
        cb_kind = ttk.Combobox(
            f, textvariable=self.var_mv_kind, state="readonly",
            values=sorted(PROFILES), width=16)
        cb_kind.grid(row=11, column=1, sticky="w", pady=4)
        cb_kind.bind("<<ComboboxSelected>>", self._on_mv_kind_changed)
        ttk.Button(
            f, text="Clear override",
            command=lambda: self.clear_maneuver_override(
                self.var_mv_kind.get()),
        ).grid(row=11, column=2, sticky="w", padx=8)

        self._mv_vars: dict[str, tk.DoubleVar] = {}
        mv_labels = {"lean_gain": "Reach (lean toward launch)",
                     "gather_gain": "Gather (windup crouch)",
                     "elongate": "Elongation (flight stretch)"}
        for i, (field, label) in enumerate(mv_labels.items()):
            row = 12 + i
            ttk.Label(f, text=label + ":", style="Panel.TLabel").grid(
                row=row, column=0, sticky="w", pady=4)
            var = tk.DoubleVar()
            self._mv_vars[field] = var
            ttk.Scale(
                f, from_=0.0, to=2.5, variable=var, orient="horizontal",
                length=240,
                command=lambda *_a, fd=field: self._on_mv_slider(fd),
            ).grid(row=row, column=1, columnspan=2, sticky="ew", pady=4)

        tk.Label(
            f,
            text="Choose Apply to save your changes.",
            bg=C_PANEL, fg=C_MUTED, font=("Segoe UI", 8), anchor="w",
        ).grid(row=16, column=0, columnspan=4, sticky="w", pady=(14, 0))
        self._sync_motion_widgets()

    # -------------------------------------------------------- 1. Presets Tab
    def _build_presets_tab(self) -> None:
        top = tk.Frame(self.tab_presets, bg=C_PANEL, padx=16, pady=12)
        top.pack(fill="x")
        tk.Label(top, text="Search", bg=C_PANEL, fg=C_TEXT).pack(side="left")
        self.var_search = tk.StringVar()
        self.var_search.trace_add("write", lambda *_: self._rebuild_gallery_cards())
        self._mk_entry(top, self.var_search, 12).pack(
            side="left", padx=8, ipady=5, expand=True, fill="x")
        from .cosmotech import toggle
        favorites, self.var_fav_only = toggle(
            top, "Favorites only", False, lambda _: self._rebuild_gallery_cards(),
            scale=self._scale, bg=C_PANEL)
        favorites.pack(side="left")
        self.lbl_preset_count = tk.Label(top, bg=C_PANEL, fg=C_CYAN, font=(FONT_SEMI, 9))
        self.lbl_preset_count.pack(side="right", padx=(12, 0))

        filters = tk.Frame(self.tab_presets, bg=C_PANEL, padx=16)
        filters.pack(fill="x")
        self.var_cat_filter = tk.StringVar(value="All")
        self.var_sort = tk.StringVar(value="category")
        categories = sorted({p["category"].title() for p in BUNDLED_PRESETS.values()})
        for label, var, values in (
            ("Collection", self.var_cat_filter, ["All", *categories, "User"]),
            ("Sort by", self.var_sort, ["category", "name", "performance"])
        ):
            tk.Label(filters, text=label, bg=C_PANEL, fg=C_MUTED).pack(side="left")
            combo = ttk.Combobox(filters, textvariable=var, values=values,
                                 state="readonly", width=13)
            combo.pack(side="left", padx=(6, 12))
            combo.bind("<<ComboboxSelected>>", lambda e: self._rebuild_gallery_cards())
        ttk.Button(filters, text="Clear", style="Studio.TButton",
                   command=self._clear_filters).pack(side="right")
        tk.Label(self.tab_presets, text="Choosing a preset applies and saves it immediately.",
                 bg=C_PANEL, fg=C_MUTED, font=(FONT_MAIN, 9)).pack(
                     anchor="w", padx=16, pady=(10, 0))

        self.gal_inner = self._scroll_page(self.tab_presets, padx=10, pady=6)
        self.gal_canvas = self.gal_inner.master
        self._gallery_cols = 0
        self._gallery_labels = []
        self._gallery_dirty = True
        self._pending_thumbs: dict[str, tuple[tk.Frame, tk.Label]] = {}
        self.gal_canvas.bind("<Configure>", self._resize_gallery, add="+")
        self.gal_canvas.bind("<Map>", self._resize_gallery, add="+")

    def _clear_filters(self) -> None:
        self.var_fav_only.set(False)
        self.var_cat_filter.set("All")
        self.var_sort.set("category")
        self.var_search.set("")

    def _resize_gallery(self, _event) -> None:
        # Size from the outer frame so a scrollbar appearing cannot make
        # the number of columns oscillate on the threshold.
        width = self.gal_canvas.master.winfo_width()
        scale = self.win.winfo_fpixels("1i") / 96
        cols = max(1, int((width - 42) / (140 + 184 * scale)))
        if cols != self._gallery_cols or self._gallery_dirty:
            self._rebuild_gallery_cards(cols)
        else:
            self._wrap_gallery_text()

    def _wrap_gallery_text(self) -> None:
        # Avoid a feedback loop between text wrapping and requested width by
        # deriving these limits only from the viewport, never its children.
        width = self.gal_canvas.master.winfo_width()
        text_width = max(108, (width - 42) // self._gallery_cols - 160)
        for name, desc in self._gallery_labels:
            name.configure(wraplength=max(80, text_width - 40))
            desc.configure(wraplength=text_width)

    def _load_visible_thumbnail(self) -> None:
        """One visible preset per UI tick, never all 30 during window open."""
        if not self._pending_thumbs:
            return
        top = self.gal_canvas.canvasy(0)
        bottom = top + self.gal_canvas.winfo_height()
        for pid, (card, label) in self._pending_thumbs.items():
            y = card.winfo_y()
            if y > bottom or y + card.winfo_height() < top:
                continue
            try:
                arr = self.render_preset_thumbnail_array(pid, w=110, h=72)
                image = _rgb_to_photoimage(arr)
                if len(self._thumb_cache) >= 96:
                    self._thumb_cache.pop(next(iter(self._thumb_cache)))
                self._thumb_cache[pid] = image
                label.configure(image=image)
                label.image = image
            except Exception:
                log.debug("Preset thumbnail unavailable", exc_info=True)
            del self._pending_thumbs[pid]
            return

    def _rebuild_gallery_cards(self, columns=None) -> None:
        if not self.is_open or not self.gal_canvas.winfo_ismapped():
            self._gallery_dirty = True
            return
        if columns is None:
            columns = self._gallery_cols or 1
        for child in self.gal_inner.winfo_children():
            child.destroy()
        for i in range(self._gallery_cols):
            self.gal_inner.columnconfigure(i, weight=0, uniform="")
        self._gallery_cols = columns
        self._gallery_dirty = False
        self._pending_thumbs.clear()
        self._gallery_labels.clear()
        signature = (self.theme_name, tuple(THEMES.get(self.theme_name, {}).values()))
        if signature != self._thumb_theme:
            self._thumb_cache.clear()
            self._thumb_theme = signature

        favs = self.working_cfg.get("favorites", [])
        presets = self.store.list_all(
            category=self.var_cat_filter.get(), search=self.var_search.get(),
            favorites_only=self.var_fav_only.get(), favorites=favs,
            sort_by=self.var_sort.get())
        self.lbl_preset_count.configure(text=f"{len(presets)} shown")
        if not presets:
            tk.Label(self.gal_inner, text="No matching presets. Clear the filters to see all.",
                     bg=C_PANEL, fg=C_MUTED, font=(FONT_MAIN, 10)).grid(pady=22)
            return
        for i in range(columns):
            self.gal_inner.columnconfigure(i, weight=1, uniform="preset")

        for idx, p in enumerate(presets):
            r, c = divmod(idx, columns)
            pid = p["id"]
            selected = pid == self.working_preset.get("id")
            bg = C_CARD_SEL if selected else C_CARD
            card = tk.Frame(self.gal_inner, bg=bg, padx=10, pady=10, highlightthickness=1,
                            highlightbackground=C_ACCENT_HI if selected else C_CARD)
            card.grid(row=r, column=c, padx=5, pady=5, sticky="nsew")
            preview = tk.Frame(card, width=110, height=72, bg=C_BG)
            preview.pack(side="left", padx=(0, 10))
            preview.pack_propagate(False)
            thumb = self._thumb_cache.get(pid)
            image = tk.Label(preview, image=thumb, bg=C_BG, bd=0)
            image.pack(fill="both", expand=True)
            if thumb is None:
                self._pending_thumbs[pid] = (card, image)
            else:
                image.image = thumb

            info = tk.Frame(card, bg=bg)
            info.pack(side="left", fill="both", expand=True)
            name = tk.Frame(info, bg=bg)
            name.pack(fill="x")
            fav = tk.Button(name, text="★" if pid in favs else "☆", bg=bg,
                            fg=C_WARN if pid in favs else C_MUTED, bd=0,
                            font=(FONT_MAIN, 12), activebackground=bg,
                            activeforeground=C_WARN, command=lambda x=pid: self.toggle_favorite(x))
            fav.pack(side="right")
            title = tk.Label(name, text=p["name"], bg=bg, fg=C_TEXT,
                             font=(FONT_SEMI, 10), justify="left")
            title.pack(side="left")
            meta = f"{p.get('category', 'custom').title()}  ·  {p.get('performance_class', 'light')}"
            tk.Label(info, text=meta, bg=bg, fg=C_CYAN, font=(FONT_MAIN, 9)).pack(anchor="w")
            desc = tk.Label(info, text=p.get("description", ""), bg=bg, fg=C_MUTED,
                            font=(FONT_MAIN, 9), justify="left")
            desc.pack(anchor="w", pady=(3, 0))
            self._gallery_labels.append((title, desc))
            self._wire_card(card, pid, selected, no_select=(fav,))
        self._wrap_gallery_text()

    # ---------------------------------------------------------- 2. Basic Tab
    def _build_basic_tab(self) -> None:
        f = self._scroll_page(self.tab_basic)

        f.columnconfigure(1, weight=1)
        self._section(f, "Trail shape and color").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))

        # Primary style selector
        ttk.Label(f, text="Primary Trail Style:", style="Panel.TLabel").grid(row=1, column=0, sticky="w", pady=5)
        self.var_basic_family = tk.StringVar(value="ribbon")
        cb_fam = ttk.Combobox(f, textvariable=self.var_basic_family, values=list(GEOMETRY_FAMILIES), state="readonly", width=18)
        cb_fam.grid(row=1, column=1, sticky="w", pady=5)
        cb_fam.bind("<<ComboboxSelected>>", self._on_basic_family_changed)

        # Primary & Secondary Color pickers
        ttk.Label(f, text="Primary Head Color:", style="Panel.TLabel").grid(row=2, column=0, sticky="w", pady=5)
        self.btn_basic_col1 = tk.Button(f, text="#8A3FFC", bg="#8A3FFC", fg="#FFFFFF", width=12, relief="flat", cursor="hand2", highlightthickness=1, highlightbackground=C_BORDER, padx=4, pady=2, command=lambda: self._pick_basic_color(0))
        self.btn_basic_col1.grid(row=2, column=1, sticky="w", pady=5)

        ttk.Label(f, text="Secondary Tail Color:", style="Panel.TLabel").grid(row=3, column=0, sticky="w", pady=5)
        self.btn_basic_col2 = tk.Button(f, text="#48CAE4", bg="#48CAE4", fg="#000000", width=12, relief="flat", cursor="hand2", highlightthickness=1, highlightbackground=C_BORDER, padx=4, pady=2, command=lambda: self._pick_basic_color(1))
        self.btn_basic_col2.grid(row=3, column=1, sticky="w", pady=5)

        # Sliders: Intensity, Opacity, Length, Width, Glow, Speed Reactivity
        self._basic_vars: dict[str, tk.DoubleVar] = {}
        self._basic_labels: dict[str, ttk.Label] = {}
        basic_sliders = [
            ("global_intensity", "Overall Intensity", 0.0, 2.0),
            ("global_opacity", "Global Opacity", 0.0, 1.0),
            ("lifetime_s", "Trail Length (Lifespan s)", 0.2, 6.0),
            ("width_px", "Trail Width (px)", 2.0, 64.0),
            ("glow_intensity", "Glow Luminance", 0.0, 2.0),
            ("speed_reactivity", "Speed Reactivity", 0.0, 2.0),
        ]
        row_i = 4
        for k, label, lo, hi in basic_sliders:
            ttk.Label(f, text=label + ":", style="Panel.TLabel").grid(row=row_i, column=0, sticky="w", pady=4)
            v = tk.DoubleVar(value=1.0)
            self._basic_vars[k] = v
            lbl_val = ttk.Label(f, text="1.00", style="Value.TLabel", width=8)
            self._basic_labels[k] = lbl_val
            lbl_val.grid(row=row_i, column=2, sticky="w", padx=6)
            sc = ttk.Scale(
                f,
                from_=lo,
                to=hi,
                variable=v,
                orient="horizontal",
                length=240,
                command=lambda _val, key=k, lv=lbl_val: self._on_basic_slider(key, lv),
            )
            sc.grid(row=row_i, column=1, sticky="ew", pady=4)
            row_i += 1

        # ---- Motion Composer Lite (V1.3): how trails feel Diffy's mood --
        row_i += 1
        self._section(f, "How mood affects trails").grid(
            row=row_i, column=0, columnspan=3, sticky="w", pady=(8, 6))
        row_i += 1
        composer_sliders = [
            ("energy_to_dim", "Dim when tired", 0.0, 1.0),
            ("arousal_to_glow", "Glow when excited", 0.0, 2.0),
            ("engagement_to_swell", "Swell when engaged", 0.0, 2.0),
            ("habituation_to_fade", "Fade when bored", 0.0, 1.0),
        ]
        for k, label, lo, hi in composer_sliders:
            ttk.Label(f, text=label + ":", style="Panel.TLabel").grid(row=row_i, column=0, sticky="w", pady=4)
            v = tk.DoubleVar(value=0.5)
            self._basic_vars[k] = v
            lbl_val = ttk.Label(f, text="0.50", style="Value.TLabel", width=8)
            self._basic_labels[k] = lbl_val
            lbl_val.grid(row=row_i, column=2, sticky="w", padx=6)
            sc = ttk.Scale(
                f,
                from_=lo,
                to=hi,
                variable=v,
                orient="horizontal",
                length=240,
                command=lambda _val, key=k, lv=lbl_val: self._on_basic_slider(key, lv),
            )
            sc.grid(row=row_i, column=1, sticky="ew", pady=4)
            row_i += 1

        # Quality preset & Accessibility toggles
        row_q = row_i + 1
        ttk.Label(f, text="Performance Quality:", style="Panel.TLabel").grid(row=row_q, column=0, sticky="w", pady=8)
        self.var_basic_quality = tk.StringVar(value="balanced")
        cb_q = ttk.Combobox(f, textvariable=self.var_basic_quality, values=list(QUALITY_LEVELS), state="readonly", width=18)
        cb_q.grid(row=row_q, column=1, sticky="w", pady=8)
        cb_q.bind("<<ComboboxSelected>>", self._on_basic_quality_changed)

        self.var_react_toggle = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            f,
            text="React to Dïffy’s movement and mood",
            variable=self.var_react_toggle,
            command=self._on_basic_toggles_changed,
        ).grid(row=row_q + 1, column=0, columnspan=2, sticky="w", pady=4)

        self.var_red_motion = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            f,
            text="Reduce motion, including waves, spins and bursts",
            variable=self.var_red_motion,
            command=self._on_basic_toggles_changed,
        ).grid(row=row_q + 2, column=0, columnspan=3, sticky="w", pady=4)

        self.var_red_flash = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            f,
            text="Reduce flashing and sparkles",
            variable=self.var_red_flash,
            command=self._on_basic_toggles_changed,
        ).grid(row=row_q + 3, column=0, columnspan=3, sticky="w", pady=4)

    # ------------------------------------------------------- 3. Advanced Tab
    def _build_advanced_tab(self) -> None:
        # ---- Top Layer Editor Bar (up to 4 layers) -------------------------
        editor = self._scroll_page(self.tab_advanced, padx=10, pady=10)
        lbar = tk.Frame(editor, bg=C_CARD, padx=8, pady=8)
        lbar.pack(fill="x", pady=(0, 6))

        lrow1 = tk.Frame(lbar, bg=C_CARD)
        lrow1.pack(fill="x")
        self._section(lrow1, "Layers", bg=C_CARD).pack(side="left", padx=(0, 8))
        self.layer_btn_frame = tk.Frame(lrow1, bg=C_CARD)
        self.layer_btn_frame.pack(side="left")

        tk.Label(lbar, text="Select the active layer again to turn it on or off.",
                 bg=C_CARD, fg=C_MUTED, font=(FONT_MAIN, 9)).pack(anchor="w", pady=(6, 0))
        ops = tk.Frame(lbar, bg=C_CARD)
        ops.pack(fill="x", pady=(6, 0))
        for label, action in (
            ("Add", self._ui_add_layer), ("Duplicate", self._ui_dup_layer),
            ("Delete", self.delete_layer), ("↑", lambda: self.reorder_layer(-1)),
            ("↓", lambda: self.reorder_layer(1)), ("Solo", self.toggle_solo_layer),
            ("Rename", self._ui_rename_layer), ("Copy", self.copy_layer_settings),
            ("Paste", self.paste_layer_settings), ("Reset", self.reset_layer),
        ):
            ttk.Button(ops, text=label, style="Layer.TButton", command=action).pack(
                side="left", padx=1, fill="x", expand=True)

        # ---- Multi-Stop Gradient Editor Panel ------------------------------
        gbox = tk.Frame(editor, bg=C_CARD, padx=8, pady=8)
        gbox.pack(fill="x", pady=6)

        gtop = tk.Frame(gbox, bg=C_CARD)
        gtop.pack(fill="x")
        self._section(gtop, "Gradient", bg=C_CARD, fg=C_CYAN).pack(side="left")

        gtop_r = tk.Frame(gtop, bg=C_CARD)
        gtop_r.pack(side="right")
        tk.Label(gtop_r, text="Palette", bg=C_CARD, fg=C_MUTED).pack(side="left")
        self.var_palette_pick = tk.StringVar(value="Choose a palette")
        cb_pal = ttk.Combobox(gtop_r, textvariable=self.var_palette_pick, values=list(PRESET_PALETTES.keys()), state="readonly", width=16)
        cb_pal.pack(side="left", padx=(4, 10))
        cb_pal.bind("<<ComboboxSelected>>", self._on_apply_preset_palette)
        ttk.Button(gtop_r, text="- Stop", width=6, command=lambda: self.remove_gradient_stop()).pack(side="left", padx=2)
        ttk.Button(gtop_r, text="+ Stop", width=6, command=lambda: self.add_gradient_stop(0.5, "#48CAE4", 0.85)).pack(side="left", padx=2)

        self.grad_canvas = tk.Canvas(gbox, width=240, height=30, bg=C_BG, highlightthickness=1, highlightbackground=C_BORDER, cursor="sb_h_double_arrow")
        self.grad_canvas.pack(fill="x", pady=(6, 4))
        self.grad_canvas.bind("<Button-1>", self._on_grad_canvas_click)
        self.grad_canvas.bind("<B1-Motion>", self._on_grad_canvas_drag)
        self.grad_canvas.bind("<Configure>", lambda _e: self._draw_gradient_bar())

        gctrl = tk.Frame(gbox, bg=C_CARD)
        gctrl.pack(fill="x")
        self.cb_stop_sel = ttk.Combobox(gctrl, state="readonly", width=8)
        self.cb_stop_sel.pack(side="left", padx=4)
        self.cb_stop_sel.bind("<<ComboboxSelected>>", self._on_stop_selected)

        tk.Label(gctrl, text="Position", bg=C_CARD, fg=C_TEXT).pack(side="left", padx=(6, 2))
        self.var_stop_pos = tk.DoubleVar(value=0.0)
        sp_pos = ttk.Scale(gctrl, from_=0.0, to=1.0, variable=self.var_stop_pos, orient="horizontal", length=80, command=self._on_stop_slider_changed)
        sp_pos.pack(side="left", padx=2, fill="x", expand=True)

        tk.Label(gctrl, text="Hex", bg=C_CARD, fg=C_TEXT).pack(side="left", padx=(6, 2))
        self.var_stop_hex = tk.StringVar(value="#8A3FFC")
        ent_hex = self._mk_entry(gctrl, self.var_stop_hex, 8, bg=C_PANEL)
        ent_hex.pack(side="left", padx=2, ipady=2)
        ent_hex.bind("<Return>", self._on_stop_hex_entered)
        self.btn_stop_pick = tk.Button(gctrl, text="Pick", bg="#8A3FFC", fg="#FFF", width=5, relief="flat", cursor="hand2", highlightthickness=1, highlightbackground=C_BORDER, command=self._on_pick_stop_color)
        self.btn_stop_pick.pack(side="left", padx=3)

        tk.Label(gctrl, text="Alpha", bg=C_CARD, fg=C_TEXT).pack(side="left", padx=(6, 2))
        self.var_stop_op = tk.DoubleVar(value=1.0)
        sp_op = ttk.Scale(gctrl, from_=0.0, to=1.0, variable=self.var_stop_op, orient="horizontal", length=70, command=self._on_stop_slider_changed)
        sp_op.pack(side="left", padx=2, fill="x", expand=True)

        # ---- Grouped Sub-Notebook for 80+ Schema Parameters ----------------
        self.adv_sub_nb = ttk.Notebook(editor, style="Layers.TNotebook")
        self.adv_sub_nb.pack(fill="x", pady=4)

        self._param_vars: dict[str, tk.Variable] = {}
        self._param_rows: dict[str, tuple[tk.Widget, ...]] = {}
        self._param_val_labels: dict[str, ttk.Label] = {}

        groups = [
            ("geometry", "Geometry"),
            ("time", "Time"),
            ("color", "Color"),
            ("blend", "Blend"),
            ("glow", "Glow"),
            ("particles", "Particles"),
            ("motion", "Motion"),
            ("behavior", "Behavior"),
            ("quality", "Quality"),
        ]
        for grp_key, grp_title in groups:
            page = ttk.Frame(self.adv_sub_nb, style="Panel.TFrame")
            self.adv_sub_nb.add(page, text=grp_title)
            self._populate_param_group_tab(page, grp_key)
        self.adv_sub_nb.bind("<<NotebookTabChanged>>", self._fit_parameters)

    def _fit_parameters(self, _event=None) -> None:
        current = self.adv_sub_nb.select()
        if current:
            page = self.adv_sub_nb.nametowidget(current)
            self.adv_sub_nb.configure(height=page.winfo_reqheight())

    def _populate_param_group_tab(self, parent: ttk.Frame, group_key: str) -> None:
        inner = tk.Frame(parent, bg=C_PANEL, padx=8, pady=10)
        inner.pack(fill="x")
        inner.columnconfigure(1, weight=1)
        inner.bind("<Configure>", self._fit_parameters)

        keys = [k for k, m in PARAM_SCHEMA.items() if m["group"] == group_key]
        for r_idx, key in enumerate(keys):
            meta = PARAM_SCHEMA[key]
            ptype = meta["type"]
            lbl = ttk.Label(inner, text=meta["label"] + ":", style="Panel.TLabel", width=24, anchor="w")
            lbl.grid(row=r_idx, column=0, sticky="w", pady=4, padx=(0, 8))

            val_lbl = ttk.Label(inner, text="", style="Value.TLabel", width=10)
            val_lbl.grid(row=r_idx, column=2, sticky="w", padx=6)
            self._param_val_labels[key] = val_lbl

            if ptype == "bool":
                var = tk.BooleanVar(value=bool(meta["default"]))
                ctrl = ttk.Checkbutton(
                    inner,
                    text=LAYER_TOGGLE_HINTS.get(key, meta.get("desc", "")),
                    variable=var,
                    command=lambda k=key: self._on_adv_param_changed(k),
                )
                ctrl.grid(row=r_idx, column=1, columnspan=2, sticky="w", pady=4)
            elif ptype == "enum":
                var = tk.StringVar(value=str(meta["default"]))
                ctrl = ttk.Combobox(inner, textvariable=var, values=list(meta["choices"]), state="readonly", width=18)
                ctrl.grid(row=r_idx, column=1, sticky="w", pady=4)
                ctrl.bind("<<ComboboxSelected>>", lambda _e, k=key: self._on_adv_param_changed(k))
            elif ptype == "color":
                var = tk.StringVar(value=str(meta["default"]))
                ctrl = tk.Button(
                    inner,
                    textvariable=var,
                    bg=str(meta["default"]),
                    fg="#FFFFFF",
                    width=12,
                    relief="flat",
                    cursor="hand2",
                    highlightthickness=1,
                    highlightbackground=C_BORDER,
                    command=lambda k=key: self._on_pick_schema_color(k),
                )
                ctrl.grid(row=r_idx, column=1, sticky="w", pady=4)
            else:
                var = tk.DoubleVar(value=float(meta["default"]))
                ctrl = ttk.Scale(
                    inner,
                    from_=float(meta["min"]),
                    to=float(meta["max"]),
                    variable=var,
                    orient="horizontal",
                    length=220,
                    command=lambda _v, k=key: self._on_adv_param_changed(k),
                )
                ctrl.grid(row=r_idx, column=1, sticky="ew", pady=4)

            self._param_vars[key] = var
            self._param_rows[key] = (lbl, ctrl, val_lbl)

    # ---------------------------------------------- 4. Preview & Reactivity Tab
    def _build_preview_tab(self) -> None:
        f = self._scroll_page(self.tab_preview)

        self._section(f, "Preview playback").pack(anchor="w", pady=(0, 10))

        row1 = tk.Frame(f, bg=C_PANEL)
        row1.pack(fill="x", pady=4)
        tk.Label(row1, text="Flight path", bg=C_PANEL, fg=C_TEXT, width=24, anchor="w").pack(side="left")
        self.var_prev_path = tk.StringVar(value=DEMO_PATH_LABELS[self.preview_path])
        cb_p = ttk.Combobox(row1, textvariable=self.var_prev_path, values=list(DEMO_PATH_LABELS.values()), state="readonly", width=20)
        cb_p.pack(side="left", padx=6)
        cb_p.bind("<<ComboboxSelected>>", self._on_preview_settings_changed)

        row2 = tk.Frame(f, bg=C_PANEL)
        row2.pack(fill="x", pady=4)
        tk.Label(row2, text="Background", bg=C_PANEL, fg=C_TEXT, width=24, anchor="w").pack(side="left")
        self.var_prev_bg = tk.StringVar(value=BACKGROUND_LABELS[self.preview_bg])
        cb_bg = ttk.Combobox(row2, textvariable=self.var_prev_bg, values=list(BACKGROUND_LABELS.values()), state="readonly", width=20)
        cb_bg.pack(side="left", padx=6)
        cb_bg.bind("<<ComboboxSelected>>", self._on_preview_settings_changed)

        row3 = tk.Frame(f, bg=C_PANEL)
        row3.pack(fill="x", pady=4)
        tk.Label(row3, text="Playback speed", bg=C_PANEL, fg=C_TEXT, width=24, anchor="w").pack(side="left")
        self.var_prev_spd = tk.DoubleVar(value=self.preview_speed)
        ttk.Scale(row3, from_=0.2, to=2.0, variable=self.var_prev_spd, orient="horizontal", length=200, command=lambda _v: self._on_preview_settings_changed()).pack(side="left", padx=6)

        row4 = tk.Frame(f, bg=C_PANEL)
        row4.pack(fill="x", pady=6)
        tk.Label(row4, text="Scrub timeline (s)", bg=C_PANEL, fg=C_TEXT, width=24, anchor="w").pack(side="left")
        self.var_prev_scrub = tk.DoubleVar(value=0.0)
        ttk.Scale(row4, from_=0.0, to=8.0, variable=self.var_prev_scrub, orient="horizontal", length=240, command=self._on_scrub_preview).pack(side="left", padx=6)

        tk.Frame(f, bg=C_BORDER, height=1).pack(fill="x", pady=16)
        self._section(f, "Preview performance").pack(anchor="w", pady=(0, 10))

        self.lbl_diag = tk.Label(
            f,
            text="",
            bg=C_CARD,
            fg=C_CYAN,
            font=("Consolas", 9),
            justify="left",
            anchor="nw",
            padx=12,
            pady=10,
            highlightthickness=1,
            highlightbackground=C_BORDER,
        )
        self.lbl_diag.pack(fill="x", pady=4)
        self._section(f, "Desktop performance").pack(anchor="w", pady=(16, 6))
        self.lbl_live_stats = tk.Label(f, bg=C_CARD, fg=C_TEXT, font=(FONT_MONO, 9),
                                       justify="left", anchor="w", padx=12, pady=10)
        self.lbl_live_stats.pack(fill="x", pady=4)

    # ------------------------------------------- 5. Management & Randomize Tab
    def _build_manage_tab(self) -> None:
        f = self._scroll_page(self.tab_manage)

        self._section(f, "Preset library").pack(anchor="w", pady=(0, 10))
        p_btns = tk.Frame(f, bg=C_PANEL)
        p_btns.pack(fill="x", pady=4)
        for label, action in (
            ("Save as…", self._prompt_save_as), ("Duplicate", self._ui_duplicate_preset),
            ("Rename custom…", self._ui_rename_preset), ("Delete custom", self._ui_delete_preset),
        ):
            ttk.Button(p_btns, text=label, command=action, style="Studio.TButton").pack(
                side="left", padx=(0, 6))

        io_btns = tk.Frame(f, bg=C_PANEL)
        io_btns.pack(fill="x", pady=6)
        ttk.Button(io_btns, text="Import JSON…", command=self._ui_import_preset).pack(side="left", padx=4)
        ttk.Button(io_btns, text="Export JSON…", command=self._ui_export_preset).pack(side="left", padx=4)

        tk.Frame(f, bg=C_BORDER, height=1).pack(fill="x", pady=16)
        self._section(f, "Randomizer and recipes").pack(anchor="w", pady=(0, 10))

        r_row1 = tk.Frame(f, bg=C_PANEL)
        r_row1.pack(fill="x", pady=4)
        tk.Label(r_row1, text="Mode", bg=C_PANEL, fg=C_TEXT).pack(side="left")
        self.var_rand_mode = tk.StringVar(value="variation")
        ttk.Combobox(r_row1, textvariable=self.var_rand_mode, values=list(RANDOMIZER_MODES), state="readonly", width=10).pack(side="left", padx=6)

        tk.Label(r_row1, text="Optional seed", bg=C_PANEL, fg=C_TEXT).pack(side="left", padx=(10, 4))
        self.var_rand_seed = tk.StringVar(value="")
        self._mk_entry(r_row1, self.var_rand_seed, 8).pack(side="left", padx=4, ipady=3)

        actions = tk.Frame(f, bg=C_PANEL)
        actions.pack(fill="x", pady=(8, 0))
        ttk.Button(actions, text="Randomize", style="Accent.TButton",
                   command=self._ui_run_randomizer).pack(side="left")
        ttk.Button(actions, text="Use seed", command=lambda: self._ui_run_randomizer(
            use_typed_seed=True)).pack(side="left", padx=8)
        ttk.Button(actions, text="Undo roll", command=self._ui_undo_randomizer).pack(side="left")

        # Lock checkboxes — grouped in a bordered card for visual structure
        tk.Label(f, text="Keep these settings when randomizing", bg=C_PANEL, fg=C_MUTED).pack(anchor="w", pady=(12, 6))
        l_frame = tk.Frame(f, bg=C_CARD, padx=12, pady=8,
                           highlightthickness=1, highlightbackground=C_BORDER)
        l_frame.pack(fill="x", pady=2)
        self.rand_lock_vars: dict[str, tk.BooleanVar] = {}
        for i, lk in enumerate(LOCK_KEYS):
            v = tk.BooleanVar(value=False)
            self.rand_lock_vars[lk] = v
            ttk.Checkbutton(l_frame, text=lk.capitalize(), variable=v, style="OnCard.TCheckbutton").grid(row=i // 4, column=i % 4, sticky="w", padx=10, pady=3)

        # Shareable recipe string
        rec_row = tk.Frame(f, bg=C_PANEL)
        rec_row.pack(fill="x", pady=(14, 4))
        tk.Label(rec_row, text="Recipe", bg=C_PANEL, fg=C_TEXT).pack(side="left")
        self.var_recipe_str = tk.StringVar(value="")
        self._mk_entry(rec_row, self.var_recipe_str, 18, fg=C_CYAN).pack(
            side="left", padx=8, ipady=5, fill="x", expand=True)
        ttk.Button(rec_row, text="Apply recipe", command=self._ui_apply_recipe).pack(side="left", padx=4)

    # ------------------------------------------- Right Persistent Preview Dock
    def _build_right_preview_dock(self, parent: tk.Frame) -> None:
        pad = self._scroll_page(parent, padx=9, pady=16)
        title = tk.Frame(pad, bg=C_PANEL)
        title.pack(fill="x", padx=6)
        self.lbl_dock_title = tk.Label(title, bg=C_PANEL, fg=C_OK, font=(FONT_SEMI, 9))
        self.lbl_dock_title.pack(side="left")
        self.lbl_category = tk.Label(title, bg=C_PANEL, fg=C_MUTED, font=(FONT_MAIN, 9))
        self.lbl_category.pack(side="right")
        self.lbl_active_preset_name = tk.Label(pad, bg=C_PANEL, fg=C_TEXT, wraplength=336,
                                               justify="left", font=(FONT_SEMI, 15))
        self.lbl_active_preset_name.pack(anchor="w", padx=6, pady=(1, 10))
        self.prev_canvas = tk.Canvas(pad, width=340, height=230, bg=C_BG,
                                     highlightthickness=1, highlightbackground=C_BORDER)
        self.prev_canvas.pack()
        pbar = tk.Frame(pad, bg=C_PANEL)
        pbar.pack(fill="x", padx=6, pady=(10, 14))
        self.btn_pause_prev = ttk.Button(pbar, width=7, style="Studio.TButton",
                                         command=self._on_toggle_pause_preview)
        self.btn_pause_prev.pack(side="right")
        self.cb_dock_path = ttk.Combobox(pbar, textvariable=self.var_prev_path,
                                         values=list(DEMO_PATH_LABELS.values()),
                                         state="readonly", width=15)
        self.cb_dock_path.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.cb_dock_path.bind("<<ComboboxSelected>>", self._on_preview_settings_changed)
        self._sync_playback()
        tk.Frame(pad, bg=C_BORDER, height=1).pack(fill="x", padx=6)
        tk.Label(pad, text="Trail layers", bg=C_PANEL, fg=C_MUTED,
                 font=(FONT_SEMI, 10)).pack(anchor="w", padx=6, pady=(12, 6))
        self.dock_layer_info = tk.Frame(pad, bg=C_PANEL)
        self.dock_layer_info.pack(fill="x", padx=6)
        self.lbl_perf_badge = tk.Label(pad, bg=C_PANEL, fg=C_MUTED, font=(FONT_MAIN, 9),
                                       justify="left", anchor="w", wraplength=324)
        self.lbl_perf_badge.pack(fill="x", padx=6, pady=(10, 0))

    def _sync_playback(self) -> None:
        self.btn_pause_prev.configure(text="Resume" if self.preview_paused else "Pause")
        self.lbl_dock_title.configure(
            text="●  Paused" if self.preview_paused else "●  Live preview",
            fg=C_WARN if self.preview_paused else C_OK)

    def _sync_dock_layers(self) -> None:
        if not self.is_open:
            return
        self._dock_durations = []
        for child in self.dock_layer_info.winfo_children():
            child.destroy()
        for i, layer in enumerate(self.working_preset["layers"]):
            selected = i == self.selected_layer_idx
            bg = C_CARD_SEL if selected else C_CARD
            row = tk.Frame(self.dock_layer_info, bg=bg)
            row.pack(fill="x", pady=2)
            tk.Frame(row, width=4, bg=layer.get("base_color", C_ACCENT_HI)).pack(
                side="left", fill="y")
            name = layer.get("family", "ribbon").replace("_", " ").title()
            tk.Label(row, text=f"{i+1}   {name}", bg=bg, fg=C_TEXT,
                     font=(FONT_SEMI, 9), padx=9, pady=5).pack(side="left")
            mode = layer.get("blend_mode", "add").title()
            if layer.get("solo"):
                mode += " · Solo"
            if not layer.get("enabled", True):
                mode += " · Off"
            duration = tk.Label(row, bg=bg, fg=C_MUTED, font=(FONT_MAIN, 9), padx=9)
            duration.pack(side="right")
            self._dock_durations.append(duration)
            tk.Label(row, text=mode, bg=bg, fg=C_MUTED, font=(FONT_MAIN, 9)).pack(side="right")
        self._sync_dock_duration()

    def _sync_dock_duration(self) -> None:
        if self.is_open:
            for label, layer in zip(self._dock_durations, self.working_preset["layers"]):
                label.configure(text=f"{layer.get('lifetime_s', 1.8):.1f} s")

    # ========================================================================
    # Widget Synchronization & Event Handlers
    # ========================================================================
    def _sync_all_widgets(self) -> None:
        if not self._is_open or self.win is None:
            return
        self._suppress_callbacks = True
        try:
            p = self.working_preset
            lyr = self.active_layer

            self.var_enabled.set(bool(self.working_cfg.get("enabled", True)))
            self.var_adaptive_tail.set(bool(self.working_cfg.get("adaptive", False)))
            self.lbl_active_preset_name.configure(text=p.get("name", "Custom"))
            self.lbl_category.configure(text=p.get("category", "custom").title())
            self._sync_dock_layers()

            # Basic tab sync
            self.var_basic_family.set(lyr.get("family", "ribbon"))
            c1 = lyr.get("base_color", "#8A3FFC")
            c2 = lyr.get("secondary_color", "#48CAE4")
            self.btn_basic_col1.configure(text=c1, bg=c1, activebackground=c1, fg=readable_fg(c1), activeforeground=readable_fg(c1))
            self.btn_basic_col2.configure(text=c2, bg=c2, activebackground=c2, fg=readable_fg(c2), activeforeground=readable_fg(c2))

            self._basic_vars["global_intensity"].set(float(self.working_cfg.get("global_intensity", 0.85)))
            self._basic_vars["global_opacity"].set(float(self.working_cfg.get("global_opacity", 0.90)))
            self._basic_vars["lifetime_s"].set(float(lyr.get("lifetime_s", 1.8)))
            self._basic_vars["width_px"].set(float(lyr.get("width_px", 18.0)))
            self._basic_vars["glow_intensity"].set(float(lyr.get("glow", {}).get("intensity", 0.65)))
            self._basic_vars["speed_reactivity"].set(float(self.working_cfg.get("speed_reactivity", 0.80)))
            # Motion Composer (V1.3 context links) — preset behavior block
            for bkey, bdef in (("energy_to_dim", 0.50),
                               ("arousal_to_glow", 0.50),
                               ("engagement_to_swell", 0.40),
                               ("habituation_to_fade", 0.35)):
                if bkey in self._basic_vars:
                    self._basic_vars[bkey].set(float(
                        p.get("behavior", {}).get(bkey, bdef)))
            for key, label in self._basic_labels.items():
                label.configure(text=f"{self._basic_vars[key].get():.2f}")
            self.var_basic_quality.set(str(self.working_cfg.get("quality", {}).get("preset", "balanced")))
            self.var_react_toggle.set(bool(p.get("behavior", {}).get("enabled", True)))
            self.var_red_motion.set(bool(self.working_cfg.get("quality", {}).get("reduced_motion", False)))
            self.var_red_flash.set(bool(self.working_cfg.get("quality", {}).get("reduced_flashing", False)))
            self._body_syncing = True
            try:
                self._sync_body_widgets()
                self._sync_motion_widgets()
            finally:
                self._body_syncing = False

            # Rebuild layer selector bar
            for ch in self.layer_btn_frame.winfo_children():
                ch.destroy()
            for i, l in enumerate(p.get("layers", [])):
                is_cur = i == self.selected_layer_idx
                solo_tag = " •" if l.get("solo") else ""
                en_tag = "✓" if l.get("enabled", True) else "○"
                btn = tk.Button(
                    self.layer_btn_frame,
                    text=f"{en_tag} {i + 1}  {l.get('family', 'ribbon').title()}{solo_tag}",
                    bg=C_ACCENT if is_cur else C_RAISED,
                    fg="#FFFFFF" if is_cur else C_TEXT,
                    relief="flat",
                    padx=6,
                    pady=3,
                    cursor="hand2",
                    activebackground=C_ACCENT_HI if is_cur else C_CARD_HI,
                    font=("Segoe UI", 9),
                    command=lambda idx=i: self._on_select_layer(idx),
                )
                btn.pack(side="left", padx=2)

            # Sync gradient editor
            self._sync_gradient_widgets()

            # Sync all 80+ schema controls & hide non-applicable family rows
            fam = lyr.get("family", "ribbon")
            for key, var in self._param_vars.items():
                meta = PARAM_SCHEMA[key]
                val = self._read_param_from_working(key)
                if val is not None:
                    var.set(val)
                if key in self._param_val_labels:
                    if meta["type"] == "float":
                        self._param_val_labels[key].configure(text=f"{float(val):.2f} {meta.get('unit', '')}")
                    elif meta["type"] == "int":
                        self._param_val_labels[key].configure(text=f"{int(val)} {meta.get('unit', '')}")
                    else:
                        self._param_val_labels[key].configure(text="")

                if meta["type"] == "color" and key in self._param_rows:
                    btn_c = self._param_rows[key][1]
                    try:
                        btn_c.configure(bg=str(val), activebackground=str(val),
                                        fg=readable_fg(val), activeforeground=readable_fg(val))
                    except tk.TclError:
                        pass

                # Family applicability visibility
                applicable = fam in meta.get("families", GEOMETRY_FAMILIES)
                row_widgets = self._param_rows.get(key, ())
                for w_item in row_widgets:
                    if applicable:
                        w_item.grid()
                    else:
                        w_item.grid_remove()

            self._rebuild_gallery_cards()
            self._refresh_status_bar()
        finally:
            self._suppress_callbacks = False

    def _read_param_from_working(self, key: str) -> Any:
        lyr = self.active_layer
        if key.startswith("behavior."):
            return self.working_preset.get("behavior", {}).get(key.split(".", 1)[1], PARAM_SCHEMA[key]["default"])
        if key.startswith("quality."):
            return self.working_cfg.get("quality", {}).get(key.split(".", 1)[1], PARAM_SCHEMA[key]["default"])
        if "." in key:
            grp, subk = key.split(".", 1)
            return lyr.get(grp, {}).get(subk, PARAM_SCHEMA[key]["default"])
        return lyr.get(key, PARAM_SCHEMA[key]["default"])

    def _sync_gradient_widgets(self) -> None:
        stops = self.active_layer.get("gradient_stops", [])
        if not stops:
            return
        self.selected_stop_idx = max(0, min(len(stops) - 1, self.selected_stop_idx))
        labels = [f"Stop {i + 1}" for i in range(len(stops))]
        self.cb_stop_sel.configure(values=labels)
        self.cb_stop_sel.current(self.selected_stop_idx)
        st = stops[self.selected_stop_idx]
        self.var_stop_pos.set(float(st["position"]))
        self.var_stop_hex.set(str(st["color"]))
        self.var_stop_op.set(float(st["opacity"]))
        try:
            self.btn_stop_pick.configure(bg=st["color"], activebackground=st["color"],
                                         fg=readable_fg(st["color"]), activeforeground=readable_fg(st["color"]))
        except tk.TclError:
            pass
        self._draw_gradient_bar()

    def _draw_gradient_bar(self) -> None:
        if not hasattr(self, "grad_canvas") or self.grad_canvas is None:
            return
        w = max(260, self.grad_canvas.winfo_width())
        h = 30
        stops = self.active_layer.get("gradient_stops", [])
        u = np.linspace(0.0, 1.0, w, dtype=np.float32)
        rgb, alpha = sample_gradient(stops, u, interp=self.active_layer.get("gradient_interp", "smooth"))
        # Composite over subtle checkerboard to show stop opacity
        chk = (((np.arange(h)[:, None] // 7) + (np.arange(w)[None, :] // 7)) % 2) * 0.12 + 0.14
        bg = np.repeat(chk[:, :, None], 3, axis=2)
        a2d = alpha[None, :, None]
        comp = (rgb[None, :, :] * a2d + bg * (1.0 - a2d)) * 255.0
        self._grad_photo = _rgb_to_photoimage(comp.astype(np.uint8))
        self.grad_canvas.delete("all")
        self.grad_canvas.create_image(0, 0, anchor="nw", image=self._grad_photo)

        # Draw stop handles
        for i, st in enumerate(stops):
            sx = int(float(st["position"]) * (w - 8)) + 4
            outline = "#FFFFFF" if i == self.selected_stop_idx else "#222222"
            width_b = 2 if i == self.selected_stop_idx else 1
            self.grad_canvas.create_oval(
                sx - 6, 6, sx + 6, 22, fill=st["color"], outline=outline, width=width_b
            )

    def _update_preview_canvas(self) -> None:
        if not self._is_open or not hasattr(self, "prev_canvas"):
            return
        import time as _time
        _t0 = _time.perf_counter()
        arr = self.step_preview_frame(dt=1 / 28.0, w=340, h=230)
        self._preview_photo = _rgb_to_photoimage(arr)
        self.prev_canvas.delete("all")
        self.prev_canvas.create_image(0, 0, anchor="nw", image=self._preview_photo)
        self._preview_dirty = False
        self._preview_cost_ms = (
            self._preview_cost_ms * 0.72
            + (_time.perf_counter() - _t0) * 1000.0 * 0.28
        )

        prof = self.preview_engine.profiler
        mod = self.preview_engine.last_modulation
        self.lbl_perf_badge.configure(
            text=f"{prof.avg_render_ms:.2f} ms per frame   ·   {prof.effective_tier.title()} quality")
        self.lbl_diag.configure(text=(
            f"State  {mod.state.lower()}    ·    Move  {mod.maneuver or 'none'}\n"
            f"Intensity  {mod.intensity_mult:.2f}×    Length  {mod.length_mult:.2f}×    Glow  {mod.glow_mult:.2f}×\n"
            f"{prof.active_samples} samples   ·   {prof.active_particles} particles   ·   {prof.avg_render_ms:.2f} ms to render"
        ))

    def _update_live_stats(self) -> None:
        """Refresh the desktop-performance dashboard from stats_provider."""
        if not hasattr(self, "lbl_live_stats"):
            return
        st = None
        if self.stats_provider is not None:
            try:
                st = self.stats_provider()
            except Exception:
                st = None
        if not st:
            self.lbl_live_stats.configure(text="No desktop measurements available.")
            return
        self.lbl_live_stats.configure(text=(
            f"{st.get('fps', 0):.0f} fps measured    ·    {st.get('tier', '—')} quality\n"
            f"Busy      {st.get('busy_ms', st.get('frame_ms', 0.0)):5.1f} ms    p95 {st.get('busy_p95_ms', 0.):5.1f} ms\n"
            f"Trails    {st.get('trail_ms', 0.):5.2f} ms    p95 {st.get('trail_p95', 0.):5.2f} ms\n"
            f"Sim {st.get('sim_ms', 0.):.2f} ms    Raster {st.get('raster_ms', 0.):.2f} ms    Present {st.get('present_ms', 0.):.2f} ms\n"
            f"Overruns {st.get('overruns', 0)}    Catch-up drops {st.get('catchup_drops', 0)}\n"
            f"Body {st.get('size', 1.):.0%}    Viewport {st.get('viewport', 0)} px"
            + (f"    Look {st['regard']}" if st.get("regard") else "")
            + f"\n{st.get('samples', 0)} samples   ·   {st.get('particles', 0)} particles"
        ))

    def _refresh_status_bar(self) -> None:
        if not self.is_open or not hasattr(self, "lbl_status"):
            return
        self.btn_undo.configure(state="normal" if self.undo_stack else "disabled")
        self.btn_redo.configure(state="normal" if self.redo_stack else "disabled")
        if self.unsaved_changes:
            self.lbl_status.configure(text="●  Unapplied changes", fg=C_WARN)
        else:
            self.lbl_status.configure(text="✓  Applied", fg=C_OK)

    # ---- UI Callbacks ------------------------------------------------------
    def _on_toggle_enabled(self) -> None:
        if self._suppress_callbacks:
            return
        self._record_undo()
        self.working_cfg["enabled"] = bool(self.var_enabled.get())
        self._mark_modified()

    def _on_toggle_adaptive(self) -> None:
        if self._suppress_callbacks:
            return
        self._record_undo()
        self.working_cfg["adaptive"] = bool(self.var_adaptive_tail.get())
        self._mark_modified()

    def _on_toggle_live_apply(self) -> None:
        self.live_desktop_apply = bool(self.var_live_apply.get())
        if self.live_desktop_apply:
            self.on_apply(copy.deepcopy(self.working_cfg), copy.deepcopy(self.working_preset))

    def _on_clear_clicked(self) -> None:
        self.preview_engine.clear()
        self._preview_dirty = True
        self.on_clear_trails()

    def _on_basic_family_changed(self, _event=None) -> None:
        if self._suppress_callbacks:
            return
        self.set_layer_param("family", self.var_basic_family.get())
        self._sync_all_widgets()

    def _pick_basic_color(self, which: int) -> None:
        cur = self.active_layer.get("base_color" if which == 0 else "secondary_color", "#8A3FFC")
        _, hex_col = colorchooser.askcolor(color=cur, parent=self.win)
        if hex_col:
            self._record_undo()
            hex_col = hex_col.upper()
            stops = self.active_layer.get("gradient_stops", [])
            if which == 0:
                self.active_layer["base_color"] = hex_col
                if stops:
                    stops[0]["color"] = hex_col
            else:
                self.active_layer["secondary_color"] = hex_col
                if len(stops) >= 2:
                    stops[-1]["color"] = hex_col
            self._mark_modified()
            self._sync_all_widgets()

    def _on_basic_slider(self, key: str, lbl: ttk.Label) -> None:
        if self._suppress_callbacks:
            return
        val = float(self._basic_vars[key].get())
        lbl.configure(text=f"{val:.2f}")
        self._record_undo_coalesced(f"basic.{key}")
        if key in ("global_intensity", "global_opacity", "speed_reactivity"):
            self.working_cfg[key] = val
        elif key in ("energy_to_dim", "arousal_to_glow",
                     "engagement_to_swell", "habituation_to_fade"):
            self.working_preset.setdefault("behavior", {})[key] = val
        elif key == "glow_intensity":
            self.active_layer.setdefault("glow", {})["intensity"] = val
        elif key == "width_px":
            self.active_layer["width_px"] = val
            self.active_layer["head_width_px"] = val * 1.15
        else:
            self.active_layer[key] = val
        self._mark_modified()
        if key == "lifetime_s":
            self._sync_dock_duration()

    def _on_basic_quality_changed(self, _event=None) -> None:
        if self._suppress_callbacks:
            return
        self._record_undo()
        self.working_cfg.setdefault("quality", {})["preset"] = self.var_basic_quality.get()
        self._mark_modified()

    def _on_basic_toggles_changed(self) -> None:
        if self._suppress_callbacks:
            return
        self._record_undo()
        self.working_preset.setdefault("behavior", {})["enabled"] = bool(self.var_react_toggle.get())
        q = self.working_cfg.setdefault("quality", {})
        q["reduced_motion"] = bool(self.var_red_motion.get())
        q["reduced_flashing"] = bool(self.var_red_flash.get())
        self._mark_modified()

    def _on_select_layer(self, idx: int) -> None:
        layers = self.working_preset.get("layers", [])
        if 0 <= idx < len(layers):
            if self.selected_layer_idx == idx:
                # Clicking already-selected layer button toggles its enabled state
                self._record_undo()
                layers[idx]["enabled"] = not bool(layers[idx].get("enabled", True))
                self._mark_modified()
            else:
                self.selected_layer_idx = idx
            self._sync_all_widgets()

    def _ui_add_layer(self) -> None:
        try:
            self.add_layer("particles")
        except ValidationError as e:
            messagebox.showwarning("Layer Limit", str(e), parent=self.win)

    def _ui_dup_layer(self) -> None:
        try:
            self.duplicate_layer()
        except ValidationError as e:
            messagebox.showwarning("Layer Limit", str(e), parent=self.win)

    def _ui_rename_layer(self) -> None:
        cur = self.active_layer.get("name", "Layer")
        name = simpledialog.askstring("Rename Layer", "Layer name:", initialvalue=cur, parent=self.win)
        if name:
            self.rename_layer(name)

    def _on_apply_preset_palette(self, _event=None) -> None:
        pal_name = self.var_palette_pick.get()
        self.var_palette_pick.set("Choose a palette")
        if pal_name in PRESET_PALETTES:
            self._record_undo()
            self.active_layer["gradient_stops"] = copy.deepcopy(PRESET_PALETTES[pal_name])
            self.active_layer["base_color"] = self.active_layer["gradient_stops"][0]["color"]
            self.active_layer["secondary_color"] = self.active_layer["gradient_stops"][-1]["color"]
            self._mark_modified()
            self._sync_all_widgets()

    def _on_stop_selected(self, _event=None) -> None:
        self.selected_stop_idx = max(0, self.cb_stop_sel.current())
        self._sync_gradient_widgets()

    def _on_stop_slider_changed(self, _val=None) -> None:
        if self._suppress_callbacks:
            return
        stops = self.active_layer.get("gradient_stops", [])
        if 0 <= self.selected_stop_idx < len(stops):
            self._record_undo_coalesced("grad.stop")
            st = stops[self.selected_stop_idx]
            st["position"] = float(np.clip(self.var_stop_pos.get(), 0.0, 1.0))
            st["opacity"] = float(np.clip(self.var_stop_op.get(), 0.0, 1.0))
            self._draw_gradient_bar()
            self._mark_modified()

    def _on_stop_hex_entered(self, _event=None) -> None:
        self.update_gradient_stop(self.selected_stop_idx, color=self.var_stop_hex.get())

    def _on_pick_stop_color(self) -> None:
        stops = self.active_layer.get("gradient_stops", [])
        if not (0 <= self.selected_stop_idx < len(stops)):
            return
        cur = stops[self.selected_stop_idx]["color"]
        _, hex_col = colorchooser.askcolor(color=cur, parent=self.win)
        if hex_col:
            self.update_gradient_stop(self.selected_stop_idx, color=hex_col)

    def _on_grad_canvas_click(self, event) -> None:
        w = max(260, self.grad_canvas.winfo_width())
        stops = self.active_layer.get("gradient_stops", [])
        if not stops:
            return
        u = float(np.clip((event.x - 4) / max(1, w - 8), 0.0, 1.0))
        best_i = min(range(len(stops)), key=lambda i: abs(float(stops[i]["position"]) - u))
        self.selected_stop_idx = best_i
        self._sync_gradient_widgets()

    def _on_grad_canvas_drag(self, event) -> None:
        w = max(260, self.grad_canvas.winfo_width())
        stops = self.active_layer.get("gradient_stops", [])
        if not (0 <= self.selected_stop_idx < len(stops)):
            return
        u = float(np.clip((event.x - 4) / max(1, w - 8), 0.0, 1.0))
        self._record_undo_coalesced("grad.drag")
        stops[self.selected_stop_idx]["position"] = u
        # Update the slider var under suppression — the direct mutation
        # above is the single source; a trace here would double-record.
        self._suppress_callbacks = True
        try:
            self.var_stop_pos.set(u)
        finally:
            self._suppress_callbacks = False
        self._draw_gradient_bar()
        self._mark_modified()

    def _on_adv_param_changed(self, key: str) -> None:
        if self._suppress_callbacks:
            return
        meta = PARAM_SCHEMA[key]
        raw_val = self._param_vars[key].get()
        if meta["type"] == "int":
            val = int(round(float(raw_val)))
        elif meta["type"] == "float":
            val = float(raw_val)
        elif meta["type"] == "bool":
            val = bool(raw_val)
        else:
            val = str(raw_val)

        if key in self._param_val_labels:
            if meta["type"] == "float":
                self._param_val_labels[key].configure(text=f"{val:.2f} {meta.get('unit', '')}")
            elif meta["type"] == "int":
                self._param_val_labels[key].configure(text=f"{val} {meta.get('unit', '')}")

        if meta["type"] in ("int", "float"):
            # ttk.Scale gestures: coalesce to one undo step per drag —
            # otherwise a single sweep floods the 40-entry undo stack.
            self._record_undo_coalesced(f"adv.{key}")
            self._set_layer_param(key, val)
            if key == "lifetime_s":
                self._sync_dock_duration()
        else:
            self.set_layer_param(key, val)
        if key == "family":
            self._sync_all_widgets()

    def _on_pick_schema_color(self, key: str) -> None:
        cur = str(self._param_vars[key].get())
        _, hex_col = colorchooser.askcolor(color=cur, parent=self.win)
        if hex_col:
            hex_col = hex_col.upper()
            self._param_vars[key].set(hex_col)
            self.set_layer_param(key, hex_col)
            self._sync_all_widgets()

    def _on_preview_settings_changed(self, _event=None) -> None:
        self.preview_path = next(key for key, label in DEMO_PATH_LABELS.items()
                                 if label == self.var_prev_path.get())
        self.preview_bg = next(key for key, label in BACKGROUND_LABELS.items()
                               if label == self.var_prev_bg.get())
        self.preview_speed = float(self.var_prev_spd.get())
        self._preview_dirty = True
        self.preview_engine.notify_discontinuity()

    def _on_toggle_pause_preview(self) -> None:
        self.preview_paused = not self.preview_paused
        self._sync_playback()

    def _on_scrub_preview(self, _val=None) -> None:
        target_t = float(self.var_prev_scrub.get())
        self.preview_paused = True
        self._sync_playback()
        self.preview_engine.clear()
        # Replay deterministically up to target_t
        steps = max(4, min(90, int(target_t * 30)))
        t0 = max(0.0, target_t - steps / 30.0)
        for i in range(steps + 1):
            t_i = t0 + i / 30.0
            snap = generate_demo_snapshot(self.preview_path, t_i, w=340, h=230, body_radius=17.0)
            self.preview_engine.step(1 / 30.0, snap)
        self.preview_t = target_t
        self._update_preview_canvas()

    # ---- Management & Randomizer UI Actions --------------------------------
    def _prompt_save_as(self) -> None:
        default_name = f"{self.working_preset.get('name', 'Custom')} Custom"
        name = simpledialog.askstring("Save Custom Preset", "Enter preset name:", initialvalue=default_name, parent=self.win)
        if not name or not name.strip():
            return
        data = copy.deepcopy(self.working_preset)
        data["name"] = name.strip()
        data["id"] = self.store.unique_id(name.strip())
        saved = self.store.save_custom(data, allow_overwrite=True)
        self.working_preset = saved
        self.working_cfg["active_preset"] = saved["id"]
        self.working_cfg["custom_working"] = None
        self.apply_changes()
        self._sync_all_widgets()

    def _ui_duplicate_preset(self) -> None:
        pid = self.working_preset.get("id", "nebula_silk")
        if pid not in BUNDLED_PRESETS and self.store.get(pid) is None:
            self.store.save_custom(self.working_preset)
        dup = self.store.duplicate(self.working_preset["id"])
        self.select_preset(dup["id"])

    def _ui_rename_preset(self) -> None:
        pid = self.working_preset.get("id", "")
        if self.store.is_builtin(pid):
            messagebox.showinfo("Bundled Preset", "Bundled presets cannot be renamed directly. Use 'Save As New Preset'.", parent=self.win)
            return
        name = simpledialog.askstring("Rename Preset", "New name:", initialvalue=self.working_preset.get("name", ""), parent=self.win)
        if name and name.strip():
            renamed = self.store.rename_custom(pid, name.strip())
            self.working_preset = renamed
            self._sync_all_widgets()

    def _ui_delete_preset(self) -> None:
        pid = self.working_preset.get("id", "")
        if self.store.is_builtin(pid):
            messagebox.showwarning("Protected Preset", "Bundled presets are immutable and cannot be deleted.", parent=self.win)
            return
        if messagebox.askyesno("Delete Custom Preset", f"Delete '{self.working_preset.get('name')}'?", parent=self.win):
            self.store.delete_custom(pid)
            self.select_preset("nebula_silk")

    def _ui_import_preset(self) -> None:
        path = filedialog.askopenfilename(
            title="Import Trail Preset",
            filetypes=[("Dïffy trail preset", "*.json"), ("All Files", "*.*")],
            parent=self.win,
        )
        if not path:
            return
        try:
            imp = self.store.import_file(path, persist=True)
            self.select_preset(imp["id"])
            messagebox.showinfo("Import Successful", f"Imported preset '{imp['name']}'.", parent=self.win)
        except Exception as e:
            messagebox.showerror("Import Error", f"Could not import preset:\n{e}", parent=self.win)

    def _ui_export_preset(self) -> None:
        slug = self.working_preset.get("id", "custom_trail")
        path = filedialog.asksaveasfilename(
            title="Export Trail Preset",
            initialfile=f"{slug}.json",
            defaultextension=".json",
            filetypes=[("Dïffy trail preset", "*.json")],
            parent=self.win,
        )
        if not path:
            return
        try:
            self.store.export_file(self.working_preset, path)
            messagebox.showinfo("Export Successful", f"Saved preset to:\n{path}", parent=self.win)
        except Exception as e:
            messagebox.showerror("Export Error", f"Could not export preset:\n{e}", parent=self.win)

    def _ui_run_randomizer(self, use_typed_seed: bool = False) -> None:
        mode = self.var_rand_mode.get()
        seed_in = self.var_rand_seed.get().strip() if use_typed_seed else None
        locks = {k: bool(v.get()) for k, v in self.rand_lock_vars.items()}
        self._record_undo()
        base_id = self.working_preset.get("id", "nebula_silk")
        new_p, num_seed = self.randomizer.randomize(
            self.working_preset, mode=mode, seed=seed_in or None, locks=locks
        )
        self.working_preset = new_p
        self.var_rand_seed.set(str(num_seed))
        self.var_recipe_str.set(self.randomizer.encode_recipe(mode, num_seed, base_id, locks))
        self._mark_modified()
        self._sync_all_widgets()

    def _ui_undo_randomizer(self) -> None:
        prev = self.randomizer.pop_undo()
        if prev is not None:
            self.working_preset = prev
            self._mark_modified()
            self._sync_all_widgets()
        else:
            self.undo()

    def _ui_apply_recipe(self) -> None:
        rec = self.var_recipe_str.get().strip()
        if not rec:
            return
        try:
            info = self.randomizer.decode_recipe(rec)
            base = self.store.get(info["base_id"]) or copy.deepcopy(self.working_preset)
            self._record_undo()
            new_p, num_seed = self.randomizer.randomize(
                base, mode=info["mode"], seed=info["seed"], locks=info["locks"]
            )
            self.working_preset = new_p
            self.var_rand_mode.set(info["mode"])
            self.var_rand_seed.set(str(num_seed))
            for k, v in info["locks"].items():
                if k in self.rand_lock_vars:
                    self.rand_lock_vars[k].set(v)
            self._mark_modified()
            self._sync_all_widgets()
        except Exception as e:
            messagebox.showerror("Invalid Recipe", str(e), parent=self.win)
