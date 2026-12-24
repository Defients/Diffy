"""TrailEngine, TrailProfiler, and AutoQuality controller for Diffy Trail Studio."""

from __future__ import annotations

from collections import deque
import copy
import math
import time
from typing import Any

import numpy as np

from .adaptive import AdaptiveTail
from .geometry import LayerRenderer, _box_blur_2d
from .history import TrailHistory
from .particles import ParticleSystem
from .presets import BUNDLED_PRESETS, PresetStore
from .reactive import ReactiveController, ReactiveModulation
from .schema import (
    QUALITY_BUDGETS,
    default_behavior_modifiers,
    default_trails_config,
    validate_preset_dict,
    validate_trails_config,
)


class TrailProfiler:
    """Rolling frame-time and resource profiler with auto-quality hysteresis."""

    _TIERS = ("eco", "balanced", "high", "ultra")

    def __init__(self):
        self.render_ms_window: deque[float] = deque(maxlen=45)
        self.step_ms_window: deque[float] = deque(maxlen=45)
        self.last_render_ms: float = 0.0
        self.last_step_ms: float = 0.0
        self.active_samples: int = 0
        self.active_particles: int = 0
        self.active_bbox: tuple[int, int, int, int] = (0, 0, 0, 0)
        self.effective_tier: str = "balanced"
        self._last_tier_change_t: float = -999.0
        self._high_load_accum: float = 0.0
        self._low_load_accum: float = 0.0

    @property
    def avg_render_ms(self) -> float:
        if not self.render_ms_window:
            return 0.0
        return float(sum(self.render_ms_window) / len(self.render_ms_window))

    @property
    def p95_render_ms(self) -> float:
        if not self.render_ms_window:
            return 0.0
        s = sorted(self.render_ms_window)
        return float(s[min(len(s) - 1, int(len(s) * 0.95))])

    def update_auto_quality(
        self,
        dt: float,
        now_t: float,
        requested_preset: str,
        auto_enabled: bool,
        target_fps: int = 60,
    ) -> dict[str, Any]:
        """Return effective quality budget dict with hysteresis protection."""
        if requested_preset in QUALITY_BUDGETS and not (
            requested_preset == "auto" or auto_enabled
        ):
            self.effective_tier = requested_preset
            return copy.deepcopy(QUALITY_BUDGETS[self.effective_tier])

        if requested_preset in self._TIERS and self.effective_tier not in self._TIERS:
            self.effective_tier = requested_preset

        frame_budget_ms = 1000.0 / max(30, int(target_fps))
        trail_budget_ms = frame_budget_ms * 0.48  # leave >50% of frame for creature + OS
        avg = self.avg_render_ms

        if len(self.render_ms_window) >= 12:
            if avg > trail_budget_ms * 1.15:
                self._high_load_accum += dt
                self._low_load_accum = 0.0
            elif avg < trail_budget_ms * 0.45:
                self._low_load_accum += dt
                self._high_load_accum = 0.0
            else:
                self._high_load_accum = max(0.0, self._high_load_accum - dt * 0.5)
                self._low_load_accum = max(0.0, self._low_load_accum - dt * 0.5)

            idx = self._TIERS.index(self.effective_tier) if self.effective_tier in self._TIERS else 1
            max_idx = (
                self._TIERS.index(requested_preset)
                if requested_preset in self._TIERS
                else 2  # cap auto at 'high' unless 'ultra' explicitly chosen
            )
            # Step down after 1.2s of sustained high load (min 1.5s between changes)
            if (
                self._high_load_accum > 1.2
                and idx > 0
                and (now_t - self._last_tier_change_t) > 1.5
            ):
                self.effective_tier = self._TIERS[idx - 1]
                self._last_tier_change_t = now_t
                self._high_load_accum = 0.0
            # Step up only after 4.0s of sustained low load (strong hysteresis)
            elif (
                self._low_load_accum > 4.0
                and idx < max_idx
                and (now_t - self._last_tier_change_t) > 4.0
            ):
                self.effective_tier = self._TIERS[idx + 1]
                self._last_tier_change_t = now_t
                self._low_load_accum = 0.0
        elif requested_preset in self._TIERS:
            self.effective_tier = requested_preset

        return copy.deepcopy(QUALITY_BUDGETS[self.effective_tier])


