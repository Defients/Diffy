"""Den frame composition — one numpy premultiplied-BGRA frame per tick.

Everything draws in den-local pixel space; the owning surface presents
the frame at the Den's desktop position. Backdrop first (a quiet glassy
floor so the Den reads as a place, never a panel), then toy pieces, the
descending spark, meet-scene actors (each rasterized by its own
Rasterizer into a scratch square and alpha-composited), and catch-flash
bursts. No text, no chrome — words live in the chooser's Tk window.
"""

from __future__ import annotations

import math

import numpy as np

from ..render.rasterizer import Rasterizer
from .craft import MATERIALS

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


def motif_points(motif_type, n=18, contour=None):
    """Normalized point sets for the pattern language, unit square.

    Primitives are parametric; a traded contour passes through as the
    owner's own line — quantized, placeless, scaleless, exactly as the
    treasury keeps it. The renderer scales the unit square into the
    object's drift region; no position or size of the original gesture
    ever survives."""
    import math as _m
    if motif_type == "traded" and contour:
        pts = [(float(x), float(y)) for x, y in contour[:n]]
        if len(pts) >= 4:
            return pts
    pts = []
    if motif_type == "spiral":
        for i in range(n):
            t = i / max(1, n - 1)
            ang = t * 2.4 * 2 * _m.pi
            r = 0.08 + 0.42 * t
            pts.append((0.5 + _m.cos(ang) * r, 0.5 + _m.sin(ang) * r))
    elif motif_type == "lattice":
        side = int(_m.sqrt(n)) or 1
        for i in range(n):
            row, col = divmod(i, side)
            pts.append((0.15 + 0.7 * (col / max(1, side - 1)),
                        0.15 + 0.7 * ((row % side) / max(1, side - 1))))
    else:  # arc — the default sweep
        for i in range(n):
            t = i / max(1, n - 1)
            ang = _m.pi * (0.15 + 0.7 * t)
            pts.append((0.5 + 0.42 * _m.cos(ang),
                        0.62 - 0.42 * _m.sin(ang)))
    return pts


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

    def _outcrop_sprite(self, yield_kind, integrity, size=1.0):
        """Crystal in the wall: a small cluster of spikes on a dark
        stone foot, hue answering the vein's kind. Integrity is visible
        honestly — a half-spent formation is a smaller cluster, because
        the room keeps no secrets it doesn't have to."""
        key = ("outcrop", yield_kind, int(integrity), round(float(size), 2))
        spr = self._piece_sprites.get(key)
        if spr is not None:
            return spr
        s = 64
        img = np.zeros((s, s, 4), np.float32)
        g = np.arange(s, dtype=np.float32) + 0.5 - s / 2
        yy, xx = np.meshgrid(g, g, indexing="ij")
        rgb = MATERIALS.get(yield_kind, MATERIALS["shard"])["rgb"]
        # stone foot — dim, wide, heavy: the room being stone
        foot = np.clip(1.0 - (np.abs(xx) / 24.0 + np.abs(yy - 18.0) / 10.0),
                       0.0, 1.0)
        img[..., 0] = 0.10 * 255.0 * foot
        img[..., 1] = 0.11 * 255.0 * foot
        img[..., 2] = 0.14 * 255.0 * foot
        img[..., 3] = np.clip(foot * 0.9, 0.0, 1.0) * 255.0
        # spikes — one per integrity point plus one, fanning upward;
        # each a small bright diamond with its own lean. Presence pass:
        # the vein is the room's one place worth a small creature's
        # while — it must catch the eye from across the den.
        n_spike = min(5, int(integrity) + 1)
        acc = np.zeros((s, s), np.float32)
        halo = np.zeros((s, s), np.float32)
        for i in range(n_spike):
            frac = i / max(1, n_spike - 1) - 0.5     # -0.5..0.5 fan
            cx0 = frac * 26.0 * float(size)
            lean = frac * 0.5
            hh = (22.0 - abs(frac) * 9.0) * float(size)
            xr = (xx - cx0) * np.cos(lean) + (yy - 4.0) * np.sin(lean)
            yr = -(xx - cx0) * np.sin(lean) + (yy - 4.0) * np.cos(lean)
            d = np.abs(xr) / 4.8 + np.abs(yr + hh * 0.42) / hh
            spike = np.clip(1.0 - d, 0.0, 1.0) ** 1.4
            acc = np.maximum(acc, spike)
        # the seam of light a vein throws on its own stone
        hd = np.hypot(xx * 1.4, (yy - 10.0) * 1.1) / 30.0
        halo = np.clip(1.0 - hd, 0.0, 1.0) ** 2.2 * 0.5
        glow = np.clip(acc + halo * 0.7, 0.0, 1.0) * 0.95
        img[..., 0] += rgb[2] * 255.0 * glow
        img[..., 1] += rgb[1] * 255.0 * glow
        img[..., 2] += rgb[0] * 255.0 * glow
        img[..., 3] = np.clip(img[..., 3] / 255.0 + glow, 0.0, 1.0) * 255.0
        spr = img.astype(np.uint8)
        self._piece_sprites[key] = spr
        return spr

    def _tool_sprite(self, kind, rot):
        """A little pickaxe: short haft, curved head — the silhouette
        every small miner deserves. Physical, not glowy: the world's
        made-things glow because of what they're for; a tool is only
        for the hand, so it reads as wood and iron."""
        bucket = int(round(rot * 16.0 / math.tau)) % 16
        key = ("tool", kind, bucket)
        spr = self._piece_sprites.get(key)
        if spr is not None:
            return spr
        s = 40
        g = np.arange(s, dtype=np.float32) + 0.5 - s / 2
        yy, xx = np.meshgrid(g, g, indexing="ij")
        a0 = bucket / 16.0 * 2 * np.pi
        xr = xx * np.cos(a0) + yy * np.sin(a0)
        yr = -xx * np.sin(a0) + yy * np.cos(a0)
        img = np.zeros((s, s, 4), np.float32)
        # haft: a warm wood bar along the diagonal
        haft = np.clip(1.0 - np.abs(xr) / 2.4, 0.0, 1.0) * \
               np.clip(1.0 - np.abs(yr) / 13.0, 0.0, 1.0)
        # head: a perpendicular iron bar at the top end, tapering
        hy = yr + 9.0
        taper = np.clip(1.0 - np.abs(hy) / 3.2, 0.0, 1.0)
        spread = np.clip(1.0 - np.abs(xr) / (9.0 - np.abs(hy) * 1.8), 0.0, 1.0)
        head = taper * spread * (yr < -4.0)
        wood = (0.45, 0.30, 0.16)
        iron = (0.62, 0.66, 0.72)
        img[..., 0] = (wood[2] * haft + iron[2] * head) * 255.0
        img[..., 1] = (wood[1] * haft + iron[1] * head) * 255.0
        img[..., 2] = (wood[0] * haft + iron[0] * head) * 255.0
        img[..., 3] = np.clip(haft + head, 0.0, 1.0) * 235.0
        spr = img.astype(np.uint8)
        self._piece_sprites[key] = spr
        return spr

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
        if kind == "spark":
            rgb = (1.0, 0.88, 0.55)
        else:
            rgb = MATERIALS.get(kind, MATERIALS["shard"])["rgb"]
            grain = MATERIALS.get(kind, MATERIALS["shard"])["grain"]
            if grain == "soft":
                # silk reads softer — the same diamond under a heavier
                # halo, edges breathing instead of cut
                halo = np.clip(1.0 - np.hypot(xx, yy) / (s / 2),
                               0.0, 1.0) ** 1.4 * 0.5
                a = np.clip(sharp * 0.7 + halo, 0.0, 1.0)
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

    # ------------------------------------------------------- inventions
    def portrait(self, desc, *, keepsake=False):
        """A still of the actual object at rest for the Nest, without a room."""
        sprite = self._keepsake_sprite(desc) if keepsake else self._invention_sprite(desc)
        size = 54 if keepsake else 90
        frame = np.zeros((size, size, 4), dtype=np.uint8)
        c = size // 2
        _composite(frame, sprite, c - sprite.shape[1]//2, c - sprite.shape[0]//2)
        if keepsake:
            self._keepsake_lights(frame, c, c, desc, 0.)
        else:
            self._invention_fx(frame, c, c, desc, desc["fx"], 0.)
        return frame

    def _invention_sprite(self, desc):
        """One sprite per (blueprint, rot bucket, composition bucket).

        The weather machine's palette is parameterized by composition:
        warmth deepens the bolt, pale lifts the cloud — and at the
        legacy defaults (warmth 0.35, pale 0.4) the colors are EXACTLY
        the machine it has always been."""
        bp = desc.get("bp", "weather_machine")
        bucket = int(round(float(desc.get("rot", 0.0)) * 4.0)) % 16
        warmth = float(desc.get("fx", {}).get("warmth",
                     desc.get("params", {}).get("warmth", 0.35)))
        pale = float(desc.get("fx", {}).get("pale",
                    desc.get("params", {}).get("pale", 0.4)))
        pq = (int(round(warmth * 8)), int(round(pale * 8)))
        key = ("inv", bp, bucket, pq)
        spr = self._piece_sprites.get(key)
        if spr is not None:
            return spr
        if bp == "constellation_vessel":
            spr = self._vessel_sprite(bucket, warmth)
        elif bp == "chime_column":
            spr = self._chime_sprite(bucket, warmth)
        else:
            spr = self._weather_machine_sprite(bucket, warmth, pale)
        self._piece_sprites[key] = spr
        return spr

    def _weather_machine_sprite(self, bucket, warmth, pale):
        """The reference machine — the legacy silhouette verbatim, with
        the bolt and cloud tinted by composition. At warmth 0.35 /
        pale 0.4 every channel reproduces the legacy sprite exactly."""
        s = 64
        g = np.arange(s, dtype=np.float32) + 0.5 - s / 2
        yy, xx = np.meshgrid(g, g, indexing="ij")
        a0 = bucket / 16.0 * 2 * np.pi
        xr = xx * np.cos(a0) + yy * np.sin(a0)
        yr = -xx * np.sin(a0) + yy * np.cos(a0)
        cy = -11.0
        d_cloud = np.full_like(xr, 99.0, dtype=np.float32)
        for bx, by, br in ((-7.5, cy + 2.5, 9.5), (0.0, cy - 2.0, 11.0),
                           (7.5, cy + 2.5, 9.0), (0.0, cy + 6.0, 10.5)):
            d_cloud = np.minimum(
                d_cloud, np.hypot(xr - bx, yr - by) / br)
        cloud = np.clip(1.0 - d_cloud, 0.0, 1.0) ** 1.05
        bx_mask = np.clip(1.0 - (np.abs(xr) - 5.5) / 4.0, 0.0, 1.0)
        by_mask = np.clip(1.0 - (np.abs(yr - 13.0) - 3.0) / 3.5, 0.0, 1.0)
        base = np.clip(bx_mask * by_mask, 0.0, 1.0) ** 1.2
        d_bolt = np.abs(xr) / 4.0 + np.abs(yr - 4.0) / 6.5
        bolt = np.clip(1.0 - d_bolt, 0.0, 1.0) ** 1.4
        halo = np.clip(1.0 - np.hypot(xx, yy) / (s / 2), 0.0, 1.0) ** 1.9 * 0.30
        # composition tinting — legacy-exact at the defaults
        wt = min(1.0, max(0.0, (warmth - 0.35) / 0.6))
        bolt_rgb = (1.0, 0.82 - 0.20 * wt, 0.38 - 0.16 * wt)
        pt = min(1.0, max(0.0, (pale - 0.4) / 0.5))
        cloud_rgb = (0.82 + 0.10 * pt, 0.88 + 0.06 * pt, 1.0)
        img = np.zeros((s, s, 4), np.float32)
        for mask, rgb in ((base, (0.42, 0.48, 0.66)),
                          (cloud, cloud_rgb),
                          (bolt, bolt_rgb)):
            img[..., 0] = np.maximum(img[..., 0], rgb[2] * 255.0 * mask)
            img[..., 1] = np.maximum(img[..., 1], rgb[1] * 255.0 * mask)
            img[..., 2] = np.maximum(img[..., 2], rgb[0] * 255.0 * mask)
        a = np.clip(cloud + base * 0.9 + bolt + halo, 0.0, 1.0)
        img[..., 3] = a * 255.0
        img[..., :3] = img[..., :3] * (img[..., 3:4] / 255.0)
        return img.astype(np.uint8)

    def _keepsake_sprite(self, desc):
        """A memory object: a small smooth stone of light-dense glass,
        rounder than anything built — nothing about it is machined.
        The hue is the moment's own. Cached per texture — the painted
        composition is part of identity, so the key must carry it."""
        hue = list(desc.get("fx", {}).get("hue") or (0.65, 0.6, 1.0))
        warmth = float(desc.get("fx", {}).get("warmth", 0.45))
        key = ("keep", tuple(round(c, 2) for c in hue),
               int(round(warmth * 8)))
        spr = self._piece_sprites.get(key)
        if spr is not None:
            return spr
        s = 48
        g = np.arange(s, dtype=np.float32) + 0.5 - s / 2
        yy, xx = np.meshgrid(g, g, indexing="ij")
        # slightly egg-soft silhouette — a held thing, not a ball
        d = np.hypot(xx / 19.5, (yy + 1.0) / 17.5)
        body = np.clip(1.0 - d, 0.0, 1.0) ** 0.75
        rim = np.clip(1.0 - np.abs(d - 0.82) / 0.22, 0.0, 1.0) ** 1.3
        core = np.clip(1.0 - d * 1.3, 0.0, 1.0) ** 1.1
        img = np.zeros((s, s, 4), np.float32)
        hr, hg, hb = hue[0], hue[1], hue[2]
        # body: light-dense tinted glass — luminous toward the heart,
        # a memory object glows rather than merely reflecting
        for mask, mul in ((body, 0.85), (core, 1.35)):
            img[..., 0] = np.maximum(img[..., 0], hb * 255.0 * mask * mul)
            img[..., 1] = np.maximum(img[..., 1], hg * 255.0 * mask * mul)
            img[..., 2] = np.maximum(img[..., 2], hr * 255.0 * mask * mul)
        # rim catches a warm edge — the object reads as lit from within
        wt = min(1.0, max(0.0, warmth))
        edge = (1.0, 0.9 - 0.2 * wt, 0.7 - 0.2 * wt)
        img[..., 0] = np.maximum(img[..., 0], edge[2] * 255.0 * rim * 0.8)
        img[..., 1] = np.maximum(img[..., 1], edge[1] * 255.0 * rim * 0.8)
        img[..., 2] = np.maximum(img[..., 2], edge[0] * 255.0 * rim * 0.8)
        # a soft halo grounds it in the dark room — presence, small
        halo = np.clip(1.0 - np.hypot(xx, yy) / (s / 2), 0.0, 1.0) ** 2.2
        img[..., 0] = np.maximum(img[..., 0], hb * 255.0 * halo * 0.30)
        img[..., 1] = np.maximum(img[..., 1], hg * 255.0 * halo * 0.30)
        img[..., 2] = np.maximum(img[..., 2], hr * 255.0 * halo * 0.30)
        a = np.clip(body * 0.95 + rim * 0.7 + halo * 0.5, 0.0, 1.0)
        img[..., 3] = a * 255.0
        img[..., :3] = img[..., :3] * (img[..., 3:4] / 255.0)
        spr = img.astype(np.uint8)
        self._piece_sprites[key] = spr
        return spr

    def _keepsake_lights(self, frame, kx, ky, desc, now):
        """The painting, alive: the texture's points as tiny lights
        hovering in the object's heart. Glow scales presence — dark
        when the room is empty, warm when company is near. The drift
        is a slow breathing of position, never a rotation — memory
        objects do not spin."""
        fx = desc.get("fx") or {}
        pts = fx.get("points") or ()
        if not pts:
            return
        glow = float(fx.get("glow", 0.0))
        base_a = (0.55 + 0.45 * min(1.0, glow)) * float(fx.get("arrive", 1.0))
        if base_a < 0.05:
            return
        hue = list(fx.get("hue") or (0.65, 0.6, 1.0))
        # the lights burn brighter than the moment's hue — white-hot
        # hearts in the memory's color, like the constellation vessel's
        bright = (min(1.0, hue[0] * 0.6 + 0.4),
                  min(1.0, hue[1] * 0.6 + 0.4),
                  min(1.0, hue[2] * 0.6 + 0.4))
        drift = float(fx.get("drift", 0.0))
        scale = 30.0                      # local-frame unit -> px —
                                          # the painting rests inside
                                          # the stone's face
        form = fx.get("form", "rings")
        # the underlight — the object's own warmth pooling beneath it.
        # This is where glow reads: stone and painting are constant,
        # but the pool of light breathes with company.
        if glow > 0.03:
            wash = self._mote_sprite(34, (hue[0], hue[1], hue[2]))
            _composite(frame, wash, int(kx - 17), int(ky - 13),
                       alpha=0.42 * min(1.0, glow) *
                       float(fx.get("arrive", 1.0)))
        positions = []
        for i, pt in enumerate(pts[:14]):
            ph = drift * 0.5 + i * 1.7
            ox = math.sin(ph) * 1.1
            oy = math.cos(ph * 0.8) * 0.9
            px = kx + float(pt[0]) * scale + ox
            py = ky + float(pt[1]) * scale + oy - 2.0
            positions.append((px, py))
        # the thread: a contour's consecutive points are one gesture —
        # faint links of light let the eye read the line, not the dots
        if form == "contour":
            for i in range(len(positions) - 1):
                x0, y0 = positions[i]
                x1, y1 = positions[i + 1]
                steps = max(1, int(math.hypot(x1 - x0, y1 - y0) / 3.0))
                for s in range(1, steps):
                    t = s / steps
                    lx = x0 + (x1 - x0) * t
                    ly = y0 + (y1 - y0) * t
                    link = self._mote_sprite(3, hue)
                    _composite(frame, link, int(lx - 1), int(ly - 1),
                               alpha=base_a * 0.7)
        for i, (px, py) in enumerate(positions):
            pulse = 0.75 + 0.25 * math.sin(drift * 0.9 + i * 2.3)
            mote = self._mote_sprite(8, bright)
            _composite(frame, mote, int(px - 3), int(py - 3),
                       alpha=base_a * pulse)

    def _vessel_sprite(self, bucket, warmth):
        """The constellation vessel: a still hoop of four material
        motes with a hollow, glimmering heart. Where the weather
        machine is a little house, this is a little orrery — round,
        open, quietly turning."""
        s = 64
        g = np.arange(s, dtype=np.float32) + 0.5 - s / 2
        yy, xx = np.meshgrid(g, g, indexing="ij")
        a0 = bucket / 16.0 * 2 * np.pi * 0.25   # slow turn
        xr = xx * np.cos(a0) + yy * np.sin(a0)
        yr = -xx * np.sin(a0) + yy * np.cos(a0)
        ring_r = 14.0
        # four motes seated on the ring — large enough to read at a
        # glance; the vessel is furniture, not filigree
        body = np.zeros_like(xr)
        for k in range(4):
            ang = k / 4.0 * 2 * np.pi + 0.4
            mx, my = np.cos(ang) * ring_r, np.sin(ang) * ring_r
            d = np.hypot(xr - mx, yr - my) / 7.0
            body = np.maximum(body, np.clip(1.0 - d, 0.0, 1.0) ** 1.15)
        # the hoop itself — visible structure between the motes
        hoop = np.clip(1.0 - np.abs(np.hypot(xr, yr) - ring_r) / 3.0,
                       0.0, 1.0) ** 1.6 * 0.55
        # the hollow heart glimmers — the promise of the light it holds
        heart = np.clip(1.0 - np.hypot(xr, yr) / 8.5, 0.0, 1.0) ** 1.8 * 0.8
        halo = np.clip(1.0 - np.hypot(xx, yy) / (s / 2), 0.0, 1.0) ** 1.9 * 0.34
        cool = (0.62, 0.78, 1.0)
        warm = (1.0, 0.72, 0.42)
        wt = min(1.0, max(0.0, (warmth - 0.3) / 0.6))
        mote_rgb = tuple(cool[i] + (warm[i] - cool[i]) * wt for i in range(3))
        img = np.zeros((s, s, 4), np.float32)
        for mask, rgb in ((hoop, (0.55, 0.62, 0.85)),
                          (body, mote_rgb),
                          (heart, (0.95, 0.9, 1.0))):
            img[..., 0] = np.maximum(img[..., 0], rgb[2] * 255.0 * mask)
            img[..., 1] = np.maximum(img[..., 1], rgb[1] * 255.0 * mask)
            img[..., 2] = np.maximum(img[..., 2], rgb[0] * 255.0 * mask)
        a = np.clip(body + hoop + heart + halo, 0.0, 1.0)
        img[..., 3] = a * 255.0
        img[..., :3] = img[..., :3] * (img[..., 3:4] / 255.0)
        return img.astype(np.uint8)

    def _chime_sprite(self, bucket, warmth):
        """The chime column: three orbs hung in a still vertical line,
        widest at the top — a little tower that reads as something
        meant to ring."""
        s = 64
        g = np.arange(s, dtype=np.float32) + 0.5 - s / 2
        yy, xx = np.meshgrid(g, g, indexing="ij")
        body = np.zeros_like(xx)
        core = np.zeros_like(xx)
        for oy, r in ((-13.0, 8.5), (0.0, 7.0), (12.0, 5.6)):
            # struck bells, not beads: wider than tall, so the column
            # reads as something meant to sound
            d = np.hypot(xx / 1.45, (yy - oy) / 0.95) / r
            body = np.maximum(body, np.clip(1.0 - d, 0.0, 1.0) ** 1.1)
            # a hot heart in every bell — the struck-metal read
            dc = np.hypot(xx / 1.3, (yy - oy) / 0.9) / (r * 0.5)
            core = np.maximum(core, np.clip(1.0 - dc, 0.0, 1.0) ** 1.3)
        # the thread tying them — a faint vertical line
        thread = np.clip(1.0 - np.abs(xx) / 1.6, 0.0, 1.0) * \
            np.clip(1.0 - np.abs(yy) / 17.0, 0.0, 1.0) * 0.45
        halo = np.clip(1.0 - np.hypot(xx, yy) / (s / 2), 0.0, 1.0) ** 1.9 * 0.34
        cool = (0.62, 0.72, 1.0)
        warm = (1.0, 0.66, 0.30)
        wt = min(1.0, max(0.0, (warmth - 0.4) / 0.55))
        orb_rgb = tuple(cool[i] + (warm[i] - cool[i]) * wt for i in range(3))
        img = np.zeros((s, s, 4), np.float32)
        core_rgb = tuple(min(1.0, c + 0.35) for c in orb_rgb)
        for mask, rgb in ((thread, (0.6, 0.65, 0.85)), (body, orb_rgb),
                          (core, core_rgb)):
            img[..., 0] = np.maximum(img[..., 0], rgb[2] * 255.0 * mask)
            img[..., 1] = np.maximum(img[..., 1], rgb[1] * 255.0 * mask)
            img[..., 2] = np.maximum(img[..., 2], rgb[0] * 255.0 * mask)
        a = np.clip(body + core * 0.9 + thread + halo, 0.0, 1.0)
        img[..., 3] = a * 255.0
        img[..., :3] = img[..., :3] * (img[..., 3:4] / 255.0)
        return img.astype(np.uint8)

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
    def _invention_fx(self, frame, ix, iy, desc, fx, now):
        """Effect channels, drawn. Every effect reads its precomputed
        intensities — the renderer owns no clocks or state machines."""
        import math as _m
        if "flash" in fx or "cloud" in fx:
            # a weather invention answers through the same sprites the
            # legacy loose-piece path uses — composition tints them
            cloud_a = float(fx.get("cloud", 0.0))
            flash_a = float(fx.get("flash", 0.0))
            if cloud_a > 0.01:
                cspr = self._cloud_sprite()
                cs = cspr.shape[0]
                _composite(frame, cspr,
                           int(ix - cs / 2), int(iy - 52 - cs / 2),
                           alpha=cloud_a * 0.95)
            if flash_a > 0.01:
                bspr = self._bolt_sprite()
                bs = bspr.shape[0]
                _composite(frame, bspr,
                           int(ix - bs / 2 + 6), int(iy - 44 - bs / 2),
                           alpha=min(1.0, flash_a * 1.6))
                ring = self._mote_sprite(30, (1.0, 0.95, 0.7))
                _composite(frame, ring, int(ix - 15 + 6),
                           int(iy - 44 - 15), alpha=flash_a * 0.55)
        glow = float(fx.get("glow", 0.0))
        if glow > 0.02:
            # the constellation: the vessel's motif redrawn in slow
            # drifting light above it. Points breathe in sequence along
            # the contour — the line reads as drawn, not scattered.
            motif = desc.get("motif") or {}
            pts = motif_points(motif.get("type", "arc"),
                               contour=desc.get("motif_pts"))
            speed = float(fx.get("speed", 1.0))
            size = float(fx.get("size", 1.0))
            warmth = float(fx.get("warmth", 0.3))
            scale = 34.0 * size
            phase = now * 0.7 * speed
            cool = (0.65, 0.8, 1.0)
            warm = (1.0, 0.78, 0.45)
            wt = min(1.0, max(0.0, (warmth - 0.3) / 0.5))
            rgb = tuple(cool[i] + (warm[i] - cool[i]) * wt for i in range(3))
            n = len(pts)
            for k, (ux, uy) in enumerate(pts):
                # slow orbital drift around the motif's home position,
                # sequenced so the contour shimmer-travels
                wob = phase + k * 0.45
                px = ix + (ux - 0.5) * scale + _m.sin(wob) * 2.2
                py = iy - 40.0 + (uy - 0.5) * scale * 0.72 + \
                    _m.cos(wob * 0.8) * 1.8
                breathe = 0.45 + 0.55 * (0.5 + 0.5 * _m.sin(
                    phase * 1.7 - k * (6.28 / max(4, n))))
                mote = self._mote_sprite(9, rgb)
                _composite(frame, mote, int(px - 4), int(py - 4),
                           alpha=glow * breathe * 0.85)
        ripple = float(fx.get("ripple", 0.0))
        if ripple > 0.01:
            warmth = float(fx.get("warmth", 0.4))
            cool = (0.7, 0.8, 1.0)
            warm = (1.0, 0.72, 0.4)
            wt = min(1.0, max(0.0, (warmth - 0.4) / 0.5))
            rgb = tuple(cool[i] + (warm[i] - cool[i]) * wt for i in range(3))
            prog = 1.0 - ripple          # 0 at strike, 1 at fade
            for ring_i in range(3):
                rr = 14.0 + (prog + ring_i * 0.33) * 46.0
                rr = min(rr, 60.0)
                fade = max(0.0, ripple - ring_i * 0.22)
                if fade <= 0.0:
                    continue
                ring = self._mote_sprite(int(rr * 2), rgb)
                rs = ring.shape[0]
                _composite(frame, ring, int(ix - rs / 2),
                           int(iy - rs / 2), alpha=fade * 0.3)

    def render_actors(self, frame, dt, actors, ox=0., oy=0.):
        """Draw just these bodies into an existing BGRA scene."""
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

    def render_into(self, frame, dt, *, origin, pieces=(), spark=None,
                    actors=(), bursts=(), now=0.0, fx=None,
                    inventions=(), keepsakes=(), ceremony=None,
                    tools=(), outcrops=(), lesson=None):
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
        # ---- outcrops first: they are the wall itself, everything
        # else in the room stands before them
        for o in outcrops:
            spr = self._outcrop_sprite(o.yield_kind, o.integrity,
                                       getattr(o, "size", 1.0))
            s = spr.shape[0]
            _composite(frame, spr, int(o.x - s / 2), int(o.y - s / 2),
                       alpha=1.0)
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
        # ---- inventions: assembled wholes, then their answers
        for desc in inventions:
            spr = self._invention_sprite(desc)
            s = spr.shape[0]
            ix, iy = float(desc.get("x", 0.0)), float(desc.get("y", 0.0))
            _composite(frame, spr, int(ix - s / 2), int(iy - s / 2))
            ifx = desc.get("fx") or {}
            self._invention_fx(frame, ix, iy, desc, ifx, now)

        # ---- keepsakes: small memory objects resting where they were
        # pressed, their painted points drifting faintly inside
        for desc in keepsakes:
            spr = self._keepsake_sprite(desc)
            s = spr.shape[0]
            kx, ky = float(desc.get("x", 0.0)), float(desc.get("y", 0.0))
            arrive = float((desc.get("fx") or {}).get("arrive", 1.0))
            if arrive <= 0.01:
                continue
            _composite(frame, spr, int(kx - s / 2), int(ky - s / 2),
                       alpha=arrive)
            self._keepsake_lights(frame, kx, ky, desc, now)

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
        # Two traces of actual travel, kept only while the gesture is live.
        if lesson is not None:
            for points, color, alpha in (
                (lesson.teacher_path, (.80, .71, 1.), .60 if lesson.zi_path else .92),
                (lesson.zi_path, (.44, 1., .87), .94),
            ):
                if not points:
                    continue
                mote = self._mote_sprite(10, color)
                last = None
                for x, y in points:
                    if last is None or math.hypot(x-last[0], y-last[1]) >= 6:
                        _composite(frame, mote, round(x-ox)-5, round(y-oy)-5, alpha=alpha)
                        last = x, y
        # ---- tools
        for tl in tools:
            spr = self._tool_sprite(tl.kind, tl.rot)
            s = spr.shape[0]
            _composite(frame, spr, int(tl.x - s / 2), int(tl.y - s / 2),
                       alpha=1.0)
        # ---- descending spark mote (desktop coords -> den-local)
        if spark is not None:
            sx, sy = int(spark[0] - ox), int(spark[1] - oy)
            s = self._spark_sprite.shape[0]
            _composite(frame, self._spark_sprite, sx - s // 2, sy - s // 2)
        # ---- actors
        self.render_actors(frame, dt, actors, ox, oy)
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
        # ---- the transformation cocoon: attention narrows (the whole
        # room dims), light-motes gather or open, and at the heart a
        # bloom in the branch's hue. Drawn last of the room: nothing
        # in the den outshines a becoming.
        if ceremony is not None:
            try:
                dim = float(ceremony.get("dim", 0.0))
                if dim > 0.0:
                    frame[..., :3] = (frame[..., :3].astype(np.float32)
                                      * (1.0 - dim)).astype(np.uint8)
                hue = ceremony.get("hue") or (1.0, 0.9, 0.65)
                lx = float(ceremony.get("x", 0.0))
                ly = float(ceremony.get("y", 0.0))
                bloom = float(ceremony.get("bloom", 0.0))
                ring_r = float(ceremony.get("ring", 1.0))
                outward = float(ceremony.get("outward", 0.0))
                u = float(ceremony.get("u", 0.0))
                if bloom > 0.01:
                    core = self._mote_sprite(int(90 + 60 * bloom), hue)
                    cs = core.shape[0]
                    _composite(frame, core, int(lx - cs / 2),
                               int(ly - cs / 2), alpha=0.85 * bloom)
                # the ring: twelve motes converging (swaddle) or
                # opening outward (emergence), each a little breath
                n_motes = 12
                base_rad = 110.0 * ring_r + 18.0
                for k in range(n_motes):
                    ang = k / n_motes * 2 * np.pi + self.t * 0.35
                    wob = 1.0 + 0.08 * np.sin(self.t * 2.1 + k * 1.7)
                    rad = base_rad * wob
                    px = int(lx + np.cos(ang) * rad)
                    py = int(ly + np.sin(ang) * rad)
                    fade = 1.0 - outward * 0.9
                    mote = self._mote_sprite(14, hue)
                    _composite(frame, mote, px - 7, py - 7,
                               alpha=max(0.0, 0.75 * u * fade))
            except Exception:
                pass
