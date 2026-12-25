"""VITATRIX Phase 4 visual evidence: base form vs evolved form per
species — the render gate. Each pair must read as the same animal
deepened, never a different creature, and the evolution must be
visible at arm's length at 100% scale.

    python tools/evolution_sheet.py [out.png]
"""

import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, ".")

from diffy.creature.species import SPECIES, apply_species_baseline
from diffy.evolution.forms import (BRANCHES, apply_branch_baseline,
                                   compose_silhouette, branch_spec)
from diffy.render.rasterizer import Rasterizer
from diffy.sim.body import BodyParams
from diffy.sim.brain import Params
from diffy.sim.region import Rect, Region
from diffy.sim.world import Sim

W = 280
OUT = sys.argv[1] if len(sys.argv) > 1 else "docs/vitatrix_evolution_sheet.png"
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


def render_form(species_key, branch):
    """One tile: the species either base (branch None) or evolved."""
    spec = SPECIES[species_key]
    p = neutral_params()
    apply_species_baseline(p, species_key)
    sil = dict(spec["silhouette"])
    theme = spec["theme"]
    if branch:
        bspec = branch_spec(branch)
        apply_branch_baseline(p, branch)
        sil = compose_silhouette(sil, branch)
        theme = bspec.get("theme", theme)
    bp = body_params(sil["n_outer"], sil.get("size_bias", 1.0),
                     sil.get("ring_ratio", 1.13))
    sim = Sim(REGION, p, body_params=bp, center=(1280, 720), seed=8)
    rast = Rasterizer(W, theme=theme, effects=2)
    import math
    for i in range(120 * 3):
        t = i / 120.0
        cx = 1280 + 200 * math.cos(t * 0.5)
        cy = 720 + 140 * math.sin(t * 0.4)
        sim.feed_cursor((cx, cy))
        sim.step(1 / 120.0)
    frame = np.zeros((W, W, 4), np.uint8)
    snap = sim.snapshot()
    c = snap["center"]
    origin = (c[0] - W / 2, c[1] - W / 2)
    rast.render(frame, snap, origin, dt=0.5)
    img = Image.fromarray(frame[:, :, [2, 1, 0]], "RGB").convert("RGBA")
    alpha = Image.fromarray(frame[:, :, 3], "L")
    img.putalpha(alpha)
    bg = Image.new("RGBA", (W, W), (13, 13, 24, 255))
    bg.alpha_composite(img)
    return bg


def main():
    tiles = []
    labels = []
    for species in ("que", "piv", "glim"):
        branch = [k for k, v in BRANCHES.items()
                  if v["species"] == species][0]
        tiles.append(render_form(species, None))
        labels.append(species)
        tiles.append(render_form(species, branch))
        labels.append(BRANCHES[branch]["name"])
    sheet = Image.new("RGBA", (W * len(tiles), W + 30), (8, 8, 16, 255))
    d = ImageDraw.Draw(sheet)
    for i, (t, lab) in enumerate(zip(tiles, labels)):
        sheet.alpha_composite(t, (i * W, 0))
        d.text((i * W + 8, W + 8), lab, fill=(180, 180, 200, 255))
    sheet.convert("RGB").save(OUT)
    print("sheet saved:", OUT)


if __name__ == "__main__":
    main()