class TrailEngine:
    """Platform-agnostic world-space trail simulation and rendering engine."""

    def __init__(
        self,
        trails_cfg: dict[str, Any] | None = None,
        preset_store: PresetStore | None = None,
        seed: int = 42,
    ):
        self.store = preset_store or PresetStore()
        self.seed = int(seed)
        self.cfg = validate_trails_config(trails_cfg or default_trails_config())
        self.history = TrailHistory(
            max_samples=320,
            min_spacing_px=float(self.cfg["quality"].get("sample_spacing_px", 6.0)),
        )
        self.reactive = ReactiveController()
        self.renderer = LayerRenderer()
        self.profiler = TrailProfiler()
        self.particle_systems: dict[str, ParticleSystem] = {}
        self.active_preset: dict[str, Any] = self._resolve_active_preset()
        self.last_modulation: ReactiveModulation = ReactiveModulation()
        # The wardrobe: scores the moment and morphs the worn tail to fit.
        # Only consulted while cfg['adaptive'] is on — off by default.
        self.adaptive = AdaptiveTail()
        self._sync_particle_systems()

        # Creature body scale matching: when on, trail widths/particle
        # sizes track the live body scale from the snapshot each frame.
        self.match_body = True
        self.body_scale = 1.0

        # Persistent render workspaces — grow/shrink capacity in pixels,
        # bounded by the largest active surface ever rendered
        # (<= quality max_surface / res_scale).
        self._ws_cap_px: int = 0
        self._ws: dict[str, np.ndarray] = {}
        self._grid_key: tuple[int, int, int] | None = None
        self._gx0: np.ndarray | None = None             # base grids (no origin)
        self._gy0: np.ndarray | None = None
        self._upbuf = np.zeros(0, dtype=np.uint8)       # flat upsample staging
        self._uppad = np.zeros(0, dtype=np.uint8)       # edge-padded grid
        self._up16 = np.zeros(0, dtype=np.uint16)       # bilinear accum

    # ----------------------------------------------------- internal buffers
    def _workspace(self, ih: int, iw: int) -> dict[str, np.ndarray]:
        """Return reused (ih, iw)-shaped shading buffers, growing as needed.

        Capacity lives in flat 1D arrays; the used prefix is reshaped into
        (ih, iw) views which are always C-contiguous regardless of capacity —
        strided slices would slow every downstream kernel substantially.
        Shrinks when utilization drops below 25% to bound memory."""
        need = ih * iw
        if need > self._ws_cap_px or not self._ws:
            cap = max(need, int(self._ws_cap_px * 1.25)) if self._ws else need
            self._ws_cap_px = cap
            self._ws = {
                "rgb": np.zeros(cap * 3, dtype=np.float32),
                "a": np.zeros(cap, dtype=np.float32),
                "obuf": np.zeros(cap * 4, dtype=np.uint8),
                "gx": np.empty(cap, dtype=np.float32),
                "gy": np.empty(cap, dtype=np.float32),
            }
            self._grid_key = None
        elif need * 4 < self._ws_cap_px:
            # sustained smaller surfaces — release the oversized capacity
            self._ws_cap_px = need
            self._ws = {
                "rgb": np.zeros(need * 3, dtype=np.float32),
                "a": np.zeros(need, dtype=np.float32),
                "obuf": np.zeros(need * 4, dtype=np.uint8),
                "gx": np.empty(need, dtype=np.float32),
                "gy": np.empty(need, dtype=np.float32),
            }
            self._grid_key = None
        ws = self._ws
        return {
            "rgb": ws["rgb"][: need * 3].reshape(ih, iw, 3),
            "a": ws["a"][:need].reshape(ih, iw),
            "obuf": ws["obuf"][: need * 4].reshape(ih, iw, 4),
            "gx": ws["gx"][:need].reshape(ih, iw),
            "gy": ws["gy"][:need].reshape(ih, iw),
        }

    def _grids(self, ih: int, iw: int, rs: int, ox: float, oy: float):
        """World-coordinate sample grids, reused between frames."""
        ws = self._workspace(ih, iw)
        key = (ih, iw, rs)
        if self._grid_key != key:
            gx_1d = np.arange(iw, dtype=np.float32) * rs + rs * 0.5
            gy_1d = np.arange(ih, dtype=np.float32) * rs + rs * 0.5
            self._gy0, self._gx0 = np.meshgrid(gy_1d, gx_1d, indexing="ij")
            self._grid_key = key
        np.add(self._gx0, np.float32(ox), out=ws["gx"])
        np.add(self._gy0, np.float32(oy), out=ws["gy"])
        return ws["gx"], ws["gy"]

    def _upsample_buffer(self, ih: int, iw: int, rs: int) -> np.ndarray:
        """Persistent (ih, iw*rs, 4) staging row-buffer for strided targets."""
        need = ih * iw * rs * 4
        if self._upbuf.size < need:
            self._upbuf = np.empty(need, dtype=np.uint8)
        return self._upbuf[:ih * iw * rs * 4].reshape(ih, iw * rs, 4)

    def _bilinear_ws(self, ih: int, iw: int, rs: int):
        """Persistent bilinear workspaces: an (ih+1, iw+1, 4) edge-padded
        uint8 grid, an (ih+1, iw*rs, 4) horizontal-pass buffer, and two
        scratch slabs — zero per-frame allocation. Weights are (rs-k)/rs,
        so products stay exact in u16 while rs <= 16 and the convex
        combination preserves the premultiplied B,G,R <= A invariant."""
        pad_need = (ih + 1) * (iw + 1) * 4
        if self._uppad.size < pad_need:
            self._uppad = np.empty(pad_need, dtype=np.uint8)
        fw = iw * rs
        ht_need = (ih + 1) * fw * 4
        v_need = ih * fw * 4
        h_need = (ih + 1) * iw * 4
        u16_need = ht_need + 2 * max(v_need, h_need)
        if self._up16.size < u16_need:
            self._up16 = np.empty(u16_need, dtype=np.uint16)
        pad = self._uppad[:pad_need].reshape(ih + 1, iw + 1, 4)
        ht = self._up16[:ht_need].reshape(ih + 1, fw, 4)
        va = self._up16[ht_need:ht_need + v_need].reshape(ih, fw, 4)
        vb = self._up16[ht_need + v_need:u16_need].reshape(ih, fw, 4)
        return pad, ht, va, vb

    def _bilinear_frame(self, obuf: np.ndarray, frame: np.ndarray,
                        ih: int, iw: int, rs: int) -> None:
        """Separable integer bilinear, H-first: horizontal blending runs
        on only ih+1 rows into `ht`, then the vertical pass writes whole
        contiguous rows into `frame[r::rs]` — fast on both contiguous
        and strided DIB destinations. Phase-0 taps are unblended copies,
        saving four whole-grid ops per frame."""
        pad, ht, va, vb = self._bilinear_ws(ih, iw, rs)
        pad[:ih, :iw] = obuf
        pad[ih, :iw] = obuf[ih - 1]              # replicate last row
        pad[:ih + 1, iw] = pad[:ih + 1, iw - 1]  # last col + corner
        u16 = np.uint16
        # H-pass on ih+1 rows (borrow va/vb prefixes as (ih+1, iw) scratch)
        h_n = (ih + 1) * iw * 4
        ha = self._up16[ht.size:ht.size + h_n].reshape(ih + 1, iw, 4)
        hb = self._up16[ht.size + h_n:
                        ht.size + 2 * h_n].reshape(ih + 1, iw, 4)
        np.multiply(pad[:, :iw], u16(rs), out=ht[:, 0::rs])
        for c in range(1, rs):
            np.multiply(pad[:, :iw], u16(rs - c), out=ha)
            np.multiply(pad[:, 1:iw + 1], u16(c), out=hb)
            np.add(ha, hb, out=ht[:, c::rs])
        # V-pass: contiguous destination rows frame[r::rs]
        inv = rs * rs
        half = u16(inv // 2)
        np.add(ht[:ih], u16(rs // 2), out=va)
        np.floor_divide(va, rs, out=va)
        np.copyto(frame[0::rs], va, casting="unsafe")
        for r in range(1, rs):
            np.multiply(ht[:ih], u16(rs - r), out=va)
            np.multiply(ht[1:ih + 1], u16(r), out=vb)
            np.add(va, vb, out=va)
            np.add(va, half, out=va)
            np.floor_divide(va, inv, out=va)
            np.copyto(frame[r::rs], va, casting="unsafe")

    def _resolve_active_preset(self) -> dict[str, Any]:
        cw = self.cfg.get("custom_working")
        if isinstance(cw, dict):
            try:
                return validate_preset_dict(cw, strict=False)
            except Exception:
                pass
        pid = self.cfg.get("active_preset", "nebula_silk")
        p = self.store.get(pid)
        if p is None:
            p = copy.deepcopy(BUNDLED_PRESETS["nebula_silk"])
        return p

    def _sync_particle_systems(self) -> None:
        layers = self.active_preset.get("layers", [])
        valid_ids = set()
        for i, lyr in enumerate(layers):
            lid = lyr["id"]
            valid_ids.add(lid)
            if lid not in self.particle_systems:
                self.particle_systems[lid] = ParticleSystem(seed=self.seed + (i + 1) * 97)
        for lid in list(self.particle_systems):
            if lid not in valid_ids:
                del self.particle_systems[lid]

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("enabled", True))

    def set_enabled(self, on: bool) -> None:
        self.cfg["enabled"] = bool(on)
        if not on:
            self.clear()

    def load_preset(self, preset_id_or_dict: str | dict[str, Any], clear_existing: bool = False) -> dict[str, Any]:
        """Switch active preset by ID or validated preset dict."""
        if isinstance(preset_id_or_dict, str):
            p = self.store.get(preset_id_or_dict)
            if p is None:
                p = copy.deepcopy(BUNDLED_PRESETS["nebula_silk"])
            self.cfg["active_preset"] = p["id"]
            self.cfg["custom_working"] = None
            rec = [x for x in self.cfg.get("recent_presets", []) if x != p["id"]]
            rec.insert(0, p["id"])
            self.cfg["recent_presets"] = rec[:10]
        else:
            p = validate_preset_dict(preset_id_or_dict, strict=False)
            self.cfg["active_preset"] = p["id"]
            self.cfg["custom_working"] = copy.deepcopy(p)

        self.active_preset = p
        self._sync_particle_systems()
        self.adaptive.note_user_pick(self)
        if clear_existing:
            self.clear()
        return copy.deepcopy(self.active_preset)

    def clear(self) -> None:
        """Clear all trail history and active particles immediately."""
        self.history.clear()
        for ps in self.particle_systems.values():
            ps.clear()
        self.profiler.active_samples = 0
        self.profiler.active_particles = 0
        self.profiler.active_bbox = (0, 0, 0, 0)

    def notify_discontinuity(self) -> None:
        """Break the current stroke (e.g. teleport, monitor change, unpause)."""
        self.history.notify_break()
        for ps in self.particle_systems.values():
            ps.notify_break()

    def has_active_visuals(self) -> bool:
        if not self.enabled:
            return False
        if len(self.history.samples) >= 2:
            return True
        return any(ps.count > 0 for ps in self.particle_systems.values())

    def max_configured_lifetime(self) -> float:
        q_max = float(self.cfg["quality"].get("max_lifetime_s", 4.5))
        layers = self.active_preset.get("layers", [])
        if not layers:
            return 1.5
        l_max = max(float(lyr.get("lifetime_s", 1.8)) for lyr in layers if lyr.get("enabled", True)) if any(lyr.get("enabled", True) for lyr in layers) else 1.0
        # 1.9 covers the maximum reactive length_mult (1.85) with headroom.
        return min(q_max * 1.4, l_max * 1.9)

    _PATH_MARGIN_FAMS = ("ribbon", "beam", "segmented", "spiral",
                       "branching", "legacy")
    _PART_MARGIN_FAMS = ("particles", "smoke", "sparks")

    def _effect_margin(self) -> tuple[float, float]:
        """Per-axis pad (px) derived from the active preset's spatial extents.

        Replaces the old fixed 96px margin which clipped extreme combos
        (drift 120px/s * 8s lifetime = 960px displacement). Terms are
        family-aware: drift displaces path-family history at render time
        (particles are already tracked live in ps.pos), strand spread only
        exists for spiral / multi-strand layers, and width radii include the
        curvature/width-noise boosts. Reactive multipliers are taken at their
        caps (width 1.45, spiral 2.0)."""
        max_life = self.max_configured_lifetime()
        bs = float(self.body_scale) if self.match_body else 1.0
        pad_x = pad_y = 24.0  # anti-alias / splat kernel floor
        for lyr in self.active_preset.get("layers", []):
            if not lyr.get("enabled", True):
                continue
            fam = lyr.get("family", "ribbon")
            scale = float(lyr.get("size_scale", 1.0)) * 1.45 * bs
            m = lyr.get("motion", {})
            g = lyr.get("glow", {})
            pc = lyr.get("particles", {})

            ext = 0.0
            drift_px = 0.0
            if fam in self._PATH_MARGIN_FAMS:
                curv = float(m.get("curvature_response", 0.4))
                wnoise = float(lyr.get("width_noise", 0.08))
                half_w = max(
                    float(lyr.get("width_px", 18.0)),
                    float(lyr.get("head_width_px", 0.0)),
                    float(lyr.get("tail_width_px", 0.0)),
                ) * scale * (1.0 + 0.6 * curv) * (1.0 + 0.35 * wnoise)
                ext += half_w
                ext += abs(float(lyr.get("offset_px", 0.0))) * bs
                if fam == "spiral" or int(lyr.get("strand_count", 1)) > 1:
                    ext += float(m.get("spiral_radius", 0.0)) * 2.7
                ext += float(m.get("wave_amplitude", 0.0)) * 2.0
                ext += float(m.get("position_jitter", 0.0))
                if fam == "branching":
                    ext += 48.0  # procedural side-branch reach + jitter floor
                ext += float(m.get("curl_noise", 0.0))
                drift_px = max_life
            elif fam in self._PART_MARGIN_FAMS:
                # Live particle positions are already inside xs/ys; the pad
                # only needs each particle's rendered radius (with growth).
                ext += (float(pc.get("size_px", 9.0))
                        * (1.0 + float(pc.get("size_variation", 0.35)))
                        * scale * 3.0)
            elif fam == "echo":
                # afterimage silhouette — bound scales with the stored body
                ext += 60.0 * scale * bs

            if g.get("enabled", True):
                ext += float(g.get("radius_px", 16.0)) * 1.5

            pad_x = max(pad_x, ext + abs(float(m.get("drift_x", 0.0))) * drift_px)
            pad_y = max(pad_y, ext + abs(float(m.get("drift_y", 0.0))) * drift_px)
        return pad_x, pad_y

    def step(
        self,
        dt: float,
        snap: dict[str, Any],
        region: Any = None,
        target_fps: int = 60,
    ) -> None:
        """Advance trail history, reactivity, and particle physics by `dt`."""
        if not self.enabled:
            if self.history.samples or any(ps.count > 0 for ps in self.particle_systems.values()):
                self.clear()
            return

        t0 = time.perf_counter()
        now_t = float(snap.get("t", 0.0))
        q_cfg = self.cfg["quality"]
        q_budget = self.profiler.update_auto_quality(
            dt,
            now_t,
            q_cfg.get("preset", "balanced"),
            bool(q_cfg.get("auto_quality", True)),
            target_fps=target_fps,
        )

        self.history.min_spacing_px = float(q_budget.get("sample_spacing_px", 6.0))
        reduced_motion = bool(q_cfg.get("reduced_motion", False))
        disable_bursts = bool(q_cfg.get("disable_bursts", False))

        # Merge preset behavior rules with user behavior overrides:
        # `behavior_modifiers` (the global, preset-independent block) wins
        # over the active preset's own values. Keys still equal to the
        # shipped default are treated as "not overridden" — the defaults
        # block is materialized into every loaded config, so comparing
        # against it is what makes an unset value distinguishable.
        beh_cfg = copy.deepcopy(self.active_preset.get("behavior", {}))
        _beh_defaults = default_behavior_modifiers()
        for bk, bv in (self.cfg.get("behavior_modifiers") or {}).items():
            if bk == "enabled" or _beh_defaults.get(bk) != bv:
                beh_cfg[bk] = bv
        mod = self.reactive.update(
            dt,
            snap,
            beh_cfg,
            speed_reactivity=float(self.cfg.get("speed_reactivity", 0.8)),
            reduced_motion=reduced_motion,
            disable_bursts=disable_bursts,
        )
        if self.cfg.get("adaptive", False):
            mod.adaptive_wave_hz = self.adaptive.update(dt, snap, mod, self)
        elif self.adaptive.mood != "home" or self.adaptive.worn_id is not None:
            # Adaptive switched off while a mood tail was worn — put the
            # configured preset back on exactly once.
            self.adaptive.release(self)
        self.last_modulation = mod

        max_life = min(float(q_budget["max_lifetime_s"]), self.max_configured_lifetime())
        self.history.record(snap, now_t=now_t, max_lifetime_s=max_life)

        # Step particle systems with shared global particle budget
        layers = self.active_preset.get("layers", [])
        any_solo = any(lyr.get("solo", False) and lyr.get("enabled", True) for lyr in layers)
        active_p_layers = [
            lyr for lyr in layers
            if lyr.get("enabled", True)
            and (not any_solo or lyr.get("solo", False))
            and lyr.get("family") in ("particles", "smoke", "sparks")
        ]
        global_p_cap = int(q_budget.get("particle_cap", 150))
        per_layer_cap = max(15, global_p_cap // max(1, len(active_p_layers)))

        c = snap.get("center")
        vel = snap.get("vel")
        ev = vel[0] if (vel is not None and len(vel) > 0) else (0.0, 0.0)
        idle_em = float(beh_cfg.get("idle_emission", 0.35))

        total_p = 0
        for lyr in layers:
            lid = lyr["id"]
            ps = self.particle_systems.get(lid)
            if ps is None:
                continue
            if lyr.get("family") not in ("particles", "smoke", "sparks") or not lyr.get("enabled", True) or (any_solo and not lyr.get("solo", False)):
                if ps.count > 0:
                    ps.clear()
                continue
            lyr["_idle_emission"] = idle_em
            burst_n = 0
            if mod.burst_factor > 0.05:
                burst_n = int(round(float(lyr.get("particles", {}).get("spawn_burst_size", 12)) * mod.burst_factor))
            ps.step(
                dt,
                lyr,
                emit_pos=c,
                emit_vel=ev,
                rate_mult=mod.particle_rate_mult,
                burst_count=burst_n,
                cap_override=per_layer_cap,
                region=region,
                reduced_motion=reduced_motion,
            )
            total_p += ps.count

        self.profiler.active_samples = len(self.history.samples)
        self.profiler.active_particles = total_p
        step_ms = (time.perf_counter() - t0) * 1000.0
        self.profiler.last_step_ms = step_ms
        self.profiler.step_ms_window.append(step_ms)

    def compute_active_bounds(
        self,
        snap: dict[str, Any],
        max_w: int = 1280,
        max_h: int = 960,
        quantize: int = 16,
    ) -> tuple[int, int, int, int] | None:
        """Compute quantized world-space bounding box (x0, y0, w, h) for active trail."""
        if not self.enabled:
            return None

        xs: list[float] = []
        ys: list[float] = []
        c = snap.get("center")
        if c is not None and math.isfinite(c[0]) and math.isfinite(c[1]):
            xs.append(float(c[0]))
            ys.append(float(c[1]))

        now_t = float(snap.get("t", 0.0))
        max_life = self.max_configured_lifetime()

        # Include live history points (plus drift allowance)
        for s in self.history.samples:
            age = max(0.0, now_t - s.t)
            if age <= max_life:
                xs.append(s.x)
                ys.append(s.y)

        # Include live particles
        for ps in self.particle_systems.values():
            if ps.count > 0:
                xs.append(float(ps.pos[:, 0].min()))
                xs.append(float(ps.pos[:, 0].max()))
                ys.append(float(ps.pos[:, 1].min()))
                ys.append(float(ps.pos[:, 1].max()))

        if len(xs) < 2 and all(ps.count == 0 for ps in self.particle_systems.values()):
            return None

        # Geometry-derived margin (width, offset, spiral, wave, jitter, curl,
        # glow radius, particle size, echo silhouette, and drift displacement).
        pad_x, pad_y = self._effect_margin()
        x_min = min(xs) - pad_x
        x_max = max(xs) + pad_x
        y_min = min(ys) - pad_y
        y_max = max(ys) + pad_y

        # Quantize outward to `quantize` pixel boundaries to avoid sub-frame jitter
        q = max(4, int(quantize))
        qx0 = int(math.floor(x_min / q) * q)
        qy0 = int(math.floor(y_min / q) * q)
        qx1 = int(math.ceil(x_max / q) * q)
        qy1 = int(math.ceil(y_max / q) * q)

        w = max(q * 4, qx1 - qx0)
        h = max(q * 4, qy1 - qy0)

        # If bbox exceeds max surface size, anchor box around creature's head
        if w > max_w:
            cx = int(c[0]) if c is not None else (qx0 + qx1) // 2
            qx0 = int(math.floor((cx - max_w * 0.5) / q) * q)
            w = max_w
        if h > max_h:
            cy = int(c[1]) if c is not None else (qy0 + qy1) // 2
            qy0 = int(math.floor((cy - max_h * 0.5) / q) * q)
            h = max_h

        self.profiler.active_bbox = (qx0, qy0, w, h)
        return (qx0, qy0, w, h)

    def render_into(
        self,
        frame: np.ndarray,
        window_origin: tuple[float, float],
        snap: dict[str, Any],
        theme_name: str = "cosmos",
        res_scale_override: int | None = None,
    ) -> bool:
        """Render all active layers into `frame` (H, W, 4 uint8 premultiplied BGRA).

        Returns True if any non-zero trail pixels were written.
        """
        if not self.enabled:
            frame.fill(0)
            return False

        t0 = time.perf_counter()
        fh, fw = frame.shape[:2]
        q_cfg = copy.deepcopy(self.cfg["quality"])
        eff_budget = QUALITY_BUDGETS.get(self.profiler.effective_tier, QUALITY_BUDGETS["balanced"])
        q_cfg["segment_cap"] = min(int(q_cfg.get("segment_cap", 120)), int(eff_budget["segment_cap"]))
        q_cfg["max_lifetime_s"] = min(float(q_cfg.get("max_lifetime_s", 4.5)), float(eff_budget["max_lifetime_s"]))

        rs = int(res_scale_override or eff_budget.get("res_scale", q_cfg.get("res_scale", 3)))
        rs = max(1, min(4, rs))
        # Ensure clean integer tiling
        while rs > 1 and (fh % rs != 0 or fw % rs != 0):
            rs -= 1

        ih = max(1, fh // rs)
        iw = max(1, fw // rs)
        ox, oy = float(window_origin[0]), float(window_origin[1])

        gx, gy = self._grids(ih, iw, rs, ox, oy)
        ws = self._workspace(ih, iw)
        dst_rgb_pre = ws["rgb"]
        dst_a = ws["a"]
        dst_rgb_pre.fill(0.0)
        dst_a.fill(0.0)

        layers = self.active_preset.get("layers", [])
        any_solo = any(lyr.get("solo", False) and lyr.get("enabled", True) for lyr in layers)
        # Sort by priority while preserving relative order
        ordered_layers = sorted(
            enumerate(layers),
            key=lambda iv: (int(iv[1].get("priority", 0)), iv[0]),
        )

        now_t = float(snap.get("t", 0.0))
        if self.match_body:
            s = snap.get("size_scale")
            self.body_scale = float(np.clip(s, 0.25, 3.5)) \
                if s is not None else float(self.body_scale)
        self.renderer.body_scale = self.body_scale if self.match_body else 1.0
        g_int = float(self.cfg.get("global_intensity", 0.85)) * float(
            self.active_preset.get("default_intensity", 0.85)
        )
        g_op = float(self.cfg.get("global_opacity", 0.90))

        for _, lyr in ordered_layers:
            if not lyr.get("enabled", True):
                continue
            if any_solo and not lyr.get("solo", False):
                continue
            ps = self.particle_systems.get(lyr["id"])
            self.renderer.render_layer(
                gx,
                gy,
                dst_rgb_pre,
                dst_a,
                lyr,
                self.history,
                ps,
                self.last_modulation,
                snap,
                now_t,
                q_cfg,
                global_intensity=g_int,
                global_opacity=g_op,
                theme_name=theme_name,
            )

        if not np.any(dst_a > 1e-3):
            frame.fill(0)
            render_ms = (time.perf_counter() - t0) * 1000.0
            self.profiler.last_render_ms = render_ms
            self.profiler.render_ms_window.append(render_ms)
            return False

        # Light tent filter to smooth low-res grid edges before upsampling
        if rs >= 2:
            _box_blur_2d(dst_rgb_pre, passes=1)
            _box_blur_2d(dst_a, passes=1)
            max_c = np.max(dst_rgb_pre, axis=-1)
            dst_a = np.clip(np.maximum(dst_a, max_c), 0.0, 1.0)
            np.minimum(dst_rgb_pre, dst_a[..., None], out=dst_rgb_pre)

        obuf = ws["obuf"]
        obuf[..., 0] = (dst_rgb_pre[..., 2] * 255.0).astype(np.uint8)  # B
        obuf[..., 1] = (dst_rgb_pre[..., 1] * 255.0).astype(np.uint8)  # G
        obuf[..., 2] = (dst_rgb_pre[..., 0] * 255.0).astype(np.uint8)  # R
        obuf[..., 3] = (dst_a * 255.0).astype(np.uint8)                # A

        if rs == 1:
            frame[:] = obuf
        else:
            # Integer bilinear into a per-phase row buffer, then one
            # contiguous copy per row-phase — the same phase-form the
            # creature rasterizer uses, so glow edges no longer carry the
            # 4x4 block signature. Each destination row is contiguous, so
            # the writes stay wide whether the frame is contiguous or a
            # strided DIB sub-slice.
            self._bilinear_frame(obuf, frame, ih, iw, rs)

        render_ms = (time.perf_counter() - t0) * 1000.0
        self.profiler.last_render_ms = render_ms
        self.profiler.render_ms_window.append(render_ms)
        return True
