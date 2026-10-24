"""ZwoopApp — lifecycle and the main loop.

One thread owns everything: the Win32 message pump, the fixed-step
simulation accumulator, the TrailEngine, the rasterizer, window compositing,
and the non-blocking Trail Studio UI pump.
"""

from __future__ import annotations

import copy
import logging
import os
import subprocess
import time
import traceback

import numpy as np

from .config import Config
from .sim.brain import Params
from .sim.body import BodyParams
from .sim.telemetry import FrameProfiler
from .sim.world import Sim
from .render.rasterizer import Rasterizer
from .render.theme import (THEMES, normalize_hex_palette, random_palette,
                           set_custom_palette)
from .trails.engine import TrailEngine
from .trails.presets import BUNDLED_PRESETS, PresetStore
from .trails.schema import QUALITY_BUDGETS, QUALITY_LEVELS
from .ui.trail_studio import TrailStudio
from .platform_win.defs import (set_dpi_awareness, user32, HWND_TOPMOST,
                                SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE)
from .platform_win.monitors import build_region, Awareness, enum_monitors
from .platform_win.spatial import SpatialObserver
from .platform_win.overlay import (
    OverlayWindow,
    TrailOverlayWindow,
    pump_messages,
    wait_or_messages,
)
from .platform_win.input import cursor_pos, idle_seconds, left_button_down
from .platform_win.tray import TrayIcon, SEP
from .platform_win import autostart

log = logging.getLogger("zwoop.app")

# tray command ids
CMD_PAUSE = 1
CMD_EXIT = 2
CMD_HIDDEN = 3
CMD_DEBUG = 4
CMD_OPENCFG = 5
CMD_AUTOSTART = 6
CMD_BENCH = 7
CMD_TRAIL_TOGGLE = 10
CMD_TRAIL_STUDIO = 11
CMD_TRAIL_CLEAR = 12
CMD_ADAPTIVE = 13
CMD_SPATIAL = 14
CMD_SPATIAL_AVOID = 15
CMD_INTERACT = 16
CMD_PERS = 200
CMD_THEME = 300
CMD_FPS = 400
CMD_FX = 500
CMD_MON = 600
CMD_TRAIL_QUAL = 700
CMD_TRAIL_INT = 720
CMD_TRAIL_PRESET = 800
CMD_SIZE = 900
CMD_SIZE_SETTINGS = 910
CMD_THEME_RANDOM = 960
CMD_MOTION = 1000
CMD_ILEVEL = 1100

PERS_NAMES = ["chill", "playful", "hyper", "shy"]
MOTION_NAMES = ["minimal", "natural", "expressive", "theatrical"]
ILEVEL_NAMES = ["passive", "gentle", "playful", "interactive"]
THEME_NAMES = list(THEMES)   # menu order = palette declaration order
FPS_NAMES = [30, 60, 120]
FX_NAMES = [0, 1, 2]
INTENSITY_LEVELS = [("Low", 0.45), ("Medium", 0.85), ("High", 1.25)]
SIZE_PRESETS = [("Tiny", 0.5), ("Small", 0.75), ("Normal", 1.0),
                ("Large", 1.5), ("Giant", 2.0)]
# Creature overlay sizes (px). All divisible by the rasterizer res_scale (4).
VIEWPORT_BUCKETS = (192, 256, 320, 448, 576, 704, 880)
PRESET_IDS_ORDERED = list(BUNDLED_PRESETS.keys())


