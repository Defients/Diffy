"""Offscreen Den contact sheet: the meeting's beats and the settled
home, composited over a mock desktop so the translucency reads
honestly -> docs/shots/den_sheet.png

    python tools/den_preview.py [out.png]

Every frame is produced by the real headless pipeline — SceneDirector,
ToyWorld, DenRenderer, and the companion's own Rasterizer for the
home row. Nothing is drawn by hand. Tools/ may use PIL; diffy/ never
does.
"""

from __future__ import annotations

import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, ".")

from diffy.den.objects import ToyWorld
from diffy.den.render import DenRenderer, ACTOR_VIEW
from diffy.den.scene import SceneDirector
from diffy.sim.brain import Params
from diffy.sim.region import Rect, Region
from diffy.sim.world import Sim
from diffy.render.rasterizer import Rasterizer

H = 1.0 / 120.0
DT = 1.0 / 60.0
DW, DH = 560, 420                    # den size
PANEL_PAD = 10
LABEL_W = 92

# the den rect in a fictional desktop — the pipeline is desktop-space
RECT = Rect(1000, 500, 1000 + DW, 500 + DH)


def _mock_desktop(w, h):
    """A plausible desktop: wallpaper gradient + two dim window slabs —
    the den floor must read as a quiet place over real work."""
    img = np.zeros((h, w, 3), np.float32)
    yy = np.linspace(0, 1, h)[:, None]
    xx = np.linspace(0, 1, w)[None, :]
    img[..., 0] = 30 + 24 * xx + 12 * yy          # B
    img[..., 1] = 24 + 16 * xx                    # G
    img[..., 2] = 40 + 30 * (1 - xx)              # R
    # window slab 1 — a document-ish bright rectangle
    img[40:230, 60:330] = (200, 196, 188)
    img[40:230, 60:330:1] = img[40:230, 60:330] * 0.92
    # window slab 2 — a darker editor-ish rectangle
    img[120:340, 380:540] = (38, 40, 48)
    return img.astype(np.uint8)


def _composite_over(den_frame, desktop_rgb):
    """Premultiplied den frame over an opaque rgb desktop patch."""
    a = den_frame[..., 3:4].astype(np.float32) * (1.0 / 255.0)
    rgb = den_frame[..., 2::-1].astype(np.float32)      # BGRA -> RGB order
    out = rgb + desktop_rgb.astype(np.float32) * (1.0 - a)
    return np.clip(out, 0, 255).astype(np.uint8)


def _drive_scene(d, toy, seconds):
    for _ in range(int(seconds / DT)):
        d.step(DT)
        bodies = [(a.center[0] - RECT.left, a.center[1] - RECT.top,
                   float(a.sim.body.speed), 31.0)
                  for a in d.actors.values()]
        toy.step(DT, bodies=bodies)


def _frame(d, toy, renderer, dt=DT):
    w, h = DW, DH
    frame = np.zeros((h, w, 4), np.uint8)
    renderer.render_into(
        frame, dt, origin=(RECT.left, RECT.top),
        pieces=list(toy.pieces), spark=d.spark,
        actors=d.actor_snapshots(), bursts=d.bursts, now=d.t)
    return frame


def _home_frame(companion_sim, renderer, raster, toy):
    """The settled state: den floor + toy, and the resident composited
    the way the desktop compositor would — its own window above."""
    w, h = DW, DH
    frame = np.zeros((h, w, 4), np.uint8)
    renderer.render_into(frame, DT, origin=(RECT.left, RECT.top),
                         pieces=list(toy.pieces), spark=None,
                         actors=(), bursts=(), now=0.0)
    # the companion rides its own overlay — composite it over the floor
    snap = companion_sim.snapshot()
    cx, cy = snap["center"]
    vw = raster.size
    scratch = np.zeros((vw, vw, 4), np.uint8)
    raster.render(scratch, snap, (cx - vw / 2, cy - vw / 2), dt=DT)
    ox = int(cx - RECT.left - vw / 2)
    oy = int(cy - RECT.top - vw / 2)
    # simple paste with clipping (same math as the compositor)
    x0, y0 = max(0, ox), max(0, oy)
    x1, y1 = min(w, ox + vw), min(h, oy + vw)
    if x1 > x0 and y1 > y0:
        sub = scratch[y0 - oy:y0 - oy + (y1 - y0), x0 - ox:x0 - ox + (x1 - x0)]
        a = sub[..., 3:4].astype(np.float32) / 255.0
        dst = frame[y0:y1, x0:x1].astype(np.float32)
        rgb = sub[..., :3].astype(np.float32)
        out = rgb + dst[..., :3] * (1.0 - a)
        alpha = sub[..., 3:4].astype(np.float32) + dst[..., 3:4] * (1.0 - a)
        frame[y0:y1, x0:x1, :3] = np.clip(out, 0, 255).astype(np.uint8)
        frame[y0:y1, x0:x1, 3:4] = np.clip(alpha, 0, 255).astype(np.uint8)
    return frame


