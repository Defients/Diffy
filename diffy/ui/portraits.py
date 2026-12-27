"""Tiny illustrated night skies for the Nest and the meeting.

All dimensions are physical pixels. Cache finished RGB pixels only, never Tk
objects (the UI host can recreate its interpreter). This art has its own
fixed seed and has no dependency on the living creature or its random stream.
"""
from __future__ import annotations

from functools import lru_cache
import tkinter as tk

import numpy as np

from . import nest_theme as T
from ..creature.species import SPECIES

# Starlight, horizon, shadow. Keep the species' own affinity even when a
# different paint colour is currently applied to the desktop companion.
_COLORS = {
    None: ("#C7BCFF", "#9977F4", "#4631A0"),
    "que": ("#FFB196", "#EA566B", "#962661"),
    "piv": ("#A3EBFF", "#499FEF", "#3049B6"),
    "glim": ("#94FFD1", "#2EB9A4", "#136677"),
}


def accent(key):
    return _COLORS.get(key, _COLORS[None])[0]


def _rgb(hex_color):
    return np.array(T.hex_to_rgb255(hex_color), dtype=np.float32)


def photo(master, rgb):
    h, w = rgb.shape[:2]
    ppm = f"P6 {w} {h} 255\n".encode("ascii") + rgb.tobytes()
    return tk.PhotoImage(master=master, data=ppm, format="PPM")


def _mix(a, b, amount):
    return a + (b - a) * np.clip(amount, 0, 1)[..., None]


def _starlight(canvas, x, y, radius, color):
    """Local glow and the four fine points of a bright star."""
    h, w = canvas.shape[:2]
    r = int(radius * 2 + 1)
    left, right = max(0, int(x)-r), min(w, int(x)+r+1)
    top, bottom = max(0, int(y)-r), min(h, int(y)+r+1)
    dy, dx = np.ogrid[top:bottom, left:right]
    u, v = abs(dx-x)/radius, abs(dy-y)/radius
    glow = np.exp(-2*(u*u+v*v)) * 0.22
    rays = np.clip((1.0 - u - v - 8*u*v) * radius, 0, 1)
    canvas[top:bottom, left:right] += (glow + rays)[..., None] * color


