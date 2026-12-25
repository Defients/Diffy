"""The making, framed — visual qualification for the build beat.

Renders a filmstrip of a constellation vessel being built: loose
bench, mid-gather, the snap burst, the first waking. Arm's-length
honesty about whether construction reads as a creature making
something.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from diffy.den.builder import BuildDirector
from diffy.den.objects import ToyWorld
from diffy.den.render import DenRenderer
from diffy.sim.region import Rect

W, H = 560, 420


class FakeBrain:
    t = 0.0
    state = None
    waypoint = None

    class regard:
        @staticmethod
        def notice(*a, **k):
            return True

    def attend(self, *a, **k):
        return True


def frame_of(toy, rect, now, extra_bursts=()):
    r = DenRenderer(W, H)
    frame = np.zeros((H, W, 4), np.uint8)
    inv_descs = []
    for inv in toy.inventions:
        inv_descs.append({
            "x": inv.x, "y": inv.y, "rot": inv.rot, "bp": inv.bp,
            "materials": inv.materials, "params": inv.params,
            "motif": inv.motif, "motif_pts": None,
            "fx": inv.fx(now)})
    pieces = toy.pieces
    r.render_into(frame, 1 / 60.0, origin=(0, 0), pieces=pieces,
                  now=now, inventions=inv_descs,
                  bursts=list(extra_bursts))
    return frame


def main():
    rect = Rect(0, 0, W, H)
    toy = ToyWorld(W, H)
    # a four-piece bench: the vessel's materials
    from diffy.den.objects import Piece
    toy.add_piece(Piece("silk_c", "silk", 300, 260, rot=1.2))
    plan = {"blueprint": "constellation_vessel",
            "materials": {"shard": 2, "silk": 2},
            "motif": {"type": "spiral", "key": None},
            "params": {"warmth": 0.5, "speed": 1.0, "size": 1.1},
            "created": {}}
    bd = BuildDirector(toy, rect, np.random.default_rng(5),
                       plan=plan, species="piv")
    brain = FakeBrain()

    frames = {}
    now = 0.0
    dt = 1 / 60.0
    captured = set()
    while not bd.finished and now < 60.0:
        now += dt
        bd.step(dt, now, brain)
        toy.step(dt, now=now)
        if bd.phase == "inspect" and "inspect" not in captured:
            captured.add("inspect")
            frames["1 inspect"] = frame_of(toy, rect, now)
        if bd.phase == "gather" and bd.t > 2.0 and "gather" not in captured:
            captured.add("gather")
            frames["2 gather"] = frame_of(toy, rect, now)
        if bd.snapped and "snap" not in captured:
            captured.add("snap")
            frames["3 the snap"] = frame_of(toy, rect, now,
                                            extra_bursts=[
                                                (toy.inventions[0].x,
                                                 toy.inventions[0].y, now)])
    # the waking: glow fed for a couple seconds of close company
    if toy.inventions:
        inv = toy.inventions[0]
        inv.glow = 0.85
        frames["4 the waking"] = frame_of(toy, rect, now + 2.0)

    tiles = list(frames.items())
    cols = 2
    rows = (len(tiles) + cols - 1) // cols
    sheet = np.zeros((rows * H // 2, cols * W // 2, 4), np.uint8)
    sheet[..., 3] = 255
    for i, (name, fr) in enumerate(tiles):
        small = fr[::2, ::2]           # half-scale tiles
        r_, c = divmod(i, cols)
        sheet[r_ * H // 2:(r_ + 1) * H // 2,
              c * W // 2:(c + 1) * W // 2] = small
        print("tile:", name)
    from PIL import Image
    Image.fromarray(sheet[..., [2, 1, 0, 3]], "RGBA").save(
        "docs/vitatrix_build_sheet.png")
    print("saved docs/vitatrix_build_sheet.png", sheet.shape)


if __name__ == "__main__":
    main()