BEATS = [("drift", "the three drift"), ("spark_in", "a spark lands"),
         ("react", "Que bats it"), ("examine", "Piv examines"),
         ("flourish", "Glim's flourish"), ("caught", "caught")]


def main(out_path="docs/shots/den_sheet.png"):
    rows = []
    desktop = _mock_desktop(DW, DH)

    # ---- the meeting: one continuous scene, frames lifted at each beat
    toy = ToyWorld(DW, DH)
    d = SceneDirector(RECT, toy)
    renderer = DenRenderer(DW, DH)
    caught = {name: None for name, _label in BEATS}
    for _ in range(int(30 / DT)):
        d.step(DT)
        bodies = [(a.center[0] - RECT.left, a.center[1] - RECT.top,
                   float(a.sim.body.speed), 31.0)
                  for a in d.actors.values()]
        toy.step(DT, bodies=bodies)
        if d.phase in caught and caught[d.phase] is None:
            # let mid-beat settle in: snap a beat slightly after entry
            caught[d.phase] = d.t + (0.45 if d.phase != "caught" else 0.18)
        for name in list(caught):
            if isinstance(caught[name], float) and d.t >= caught[name]:
                caught[name] = _frame(d, toy, renderer).copy()
        if all(isinstance(v, np.ndarray) for v in caught.values()):
            break
    labels = dict(BEATS)
    for name, _ in BEATS:
        f = caught[name]
        if isinstance(f, np.ndarray):
            rows.append((labels[name], _composite_over(f, desktop)))

    # ---- home: the resident + the toy it has been nosing around
    union = Region([Rect(0, 0, 2560, 1440)])
    sim = Sim(union, seed=11,
              center=(RECT.cx - 60, RECT.cy + 40))
    # cage the region — the post-morph world
    den_region = Region([RECT])
    sim.region = den_region
    sim.brain.region = den_region
    raster = Rasterizer(176, theme="arctic", effects=2, opacity=0.94)
    toy2 = ToyWorld(DW, DH)
    toy2.add_piece(type(toy2.pieces[0])("spark", "spark", DW * 0.5,
                                        DH * 0.55, rot=1.1))
    r2 = DenRenderer(DW, DH)
    for _ in range(int(5 / DT)):
        sim.step(H)
        sim.step(H)
        c = sim.body.center
        toy2.step(DT, body_local=(c[0] - RECT.left, c[1] - RECT.top),
                  body_speed=float(sim.body.speed))
    rows.append(("home — Piv-form resident nosing the toy",
                 _composite_over(_home_frame(sim, r2, raster, toy2),
                                 desktop)))

    # ---- sheet
    pad = PANEL_PAD
    sheet_w = LABEL_W + DW + pad * 2
    sheet_h = (DH + pad) * len(rows) + pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (12, 10, 18))
    draw = ImageDraw.Draw(sheet)
    y = pad
    for label, rgb in rows:
        img = Image.fromarray(rgb, "RGB")
        sheet.paste(img, (LABEL_W, y))
        draw.text((8, y + DH // 2 - 6), label, fill=(200, 190, 220))
        y += DH + pad
    import os
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    sheet.save(out_path)
    print(f"wrote {out_path} ({sheet_w}x{sheet_h}, {len(rows)} rows)")


if __name__ == "__main__":
    main(*sys.argv[1:2])
