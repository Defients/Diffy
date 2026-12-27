"""Shared playdate charms. Only public forms, cast and one gesture shape the art."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math

import numpy as np

from .pairing import FORMS
from .render import DenRenderer, _composite


MOTIFS = {"wave": "Wish star", "hop": "Moonflower", "loop": "Little planet", "bow": "Heart drop"}
COLORS = {"que": (255, 92, 132), "piv": (98, 183, 255), "glim": (63, 228, 181),
          "que.edge": (255, 148, 77), "piv.lumen": (173, 143, 255), "glim.crown": (178, 242, 99)}


@dataclass(frozen=True)
class Design:
    motif: str
    left: str
    right: str
    trio: bool

    def __post_init__(self):
        if (self.motif not in MOTIFS or self.left not in FORMS or self.right not in FORMS
                or type(self.trio) is not bool):
            raise ValueError("Unknown charm")

    @property
    def title(self):
        return MOTIFS[self.motif]


@lru_cache(maxsize=64)
def jewel(design: Design, size: int):
    """Premultiplied BGRA. Two enamel colors in a gold setting, with Zi's pearl."""
    y, x = np.mgrid[:size, :size].astype(np.float32)
    x = (x+.5-size*.5)/(size*.5)
    y = (y+.5-size*.52)/(size*.5)
    r = np.hypot(x, y)
    a = np.arctan2(x, -y)
    aa = 2/size
    img = np.zeros((size, size, 4), np.float32)
    gold = np.array([255, 201, 106], np.float32)
    ivory = np.array([255, 248, 196], np.float32)

    def layer(mask, color):
        f = np.clip(mask, 0., 1.)[..., None]
        img[..., :3] += (color-img[..., :3])*f
        img[..., 3:] += (255-img[..., 3:])*f

    def fill(d, color):
        layer(.5-d/aa, color)

    def gleam(cx, cy, radius):
        u, v = abs(x-cx)/radius, abs(y-cy)/radius
        layer(np.exp(-2*(u*u+v*v)), gold)
        fill((np.sqrt(u)+np.sqrt(v)-1)*radius, ivory)

    layer(.42*np.exp(-3.6*r*r), np.array([255, 155, 61]))
    left, right = (np.array(COLORS[k], np.float32) for k in (design.left, design.right))
    mix = np.clip(.5+x*.84+y*.29, 0., 1.)[..., None]
    glass = left*(1-mix) + right*mix
    fill(np.maximum(abs(x)-.032, abs(y+.55)-.11), gold)
    fill(abs(np.hypot(x, y+.72)-.115)-.027, gold)
    if design.motif == "wave":
        angle = abs((a+math.pi/5) % (math.tau/5)-math.pi/5)
        d = r*(np.cos(angle)+1.09*np.sin(angle))-.75
        d /= 1.45
    elif design.motif == "hop":
        d = r-.58-.115*np.cos(6*a)
    elif design.motif == "loop":
        d = r-.53
    else:
        d = np.hypot(x, y+.43*np.sqrt(abs(x))-.185)-.55
    fill(d-.056, np.array([145, 73, 54]))
    fill(d-.035, gold)
    fill(d+.012, ivory)
    facets = .85 + .14*np.cos(10*a) - .31*y
    fill(d+.045, np.clip(glass*facets[..., None], 0, 255))
    layer(np.clip(.5-(d+.048)/aa, 0, 1)*np.exp(-12*(y+.3)**2)*.5, ivory)
    if design.motif == "loop":
        orbit = np.hypot(x*.925-y*.38, (y*.925+x*.38)*3.35)
        mask = (d > 0) | (y+.41*x >= 0)
        layer((.5-(abs(orbit-.8)-.072)/aa)*mask, gold)
        layer((.5-(abs(orbit-.8)-.026)/aa)*mask, ivory)
    if design.trio:
        fill(r-.172, gold)
        fill(r-.129, np.array([93, 245, 248]))
        gleam(-.03, -.035, .125)
    else:
        gleam(0., 0., .22)
    for dx, dy in [(-.69, -.48), (.62, .5), (.75, -.37), (-.61, .59)]:
        gleam(dx, dy, .115)
    return np.ascontiguousarray(img[..., [2, 1, 0, 3]].astype(np.uint8))


def hang(frame, design, x, y, size, strength=1., *, top=0):
    """Draw a local pendant on a fine chain."""
    art = jewel(design, size)
    length = max(0, int(y-size*.42)-top)
    chain = np.full((length, 2, 4), [55, 119, 155, 180], dtype=np.uint8)
    _composite(frame, chain, round(x)-1, top, strength)
    _composite(frame, art, round(x-size/2), round(y-size/2), strength)


def _ease(t):
    t = min(1., max(0., t))
    return t*t*(3-2*t)


class Making:
    """One strand of light from each catcher, then a finished pendant."""

    def __init__(self, players, lead, motif):
        self.design = Design(motif, players[0].form, players[1].form, any(p.zi for p in players))
        order = [lead, 2, 1-lead] if self.design.trio else [lead, 1-lead]
        colors = [COLORS[p.form] for p in players] + [(95, 250, 255)]
        self.strands = [(i, .35+n*3.85/len(order),
                         DenRenderer._mote_sprite(21, tuple(c/255 for c in colors[i])))
                        for n, i in enumerate(order)]

    def draw(self, frame, dots, elapsed, scale):
        h, w = frame.shape[:2]
        settle = _ease((elapsed-4.55)/1.25)
        x, y = w*(.5-.373*settle), h*(.235-.088*settle)
        size = int((118-45*settle)*scale)
        for i, start, sprite in self.strands:
            t = (elapsed-start)/.88
            if not 0 < t < 1.48:
                continue
            sx, sy = dots[i].body.center
            for n in range(15):
                p = t-.032*n
                if 0 <= p <= 1:
                    bend = math.sin(p*math.pi)
                    px = sx*(1-p)+x*p + (20 if i == 2 else 0)*bend
                    py = sy*(1-p)+y*p - h*.14*bend
                    _composite(frame, sprite, round(px)-10, round(py)-10, (1-n/15)**2)
        glow = _ease((elapsed-1.)/2.7)
        if glow:
            hang(frame, self.design, x, y, size, glow)
        if 3.7 < elapsed < 4.65:
            t = (elapsed-3.7)/.95
            for i in range(16):
                a = i*math.pi/8
                r = size*(.28+t*(.67+.22*(i%2)))
                _composite(frame, self.strands[i % len(dots)][2],
                           round(x+r*math.cos(a))-10, round(y+r*math.sin(a))-10, 1-t)
