"""Numpy metaball rasterizer -> premultiplied BGRA frame.

Field:  F(p) = sum_i  R_i^2 / (|p - p_i|^2 + eps)
Silhouette from a smooth threshold; layered gradients for depth;
velocity/deformation tint; optional fading trail of past centers.

Performance: the entire shading pipeline runs on a quarter-resolution
grid (the metaball kernel's long tail makes bounding boxes useless, and
every feature of the visual — field, glow, plasma — is far smoother
than the 4px sampling).  Only the final premultiplied BGRA conversion
happens at output resolution, where a separable bilinear upsample of the
premultiplied buffer keeps the silhouette edge smooth at 1px grain.
~10x faster than full-resolution evaluation.

All writes go straight into the overlay's DIB-backed numpy buffer —
zero-copy presentation.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from .theme import THEMES, THEME_KEYS


def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _tent(f):
    """One 3x3 tent-filter pass, in place (interior only)."""
    f[1:-1, 1:-1] = (f[1:-1, 1:-1] * 4 +
                     f[:-2, 1:-1] + f[2:, 1:-1] +
                     f[1:-1, :-2] + f[1:-1, 2:]) * 0.125
    return f


class Rasterizer:
    def __init__(self, size: int, theme="cosmos", effects=2, opacity=0.92,
                 trail=True, res_scale=4):
        self.size = size
        self.effects = effects
        self.opacity = opacity
        self.trail_on = trail
        self._res_scale = res_scale

        # internal : output resolution ratio
        self.rs = res_scale if size % res_scale == 0 else 1
        self.isize = size // self.rs

        self._theme_cols = {}
        self._pal_override = None
        # Color lock (render.lock_colors): the configured theme/custom
        # palette always wins — palette overrides and per-frame recolors
        # (glass stain, gold glints) are ignored while on.
        self.color_lock = False
        self.set_theme(theme)

        # internal-res pixel grid (window coords, pixel centers)
        g = np.arange(self.isize, dtype=np.float32) * self.rs + self.rs * 0.5
        self.gy, self.gx = np.meshgrid(g, g, indexing="ij")

        self.field = np.zeros((self.isize, self.isize), np.float32)
        # outer-ring-only field — the membrane's cellular shimmer. Same
        # metaballs as the silhouette, accumulated separately so the
        # interior can show the spring ring flexing under the skin.
        self.ring_field = np.zeros((self.isize, self.isize), np.float32)
        self.obuf = np.zeros((self.isize, self.isize, 4), np.uint8)
        self._t1 = np.zeros((self.isize, self.isize), np.float32)
        self._t2 = np.zeros((self.isize, self.isize), np.float32)
        self._rgb = np.zeros((3, self.isize, self.isize), np.float32)
        self.trail = deque(maxlen=14)          # (x,y) recent centers

        # warm gold used for motif/recall glints (remembered contours)
        self._c_gold = np.array((1.0, 0.82, 0.42), np.float32)
        # output-resolution reconstruction state (rs>1 only)
        self._build_upsample()

        # flowing interior texture clock
        self.t = 0.0
        # V1.4 somatic phases — integrated at context-driven rates so the
        # creature breathes/shimmers at a physiological cadence, never a
        # fixed mechanical one. Defaults reproduce the V1.3 look exactly.
        self._breath_phase = 0.0
        self._flow_phase = 0.0

    def resize(self, size: int) -> bool:
        """Rebuild viewport-sized buffers at a new square size. Called only
        on bucket transitions — never per-frame (no render-path allocs)."""
        size = int(size)
        if size == self.size:
            return False
        self.size = size
        self.rs = self._res_scale if size % self._res_scale == 0 else 1
        self.isize = size // self.rs
        g = np.arange(self.isize, dtype=np.float32) * self.rs + self.rs * 0.5
        self.gy, self.gx = np.meshgrid(g, g, indexing="ij")
        self.field = np.zeros((self.isize, self.isize), np.float32)
        self.ring_field = np.zeros((self.isize, self.isize), np.float32)
        self.obuf = np.zeros((self.isize, self.isize, 4), np.uint8)
        self._t1 = np.zeros((self.isize, self.isize), np.float32)
        self._t2 = np.zeros((self.isize, self.isize), np.float32)
        self._rgb = np.zeros((3, self.isize, self.isize), np.float32)
        self._build_upsample()
        self.trail.clear()
        return True

    def _build_upsample(self):
        """Precompute the separable bilinear reconstruction state.

        The output grid is a uniform rs:1 magnification of the internal
        grid, so every output pixel in residue class r blends the same
        two adjacent source cells — the "phase" form of bilinear
        sampling. Sorted by weight, the phase weights form an arithmetic
        sequence (step 1/rs), so each pass walks the per-cell deltas once
        and adds them incrementally — no per-frame allocation, and the
        only writes into the frame are its strided row slabs.
        """
        rs = self.rs
        self._up_ph = []
        self._up_ord = []
        if rs <= 1:
            self._up_hbf = self._up_hstep = self._up_hval = None
            self._up_ht = self._up_ht_u8 = None
            self._up_vstep = self._up_vval = None
            self._up_inv_rs = self._up_w1_0 = np.float32(0.0)
            return
        for r in range(rs):
            s = (r + 0.5) / rs - 0.5           # source offset within a block
            o = int(math.floor(s))             # always -1 or 0 for rs >= 2
            w = float(s - o)
            self._up_ph.append((r, o, 1.0 - w, w))
        self._up_ord = sorted(self._up_ph, key=lambda p: p[3])
        # phase-major horizontal plane (float so the vertical pass blends
        # before the single uint8 truncation at the frame write)
        self._up_hbf = np.zeros(
            (rs, self.isize, self.isize, 4), np.float32)
        self._up_hstep = np.zeros(
            (self.isize, self.isize - 1, 4), np.float32)
        self._up_hval = np.zeros(
            (self.isize, self.isize - 1, 4), np.float32)
        # horizontally-upsampled staging: internal rows, output columns
        self._up_ht = np.zeros((self.isize, self.size, 4), np.float32)
        self._up_ht_u8 = np.zeros((2, self.size, 4), np.uint8)
        self._up_vstep = np.zeros(
            (self.isize - 1, self.size, 4), np.float32)
        self._up_vval = np.zeros(
            (self.isize - 1, self.size, 4), np.float32)
        self._up_inv_rs = np.float32(1.0 / rs)
        self._up_w1_0 = np.float32(self._up_ord[0][3] * rs)

    def set_theme(self, name):
        if name not in THEMES:
            name = "cosmos"
        # Track the resolved name so callers can compare against the LIVE
        # theme (not saved config) — required for correct preview/revert.
        self.theme_name = name
        self._theme_cols = {k: tuple(THEMES[name][k]) for k in THEME_KEYS}
        self._apply_palette()

    def set_palette_override(self, pal):
        """Live color override (e.g. mood coloring). `pal` maps the five
        THEME_KEYS roles to rgb01 tuples; None restores the theme. Never
        touches `theme_name` or THEMES — the saved palette survives."""
        self._pal_override = {k: tuple(v) for k, v in pal.items()} \
            if pal else None
        self._apply_palette()

    def set_color_lock(self, on):
        """Body & Appearance's colors override every other recoloring.
        Re-applies immediately so a live mood palette drops off (or
        returns) the moment the flag flips."""
        on = bool(on)
        if on == self.color_lock:
            return
        self.color_lock = on
        self._apply_palette()

    def _apply_palette(self):
        src = self._theme_cols if self.color_lock else \
            (self._pal_override or self._theme_cols)
        self.c_deep = np.array(src["deep"], np.float32)
        self.c_mid = np.array(src["mid"], np.float32)
        self.c_core = np.array(src["core"], np.float32)
        self.c_rim = np.array(src["rim"], np.float32)
        self.c_spark = np.array(src["spark"], np.float32)

    def render(self, frame, snap, window_origin, dt=1 / 60, debug=False):
        """Fill `frame` (H,W,4 uint8 BGRA premul) for this snapshot.

        window_origin: (x,y) desktop coords of frame's top-left.
        """
        ox, oy = float(window_origin[0]), float(window_origin[1])
        rs = self.rs
        self.t += dt
        # V1.4 somatic shader state: behavioral context sets breathing
        # cadence, plasma flow speed and core dilation; tactile contact
        # lights the rim on the touched side. Empty context -> exact
        # V1.3 constants (2.2 rad/s breath, 1.0 flow, core_lo 2.0).
        bctx = snap.get("behavior") or {}
        som = snap.get("somatic") or {}
        if bctx:
            energy = float(np.clip(bctx.get("energy", 0.85), 0.0, 1.0))
            arousal = float(np.clip(bctx.get("arousal", 0.3), 0.0, 1.0))
            engagement = float(np.clip(bctx.get("engagement", 0.0), 0.0, 1.0))
            breath_rate = 1.1 + 1.8 * arousal + 0.7 * energy
            flow_rate = 0.55 + 0.95 * (0.5 * energy + 0.5 * arousal)
            core_lo = float(np.clip(
                2.0 - 0.30 * engagement - 0.15 * arousal, 1.2, 2.0))
        else:
            breath_rate, flow_rate, core_lo = 2.2, 1.0, 2.0
        self._breath_phase += dt * breath_rate
        self._flow_phase += dt * flow_rate
        pos = np.asarray(snap["pos"], np.float32)
        rad = np.asarray(snap["radius"], np.float32)
        n = len(pos)
        gx, gy = self.gx, self.gy

        # ---- metaball field -------------------------------------------
        # Calibrated: eps=800 gives each ball ~0.85 field at its own
        # center; ring surface sums to ~2.4; field falls to ~1.1 around
        # 75px from center -> silhouette ~150px diameter.
        field = self.field
        rfield = self.ring_field
        t1 = self._t1
        t2 = self._t2
        field.fill(0.0)
        rfield.fill(0.0)
        wx = pos[:, 0] - ox
        wy = pos[:, 1] - oy
        # kernel constants were calibrated for a 30px core ball — scale
        # them with the actual body so the silhouette scales too
        self.scale = float(rad[0]) / 30.0 if rad[0] > 0 else 1.0
        eps = 800.0 * self.scale * self.scale
        R = np.where(np.arange(n) == 0, rad * 1.4, rad * 1.2)
        R2 = R * R
        for i in range(n):
            np.subtract(gx, wx[i], out=t1)
            np.multiply(t1, t1, out=t1)
            np.subtract(gy, wy[i], out=t2)
            np.multiply(t2, t2, out=t2)
            t1 += t2
            t1 += eps
            np.divide(R2[i], t1, out=t1)
            if i == 0:
                np.copyto(field, t1)
            else:
                rfield += t1
        field += rfield

        # ---- trail (only at speed: a fast swoosh, not a wake) ----------
        if (self.trail_on and self.effects >= 2 and snap["speed"] > 280):
            self.trail.append((float(snap["center"][0]),
                               float(snap["center"][1])))
            k = len(self.trail)
            s2 = self.scale * self.scale
            for j, (tx, ty) in enumerate(self.trail):
                w = (j / max(1, k - 1)) ** 2 * 0.055
                np.subtract(gx, tx - ox, out=t1)
                np.multiply(t1, t1, out=t1)
                np.subtract(gy, ty - oy, out=t2)
                np.multiply(t2, t2, out=t2)
                t1 += t2
                t1 += 400.0 * s2
                np.divide(w * 2100.0 * s2, t1, out=t1)
                field += t1
        elif len(self.trail) > 3:
            self.trail.popleft()

        _tent(field)     # hide raster steps before thresholding

        # ---- silhouette ------------------------------------------------
        thr = 1.25
        alpha = _smoothstep(thr - 0.42, thr + 0.30, field) \
            * self.opacity * 0.88
        inner = _smoothstep(thr, thr + 1.4, field)       # 0 rim ->1 core

        # Regard shifts only the *core* field. Alpha stays on the
        # unshifted metaball, so a look never bulges the silhouette.
        gaze_kern = None
        gaze_catch = None
        gaze_shade = None
        gaze_lid = None
        gopen, ginterest, gmode = 1.0, 0.0, ""
        if self.effects >= 1:
            core_lo, gaze_kern, gaze_catch, gaze_shade, gaze_lid, \
                gopen, ginterest, gmode = \
                self._regard_core(field, snap, ox, oy, core_lo)

        rgb = self._rgb                      # channel-first (3,H,W)
        if self.effects >= 1:
            depth = np.clip(field * 0.33, 0, 1)
            np.multiply((self.c_mid - self.c_deep)[:, None, None],
                        depth[None], out=rgb)
            rgb += self.c_deep[:, None, None]
            # core dilates with engagement/arousal — an attentive pupil.
            # When Regard is present the pupil is evaluated on a field
            # pooled toward the gaze (see _regard_core).
            core_src = field if gaze_kern is None else field + gaze_kern * (
                0.62 * (0.25 + 0.75 * gopen) * (0.30 + 0.70 * ginterest))
            core_mask = _smoothstep(core_lo, 3.4, core_src)
            rgb += (self.c_core[:, None, None] - rgb) * core_mask[None]
        else:
            rgb[:] = self.c_mid[:, None, None]

        if self.effects >= 2:
            # rim light, brighter toward travel direction
            rim = _smoothstep(0.9, 1.25, field) * \
                (1 - _smoothstep(1.25, 1.7, field))
            v = snap["vel"][0]
            v0, v1 = float(v[0]), float(v[1])
            vn = math.hypot(v0, v1)
            if vn > 1:
                lit = ((gx - (float(snap["center"][0]) - ox)) * (v0 / vn) +
                       (gy - (float(snap["center"][1]) - oy)) * (v1 / vn))
                rim *= 0.75 + 0.5 * np.clip(lit / (90.0 * self.scale),
                                            -1, 1)
            rgb += rim[None] * self.c_rim[:, None, None] * 0.85

            # interior flow: world-anchored plasma so it slides under the skin
            pxt = gx + ox
            pyt = gy + oy
            flow = (np.sin(pxt * 0.021 + self._flow_phase * 1.1) *
                    np.cos(pyt * 0.017 - self._flow_phase * 0.9) +
                    np.sin((pxt + pyt) * 0.013 + self._flow_phase * 0.5)) * 0.5 + 0.5
            rgb += (flow[None] - 0.5) * self.c_spark[:, None, None] \
                * 0.28 * inner[None]

            # somatic ring caustics: the outer spring ring prints a soft
            # cellular shimmer into the membrane. Because it is summed
            # from the body's own ring particles, stretching, gathering
            # and perching all visibly flex the lattice under the skin.
            caus = _smoothstep(0.55, 1.15, rfield) * \
                (1.0 - _smoothstep(1.15, 2.10, rfield))
            rgb += (caus * (0.35 + 0.65 * flow) * 0.16 *
                    inner)[None] * self.c_rim[:, None, None]

            # tactile shimmer (V1.4): the skin glows on the side the
            # cursor is brushing, scaled by the live tactile strain.
            tact = float(np.clip(som.get("tactile", 0.0), 0.0, 1.0))
            cpos = som.get("cursor_pos")
            if tact > 0.02 and cpos is not None:
                cc0 = float(snap["center"][0])
                cc1 = float(snap["center"][1])
                dirx = float(cpos[0]) - cc0
                diry = float(cpos[1]) - cc1
                dn = math.hypot(dirx, diry)
                if dn > 1.0:
                    ccx = cc0 - ox
                    ccy = cc1 - oy
                    lit_t = np.clip(
                        ((gx - ccx) * (dirx / dn) +
                         (gy - ccy) * (diry / dn)) / (90.0 * self.scale),
                        0.0, 1.0)
                    rgb += (lit_t * tact * 0.65 * inner)[None] * \
                        self.c_spark[:, None, None]

            # top-light: the body reads as a volume, not a flat disc
            top_l = np.clip(
                (gy - (float(snap["center"][1]) - oy)) /
                (-130.0 * self.scale), -1.0, 1.0) * 0.10
            rgb += top_l[None] * inner[None] * \
                self.c_rim[:, None, None]

            # speed tint: hot spark toward violet-white when fast
            heat = min(1.0, float(snap["speed"]) / 850.0) * 0.35 + \
                min(1.0, float(snap["deform"]) * 1.6) * 0.25
            hi = heat * inner
            rgb += (self.c_spark[:, None, None] - rgb) * hi[None]

            # Regard: the inner light pools toward what is being looked
            # at, and the far side cools, so the core reads as a gaze
            # rather than a centered lamp. A tight catchlight rides ahead
            # of the pool — that small hot spark is what reads as "an
            # eye" at desktop distance. Doze lowers a soft lid over the
            # top of the aperture, leaving a warm crescent below.
            if gaze_kern is not None:
                pool = gaze_kern * inner * (0.18 + 0.42 * ginterest) * (
                    0.35 + 0.65 * gopen)
                rgb += pool[None] * self.c_core[:, None, None]
                if gaze_catch is not None:
                    cw = gaze_catch * inner * (0.20 + 0.55 * ginterest) * (
                        0.25 + 0.75 * gopen)
                    rgb += cw[None] * self.c_spark[:, None, None]
                if gmode in ("notice", "touch"):
                    rgb += (gaze_kern * inner * ginterest * 0.28)[None] \
                        * self.c_spark[:, None, None]
                if gaze_shade is not None:
                    rgb *= 1.0 - (0.20 * gaze_shade * inner * gopen)[None]
                if gmode == "doze":
                    rgb *= 1.0 - (0.32 * (1.0 - gopen) * inner)[None]
                    if gaze_lid is not None:
                        rgb *= 1.0 - (0.55 * (1.0 - gopen) *
                                      (1.0 - gaze_lid) * gaze_kern *
                                      inner)[None]

            # turn-taking corona: while a duet listens or waits for an
            # answer, a soft ring breathes on the inner rim — the body
            # itself says "listening" / "your turn" even with trails off.
            # Remembered contours tint warm, open turns tint cool.
            duet = snap.get("duet") or {}
            dphase = str(duet.get("phase") or "")
            shared = snap.get("shared_attention") or {}
            sphase = str(shared.get("phase") or "")
            if dphase in ("listening", "your_turn") or \
                    sphase in ("remembering", "pointing"):
                ring = _smoothstep(1.22, 1.50, field) * \
                    (1.0 - _smoothstep(1.50, 1.95, field)) * inner
                rate = 6.0 if dphase == "your_turn" else \
                    4.2 if sphase == "pointing" else 3.5
                pulse = 0.55 + 0.45 * math.sin(self.t * rate)
                if duet.get("motif") or sphase in ("remembering", "pointing"):
                    tint = self.c_spark if self.color_lock else \
                        0.5 * self.c_spark + 0.5 * self._c_gold
                else:
                    tint = self.c_spark
                rgb += (ring * pulse * 0.32)[None] * tint[:, None, None]

            # voice resonance: while a call is in the air the core
            # shimmers with a harmonic wave riding the call's own pitch
            # and envelope — the creature visibly sings its chirps, coos
            # and traded melodies, and sung contours glint warm gold.
            voice = snap.get("voice") or {}
            if voice.get("active"):
                env = float(np.clip(voice.get("envelope", 1.0), 0.0, 1.0))
                pitch = float(np.clip(voice.get("pitch", 0.5), 0.0, 1.0))
                bright = float(np.clip(voice.get("bright", 0.5), 0.0, 1.0))
                vkind = str(voice.get("kind") or "")
                wave = np.sin(
                    self.t * (14.0 + 12.0 * pitch) - field * 1.8)
                vib = core_mask * inner * env * (
                    0.08 + 0.09 * wave * (0.5 + 0.5 * bright))
                tint = self.c_spark if self.color_lock or \
                    vkind not in ("melody", "trill") \
                    else 0.55 * self.c_spark + 0.45 * self._c_gold
                rgb += vib[None] * tint[:, None, None]

            # gentle breathing pulse — rate follows felt state
            rgb *= 1.0 + 0.05 * math.sin(self._breath_phase)

        # The glass stains the skin. Alpha stays on the metaball, so a
        # remembered difference never changes the silhouette.
        glass = snap.get("glass") or {}
        stain = glass.get("stain")
        try:
            weight = float(glass.get("weight") or 0.0)
        except (TypeError, ValueError):
            weight = 0.0
        if (self.effects >= 1 and not self.color_lock
                and weight > 0.012 and stain is not None
                and len(stain) >= 3):
            col = np.array(stain[:3], np.float32)
            gain = float(np.clip(weight, 0.0, 0.45))
            rgb += (col[:, None, None] - rgb) * (gain * inner[None])

        # ---- debug overlays --------------------------------------------
        if debug:
            self._debug_overlay(rgb, alpha, snap, ox, oy)

        # ---- to premultiplied BGRA -------------------------------------
        np.clip(rgb, 0.0, 1.0, out=rgb)
        a255 = alpha * 255.0
        out = self.obuf
        out[..., 0] = (rgb[2] * a255).astype(np.uint8)   # B
        out[..., 1] = (rgb[1] * a255).astype(np.uint8)   # G
        out[..., 2] = (rgb[0] * a255).astype(np.uint8)   # R
        out[..., 3] = a255.astype(np.uint8)
        # premult invariant guard: interpolation is a convex combination
        # of these cells, so a valid source implies a valid frame
        np.minimum(out[..., :3], out[..., 3:4], out=out[..., :3])
        if rs == 1:
            frame[:] = out
        else:
            # separable bilinear upsample in phase form, horizontal
            # first. Sorted phase weights form an arithmetic sequence
            # (step 1/rs), so each pass computes the per-cell deltas once
            # and adds them incrementally. All blending stays float32 —
            # the single uint8 truncation happens where the strided row
            # slabs are written into the frame (contiguous or strided).
            # Interpolating premultiplied channels is a convex
            # combination, so B,G,R <= A is preserved by construction.
            order = self._up_ord
            hstep = self._up_hstep
            hval = self._up_hval
            hb_f = self._up_hbf
            ht = self._up_ht
            ht_u8 = self._up_ht_u8
            vstep = self._up_vstep
            vval = self._up_vval
            np.subtract(out[:, 1:], out[:, :-1], out=hstep,
                        dtype=np.float32)
            hstep *= self._up_inv_rs
            for k, (r, o, w0, w1) in enumerate(order):
                hdst = hb_f[r]
                if k == 0:
                    np.multiply(hstep, self._up_w1_0, out=hval)
                    np.add(out[:, :-1], hval, out=hval)
                else:
                    np.add(hval, hstep, out=hval)
                if o:
                    hdst[:, 1:] = hval
                    hdst[:, 0] = out[:, 0]
                else:
                    hdst[:, :-1] = hval
                    hdst[:, -1] = out[:, -1]
            ht.reshape(self.isize, self.isize, rs, 4)[:] = \
                hb_f.transpose(1, 2, 0, 3)
            np.copyto(ht_u8[0], ht[0], casting="unsafe")
            np.copyto(ht_u8[1], ht[-1], casting="unsafe")
            np.subtract(ht[1:], ht[:-1], out=vstep)
            vstep *= self._up_inv_rs
            for k, (r, o, w0, w1) in enumerate(order):
                if k == 0:
                    np.multiply(vstep, self._up_w1_0, out=vval)
                    np.add(ht[:-1], vval, out=vval)
                else:
                    np.add(vval, vstep, out=vval)
                fs = frame[r::rs]
                if o:
                    np.copyto(fs[1:], vval, casting="unsafe")
                    fs[0] = ht_u8[0]
                else:
                    np.copyto(fs[:-1], vval, casting="unsafe")
                    fs[-1] = ht_u8[1]

    def _regard_core(self, field, snap, ox, oy, core_lo):
        """Pool the bright core along the gaze without touching alpha.

        Returns (core_lo, kern, catch, shade, lid, openness, interest,
        mode). kern/catch/shade/lid are None when the snapshot has no
        look — the caller then shades exactly as before.
        """
        reg = snap.get("regard") or {}
        gdir = reg.get("dir") if reg else None
        if not gdir or len(gdir) < 2:
            return core_lo, None, None, None, None, 1.0, 0.0, ""
        try:
            dx, dy = float(gdir[0]), float(gdir[1])
        except (TypeError, ValueError):
            return core_lo, None, None, None, None, 1.0, 0.0, ""
        gn = math.hypot(dx, dy)
        if gn < 1e-6:
            return core_lo, None, None, None, None, 1.0, 0.0, ""
        dx, dy = dx / gn, dy / gn
        gopen = float(np.clip(reg.get("openness", 1.0), 0.0, 1.0))
        ginterest = float(np.clip(reg.get("interest", 0.0), 0.0, 1.0))
        gmode = str(reg.get("mode") or "")
        if gmode == "doze":
            # Higher threshold shrinks the bright core as sleep settles.
            core_lo = core_lo + (2.70 - core_lo) * (1.0 - gopen)
        elif gmode in ("notice", "touch", "watch", "study"):
            core_lo = max(1.12, core_lo - 0.42 * ginterest)
        shift = (9.0 + 16.0 * ginterest) * max(gopen, 0.15) * self.scale
        ccx = float(snap["center"][0]) - ox
        ccy = float(snap["center"][1]) - oy
        # tighter iris pool than V1.x — the core reads as an aperture,
        # not a diffuse smear
        sig = 26.0 * self.scale
        px = self.gx - ccx - dx * shift
        py = self.gy - ccy - dy * shift
        kern = np.exp(-(px * px + py * py) / (sig * sig)).astype(np.float32)
        # focal catchlight: a small hot kernel pushed a little further
        # along the gaze — the glint that makes the pool read as a pupil
        sig_c = 9.5 * self.scale
        qcx = self.gx - ccx - dx * shift * 1.15
        qcy = self.gy - ccy - dy * shift * 1.15
        # catch/lid are only consumed by the effects>=2 shading block —
        # skip the kernels entirely on the eco path
        catch = np.exp(-(qcx * qcx + qcy * qcy) / (sig_c * sig_c)).astype(
            np.float32) if self.effects >= 2 else None
        qx = self.gx - ccx + dx * shift * 0.85
        qy = self.gy - ccy + dy * shift * 0.85
        shade = np.exp(-(qx * qx + qy * qy) / ((sig * 1.15) ** 2)).astype(
            np.float32)
        lid = None
        if gmode == "doze" and self.effects >= 2:
            # crescent eyelid: a soft hood whose edge descends as
            # openness falls, so the aperture closes top-down and the
            # surviving light pools into a warm lower crescent
            drop = 1.0 - gopen
            edge = (10.0 - 26.0 * drop) * self.scale
            band = 8.0 * self.scale
            lid = _smoothstep(edge - band, edge + band, self.gy - ccy)
        return core_lo, kern, catch, shade, lid, gopen, ginterest, gmode

    def _debug_overlay(self, rgb, alpha, snap, ox, oy):
        """Particle dots, core marker, waypoint X."""
        rs = self.rs

        def dot(x, y, color, rr=3):
            x0, y0 = int(x / rs), int(y / rs)
            rr = max(1, rr // rs)
            h, w = alpha.shape
            for dy in range(-rr, rr + 1):
                for dx in range(-rr, rr + 1):
                    if dx * dx + dy * dy > rr * rr:
                        continue
                    xx, yy = x0 + dx, y0 + dy
                    if 0 <= xx < w and 0 <= yy < h:
                        rgb[:, yy, xx] = color
                        alpha[yy, xx] = 1.0
        for i, p in enumerate(snap["pos"]):
            dot(p[0] - ox, p[1] - oy, (1, 1, 1), 2 if i else 4)
        if snap.get("waypoint") is not None:
            w = snap["waypoint"]
            dot(w[0] - ox, w[1] - oy, (0, 1, 0.3), 4)
        reg = snap.get("regard") or {}
        gd = reg.get("dir")
        if gd is not None and len(gd) >= 2:
            c = snap["center"]
            dot(c[0] - ox + float(gd[0]) * 36,
                c[1] - oy + float(gd[1]) * 36,
                (1.0, 0.85, 0.2), 3)
