"""Public Den performance. Fresh bodies, local coordinates, no private inputs.

The only facts brought across are the chosen silhouette, a stock palette
and whether Zi lives here. No app, desktop, private scene or saved state
is accessible to this director. Time, light and audience responses expire
with the stage. The two actors keep their normal fixed-step cadences.
"""
from __future__ import annotations

from collections import deque
import math

import numpy as np

from ..creature.species import SPECIES, apply_species_baseline, body_params
from ..events.schema import STAGE_EFFECTS, VOTES
from ..evolution.forms import branch_spec
from ..render.theme import THEMES
from ..sim.brain import Params
from ..sim.region import Rect, Region
from ..sim.steering import Maneuver
from ..sim.world import Sim
from .actors.actor import Apprentice
from .lessons import STYLES, gesture_point
from .render import DenRenderer, _composite

HZ = 120
POLL_SECONDS = 10.
EMBER_SECONDS = 6.


def _night(size):
    """A moonlit amphitheatre with two low orbits and a fixed star field."""
    y, x = np.mgrid[:size, :size].astype(np.float32) / size
    glow = np.exp(-5 * ((x - .5)**2 + (y - .56)**2))
    pool = np.exp(-10 * (x - .5)**2 - 70 * (y - .74)**2)
    halo = np.exp(-13 * (x - .26)**2 - 22 * (y - .34)**2)
    floor = np.hypot((x - .5) * 2.54, (y - .73) * 11.)
    rings = sum(np.exp(-((floor - r) * size * .13)**2) for r in (.89, 1.))
    frame = np.empty((size, size, 4), np.uint8)
    frame[..., 0] = 25 + glow * 38 + pool * 35 + halo * 26 + rings * 60
    frame[..., 1] = 10 + glow * 13 + pool * 23 + halo * 4 + rings * 35
    frame[..., 2] = 9 + glow * 15 + pool * 7 + halo * 24 + rings * 26
    frame[..., 3] = 255
    rng = np.random.default_rng(269)
    for i, (u, v) in enumerate(rng.uniform(.035, .965, (88, 2))):
        s = 10 if i % 9 == 0 else 4
        star = DenRenderer._mote_sprite(s, (.77, .82, 1.))
        _composite(frame, star, int(u*size)-s//2, int(v*size)-s//2, .28 + .1*(i % 5))
    return frame


def _vote_prompts(size):
    """Fixed command stencils. The stage has no text or chat renderer."""
    glyphs = {
        "!": (4, 4, 4, 4, 4, 0, 4), "h": (17, 17, 17, 31, 17, 17, 17),
        "o": (14, 17, 17, 17, 17, 17, 14), "p": (30, 17, 17, 30, 16, 16, 16),
        "r": (30, 17, 17, 30, 20, 18, 17), "b": (30, 17, 17, 30, 17, 17, 30),
        "i": (14, 4, 4, 4, 4, 4, 14), "t": (31, 4, 4, 4, 4, 4, 4),
        "w": (17, 17, 17, 17, 21, 21, 10),
    }
    scale = 3 if size == 640 else 2
    result = []
    for i, name in enumerate(VOTES):
        bits = np.array([glyphs[c] for c in "!" + name], dtype=np.uint8)
        mask = ((bits.T[:, :, None] >> np.arange(5, -1, -1)) & 1).reshape(7, -1)
        mask = mask.repeat(scale, axis=0).repeat(scale, axis=1).astype(bool)
        x = round(size * (.224 + .276*i)) - mask.shape[1]//2
        result.append((x, mask))
    return result


class Stage:
    def __init__(self, size: int, background: str, *, species=None,
                 branch=None, theme=None, zi=False):
        if size not in (320, 480, 640) or background not in ("opaque", "chroma"):
            raise ValueError("Unknown public stage format")
        self.size, self.background = size, background
        species = species if species in SPECIES else None
        form = branch_spec(branch)
        if not form or form["species"] != species:
            branch, form = None, None
        if theme not in THEMES or theme == "custom":
            theme = (form or SPECIES.get(species, {})).get("theme", "cosmos")
        self.style = STYLES[branch or species or "que"]
        self.renderer = DenRenderer(size, size)
        # Keep the actors' premultiplied light separate from the key colour.
        # Blending their translucent bodies over green makes Zi disappear
        # when the encoder removes that same green.
        self.plate = _night(size) if background == "opaque" else 0
        self.frame = np.empty((size, size, 4), np.uint8)
        self.region = Region([Rect(0, 0, size, size)])
        self.left = np.array([.31 if zi else .5, .54]) * size
        self.right = np.array([.736, .54]) * size
        self.sim = Sim(self.region, apply_species_baseline(Params(), species),
                       body_params(species, branch), center=self.left, seed=238)
        self.sim.cursor_ok = False
        if size == 320:
            self.sim.set_size_scale(.76, instant=True)
        self.zi = Apprentice("zi", self.right) if zi else None
        self.actors = [("companion", {"theme": theme}, self.sim, 1.)]
        if self.zi:
            self.actors.append(("zi", {"theme": self.zi.spec["theme"]}, self.zi, 1.))
        self.step_count, self.remainder = 0, 0.
        self.target = self.left.copy()
        self.move = Maneuver("lesson", 120., windup=.08, cruise=900., max_accel=5600.,
                             _fn=lambda _: self.target)
        self.sim.brain.stage(self.move)
        self.lights = (DenRenderer._mote_sprite(18, (1., .68, .26)),
                       DenRenderer._mote_sprite(11, (.75, .92, 1.)))
        self.traces = (deque(maxlen=18), deque(maxlen=18))
        self.embers = deque(maxlen=24)
        self.prompts = _vote_prompts(size)
        self.reset_audience()

    @property
    def time(self):
        return self.step_count / HZ

    def reset_audience(self):
        self.embers.clear()
        for trace in self.traces:
            trace.clear()
        self.action = None
        self.since = 0.
        self.duration = 0.
        self.votes = dict.fromkeys(VOTES, 0)
        self.deadline = None
        self.winner = None

    def request(self, name: str):
        """One anonymous light per accepted cue. Moves never interrupt a winner."""
        if not isinstance(name, str) or name not in STAGE_EFFECTS:
            return False
        self.embers.append((self.time, len(self.embers) * 2.4 + self.time))
        if name in VOTES:
            if self.deadline is None:
                self.deadline = self.time + POLL_SECONDS
            self.votes[name] = min(99, self.votes[name] + 1)
        elif self.winner is None and (self.action is None or self.time - self.since >= 1.2):
            self.action, self.since, self.duration = name, self.time, 2.4
        return True

    def _direct(self):
        if self.action and self.time - self.since >= self.duration + .48:
            self.action = self.winner = None
        if self.deadline is not None and self.time >= self.deadline:
            preferred, self.duration, _, _ = self.style
            # The companion breaks a tie in favour of its signature.
            pick = max(self.votes, key=lambda k: (self.votes[k], VOTES[k] == preferred))
            self.action = self.winner = VOTES[pick]
            self.since = self.time
            self.votes = dict.fromkeys(VOTES, 0)
            self.deadline = None
        while self.embers and self.time - self.embers[0][0] >= EMBER_SECONDS:
            self.embers.popleft()

    def _mark(self, pupil=False):
        """Inward-facing call and response, a little late on Zi's side."""
        t = self.time - (.42 if pupil else 0)
        sign = -1 if pupil and not self.winner else 1
        base = self.right if pupil else self.left
        scale = self.size * (.091 if pupil else .118) * self.style[2]
        phase = (t - self.since) / max(.1, self.duration)
        if not self.action or not 0 <= phase <= 1:
            dx = .41 * math.sin(1.23*t) + .12 * math.sin(2.4*t)
            dy = .33 * math.cos(1.83*t) + .19 * math.sin(.72*t)
        elif self.winner:
            dx, dy = gesture_point(self.action, phase, self.style[3])
        else:
            a = math.pi * phase
            pulse = math.sin(a)
            if self.action == "wave":
                dx, dy = .83*math.sin(4*a)*pulse, -.9*pulse
            elif self.action == "cheer":
                dx, dy = .35*pulse, -1.35*math.sin(2*a)**2
            elif self.action == "pat":
                dx, dy = .46*pulse, .7*math.sin(2*a)**2
            elif self.action == "startle":
                dx, dy = -.62*math.sin(min(math.pi, 4*a)), -.9*pulse
            elif self.action == "treat":
                dx, dy = .66*pulse, .47*math.sin(4*a)*pulse
            else:
                dx, dy = .8*pulse, -1.52*pulse
        return base + np.array([sign * dx, dy]) * scale

    def advance(self, dt: float):
        # Never play a backlog after sleep, a long drag or a breakpoint.
        self.remainder += max(0., min(.25, dt)) * HZ
        steps = int(self.remainder + 1e-9)
        self.remainder -= steps
        for _ in range(steps):
            self.step_count += 1
            self._direct()
            self.target = self._mark()
            if self.sim.brain.maneuver is not self.move:
                self.sim.brain.stage(self.move)
            self.sim.step(1 / HZ)
            if self.zi and self.step_count % 2 == 0:
                focus = None if self.action else self.sim.body.center
                self.zi.step(2 / HZ, {"region": self.region,
                                     "lesson": (self._mark(True), focus)})
            if self.step_count % 6 == 0:
                for trail, (_, _, actor, _) in zip(self.traces, self.actors):
                    trail.append(tuple(actor.body.center))

    def render(self, dt: float):
        self.frame[:] = self.plate
        for trail in self.traces:
            for i, (x, y) in enumerate(trail):
                _composite(self.frame, self.lights[1], round(x)-5, round(y)-5,
                           .52 * (i + 1) / trail.maxlen)
        for born, seed in self.embers:
            age = self.time - born
            x = self.size * (.5 + .36 * math.cos(seed + .91*age))
            y = self.size * (.77 - .10*age + .055 * math.sin(seed + age*3))
            _composite(self.frame, self.lights[0], round(x)-9, round(y)-9,
                       min(1., EMBER_SECONDS-age))
        if self.deadline is not None:
            lead = max(self.votes.values())
            for (x, mask), count in zip(self.prompts, self.votes.values()):
                y = round(self.size * .083)
                patch = self.frame[y:y+mask.shape[0], x:x+mask.shape[1]]
                if self.background == "chroma":
                    self.frame[y-5:y+mask.shape[0]+5, x-6:x+mask.shape[1]+6] = (45, 22, 19, 255)
                patch[mask] = (140, 212, 255, 255) if count == lead else (247, 228, 220, 255)
                for i in range(min(count, 8)):
                    dx = x + mask.shape[1]//2 + (i - (min(count, 8)-1)/2)*9
                    _composite(self.frame, self.lights[0], round(dx)-9, round(self.size*.165)-9)
            remaining = (self.deadline - self.time) / POLL_SECONDS
            for i in range(math.ceil(remaining * 21)):
                _composite(self.frame, self.lights[1], round(self.size*(.22+i*.028))-5,
                           round(self.size*.211)-5, .68)
        self.renderer.render_actors(self.frame, dt, self.actors)
        if self.background == "chroma":
            # Preserve the coloured glow against a dark edge. Only empty
            # pixels and the very faint outer falloff become pure green.
            np.copyto(self.frame.view("<u4")[..., 0], np.uint32(0xff00ff00),
                      where=self.frame[..., 3] < 35)
        self.frame[..., 3] = 255
        return self.frame

