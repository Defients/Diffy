"""V1.2 evidence: creature rendered at multiple body scales + trail matching.

    python tools/size_shot.py [outdir]

Produces:
  size_ladder.png  — the creature at 50% / 100% / 150% / 200%
  trail_match.png  — trails following a 2x body vs a 0.6x body
"""

import sys
import numpy as np
from PIL import Image

sys.path.insert(0, ".")
from zwoop.sim.region import Region, Rect
from zwoop.sim.world import Sim
from zwoop.sim.brain import Params
from zwoop.render.rasterizer import Rasterizer
from zwoop.trails import TrailEngine, BUNDLED_PRESETS
from zwoop.trails.schema import default_trails_config
from zwoop.ui.trail_studio import generate_demo_snapshot

OUT = sys.argv[1] if len(sys.argv) > 1 else "docs/shots"
BG = np.array([13, 14, 24], np.uint8)


def composite(frame, bg=BG):
    """Premultiplied BGRA frame over a solid background -> RGB image."""
    a = frame[:, :, 3:4].astype(np.float32) / 255.0
    rgb = frame[:, :, [2, 1, 0]].astype(np.float32) + bg[None, None] * (1 - a)
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")


def size_ladder():
    """Same pose, four scales — proves geometry scales, not just the sprite."""
    region = Region([Rect(0, 0, 2560, 1440)])
    tiles = []
    for scale in (0.5, 1.0, 1.5, 2.0):
        sim = Sim(region, Params(size_scale=scale), seed=11)
        for _ in range(240):          # settle into a deformed pose
            sim.feed_cursor(None)
            sim.step(1 / 120.0)
        snap = sim.snapshot()
        sz = int(240 * scale)         # viewport tracks content
        sz += (-sz) % 4
        rast = Rasterizer(sz, theme="cosmos", effects=2)
        frame = np.zeros((sz, sz, 4), np.uint8)
        c = snap["center"]
        rast.render(frame, snap, (c[0] - sz / 2, c[1] - sz / 2), dt=0.05)
        tile = np.zeros((480, 480, 4), np.uint8)
        off = (480 - sz) // 2
        tile[off:off + sz, off:off + sz] = frame
        tiles.append(composite(tile))
    sheet = Image.new("RGB", (480 * 4 + 30, 480), (13, 14, 24))
    for i, t in enumerate(tiles):
        sheet.paste(t, (i * 490, 0))
    p = f"{OUT}/size_ladder.png"
    sheet.save(p)
    print("saved", p)


def trail_match():
    """Same path at body 2.0x vs 0.6x — trail widths must follow the body."""
    frames = []
    for bs in (2.0, 0.6):
        cfg = default_trails_config()
        cfg["active_preset"] = "nebula_silk"
        eng = TrailEngine(cfg)
        eng.match_body = True
        for i in range(90):
            t = i / 30.0
            snap = generate_demo_snapshot("swoop", t, w=560, h=360,
                                          body_radius=17.0)
            snap["size_scale"] = bs
            eng.step(1 / 30.0, snap)
        snap = generate_demo_snapshot("swoop", 3.0, w=560, h=360,
                                      body_radius=17.0)
        snap["size_scale"] = bs
        frame = np.zeros((360, 560, 4), np.uint8)
        eng.render_into(frame, (0, 0), snap)
        frames.append(composite(frame))
    sheet = Image.new("RGB", (560, 360 * 2 + 10), (13, 14, 24))
    sheet.paste(frames[0], (0, 0))
    sheet.paste(frames[1], (0, 370))
    p = f"{OUT}/trail_match.png"
    sheet.save(p)
    print("saved", p)


if __name__ == "__main__":
    import os
    os.makedirs(OUT, exist_ok=True)
    size_ladder()
    trail_match()
