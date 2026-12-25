"""Keepsake contact sheet — the visual qualification for memory objects.

One tile per form, at real den scale, glow fed: the contour keepsake
(a traded line), rings (homecoming), scatter (discovery), sundial
(game session). Arm's-length honesty: does a memory object read as
a small warm thing worth finding?
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from diffy.den.keepsake import Keepsake
from diffy.den.painting import paint
from diffy.den.render import DenRenderer

W, H = 560, 420


def tile(entry, treasury_pts=None, glow=0.85):
    tex = paint(entry, treasury_pts=treasury_pts)
    k = Keepsake("k", {"kind": entry["kind"], "entry_id": entry["id"],
                       "t": entry.get("t", 0.0)},
                 tex, W / 2, H / 2, born=1.0)
    k.glow = glow
    r = DenRenderer(W, H)
    frame = np.zeros((H, W, 4), np.uint8)
    fx = k.fx(30.0)
    fx["arrive"] = 1.0
    r.render_into(frame, 1 / 60.0, origin=(0, 0), now=30.0,
                  keepsakes=[{"x": k.x, "y": k.y, "fx": fx}])
    return frame


def main():
    contour = [[0.1, 0.5], [0.2, 0.3], [0.4, 0.2], [0.6, 0.35],
               [0.8, 0.6], [0.7, 0.8], [0.5, 0.85], [0.3, 0.75]]
    tiles = [
        ("contour (duet)", tile({"id": 1, "kind": "duet", "sig": "a",
                                 "t": 1.0, "tier": "episode", "refs": {}},
                                treasury_pts=contour)),
        ("rings (homecoming)", tile({"id": 2, "kind": "homecoming",
                                     "sig": "b", "t": 1.0,
                                     "tier": "episode", "refs": {}})),
        ("scatter (discovery)", tile({"id": 3, "kind": "discovery",
                                      "sig": "c", "t": 1.0,
                                      "tier": "milestone",
                                      "refs": {"first": True}})),
        ("sundial (game)", tile({"id": 4, "kind": "game_session",
                                 "sig": "d", "t": 1.0, "tier": "episode",
                                 "refs": {"minutes": 90}})),
        ("rings, another life", tile({"id": 5, "kind": "homecoming",
                                      "sig": "e", "t": 1.0,
                                      "tier": "episode", "refs": {}})),
        ("unlit (empty room)", tile({"id": 2, "kind": "homecoming",
                                     "sig": "b", "t": 1.0,
                                     "tier": "episode", "refs": {}},
                                    glow=0.0)),
    ]
    cols = 3
    rows = 2
    sheet = np.zeros((rows * H // 2, cols * W // 2, 4), np.uint8)
    sheet[..., 3] = 255
    for i, (name, fr) in enumerate(tiles):
        small = fr[::2, ::2]
        r_, c = divmod(i, cols)
        sheet[r_ * H // 2:(r_ + 1) * H // 2,
              c * W // 2:(c + 1) * W // 2] = small
        print("tile:", name)
    from PIL import Image
    Image.fromarray(sheet[..., [2, 1, 0, 3]], "RGBA").save(
        "docs/vitatrix_keepsakes_sheet.png")
    print("saved docs/vitatrix_keepsakes_sheet.png", sheet.shape)


if __name__ == "__main__":
    main()
