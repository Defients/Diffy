"""Den frame composition — one numpy premultiplied-BGRA frame per tick.

Everything draws in den-local pixel space; the owning surface presents
the frame at the Den's desktop position. Backdrop first (a quiet glassy
floor so the Den reads as a place, never a panel), then toy pieces, the
descending spark, meet-scene actors (each rasterized by its own
Rasterizer into a scratch square and alpha-composited), and catch-flash
bursts. No text, no chrome — words live in the chooser's Tk window.
"""

from __future__ import annotations

import numpy as np

from ..render.rasterizer import Rasterizer

ACTOR_VIEW = 176                  # actor viewport square, px
BURST_LIFE = 0.9                  # s of catch-flash


def _composite(dst, src, dx, dy, alpha=1.0):
    """Premultiplied-alpha `src over dst` at integer offset, clipped.
    Both buffers are (H, W, 4) uint8 BGRA premultiplied. Writes dst in
    place; fully transparent source regions cost almost nothing."""
    sh, sw = src.shape[:2]
    dh, dw = dst.shape[:2]
    x0, y0 = max(0, dx), max(0, dy)
    x1, y1 = min(dw, dx + sw), min(dh, dy + sh)
    if x1 <= x0 or y1 <= y0:
        return
    sx0, sy0 = x0 - dx, y0 - dy
    sub = src[sy0:sy0 + (y1 - y0), sx0:sx0 + (x1 - x0)].astype(np.float32)
    if alpha < 1.0:
        sub *= float(alpha)         # premultiplied: scale every channel
    out = dst[y0:y1, x0:x1].astype(np.float32)
    inv = (255.0 - sub[..., 3:4]) / 255.0
    out[..., :3] = sub[..., :3] + out[..., :3] * inv
    out[..., 3:4] = sub[..., 3:4] + out[..., 3:4] * inv
    dst[y0:y1, x0:x1] = np.clip(out, 0, 255).astype(np.uint8)


