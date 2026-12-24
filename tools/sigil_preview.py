"""Render every impression sigil to a PNG grid for visual review.

python tools/sigil_preview.py [out.png] [--age 0.4] [--hot]
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diffy.impressions import Glass, composite_blooms, _KIND  # noqa: E402

KINDS = list(_KIND)
OUT = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") \
    else "sigils.png"
HOT = "--hot" in sys.argv
AGE = 0.4 if "--young" in sys.argv else 6.0
BG = 200 if "--light" in sys.argv else 12     # bright desktop check


def main():
    cell = 340
    cols = 4
    rows = (len(KINDS) + 1 + cols - 1) // cols
    W, H = cols * cell, rows * cell
    frame = np.zeros((H, W, 4), np.uint8)
    frame[..., 0] = BG                        # BGRA
    frame[..., 1] = max(0, BG - 14)
    frame[..., 2] = max(0, BG - 30)
    frame[..., 3] = 255

    g = Glass()
    for i, kind in enumerate(KINDS):
        r, c = divmod(i, cols)
        x, y = c * cell + cell // 2, r * cell + cell // 2
        g.press_difference(
            category=kind, action="journal", score=0.8,
            fact=kind, signature="preview:" + kind,
            pos=(x, y), t=0.0)
    # and a constellation for completeness
    r, c = divmod(len(KINDS), cols)
    g.press_constellation(
        (c * cell + cell // 2, r * cell + cell // 2), 0.0,
        fact="dream", signature="preview:dream")
    g.now = AGE
    if HOT:
        # attend the sundial — alive at every preview age — so its
        # wake state (and its neighbors' falloff) is visible
        pick = next((it for it in g.items if it.kind == "long_dwell"),
                    g.items[0])
        g.set_attention((pick.x, pick.y))
    blooms = g.snapshot()["blooms"]
    composite_blooms(frame, (0, 0), blooms)

    try:
        from PIL import Image
        Image.fromarray(frame[..., [2, 1, 0, 3]], "RGBA").save(OUT)
    except ImportError:
        # raw BGRA dump — view with: ImageMagick, or convert later
        frame.tofile(OUT + ".bgra")
        print("no PIL; wrote raw bgra")
        return
    print(f"wrote {OUT} ({W}x{H}), {len(blooms)} marks, age={AGE}, hot={HOT}")


if __name__ == "__main__":
    main()
