"""Stardust emotion profiles: shape + motion + rhythm per activity.

Pure data — no rendering, no platform. Each profile differs in shape
(star/diamond/mote/spark/ring), motion (inward gather, outward expand,
orbit, jitter, drift) and rhythm (twinkle/start-stop frequency), not
only colour. Palettes are 0..1 RGB tuples; `palettes` settings or the
theme colors may override them at engine level.
"""

from __future__ import annotations

from dataclasses import dataclass

SHAPE_IDS = {"mote": 0, "star": 1, "diamond": 2, "spark": 3, "ring": 4}

EMOTION_IDS = ("wonder", "discovery", "investigation", "excitement",
               "anticipation", "satisfaction", "confusion", "rest")


@dataclass(frozen=True)
class Profile:
    palette: tuple          # ((r,g,b), ...) 0..1
    shapes: tuple           # shape names, weighted by order
    speed: float            # px/s initial velocity scale
    spread: float           # 0..1 emission angle randomness
    drift: tuple            # (vx, vy) px/s ambient drift accel
    gravity: float          # px/s^2 downward accel
    swirl: float            # tangential accel around spawn home
    radial: float           # >0 expands outward, <0 gathers inward
    turbulence: float       # accel noise scale
    rhythm_hz: float        # twinkle / start-stop beat frequency
    density: float          # 0..1 emission weight
    life: tuple             # (min, max) seconds
    size: tuple             # (min, max) px radius


def _p(*rgbs):
    return tuple(tuple(c / 255.0 for c in rgb) for rgb in rgbs)


PROFILES = {
    # gold/amber starburst + glitter
    "wonder": Profile(
        palette=_p((255, 200, 90), (255, 235, 150), (255, 160, 60)),
        shapes=("star", "star", "mote"),
        speed=190.0, spread=1.0, drift=(0.0, -8.0), gravity=14.0,
        swirl=18.0, radial=40.0, turbulence=10.0, rhythm_hz=3.2,
        density=1.0, life=(0.8, 1.6), size=(2.2, 4.2)),
    # cyan/teal diamonds, delicate outward spiral
    "discovery": Profile(
        palette=_p((80, 235, 255), (120, 255, 220), (60, 200, 255)),
        shapes=("diamond", "diamond", "mote"),
        speed=95.0, spread=0.85, drift=(0.0, -6.0), gravity=4.0,
        swirl=95.0, radial=22.0, turbulence=6.0, rhythm_hz=1.4,
        density=0.9, life=(1.0, 2.0), size=(2.0, 3.6)),
    # violet/indigo motes, slow orbit wisps
    "investigation": Profile(
        palette=_p((150, 130, 255), (100, 80, 235), (190, 170, 255)),
        shapes=("mote",),
        speed=42.0, spread=0.8, drift=(0.0, -3.0), gravity=0.0,
        swirl=120.0, radial=-6.0, turbulence=4.0, rhythm_hz=0.6,
        density=0.8, life=(1.4, 2.6), size=(1.8, 3.0)),
    # pink/coral sparks, fast scatter
    "excitement": Profile(
        palette=_p((255, 110, 160), (255, 150, 130), (255, 90, 190)),
        shapes=("spark", "spark", "mote"),
        speed=340.0, spread=1.0, drift=(0.0, 4.0), gravity=30.0,
        swirl=8.0, radial=30.0, turbulence=60.0, rhythm_hz=4.5,
        density=1.0, life=(0.5, 1.1), size=(1.6, 3.0)),
    # silver/ice motes, gathering inward orbit
    "anticipation": Profile(
        palette=_p((205, 225, 255), (180, 205, 245), (230, 240, 255)),
        shapes=("mote",),
        speed=55.0, spread=0.9, drift=(0.0, -2.0), gravity=0.0,
        swirl=55.0, radial=-70.0, turbulence=3.0, rhythm_hz=1.0,
        density=0.7, life=(0.9, 1.8), size=(1.6, 2.8)),
    # emerald/soft gold rings expanding outward, shimmer
    "satisfaction": Profile(
        palette=_p((150, 255, 170), (255, 225, 130), (110, 230, 160)),
        shapes=("ring", "ring", "ring", "mote"),
        speed=115.0, spread=0.7, drift=(0.0, -5.0), gravity=2.0,
        swirl=10.0, radial=65.0, turbulence=4.0, rhythm_hz=2.2,
        density=0.85, life=(1.0, 1.9), size=(2.0, 3.8)),
    # muted amber/lilac motes, irregular hesitant start-stop jitter
    "confusion": Profile(
        palette=_p((215, 175, 120), (190, 160, 220), (170, 150, 140)),
        shapes=("mote",),
        speed=70.0, spread=1.0, drift=(0.0, 0.0), gravity=0.0,
        swirl=14.0, radial=0.0, turbulence=45.0, rhythm_hz=1.15,
        density=0.6, life=(0.7, 1.5), size=(1.6, 2.6)),
    # soft blue/lavender sparse slow drift
    "rest": Profile(
        palette=_p((140, 170, 240), (185, 175, 230), (160, 190, 250)),
        shapes=("mote",),
        speed=14.0, spread=1.0, drift=(6.0, -4.0), gravity=0.0,
        swirl=6.0, radial=0.0, turbulence=2.0, rhythm_hz=0.25,
        density=0.3, life=(1.6, 3.0), size=(1.6, 2.6)),
}


def emotion_id(name) -> int:
    try:
        return EMOTION_IDS.index(str(name))
    except ValueError:
        return -1
