"""VITATRIX Phase 1 visual evidence: the three species, side by side.

Renders each species' silhouette (ring geometry, palette affinity) in
the same pose sequence as a contact sheet — the arm's-length
distinctness check the directive demands: species must read as
different animals before any color, at 100% scale.

    python tools/species_contact_sheet.py [out.png]
"""

import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, ".")

from diffy.creature.species import SPECIES, apply_species_baseline
from diffy.render.rasterizer import Rasterizer
from diffy.sim.body import BodyParams
from diffy.sim.brain import Params
from diffy.sim.region import Rect, Region
from diffy.sim.world import Sim

W = 320                        # per-tile frame, 100% creature scale
POSES = 3                      # frames per species — rest, motion, expression
OUT = sys.argv[1] if len(sys.argv) > 1 else "docs/vitatrix_species_sheet.png"

REGION = Region([Rect(0, 0, 2560, 1440)])


def neutral_params():
    return Params(activity=0.6, curiosity=0.5, shyness=0.3,
                  expressiveness=0.6, preferred_distance=150.0,
                  interest_radius=300.0, scare_radius=100.0,
                  rest_after_idle=30.0, maneuver_cooldown=6.0)


def body_params(n_outer, size_bias=1.0, ring_ratio=1.13):
    base = 31.0
    return BodyParams(
        n_outer=n_outer,
        ring_radius=base * ring_ratio * size_bias,
        core_radius=base * 0.65 * size_bias,
        outer_radius=base * 0.48 * size_bias)


def render_species(key):
    """One column: POSES frames of the species at creature scale."""
    spec = SPECIES[key]
    tiles = []
    for pose in range(POSES):
        p = neutral_params()
        apply_species_baseline(p, key)
        sil = spec["silhouette"]
        bp = body_params(sil["n_outer"], sil.get("size_bias", 1.0),
                         sil.get("ring_ratio", 1.13))
        sim = Sim(REGION, p, body_params=bp, center=(1280, 720),
                  seed=5 + pose)
        rast = Rasterizer(W, theme=spec["theme"], effects=2)
        frame = np.zeros((W, W, 4), np.uint8)
        # settle into a natural pose — the same scripted moment for all
        # three so the comparison is silhouette, not choreography
        import math
        for i in range(120 * (pose + 2)):
            t = i / 120.0
            cx = 1280 + 200 * math.cos(t * 0.5)
            cy = 720 + 140 * math.sin(t * 0.4)
            sim.feed_cursor((cx, cy))
            sim.step(1 / 120.0)
        snap = sim.snapshot()
        c = snap["center"]
        origin = (c[0] - W / 2, c[1] - W / 2)
        rast.render(frame, snap, origin, dt=0.5)
        img = Image.fromarray(frame[:, :, [2, 1, 0]], "RGB").convert("RGBA")
        alpha = Image.fromarray(frame[:, :, 3], "L")
        img.putalpha(alpha)
        # composite over the nest's deep-space background
        bg = Image.new("RGBA", (W, W), (13, 13, 24, 255))
        bg.alpha_composite(img)
        tiles.append((bg.convert("RGB"), snap["state"]))
    return tiles


def main():
    keys = list(SPECIES)
    label_h = 34
    sheet = Image.new("RGB", (W * len(keys), (W + label_h) * POSES + label_h),
                      (13, 13, 24))
    draw = ImageDraw.Draw(sheet)
    for col, key in enumerate(keys):
        spec = SPECIES[key]
        draw.text((W * col + 12, 8),
                  ("%s - %s" % (spec["name"], spec["blurb"])).encode(
                      "ascii", "replace").decode(),
                  fill=(200, 200, 220))
        tiles = render_species(key)
        for row, (img, state) in enumerate(tiles):
            sheet.paste(img, (W * col, label_h + row * (W + label_h)))
            draw.text((W * col + 12, label_h + row * (W + label_h) + W + 8),
                      state.lower(), fill=(110, 110, 140))
    sheet.save(OUT)
    print("species contact sheet -> %s (%dx%d)" % (OUT, sheet.width, sheet.height))


if __name__ == "__main__":
    main()
