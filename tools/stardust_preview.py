"""Offscreen Stardust contact sheet: every emotion's burst + trail +
residue + constellation over dark (#101018) and light (#F2F2F2)
backgrounds -> docs/shots/stardust_sheet.png

    python tools/stardust_preview.py [out.png]

Each row is a per-pixel MAX over the simulated frames, so every
particle shows at its peak brightness without additive blowout.
Tools/ may use PIL; diffy/ itself never does.
"""

from __future__ import annotations

import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, ".")
from diffy.stardust import StardustEngine

EMOTIONS = ["anticipation", "satisfaction", "confusion", "rest",
            "wonder", "discovery", "investigation", "excitement"]

ROW_H = 120
PANEL_W = 700
MARGIN = 12
LABEL_W = 110
DARK = (16, 16, 24)      # #101018
LIGHT = (242, 242, 242)  # #F2F2F2


def _snap(cx, cy, vx, vy, t):
    return {"center": np.array([cx, cy], np.float32),
            "vel": np.tile(np.array([vx, vy], np.float32), (13, 1)),
            "speed": float(np.hypot(vx, vy)), "state": "PERFORM", "t": t}


def _peak_compose(panel_rgb, dev, frame, bg):
    """Composite frame over the flat background, then keep whichever
    pixel deviates most from the background so far — a
    time-integrated peak view that works on dark AND light panels."""
    a = frame[..., 3:4].astype(np.float32) * (1.0 / 255.0)
    lit = frame[..., 2::-1].astype(np.float32) + bg * (1.0 - a)
    d = np.abs(lit - bg).sum(axis=2)
    m = d > dev
    dev[m] = d[m]
    panel_rgb[m] = lit[m].astype(np.uint8)


def _row(panel, y0, emotion, bg):
    """One emotion row: burst (left), trail arc (mid-left), residue
    (mid-right), constellation (right)."""
    eng = StardustEngine(
        lambda: {"quality": "balanced", "density": 1.0,
                 "size": 1.35, "glow": 1.2},
        seed=hash(emotion) % 997)
    eng.set_activity(emotion, 1.0)
    oy = float(y0)
    cy = oy + ROW_H * 0.55
    dt = 1.0 / 60.0
    frame = np.zeros((ROW_H, PANEL_W, 4), np.uint8)
    dev = np.zeros((ROW_H, PANEL_W), np.float32)

    eng.burst(emotion, (LABEL_W + 70.0, cy), 1.0, 1.0)
    eng.residue((LABEL_W + 330, y0 + 35, 120, 55), emotion, 0.9)
    eng.constellation([(LABEL_W + 480.0, oy + 70.0),
                       (LABEL_W + 550.0, oy + 30.0),
                       (LABEL_W + 620.0, oy + 65.0)],
                      [0.8, 0.7, 0.6])
    # curved dash across the middle of the row (~320 px/s)
    cx0, cx1 = LABEL_W + 155.0, LABEL_W + 310.0
    n = 30
    for i in range(n):
        t = i * dt
        f = i / (n - 1.0)
        cx = cx0 + (cx1 - cx0) * f
        yy = cy - 24.0 * np.sin(f * np.pi)
        vx = (cx1 - cx0) / (n * dt)
        vy = -24.0 * np.pi * np.cos(f * np.pi) / (n * dt)
        eng.step(dt, _snap(cx, yy, vx, vy, t))
        if eng.render_into(frame, (0.0, oy)):
            _peak_compose(panel[y0:y0 + ROW_H], dev, frame, bg)
            frame[:] = 0
    # let residue/constellation drift a moment longer, then peak
    for i in range(18):
        t = (n + i) * dt
        eng.step(dt, _snap(cx1, cy, 0.0, 0.0, t))
        if eng.render_into(frame, (0.0, oy)):
            _peak_compose(panel[y0:y0 + ROW_H], dev, frame, bg)
            frame[:] = 0


def _panel(bg):
    h = MARGIN * 2 + ROW_H * len(EMOTIONS)
    panel = np.empty((h, PANEL_W, 3), np.uint8)
    panel[:] = bg
    bga = np.asarray(bg, np.float32)[None, None, :]
    for r, emo in enumerate(EMOTIONS):
        _row(panel, MARGIN + r * ROW_H, emo, bga)
    return panel


def main(out="docs/shots/stardust_sheet.png"):
    dark = _panel(DARK)
    light = _panel(LIGHT)
    gap = 24
    h = dark.shape[0] + MARGIN * 2
    w = PANEL_W * 2 + gap + MARGIN * 2
    sheet = np.empty((h, w, 3), np.uint8)
    sheet[:] = (28, 28, 34)
    sheet[MARGIN:MARGIN + dark.shape[0], MARGIN:MARGIN + PANEL_W] = dark
    x2 = MARGIN + PANEL_W + gap
    sheet[MARGIN:MARGIN + light.shape[0], x2:x2 + PANEL_W] = light
    img = Image.fromarray(sheet)
    d = ImageDraw.Draw(img)
    for r, emo in enumerate(EMOTIONS):
        y = MARGIN + r * ROW_H + 4
        d.text((MARGIN + 6, y), emo, fill=(160, 160, 170))
        d.text((x2 + 6, y), emo, fill=(90, 90, 100))
    d.text((MARGIN + 6, 2), "stardust — dark #101018",
           fill=(140, 140, 150))
    d.text((x2 + 6, 2), "stardust — light #F2F2F2",
           fill=(140, 140, 150))
    img.save(out)
    print("wrote", out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else
         "docs/shots/stardust_sheet.png")