class DenRenderer:
    def __init__(self, w, h):
        self.w = int(w)
        self.h = int(h)
        self._actors = {}           # key -> (Rasterizer, scratch frame)
        self._backdrop = self._build_backdrop(self.w, self.h)
        self._piece_sprites = {}
        self._spark_sprite = self._mote_sprite(38, (1.0, 0.9, 0.55))
        self.t = 0.0

    # ---------------------------------------------------------- sprites
    @staticmethod
    def _build_backdrop(w, h):
        """A quiet floor: dark translucent rounded slab, slightly deeper
        at the bottom, with a hairline top sheen. Alpha low enough that
        the desktop reads through — a place, not a window."""
        img = np.zeros((h, w, 4), np.float32)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        # rounded-rect coverage mask
        r = 26.0
        cx = np.clip(xx, r, w - r)
        cy = np.clip(yy, r, h - r)
        dist = np.hypot(xx - cx, yy - cy)
        cover = np.clip(r * 0.35 - dist, 0.0, 1.0)
        # interior fill: deep blue-violet, very quiet
        depth = yy / max(1.0, h - 1)
        alpha = (0.16 + 0.10 * depth) * cover
        img[..., 0] = 26.0 + 10.0 * depth      # B
        img[..., 1] = 18.0 + 6.0 * depth       # G
        img[..., 2] = 34.0 + 14.0 * depth      # R — BGRA byte order
        img[..., 3] = alpha * 255.0
        # hairline edge light, strongest at the top
        edge = np.clip(1.0 - dist, 0.0, 1.0) * \
            np.clip(1.5 - np.abs(dist - 0.5), 0.0, 1.0)
        sheen = (cover > 0) & (yy < r + 2)
        img[..., 3] += sheen * 18.0
        # premultiply
        img[..., :3] *= (img[..., 3:4] / 255.0)
        return img.astype(np.uint8)

    @staticmethod
    def _mote_sprite(size, rgb):
        """Soft radial mote — the spark, and burst particles."""
        s = int(size)
        g = np.arange(s, dtype=np.float32) + 0.5 - s / 2
        yy, xx = np.meshgrid(g, g, indexing="ij")
        d = np.hypot(xx, yy) / (s / 2)
        core = np.clip(1.0 - d, 0.0, 1.0) ** 2.2
        halo = np.clip(1.0 - d, 0.0, 1.0) ** 0.9 * 0.45
        a = np.clip(core + halo, 0.0, 1.0)
        img = np.zeros((s, s, 4), np.float32)
        img[..., 0] = rgb[2] * 255.0 * a
        img[..., 1] = rgb[1] * 255.0 * a
        img[..., 2] = rgb[0] * 255.0 * a
        img[..., 3] = a * 255.0
        return img.astype(np.uint8)

    def _piece_sprite(self, kind, rot):
        """A little glow-shard: a diamond silhouette inside a soft halo,
        rotated in quantized buckets so sprites cache. spark pieces are
        warmer and brighter than plain shards. The weather toy is its
        own silhouette — a little cloud machine, not a shard."""
        if kind == "weather":
            return self._weather_sprite(rot)
        bucket = int(round(rot * 4.0)) % 16
        key = (kind, bucket)
        spr = self._piece_sprites.get(key)
        if spr is not None:
            return spr
        s = 44
        g = np.arange(s, dtype=np.float32) + 0.5 - s / 2
        yy, xx = np.meshgrid(g, g, indexing="ij")
        a0 = bucket / 16.0 * 2 * np.pi
        xr = xx * np.cos(a0) + yy * np.sin(a0)
        yr = -xx * np.sin(a0) + yy * np.cos(a0)
        # diamond-ish SDF: squashed octahedron read
        d = (np.abs(xr) / 13.5 + np.abs(yr) / 9.5)
        body = np.clip(1.0 - d, 0.0, 1.0)
        sharp = body ** 1.6
        halo = np.clip(1.0 - np.hypot(xx, yy) / (s / 2), 0.0, 1.0) ** 1.8 * 0.35
        a = np.clip(sharp + halo, 0.0, 1.0)
        rgb = {"spark": (1.0, 0.88, 0.55),
               "shard": (0.62, 0.78, 1.0)}.get(kind, (0.62, 0.78, 1.0))
        img = np.zeros((s, s, 4), np.float32)
        img[..., 0] = rgb[2] * 255.0 * a
        img[..., 1] = rgb[1] * 255.0 * a
        img[..., 2] = rgb[0] * 255.0 * a
        img[..., 3] = a * 255.0
        # premultiply sprite edges are already scaled through `a` above
        spr = img.astype(np.uint8)
        self._piece_sprites[key] = spr
        return spr

    def _weather_sprite(self, rot):
        """The finished toy: a little weather machine — a three-bump
        cloud on a squat base with a warm bolt tucked under it. Bigger
        and stiller than the shards it was made from, so the change
        reads at a glance."""
        bucket = int(round(rot * 4.0)) % 16
        key = ("weather", bucket)
        spr = self._piece_sprites.get(key)
        if spr is not None:
            return spr
        s = 64
        g = np.arange(s, dtype=np.float32) + 0.5 - s / 2
        yy, xx = np.meshgrid(g, g, indexing="ij")
        a0 = bucket / 16.0 * 2 * np.pi
        xr = xx * np.cos(a0) + yy * np.sin(a0)
        yr = -xx * np.sin(a0) + yy * np.cos(a0)
        # cloud: three overlapping bumps merging into one puffy mass —
        # tight enough to read as a single cloud, not three balls
        cy = -11.0
        d_cloud = np.full_like(xr, 99.0, dtype=np.float32)
        for bx, by, br in ((-7.5, cy + 2.5, 9.5), (0.0, cy - 2.0, 11.0),
                           (7.5, cy + 2.5, 9.0), (0.0, cy + 6.0, 10.5)):
            d_cloud = np.minimum(
                d_cloud, np.hypot(xr - bx, yr - by) / br)
        cloud = np.clip(1.0 - d_cloud, 0.0, 1.0) ** 1.05
        # base: a small pedestal foot beneath the cloud's middle
        bx_mask = np.clip(1.0 - (np.abs(xr) - 5.5) / 4.0, 0.0, 1.0)
        by_mask = np.clip(1.0 - (np.abs(yr - 13.0) - 3.0) / 3.5, 0.0, 1.0)
        base = np.clip(bx_mask * by_mask, 0.0, 1.0) ** 1.2
        # bolt: a small warm diamond tucked beneath the cloud's middle
        d_bolt = np.abs(xr) / 4.0 + np.abs(yr - 4.0) / 6.5
        bolt = np.clip(1.0 - d_bolt, 0.0, 1.0) ** 1.4
        halo = np.clip(1.0 - np.hypot(xx, yy) / (s / 2), 0.0, 1.0) ** 1.9 * 0.30
        img = np.zeros((s, s, 4), np.float32)
        # layer: base (dusk blue), cloud (soft blue-white), bolt (warm)
        for mask, rgb in ((base, (0.42, 0.48, 0.66)),
                          (cloud, (0.82, 0.88, 1.0)),
                          (bolt, (1.0, 0.82, 0.38))):
            img[..., 0] = np.maximum(img[..., 0], rgb[2] * 255.0 * mask)
            img[..., 1] = np.maximum(img[..., 1], rgb[1] * 255.0 * mask)
            img[..., 2] = np.maximum(img[..., 2], rgb[0] * 255.0 * mask)
        a = np.clip(cloud + base * 0.9 + bolt + halo, 0.0, 1.0)
        img[..., 3] = a * 255.0
        # premultiply honestly: scale color channels toward the alpha
        img[..., :3] = img[..., :3] * (img[..., 3:4] / 255.0)
        spr = img.astype(np.uint8)
        self._piece_sprites[key] = spr
        return spr

    def _cloud_sprite(self):
        """The little cloud a tap calls up — soft, brief, a little
        proud. Lazy-built once per renderer."""
        spr = self._piece_sprites.get(("fx_cloud", 0))
        if spr is not None:
            return spr
        s = 56
        g = np.arange(s, dtype=np.float32) + 0.5 - s / 2
        yy, xx = np.meshgrid(g, g, indexing="ij")
        d = np.full_like(xx, 99.0, dtype=np.float32)
        for bx, by, br in ((-8.0, 2.5, 10.0), (0.0, -2.0, 11.5),
                           (8.0, 2.5, 9.5), (0.0, 5.5, 10.5)):
            d = np.minimum(d, np.hypot(xx - bx, yy - by) / br)
        body = np.clip(1.0 - d, 0.0, 1.0) ** 1.05
        a = np.clip(body * 0.95, 0.0, 1.0)
        img = np.zeros((s, s, 4), np.float32)
        img[..., 0] = 255.0 * 0.95 * a      # B — pale blue-white
        img[..., 1] = 255.0 * 0.97 * a
        img[..., 2] = 255.0 * 1.00 * a
        img[..., 3] = a * 255.0
        spr = img.astype(np.uint8)
        self._piece_sprites[("fx_cloud", 0)] = spr
        return spr

    def _bolt_sprite(self):
        """One zigzag flash — distance-to-segment raster, warm white."""
        spr = self._piece_sprites.get(("fx_bolt", 0))
        if spr is not None:
            return spr
        s = 34
        g = np.arange(s, dtype=np.float32) + 0.5
        yy, xx = np.meshgrid(g, g, indexing="ij")
        # zigzag down the sprite: classic three-segment bolt
        pts = [(s * 0.58, s * 0.04), (s * 0.40, s * 0.44),
               (s * 0.56, s * 0.52), (s * 0.34, s * 0.96)]
        dist = np.full_like(xx, 99.0, dtype=np.float32)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            dxs, dys = x1 - x0, y1 - y0
            L2 = dxs * dxs + dys * dys
            tt = np.clip(((xx - x0) * dxs + (yy - y0) * dys) / L2, 0.0, 1.0)
            px = x0 + tt * dxs
            py = y0 + tt * dys
            dist = np.minimum(dist, np.hypot(xx - px, yy - py))
        core = np.clip(1.0 - dist / 2.6, 0.0, 1.0) ** 1.3
        glow = np.clip(1.0 - dist / 7.0, 0.0, 1.0) ** 2.0 * 0.5
        a = np.clip(core + glow, 0.0, 1.0)
        img = np.zeros((s, s, 4), np.float32)
        img[..., 0] = 255.0 * 0.55 * a      # B — warm white-yellow
        img[..., 1] = 255.0 * 0.88 * a
        img[..., 2] = 255.0 * 1.00 * a
        img[..., 3] = a * 255.0
        spr = img.astype(np.uint8)
        self._piece_sprites[("fx_bolt", 0)] = spr
        return spr

    # ----------------------------------------------------------- actors
    def _actor_raster(self, key, form):
        entry = self._actors.get(key)
        if entry is None:
            r = Rasterizer(ACTOR_VIEW, theme=form["theme"], effects=2,
                           opacity=0.94)
            scratch = np.zeros((ACTOR_VIEW, ACTOR_VIEW, 4), np.uint8)
            entry = (r, scratch)
            self._actors[key] = entry
        return entry

    def drop_actor(self, key):
        self._actors.pop(key, None)

    def drop_all_actors(self):
        self._actors.clear()

    # ------------------------------------------------------------ frame
    def render_into(self, frame, dt, *, origin, pieces=(), spark=None,
                    actors=(), bursts=(), now=0.0, fx=None):
        """Compose one frame. `origin` is the den's desktop (x, y) so
        callers pass desktop-space positions for scene objects; pieces
        are already den-local. All inputs are plain data — the renderer
        owns no stateful truth beyond sprite caches. `fx` is the weather
        toy's answer: {"x", "y", "flash", "cloud"} in den-local coords
        with intensities precomputed by the owner."""
        self.t += dt
        ox, oy = float(origin[0]), float(origin[1])
        frame[:] = 0
        frame[:] = self._backdrop
        # ---- toy pieces (den-local already)
        for p in pieces:
            spr = self._piece_sprite(p.kind, p.rot)
            # grouped pieces glow a little warmer at the seams — the
            # cluster reads as one made thing
            s = spr.shape[0]
            _composite(frame, spr, int(p.x - s / 2), int(p.y - s / 2),
                       alpha=1.0 if not p.group else 1.0)
            if p.group:
                mote = self._mote_sprite(12, (1.0, 0.85, 0.5))
                _composite(frame, mote, int(p.x - 6), int(p.y - 6),
                           alpha=0.25)
        # ---- the weather toy's answer: one flash, one little cloud
        if fx:
            fxp, fya = float(fx.get("x", 0.0)), float(fx.get("y", 0.0))
            cloud_a = float(fx.get("cloud", 0.0))
            flash_a = float(fx.get("flash", 0.0))
            if cloud_a > 0.01:
                cspr = self._cloud_sprite()
                cs = cspr.shape[0]
                _composite(frame, cspr,
                           int(fxp - cs / 2), int(fya - 52 - cs / 2),
                           alpha=cloud_a * 0.95)
            if flash_a > 0.01:
                bspr = self._bolt_sprite()
                bs = bspr.shape[0]
                _composite(frame, bspr,
                           int(fxp - bs / 2 + 6), int(fya - 44 - bs / 2),
                           alpha=min(1.0, flash_a * 1.6))
                ring = self._mote_sprite(30, (1.0, 0.95, 0.7))
                _composite(frame, ring, int(fxp - 15 + 6),
                           int(fya - 44 - 15), alpha=flash_a * 0.55)
        # ---- descending spark mote (desktop coords -> den-local)
        if spark is not None:
            sx, sy = int(spark[0] - ox), int(spark[1] - oy)
            s = self._spark_sprite.shape[0]
            _composite(frame, self._spark_sprite, sx - s // 2, sy - s // 2)
        # ---- actors
        for key, form, sim, alpha in actors:
            if alpha <= 0.0:
                continue
            r, scratch = self._actor_raster(key, form)
            scratch[:] = 0
            snap = sim.snapshot()
            cx, cy = snap["center"]
            r.render(scratch, snap, (cx - ACTOR_VIEW / 2,
                                     cy - ACTOR_VIEW / 2), dt=dt)
            dx = int(cx - ox - ACTOR_VIEW / 2)
            dy = int(cy - oy - ACTOR_VIEW / 2)
            _composite(frame, scratch, dx, dy, alpha=float(alpha))
        # ---- catch-flash bursts
        for bx, by, t0 in bursts:
            age = now - t0
            if age < 0.0 or age > BURST_LIFE:
                continue
            f = age / BURST_LIFE
            lx, ly = bx - ox, by - oy
            for k in range(10):
                ang = k / 10 * 2 * np.pi + 0.3
                rad = 8.0 + f * 60.0 * (0.7 + 0.3 * np.sin(k * 2.7))
                px = int(lx + np.cos(ang) * rad)
                py = int(ly + np.sin(ang) * rad)
                mote = self._mote_sprite(10, (1.0, 0.9, 0.6))
                _composite(frame, mote, px - 5, py - 5,
                           alpha=max(0.0, (1.0 - f)) * 0.9)
            ring = self._mote_sprite(int(24 + f * 90), (1.0, 0.95, 0.7))
            rs = ring.shape[0]
            _composite(frame, ring, int(lx - rs / 2), int(ly - rs / 2),
                       alpha=max(0.0, 0.5 - f * 0.5))
