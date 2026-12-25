"""Visual qualification sheet for the invention grammar.

Renders each blueprint idle and mid-effect, plus material pieces,
into one contact sheet — the arm's-length test for amendment 6.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from diffy.den.render import DenRenderer, motif_points

TILE = 150
COLS = 4


def tile_with(descs, now=10.0, pieces=(), fx=None):
    r = DenRenderer(TILE, TILE)
    frame = np.zeros((TILE, TILE, 4), np.uint8)
    centered = []
    for d in descs:
        dd = dict(d)
        dd["x"], dd["y"] = TILE * 0.5, TILE * 0.62
        centered.append(dd)
    ps = []
    for kind, fx_, fy_ in pieces:
        class P:
            pass
        p = P()
        p.kind, p.rot, p.group = kind, 0.6, 0
        p.x, p.y = TILE * fx_, TILE * fy_
        ps.append(p)
    r.render_into(frame, 1 / 60, origin=(0, 0), pieces=ps,
                  now=now, fx=fx, inventions=centered)
    return frame


def weather_desc(fx=None, params=None):
    return {"x": 0, "y": 0, "rot": 0.0, "bp": "weather_machine",
            "materials": {"shard": 2, "ember": 1},
            "params": params or {"warmth": 0.35, "pale": 0.4},
            "motif": {"type": "arc", "key": None}, "motif_pts": None,
            "fx": fx or {}}


def vessel_desc(fx=None, motif=None, contour=None):
    return {"x": 0, "y": 0, "rot": 0.0, "bp": "constellation_vessel",
            "materials": {"shard": 2, "silk": 2},
            "params": {"warmth": 0.5, "speed": 1.0, "size": 1.1},
            "motif": motif or {"type": "spiral", "key": None},
            "motif_pts": contour,
            "fx": fx or {}}


def chime_desc(fx=None):
    return {"x": 0, "y": 0, "rot": 0.0, "bp": "chime_column",
            "materials": {"ember": 2, "shard": 1},
            "params": {"warmth": 0.8, "decay": 1.2},
            "motif": {"type": "lattice", "key": None}, "motif_pts": None,
            "fx": fx or {}}


def main():
    # a hand-drawn-ish contour: the owner's sweeping spiral gesture
    contour = motif_points("spiral", n=16)
    tiles = [
        # row 1: the materials
        tile_with([], pieces=[("shard", 0.3, 0.4), ("ember", 0.5, 0.4),
                              ("silk", 0.7, 0.4)]),
        tile_with([weather_desc()]),
        tile_with([vessel_desc()]),
        tile_with([chime_desc()]),
        # row 2: the answers
        tile_with([weather_desc(fx={"flash": 0.9, "cloud": 0.7})]),
        tile_with([vessel_desc(fx={"glow": 0.85, "drift": 3.0,
                                   "warmth": 0.5, "speed": 1.0,
                                   "size": 1.1})], now=3.0),
        tile_with([vessel_desc(fx={"glow": 0.85, "drift": 3.0,
                                   "warmth": 0.5, "speed": 1.0,
                                   "size": 1.1},
                               motif={"type": "traded", "key": "m_x"},
                               contour=contour)], now=3.0),
        tile_with([chime_desc(fx={"ripple": 0.6, "warmth": 0.8,
                                  "decay": 1.2})]),
    ]
    rows = (len(tiles) + COLS - 1) // COLS
    sheet = np.zeros((rows * TILE, COLS * TILE, 4), np.uint8)
    sheet[..., 3] = 255
    for i, t in enumerate(tiles):
        r, c = divmod(i, COLS)
        sheet[r * TILE:(r + 1) * TILE, c * TILE:(c + 1) * TILE] = t
    # to png via PIL if available else raw save through diffy's util
    try:
        from PIL import Image
        bgra = sheet[..., [2, 1, 0, 3]]
        Image.fromarray(bgra, "RGBA").save("docs/vitatrix_inventions_sheet.png")
        print("sheet saved docs/vitatrix_inventions_sheet.png",
              sheet.shape)
    except ImportError:
        np.save("docs/_inventions_sheet.npy", sheet)
        print("PIL missing — npy saved")


if __name__ == "__main__":
    main()