class ZwoopApp:
    def __init__(self, config: Config, open_studio_on_start: bool = False,
                 use_tray: bool = True):
        self.cfg = config
        self.open_studio_on_start = open_studio_on_start
        self.use_tray = use_tray
        self.running = False
        self.paused = False
        self.hidden = False
        self.debug = bool(config.get("debug", False))
        self.region = None
        self.sim = None
        self.overlay = None
        self.trail_overlay = None
        self.raster = None
        self.preset_store = None
        self.trail_engine = None
        self.studio = None
        self.tray = None
        self.awareness = None
        self.spatial = None                 # Win32 observer (V1.3)
        self._prev_snap = None
        self._acc = 0.0
        self._last_frame_t = None
        self._fps_target = int(config.get("render.fps", 60))
        self._sim_h = 1.0 / int(config.get("sim.hz", 120))
        self._interpolate = bool(config.get("render.interpolate", True))
        self._monitor_sig = None
        self._monitor_next = 0.0
        self._bench = None
        self._hidden_since = None
        self._trail_error_count = 0
        self._shutdown_done = False
        self._last_vp_change = 0.0
        self._topmost_next = 0.0
        self._studio_hwnd = None
        self.frame_prof = FrameProfiler()  # honest frame telemetry (V1.3)

    # ------------------------------------------------------------ setup
    def _build_params(self) -> Params:
        b = self.cfg.data["behavior"]
        mo = self.cfg.data.get("motion", {})
        return Params(
            activity=b["activity"], curiosity=b["curiosity"],
            shyness=b["shyness"], expressiveness=b["expressiveness"],
            preferred_distance=b["preferred_distance"],
            interest_radius=b["interest_radius"],
            scare_radius=b["scare_radius"],
            rest_after_idle=b["rest_after_idle"],
            maneuver_cooldown=b["maneuver_cooldown"],
            size_scale=self.cfg.get("creature.size", 1.0),
            adaptive=bool(b.get("adaptive", True)),
            spatial_avoid=bool(
                self.cfg.data.get("spatial", {}).get("avoid_windows", True)),
            interact=bool(
                self.cfg.data.get("interaction", {}).get("enabled", True)),
            interaction_level=str(
                self.cfg.data.get("interaction", {}).get("level", "playful")),
            anticipation=float(mo.get("anticipation", 0.7)),
            anticipation_time=float(mo.get("anticipation_time", 1.0)),
            follow_through=float(mo.get("follow_through", 0.7)),
            elasticity=float(mo.get("elasticity", 0.7)),
            recovery_softness=float(mo.get("recovery_softness", 0.5)),
            motion_style=str(mo.get("style", "expressive")),
            motion_per_maneuver=dict(mo.get("per_maneuver", {})))

    def _build_region(self):
        pref = self.cfg.get("platform.monitor", "auto")
        if not self.cfg.get("platform.roam_monitors", True) and \
                pref == "auto":
            pref = 0
        self.region = build_region(pref)

    def setup(self):
        set_dpi_awareness()
        self._build_region()
        p = self._build_params()
        bp = BodyParams(
            n_outer=max(6, int(self.cfg.get("creature.particle_count", 13)) - 1),
            ring_radius=self.cfg.get("creature.base_radius", 31.0) * 1.13,
            core_radius=self.cfg.get("creature.base_radius", 31.0) * 0.65,
            outer_radius=self.cfg.get("creature.base_radius", 31.0) * 0.48)
        self.sim = Sim(self.region, p, body_params=bp)

        # Register the custom palette into THEMES["custom"] before any
        # consumer resolves a theme — creature AND theme-synced trails.
        set_custom_palette(self.cfg.get("render.custom_theme"))

        # World-space trail engine + persistent bounded trail overlay
        user_preset_dir = os.path.join(os.path.dirname(self.cfg.path), "presets")
        self.preset_store = PresetStore(user_dir=user_preset_dir)
        self.trail_engine = TrailEngine(
            self.cfg.get("render.trails"), preset_store=self.preset_store
        )
        self.trail_engine.match_body = bool(
            self.cfg.get("creature.match_trails", True))
        self.trail_overlay = TrailOverlayWindow(max_w=1600, max_h=1200)
        self.trail_overlay.create()

        # Creature viewport starts at the bucket the configured size needs;
        # it adapts at runtime on bucket transitions (hysteresis + cooldown).
        win = self._viewport_bucket(self._needed_viewport_diameter())
        self.overlay = OverlayWindow(win)
        self.overlay.create()

        is_legacy_preset = (
            self.trail_engine.enabled
            and self.trail_engine.active_preset.get("id") == "legacy_zwoop"
        )
        self.raster = Rasterizer(
            win, theme=self.cfg.get("render.theme", "cosmos"),
            effects=int(self.cfg.get("render.effects_level", 2)),
            opacity=float(self.cfg.get("render.opacity", 0.92)),
            trail=is_legacy_preset)
        log.info("creature viewport: %dpx (size %.2f)",
                 win, self.sim.body.size_scale)

        self.studio = TrailStudio(
            self.trail_engine.cfg,
            preset_store=self.preset_store,
            on_apply=self._on_studio_apply,
            on_commit=self._on_studio_commit,
            on_clear_trails=self._on_clear_trails,
            theme_name=self.cfg.get("render.theme", "cosmos"),
            body_state={
                "size": self.sim.body.size_scale,
                "match_trails": self.trail_engine.match_body,
                "theme": self.cfg.get("render.theme", "cosmos"),
                "opacity": self.raster.opacity,
                "palette": copy.deepcopy(
                    self.cfg.get("render.custom_theme", {})),
            },
            on_body_apply=self._on_body_apply,
            on_body_commit=self._on_body_commit,
            motion_state=copy.deepcopy(self.cfg.data.get("motion", {})),
            on_motion_apply=self._on_motion_apply,
            on_motion_commit=self._on_motion_commit,
            stats_provider=self._live_stats,
            expert_mode=bool(self.cfg.get("studio.expert_mode", True)),
            on_mode_change=self._on_studio_mode,
        )
        self.awareness = Awareness(
            enabled=bool(self.cfg.get("platform.hide_on_fullscreen", True)))
        # V1.3 spatial awareness: read-only geometry observer feeding the
        # pure sim-side SpatialModel (no titles/text/pixels — rects only).
        spatial_cfg = self.cfg.data.get("spatial", {})
        self.spatial = SpatialObserver(
            enabled=bool(spatial_cfg.get("enabled", True)),
            interval=float(spatial_cfg.get("poll_interval", 0.5)),
            own_hwnds=(self.overlay.hwnd, self.trail_overlay.hwnd),
            monitor_rects=tuple(self.region.rects))
        self.sim.spatial.enabled = bool(spatial_cfg.get("enabled", True))
        self._spatial_avoid = bool(spatial_cfg.get("avoid_windows", True))
        if self.use_tray:
            self.tray = TrayIcon(
                "Zwoop",
                on_command=self._on_command,
                on_double=self.open_trail_studio,
                get_spec=self.menu_spec,
            )
            self.tray.create()
        self._monitor_sig = tuple((r.left, r.top, r.right, r.bottom)
                                  for r in enum_monitors())
        if self.open_studio_on_start:
            self.open_trail_studio()
        log.info("setup complete")

    def open_trail_studio(self):
        if self.studio is not None:
            self.studio.open_window()

    def _on_studio_mode(self, expert: bool) -> None:
        """Studio Simple/Expert toggle -> persist the preference."""
        self.cfg.set("studio.expert_mode", bool(expert))
        self.cfg.save()

    # ------------------------------------------------------ body size
    def set_body_size(self, scale: float, instant: bool = False,
                      persist: bool = True) -> float:
        """Single entry point for runtime body-size changes (tray, studio,
        config). Smooth transition by default; persists when asked."""
        s = self.sim.set_size_scale(scale, instant=instant)
        if persist:
            self.cfg.set("creature.size", round(s, 3))
            self.cfg.save()
        if self.studio is not None:
            self.studio.sync_body_size(s)
        return s

    def _needed_viewport_diameter(self) -> float:
        """Px diameter the overlay needs for the current body. Worst case =
        ring at max_stretch + outer halo + metaball tail pad."""
        p = self.sim.body.p
        return (p.ring_radius * p.max_stretch
                + p.outer_radius * 1.4) * 2.0 + 40.0

    def _viewport_bucket(self, needed: float) -> int:
        for b in VIEWPORT_BUCKETS:
            if needed <= b:
                return b
        return VIEWPORT_BUCKETS[-1]

    VP_GROW_CD = 0.08    # growth is a correctness path — near-immediate
    VP_SHRINK_CD = 0.30  # shrink is cosmetic — longer cooldown prevents churn

    def _maybe_resize_viewport(self) -> None:
        """Bucketed dynamic viewport with asymmetric hysteresis.

        Growth uses a short cooldown: an undersized surface clips the body,
        so correctness beats realloc cost even on instant multi-bucket
        jumps. Shrinking waits for ample slack (<62% of current) plus a
        longer cooldown so smooth transitions don't churn the DIB.
        A failed resize is logged, not fatal — next frame retries.
        """
        if self.overlay is None:
            return
        needed = self._needed_viewport_diameter()
        cur = self.overlay.size
        grow = needed > cur
        shrink = (not grow) and needed < cur * 0.62
        if not grow and not shrink:
            return
        now = time.perf_counter()
        cd = self.VP_GROW_CD if grow else self.VP_SHRINK_CD
        if now - self._last_vp_change < cd:
            return
        bucket = self._viewport_bucket(needed)
        if bucket == cur:
            return
        try:
            if self.overlay.resize(bucket):
                self.raster.resize(bucket)
                self._last_vp_change = now
                log.info("creature viewport %d -> %d (need %.0f px)",
                         cur, bucket, needed)
        except Exception:
            log.error("viewport resize %d -> %d failed:\n%s",
                      cur, bucket, traceback.format_exc())

    def _on_studio_apply(self, new_trails_cfg: dict, new_preset: dict):
        """Live preview apply — updates the running engine only, no disk I/O.

        Slider drags route here every tick; keeping this cheap (no atomic
        JSON write/fsync) is what makes live preview responsive."""
        self.trail_engine.cfg = copy.deepcopy(new_trails_cfg)
        self.trail_engine.load_preset(copy.deepcopy(new_preset), clear_existing=False)
        if not self.trail_engine.enabled and self.trail_overlay:
            self.trail_overlay.set_visible(False)
        if self.raster:
            self.raster.trail_on = (
                self.trail_engine.enabled
                and new_preset.get("id") == "legacy_zwoop"
            )

    def _on_studio_commit(self, new_trails_cfg: dict, new_preset: dict):
        """Explicit commit — apply live AND persist atomically to disk."""
        self._on_studio_apply(new_trails_cfg, new_preset)
        self.cfg.data["render"]["trails"] = copy.deepcopy(new_trails_cfg)
        self.cfg.data["render"]["trail"] = bool(new_trails_cfg.get("enabled", True))
        self.cfg.save()

    def _live_stats(self) -> dict:
        """Snapshot of desktop performance for the Studio dashboard.

        Honest labels (V1.3): ``fps`` is the measured present-to-present
        rate (includes pacing); ``busy_ms`` is the work performed inside a
        frame. They are NOT the same number.
        """
        prof = self.trail_engine.profiler if self.trail_engine else None
        m = self.frame_prof.metrics()
        sub = m["subsystems_ms"]
        return {
            "frame_ms": m["busy_ms"],           # kept for back-compat
            "busy_ms": m["busy_ms"],
            "busy_p95_ms": m["busy_p95_ms"],
            "interval_ms": m["interval_ms"],
            "fps": m["real_fps"],
            "overruns": m["overruns"],
            "catchup_drops": m["catchup_drops"],
            "idle_fraction": m["idle_fraction"],
            "sim_ms": sub.get("sim", 0.0),
            "trail_step_ms": sub.get("trail", 0.0),
            "raster_ms": sub.get("raster", 0.0),
            "present_ms": sub.get("present", 0.0),
            "trail_ms": getattr(prof, "avg_render_ms", 0.0),
            "trail_p95": getattr(prof, "p95_render_ms", 0.0),
            "tier": getattr(prof, "effective_tier", "—"),
            "samples": getattr(prof, "active_samples", 0),
            "particles": getattr(prof, "active_particles", 0),
            "size": getattr(self.sim.body, "size_scale", 1.0) if self.sim else 1.0,
            "viewport": self.overlay.size if self.overlay else 0,
            "regard": (
                self.sim.brain.regard.mode
                if self.sim is not None and self.sim.brain.regard.enabled
                else ""),
        }

    def _on_body_apply(self, body: dict):
        """Live appearance preview — no disk write."""
        try:
            s = float(body.get("size", self.sim.body.size_scale))
            self.sim.set_size_scale(s)
            self.raster.opacity = float(
                np.clip(body.get("opacity", self.raster.opacity), 0.25, 1.0))
            # Compare against the rasterizer's LIVE theme, not saved config —
            # after previewing theme B, reverting to saved theme A must
            # still re-apply A (cfg was never written during preview).
            theme = str(body.get("theme", self.raster.theme_name))
            if isinstance(body.get("palette"), dict):
                # Refresh THEMES["custom"] even while another theme is
                # active — pre-edits land when Custom is later selected.
                set_custom_palette(body["palette"])
            if theme != self.raster.theme_name or theme == "custom":
                # "custom" always re-applies: the palette may have changed
                # under the same theme name.
                self.raster.set_theme(theme)
            self.trail_engine.match_body = bool(body.get("match_trails", True))
        except Exception as e:
            log.warning("body preview failed: %s", e)

    def _on_body_commit(self, body: dict):
        """Appearance commit — apply live AND persist atomically."""
        self._on_body_apply(body)
        self.cfg.set("creature.size",
                     round(float(self.sim.body.size_target), 3))
        self.cfg.set("creature.match_trails",
                     bool(self.trail_engine.match_body))
        self.cfg.set("render.theme", str(body.get("theme", "cosmos")))
        if isinstance(body.get("palette"), dict):
            self.cfg.set("render.custom_theme",
                         normalize_hex_palette(body["palette"]))
        self.cfg.set("render.opacity",
                     float(np.clip(body.get("opacity", 0.92), 0.25, 1.0)))
        self.cfg.save()

    def _on_motion_apply(self, mo: dict):
        """Motion-tab live preview — bind knobs to the running sim
        WITHOUT writing config (Apply commits)."""
        try:
            p = self.sim.brain.p
            for k in ("anticipation", "anticipation_time",
                      "follow_through", "elasticity", "recovery_softness"):
                if k in mo:
                    setattr(p, k, float(mo[k]))
            if "style" in mo:
                p.motion_style = str(mo["style"])
            if isinstance(mo.get("per_maneuver"), dict):
                p.motion_per_maneuver = dict(mo["per_maneuver"])
        except Exception as e:
            log.warning("motion preview failed: %s", e)

    def _on_motion_commit(self, mo: dict):
        """Motion commit — apply live AND persist to config."""
        for k in ("anticipation", "anticipation_time", "follow_through",
                  "elasticity", "recovery_softness", "style"):
            if k in mo:
                self.cfg.set(f"motion.{k}", mo[k])
        if isinstance(mo.get("per_maneuver"), dict):
            self.cfg.data["motion"]["per_maneuver"] = dict(mo["per_maneuver"])
        p_new = self._build_params()
        self.sim.p = self.sim.brain.p = p_new
        self.cfg.save()

    def _on_clear_trails(self):
        if self.trail_engine:
            self.trail_engine.clear()
        if self.trail_overlay:
            self.trail_overlay.set_visible(False)

    # ------------------------------------------------------------ loop
    def run(self):
        self.running = True
        log.info("Zwoop running")
        last = time.perf_counter()
        try:
            while self.running:
                if not pump_messages():
                    break
                now = time.perf_counter()
                dt_frame = min(now - last, 0.25)
                last = now

                if self.studio and self.studio.is_open:
                    self.studio.pump(now)
                    # V1.4: while the Studio window is open it is our own
                    # window — exclude it from spatial observation so the
                    # creature doesn't flee its own editor.
                    if self.spatial is not None and \
                            self.studio.win is not None:
                        try:
                            hwnd = int(self.studio.win.winfo_id())
                        except Exception:
                            hwnd = 0
                        if hwnd and hwnd != self._studio_hwnd:
                            self._studio_hwnd = hwnd
                            self.spatial.set_own_windows(
                                self.overlay.hwnd,
                                self.trail_overlay.hwnd, hwnd)
                elif self._studio_hwnd is not None and \
                        self.spatial is not None:
                    self._studio_hwnd = None
                    self.spatial.set_own_windows(
                        self.overlay.hwnd, self.trail_overlay.hwnd)

                # Monitor topology hotplug / resolution change check
                if now >= self._monitor_next:
                    self._monitor_next = now + 1.5
                    sig = tuple((r.left, r.top, r.right, r.bottom) for r in enum_monitors())
                    if sig != self._monitor_sig:
                        log.info("display layout changed -> rebuilding region")
                        self._monitor_sig = sig
                        self._build_region()
                        self.sim.region = self.region
                        self.sim.brain.region = self.region
                        self.sim.brain.waypoint = None
                        if self.spatial is not None:
                            self.spatial.set_monitor_rects(self.region.rects)
                        if self.trail_engine:
                            self.trail_engine.notify_discontinuity()

                if self.paused or self.hidden or self.awareness.poll(now):
                    self._sleep_step(now)
                    continue
                elif not self.overlay.visible:
                    self.overlay.set_visible(True)
                    if self.trail_engine:
                        self.trail_engine.notify_discontinuity()

                # ---- perception + fixed-step simulation ---------------
                self.frame_prof.frame_begin(now)
                t_sim = time.perf_counter()
                self.sim.feed_cursor(cursor_pos())
                self.sim.set_user_idle(idle_seconds())
                # V1.4: click edges route through the sim — only a click
                # inside the tactile contact radius is a poke; ambient
                # desktop clicks are the user's own work, not a jab.
                self.sim.feed_click(left_button_down())

                # V1.3: cadence-gated desktop observation -> spatial model
                if self.spatial is not None:
                    snap_sp = self.spatial.poll(now)
                    if snap_sp is not None:
                        self.sim.spatial.update(snap_sp)

                self._acc += dt_frame
                n_steps = 0
                while self._acc >= self._sim_h and n_steps < 30:
                    self._prev_snap = self.sim.snapshot()
                    self.sim.step(self._sim_h)
                    self._acc -= self._sim_h
                    n_steps += 1
                self.frame_prof.record_subsystem(
                    "sim", (time.perf_counter() - t_sim) * 1000.0)
                if self._acc > self._sim_h * 30:
                    # long stall: drop backlog (counted as catch-up loss)
                    self.frame_prof.record_catchup(int(self._acc / self._sim_h))
                    self._acc = 0.0
                    if self.trail_engine:
                        self.trail_engine.notify_discontinuity()

                # ---- render trails + creature ------------------------
                # Render pose = lerp(prev_step, cur_step, acc/h) — reads one
                # sim-step in the past but eliminates 8ms positional
                # quantization at render rates below the sim rate.
                snap = self.sim.snapshot()
                if self._interpolate and self._prev_snap is not None:
                    a = float(np.clip(self._acc / self._sim_h, 0.0, 1.0))
                    if 0.0 < a < 1.0:
                        snap = dict(snap)
                        prev = self._prev_snap
                        for k in ("pos", "vel", "center", "radius"):
                            snap[k] = prev[k] + (snap[k] - prev[k]) * a
                t_tr = time.perf_counter()
                self._step_and_render_trails(dt_frame, snap)
                self.frame_prof.record_subsystem(
                    "trail", (time.perf_counter() - t_tr) * 1000.0)

                # Resize BEFORE composing the frame so a bucket transition
                # never produces a clipped frame.
                self._maybe_resize_viewport()
                frame = self.overlay.frame
                if frame is None:
                    # DIB lost (failed resize/GDI) — skip this frame rather
                    # than crash the loop; the resize path retries.
                    self._tick_bench()
                    if not wait_or_messages(4):
                        break
                    continue
                w = self.overlay.size
                cx, cy = snap["center"]
                origin = (cx - w / 2, cy - w / 2)
                try:
                    t_r = time.perf_counter()
                    self.raster.render(frame, snap, origin,
                                       dt=dt_frame, debug=self.debug)
                    self.frame_prof.record_subsystem(
                        "raster", (time.perf_counter() - t_r) * 1000.0)
                    t_p = time.perf_counter()
                    self.overlay.present(cx, cy)
                    self.frame_prof.record_subsystem(
                        "present", (time.perf_counter() - t_p) * 1000.0)
                    # Only a frame that actually reached the screen counts
                    # toward the presentation rate — a render exception
                    # must not fake a present into the real-FPS window.
                    self.frame_prof.presented(time.perf_counter())
                except Exception:
                    log.error("render failed:\n%s", traceback.format_exc())
                    time.sleep(0.1)

                # Keep the overlays at the head of the topmost band:
                # WS_EX_TOPMOST places a window in the band, but every
                # other topmost window (newly opened "always on top"
                # apps, flyouts) stacks above us until we re-assert.
                if now >= self._topmost_next:
                    self._topmost_next = now + 0.35
                    self._assert_topmost()

                self._tick_bench()

                # ---- pacing ------------------------------------------
                # Close the frame: busy = work measured since frame_begin.
                spent = time.perf_counter() - now
                budget = 1.0 / self._fps_target
                self.frame_prof.frame_end(time.perf_counter(), budget)
                wait_ms = max(1, int((budget - spent) * 1000))
                if not wait_or_messages(wait_ms):
                    break
        finally:
            self.shutdown()

    def _assert_topmost(self):
        """Hoist the overlays to the top of the topmost z-order band.

        SetWindowPos(HWND_TOPMOST) on an already-topmost window raises it
        above all *other* topmost windows — a cheap no-op when we're
        already on top. The trail slots directly beneath the creature so
        both stay above everything else in the band."""
        ow = self.overlay
        if not (ow and ow.hwnd and ow.visible):
            return
        user32.SetWindowPos(ow.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        tw = self.trail_overlay
        if tw and tw.hwnd and tw.visible:
            user32.SetWindowPos(tw.hwnd, ow.hwnd, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def _step_and_render_trails(self, dt_frame: float, snap: dict):
        if not self.trail_engine or not self.trail_overlay:
            return
        if not self.trail_engine.enabled:
            if self.trail_overlay.visible:
                self.trail_overlay.set_visible(False)
            return

        try:
            self.trail_engine.step(
                dt_frame, snap, region=self.region, target_fps=self._fps_target
            )
            eff_tier = self.trail_engine.profiler.effective_tier
            q_bud = QUALITY_BUDGETS.get(eff_tier, QUALITY_BUDGETS["balanced"])
            max_w = min(self.trail_overlay.max_w, int(q_bud["max_surface_w"]))
            max_h = min(self.trail_overlay.max_h, int(q_bud["max_surface_h"]))

            bbox = self.trail_engine.compute_active_bounds(snap, max_w=max_w, max_h=max_h)
            if bbox is None:
                if self.trail_overlay.visible:
                    self.trail_overlay.set_visible(False)
                return

            bx, by, bw, bh = bbox
            sub = self.trail_overlay.subframe(bw, bh)
            theme_name = self.cfg.get("render.theme", "cosmos")
            drew = self.trail_engine.render_into(sub, (bx, by), snap, theme_name=theme_name)
            if drew:
                self.trail_overlay.present_rect(
                    bx, by, bw, bh, behind_hwnd=self.overlay.hwnd
                )
            elif self.trail_overlay.visible:
                self.trail_overlay.set_visible(False)
            self._trail_error_count = 0
        except Exception:
            self._trail_error_count += 1
            log.error("trail subsystem error (#%d):\n%s",
                      self._trail_error_count, traceback.format_exc())
            if self.trail_overlay.visible:
                self.trail_overlay.set_visible(False)
            self.trail_engine.clear()
            if self._trail_error_count >= 5:
                log.warning("disabling trails after repeated errors to protect desktop")
                self.trail_engine.set_enabled(False)

    def _sleep_step(self, now):
        """Paused/hidden/suppressed: clear & hide overlays and keep process cheap."""
        if self.overlay.visible:
            self.overlay.set_visible(False)
        if self.trail_overlay and self.trail_overlay.visible:
            self.trail_overlay.set_visible(False)
        if self.trail_engine and self.trail_engine.has_active_visuals():
            self.trail_engine.clear()
        # keep the cursor tracker warm so resuming doesn't fake a "jerk"
        self.sim.feed_cursor(cursor_pos())
        # Sleep periods are not "slow frames" — drop them from the
        # rate/cadence windows entirely.
        self.frame_prof.reset()
        wait_or_messages(120)

    # ------------------------------------------------------------- tray
    def _build_trails_submenu(self) -> list:
        te = self.trail_engine
        tcfg = te.cfg if te else self.cfg.get("render.trails", {})
        enabled = bool(tcfg.get("enabled", True))
        active_id = tcfg.get("active_preset", "nebula_silk")
        favs = tcfg.get("favorites", [])
        recents = tcfg.get("recent_presets", [])
        cur_qual = tcfg.get("quality", {}).get("preset", "balanced")
        cur_int = float(tcfg.get("global_intensity", 0.85))

        # Presets submenu: Recently used, Favorites, Featured Bundled
        recent_items = []
        for pid in recents[:5]:
            if pid in PRESET_IDS_ORDERED:
                idx = PRESET_IDS_ORDERED.index(pid)
                p = BUNDLED_PRESETS[pid]
                recent_items.append((p["name"], CMD_TRAIL_PRESET + idx, pid == active_id))

        fav_items = []
        for pid in favs[:8]:
            if pid in PRESET_IDS_ORDERED:
                idx = PRESET_IDS_ORDERED.index(pid)
                p = BUNDLED_PRESETS[pid]
                fav_items.append((p["name"], CMD_TRAIL_PRESET + idx, pid == active_id))

        featured_ids = [
            "nebula_silk", "stardust", "event_horizon", "solar_flare",
            "storm_arc", "ghost_veil", "aurora_threads", "plasma_jet",
            "hyperdrive", "pixie_dust", "double_helix", "legacy_zwoop",
        ]
        featured_items = [
            (BUNDLED_PRESETS[pid]["name"],
             CMD_TRAIL_PRESET + PRESET_IDS_ORDERED.index(pid),
             pid == active_id)
            for pid in featured_ids if pid in PRESET_IDS_ORDERED
        ]

        presets_sub = []
        if recent_items:
            presets_sub.append(("Recently Used", recent_items, None))
        if fav_items:
            presets_sub.append(("Favorites", fav_items, None))
        presets_sub.extend(featured_items)

        int_sub = [
            (f"{label} ({val:.2f})", CMD_TRAIL_INT + i, abs(cur_int - val) < 0.08)
            for i, (label, val) in enumerate(INTENSITY_LEVELS)
        ]
        int_sub.append(("Custom (Trail Studio)...", CMD_TRAIL_STUDIO, False))

        qual_sub = [
            (q.capitalize(), CMD_TRAIL_QUAL + i, cur_qual == q)
            for i, q in enumerate(QUALITY_LEVELS)
        ]

        return [
            ("Enable Trails" if not enabled else "Disable Trails",
             CMD_TRAIL_TOGGLE, enabled),
            ("Open Trail Studio...", CMD_TRAIL_STUDIO, False),
            SEP,
            ("Presets", presets_sub, None),
            ("Intensity", int_sub, None),
            ("Quality", qual_sub, None),
            SEP,
            ("Clear current trails", CMD_TRAIL_CLEAR, False),
        ]

    def _build_size_submenu(self) -> list:
        cur = float(self.sim.body.size_target) if self.sim else 1.0
        items = [
            (f"{name} ({int(val * 100)}%)", CMD_SIZE + i,
             abs(cur - val) < 0.03)
            for i, (name, val) in enumerate(SIZE_PRESETS)
        ]
        items.append(SEP)
        items.append((f"Current: {int(round(cur * 100))}%  —  Studio…",
                      CMD_SIZE_SETTINGS, False))
        return items

    def menu_spec(self):
        cfg = self.cfg
        spec = [
            (f"Zwoop — {self.sim.brain.state.name}"
             + (f" ·{self.sim.last_out.maneuver}" if self.sim.last_out and self.sim.last_out.maneuver else "")
             + (" [paused]" if self.paused else ""), None, None),
            SEP,
            ("Open Trail Studio...", CMD_TRAIL_STUDIO,
             bool(self.studio and self.studio.is_open)),
            ("Trails", self._build_trails_submenu(), None),
            SEP,
            ("Hide creature" if not self.hidden else "Show creature",
             CMD_HIDDEN, self.hidden),
            ("Pause" if not self.paused else "Resume", CMD_PAUSE, self.paused),
            SEP,
            ("Senses", [
                ("Adaptive behavior", CMD_ADAPTIVE,
                 bool(cfg.get("behavior.adaptive", True))),
                ("Desktop awareness", CMD_SPATIAL,
                 bool(cfg.get("spatial.enabled", True))),
                ("Avoid windows", CMD_SPATIAL_AVOID,
                 bool(cfg.get("spatial.avoid_windows", True))),
                ("Playful interactions", CMD_INTERACT,
                 bool(cfg.get("interaction.enabled", True))),
                ("Intensity", [
                    (n.capitalize(), CMD_ILEVEL + i,
                     cfg.get("interaction.level", "playful") == n)
                    for i, n in enumerate(ILEVEL_NAMES)], None),
            ], None),
            ("Personality", [
                (n.capitalize(), CMD_PERS + i,
                 cfg.get("personality") == n) for i, n in
                enumerate(PERS_NAMES)], None),
            ("Motion style", [
                (n.capitalize(), CMD_MOTION + i,
                 cfg.get("motion.style") == n) for i, n in
                enumerate(MOTION_NAMES)], None),
            ("Zwoop Size", self._build_size_submenu(), None),
            ("Theme", [(n.capitalize(), CMD_THEME + i,
                        cfg.get("render.theme") == n) for i, n in
                       enumerate(THEME_NAMES)]
                      + [SEP,
                         ("Randomize colors", CMD_THEME_RANDOM, False),
                         ("Customize colors…", CMD_SIZE_SETTINGS, False)],
             None),
            ("Frame rate", [(f"{f} fps", CMD_FPS + i,
                             self._fps_target == f) for i, f in
                            enumerate(FPS_NAMES)], None),
            ("Effects", [(f"Level {i}", CMD_FX + i,
                          self.raster.effects == i) for i in FX_NAMES],
             None),
            ("Monitor", [("Roam all", CMD_MON,
                          cfg.get("platform.monitor") == "auto")] +
                        [(f"Display {i}", CMD_MON + 1 + i,
                          cfg.get("platform.monitor") == i)
                         for i in range(len(self.region.rects))], None),
            SEP,
            ("Debug overlay", CMD_DEBUG, self.debug),
            ("Launch on login", CMD_AUTOSTART, autostart.is_enabled()),
            ("Open config folder", CMD_OPENCFG, False),
            SEP,
            ("Exit Zwoop", CMD_EXIT, False),
        ]
        return spec

    def _on_command(self, cid):
        cfg = self.cfg
        if cid == CMD_EXIT:
            self.running = False
        elif cid == CMD_PAUSE:
            self.paused = not self.paused
            log.info("paused=%s", self.paused)
        elif cid == CMD_HIDDEN:
            self.hidden = not self.hidden
            log.info("hidden=%s", self.hidden)
        elif cid == CMD_DEBUG:
            self.debug = not self.debug
        elif cid == CMD_AUTOSTART:
            autostart.set_enabled(not autostart.is_enabled())
        elif cid == CMD_OPENCFG:
            folder = os.path.dirname(cfg.path)
            os.makedirs(folder, exist_ok=True)
            subprocess.Popen(["explorer", folder])
        elif cid == CMD_TRAIL_STUDIO:
            self.open_trail_studio()
        elif cid == CMD_ADAPTIVE:
            v = not bool(cfg.get("behavior.adaptive", True))
            cfg.set("behavior.adaptive", v)
            cfg.save()
            self.sim.p.adaptive = v
            self.sim.brain.ctx.enabled = v
            log.info("adaptive context %s", v)
        elif cid == CMD_SPATIAL:
            v = not bool(cfg.get("spatial.enabled", True))
            cfg.set("spatial.enabled", v)
            cfg.save()
            if self.spatial is not None:
                self.spatial.enabled = v
            self.sim.spatial.enabled = v
            if not v:
                self.sim.spatial.clear()
            log.info("spatial awareness %s", v)
        elif cid == CMD_SPATIAL_AVOID:
            v = not bool(cfg.get("spatial.avoid_windows", True))
            cfg.set("spatial.avoid_windows", v)
            cfg.save()
            self.sim.p.spatial_avoid = v
            log.info("avoid windows %s", v)
        elif cid == CMD_INTERACT:
            v = not bool(cfg.get("interaction.enabled", True))
            cfg.set("interaction.enabled", v)
            cfg.save()
            self.sim.p.interact = v
            log.info("interaction playground %s", v)
        elif cid == CMD_TRAIL_TOGGLE:
            new_on = not self.trail_engine.enabled
            self.trail_engine.set_enabled(new_on)
            cfg.set("render.trails.enabled", new_on)
            if not new_on and self.trail_overlay:
                self.trail_overlay.set_visible(False)
            if self.studio:
                self.studio.sync_from_app(self.trail_engine.cfg)
            cfg.save()
        elif cid == CMD_TRAIL_CLEAR:
            self._on_clear_trails()
        elif CMD_TRAIL_QUAL <= cid < CMD_TRAIL_QUAL + len(QUALITY_LEVELS):
            q = QUALITY_LEVELS[cid - CMD_TRAIL_QUAL]
            self.trail_engine.cfg["quality"]["preset"] = q
            cfg.set("render.trails.quality.preset", q)
            if self.studio:
                self.studio.sync_from_app(self.trail_engine.cfg)
            cfg.save()
        elif CMD_TRAIL_INT <= cid < CMD_TRAIL_INT + len(INTENSITY_LEVELS):
            _, val = INTENSITY_LEVELS[cid - CMD_TRAIL_INT]
            self.trail_engine.cfg["global_intensity"] = val
            cfg.set("render.trails.global_intensity", val)
            if self.studio:
                self.studio.sync_from_app(self.trail_engine.cfg)
            cfg.save()
        elif CMD_TRAIL_PRESET <= cid < CMD_TRAIL_PRESET + len(PRESET_IDS_ORDERED):
            pid = PRESET_IDS_ORDERED[cid - CMD_TRAIL_PRESET]
            p = self.trail_engine.load_preset(pid, clear_existing=True)
            cfg.set("render.trails.active_preset", pid)
            cfg.set("render.trails.custom_working", None)
            cfg.set("render.trails.recent_presets", self.trail_engine.cfg["recent_presets"])
            self.raster.trail_on = (self.trail_engine.enabled and pid == "legacy_zwoop")
            if self.studio:
                self.studio.sync_from_app(self.trail_engine.cfg, preset=p)
            cfg.save()
        elif CMD_SIZE <= cid < CMD_SIZE + len(SIZE_PRESETS):
            self.set_body_size(SIZE_PRESETS[cid - CMD_SIZE][1])
        elif cid == CMD_SIZE_SETTINGS:
            if self.studio is not None:
                self.studio.open_window("appearance")
        elif CMD_PERS <= cid < CMD_PERS + len(PERS_NAMES):
            name = PERS_NAMES[cid - CMD_PERS]
            cfg.apply_personality(name)
            # sim.p and brain.p must remain the same object — downstream
            # writes (set_size_scale, spatial_avoid, adaptive) go through
            # sim.p; rebinding only brain.p silently orphans them.
            p_new = self._build_params()
            self.sim.p = self.sim.brain.p = p_new
            self.sim.brain.ctx.enabled = p_new.adaptive
            cfg.save()
            log.info("personality=%s", name)
        elif CMD_MOTION <= cid < CMD_MOTION + len(MOTION_NAMES):
            name = MOTION_NAMES[cid - CMD_MOTION]
            cfg.apply_motion_style(name)
            p_new = self._build_params()
            self.sim.p = self.sim.brain.p = p_new
            cfg.save()
            if self.studio:
                self.studio.sync_motion(cfg.data["motion"])
            log.info("motion style=%s", name)
        elif CMD_ILEVEL <= cid < CMD_ILEVEL + len(ILEVEL_NAMES):
            name = ILEVEL_NAMES[cid - CMD_ILEVEL]
            cfg.set("interaction.level", name)
            p_new = self._build_params()
            self.sim.p = self.sim.brain.p = p_new
            cfg.save()
            log.info("interaction level=%s", name)
        elif cid == CMD_THEME_RANDOM:
            pal = random_palette()
            set_custom_palette(pal)
            cfg.set("render.custom_theme", pal)
            cfg.set("render.theme", "custom")
            self.raster.set_theme("custom")
            if self.studio:
                self.studio.theme_name = "custom"
                self.studio.preview_creature.set_theme("custom")
                self.studio.working_body["theme"] = "custom"
                self.studio.committed_body["theme"] = "custom"
                self.studio.working_body["palette"] = dict(pal)
                self.studio.committed_body["palette"] = dict(pal)
            cfg.save()
            log.info("randomized custom palette: %s", pal)
        elif CMD_THEME <= cid < CMD_THEME + len(THEME_NAMES):
            name = THEME_NAMES[cid - CMD_THEME]
            cfg.set("render.theme", name)
            self.raster.set_theme(name)
            if self.studio:
                self.studio.theme_name = name
                self.studio.preview_creature.set_theme(name)
                self.studio.working_body["theme"] = name
                self.studio.committed_body["theme"] = name
            cfg.save()
        elif CMD_FPS <= cid < CMD_FPS + len(FPS_NAMES):
            self._fps_target = FPS_NAMES[cid - CMD_FPS]
            cfg.set("render.fps", self._fps_target)
            cfg.save()
        elif CMD_FX <= cid < CMD_FX + len(FX_NAMES):
            lvl = FX_NAMES[cid - CMD_FX]
            self.raster.effects = lvl
            cfg.set("render.effects_level", lvl)
            cfg.save()
        elif CMD_MON <= cid < CMD_MON + 16:
            sel = "auto" if cid == CMD_MON else cid - CMD_MON - 1
            cfg.set("platform.monitor", sel)
            cfg.save()
            self._build_region()
            self.sim.region = self.region
            self.sim.brain.region = self.region
            self.sim.brain.waypoint = None
            if self.spatial is not None:
                self.spatial.set_monitor_rects(self.region.rects)
            if self.trail_engine:
                self.trail_engine.notify_discontinuity()

    # ------------------------------------------------------------ utils
    def _tick_bench(self):
        if self._bench is None:
            return
        n, t0 = self._bench
        self._bench = (n + 1, t0)
        if n and n % 600 == 0:
            log.info("bench: %d frames in %.1fs (%.1f fps)",
                     n, time.perf_counter() - t0, n / (time.perf_counter() - t0))

    def shutdown(self):
        """Idempotent teardown — safe to call twice (loop finally + signal)."""
        if self._shutdown_done:
            return
        self._shutdown_done = True
        log.info("shutting down")
        try:
            if self.studio and self.studio.is_open:
                self.studio.close_window(interact=False)
        except Exception:
            pass
        try:
            self.cfg.save()
        except Exception:
            pass
        try:
            if self.tray:
                self.tray.destroy()
                self.tray = None
        except Exception as e:
            log.warning("tray cleanup: %s", e)
        try:
            if self.trail_overlay:
                self.trail_overlay.destroy()
        except Exception as e:
            log.warning("trail overlay cleanup: %s", e)
        try:
            if self.overlay:
                self.overlay.destroy()
        except Exception as e:
            log.warning("overlay cleanup: %s", e)