def _hills(canvas, rng, base, color, jaggedness, trees):
    """Layered ridges with a fine pine silhouette on the near bank."""
    h, w = canvas.shape[:2]
    x = np.arange(w)
    ridge = np.full(w, base, dtype=np.float32)
    for freq, amp in ((6, .09), (15, .043), (37, .017), (105, .008)):
        ridge += np.interp(x, np.linspace(0, w, freq),
                           rng.uniform(-amp, amp, freq)) * jaggedness
    ridge *= h
    if trees:
        bank = ridge.copy()
        for cx in rng.integers(0, w, max(8, w//3)):
            height = h * rng.uniform(.018, .16) * (.4+abs(cx/w-.50)*1.6)
            rad = int(height * .3) + 1
            span = slice(max(0, cx-rad), cx+rad+1)
            dx = np.abs(x[span]-cx) / height
            # Tiers widen towards the base of each tree.
            tree = dx*3.15 + np.where(dx < .09, 0, np.where(dx < .16, .12, .24))
            ridge[span] = np.minimum(ridge[span], bank[cx] + height*(tree-1))
    mask = np.clip(np.arange(h, dtype=np.float32)[:, None] - ridge + .5, 0, 1)
    canvas[:] = _mix(canvas, color, mask)


def appearance(theme, lobes):
    """Use the actual chosen body colors without repainting the species' sky."""
    from ..render.theme import THEMES, rgb01_to_hex
    palette = THEMES.get(theme)
    if palette is None:
        return None
    return (tuple(rgb01_to_hex(palette[k]) for k in ("rim", "mid", "deep")), lobes)


def _orb(x, y, r, key, light, hue, shade, lobes=None, ring=None):
    """A translucent glass body with the species' characteristic lobes."""
    a = np.arctan2(y, x)
    n = lobes or SPECIES.get(key, {}).get("silhouette", {}).get("n_outer", 11)
    # For a live portrait sample the deformed particle ring in polar
    # order. Keep the same glass highlights as the still illustration.
    if ring is not None:
        theta, radii = ring
        r = np.interp(a, theta, radii, period=2*np.pi).astype(np.float32)
    d = np.hypot(x, y) / r
    d *= 1 + (.036 if key == "que" else .012)*np.cos(a*n+.4) + .025*np.sin(a*3)
    surface = _mix(shade, hue, .51 - .42*y/r - .26*x/r)
    surface = _mix(surface, light, .92*np.exp(-2.6*((x/r+.21)**2+(y/r+.2)**2)))
    surface += np.exp(-((d-.97)*19)**2)[..., None] * light * .66
    surface += np.exp(-((d-.81)*8)**2)[..., None] * hue * .24
    surface += np.exp(-((x/r+.37)**2+(y/r+.43)**2)*35)[..., None] * 80
    surface += np.exp(-((x/r-.34)**2+(y/r-.53)**2)*9)[..., None] * light * .45
    return surface, np.clip((1-d)*r*.8+.5, 0, 1)


def paint_body(sky, key, body, scale):
    """Draw a moving portrait from the SoftBody, leaving the sky reusable."""
    rgb = sky.copy()
    cx, cy = body.center * scale
    ring = (body.pos[1:] - body.center) * scale
    angles = np.arctan2(ring[:, 1], ring[:, 0])
    radii = np.linalg.norm(ring, axis=1) + body.radius[1:] * scale
    radius = float(radii.mean())
    padding = int(max(radii)*1.8 + 2)
    x0, x1 = max(0, int(cx)-padding), min(sky.shape[1], int(cx)+padding)
    y0, y1 = max(0, int(cy)-padding), min(sky.shape[0], int(cy)+padding)
    x = np.arange(x0, x1, dtype=np.float32) - cx
    y = np.arange(y0, y1, dtype=np.float32)[:, None] - cy
    light, hue, shade = map(_rgb, _COLORS[key])
    orb, opacity = _orb(x, y, radius, key, light, hue, shade, ring=(angles, radii))
    glow = np.exp(-1.9*(x*x + y*y)/(radius*radius))[..., None]
    patch = _mix(sky[y0:y1, x0:x1] + glow*light*1.55, orb, opacity)
    _starlight(patch, cx-x0-.22*radius, cy-y0-.19*radius, .51*radius, _rgb("#FFFFFF"))
    rgb[y0:y1, x0:x1] = np.clip(patch, 0, 255)
    return rgb


@lru_cache(maxsize=16)
def scene(key, width, height, bg, *, wide=False, body=True, look=None, orbit=True):
    """Wide compositions leave a dark margin for text on the left.
    A body-free version is the backing plate for the live simulation.
    """
    light, hue, shade = map(_rgb, _COLORS.get(key, _COLORS[None]))
    rng = np.random.default_rng(149 + list(_COLORS).index(key if key in _COLORS else None))
    w, h = width, height
    cx, cy = int(w*(.742 if wide else .50)), int(h*.438)
    scale = min(h, w*(.48 if wide else 1.))
    y = np.arange(h, dtype=np.float32)[:, None]
    x = np.arange(w, dtype=np.float32)
    u, v = (x-cx)/scale, (y-cy)/scale
    sky = _mix(_rgb("#10152F"), shade, .24 + .56*y/h) + np.zeros((1, w, 1), np.float32)
    # A bank of light, reflected across the valley.
    sky += np.exp(-((v-.32)**2*13 + u*u*1.7))[..., None] * hue * .73
    sky += np.exp(-((v-.33)**2*70 + u*u*2.6))[..., None] * _rgb("#FFC2A5") * .37
    for i in range(3):
        arc = v + .2 - .3*np.sin(2.7*u+1.16*i) - .38*u
        sky += (np.exp(-arc**2*43)*.094)[..., None] * hue
    for _ in range(max(14, w*h//240)):
        px, py = rng.integers(0, w), rng.integers(0, max(1, int(h*.78)))
        sky[py, px] += light*rng.uniform(.18, .8)
    for sx, sy, sr in ((-.31, -.13, .034), (.32, -.23, .025),
                       (.40, .07, .018), (-.47, .13, .021), (.18, -.30, .012)):
        _starlight(sky, cx + sx*scale, cy + sy*scale, scale*sr, light)

    _hills(sky, rng, .74, .35*hue+.45*shade, 1, False)
    _hills(sky, rng, .80, .57*shade+_rgb("#10132B"), .88, False)
    _hills(sky, rng, .89, .32*shade+_rgb("#0E1227"), .72, True)
    _hills(sky, rng, .96, _rgb("#0C1022"), .5, True)
    # One tilted orbit passes behind and then in front of the creature.
    d = u*u + v*v
    if orbit:
        sky += (.43*np.exp(-d*10) + .4*np.exp(-d*28))[..., None]*hue
    ring = np.hypot(u-.29*v, (v+.29*u)*3.85)
    thread = np.clip(1.05-abs(ring-.38)*scale*.52, 0, 1)
    if orbit:
        sky = _mix(sky, light, thread*.72)
    if body:
        r = scale * {"que": .206, "piv": .183, "glim": .228}.get(key, .21)
        colors, lobes = look if look else (None, None)
        paint = tuple(map(_rgb, colors)) if colors else (light, hue, shade)
        orb, opacity = _orb(x-cx, y-cy, r, key, *paint, lobes=lobes)
        sky = _mix(sky, orb, opacity)
        sky = _mix(sky, _rgb("#FFFFFF"), thread*.66*(v+.29*u > 0))
        _starlight(sky, cx-.18*r, cy-.18*r, .47*r, _rgb("#FFFFFF"))
    if orbit:
        _starlight(sky, cx+.307*scale, cy-.045*scale, .048*scale, _rgb("#FFF9D5"))
    if wide:
        sky = _mix(sky, _rgb("#191A38"), np.clip(1.21 - (x/w)**2*2.55, 0, .93))
    corner = min(scale*.105, w*.06)
    distance = np.hypot(np.maximum(abs(x-(w-1)/2)-(w/2-corner), 0),
                        np.maximum(abs(y-(h-1)/2)-(h/2-corner), 0))
    sky = _mix(sky, _rgb(bg), distance-corner+.5)
    return np.clip(sky, 0, 255).astype(np.uint8)


def portrait(master, key, width, height, *, bg=None, look=None) -> tk.PhotoImage:
    return photo(master, scene(key, width, height, bg or T.C_PANEL, look=look))

