"""The playdate room. Both ends draw their own Den-local performance.

Public forms and turns drive the shared game. The opening hello may also
use two local gesture keys. No names, histories or network objects enter.
"""
from __future__ import annotations

from collections import deque
from functools import lru_cache
import math

import numpy as np

from ..creature.species import SPECIES
from ..evolution.forms import branch_spec, compose_silhouette
from ..sim.region import Rect, Region
from .actors.actor import Apprentice
from .actors.registry import APPRENTICES
from .charms import Making
from .lessons import STYLES, gesture_point
from .pairing import Cue, FORMS, MOVES, Player, TURN
from .render import DenRenderer, _composite

MOVE_NAMES = {"star": "Pass the star", "wave": "Wave", "hop": "Double hop",
              "loop": "Little orbit", "bow": "Play bow"}


def title(form):
    return (branch_spec(form) or SPECIES.get(form, {})).get("name", form.title())


def _companion(form, center, scale, side):
    """Use the lightweight actor, with the public silhouette and movement style."""
    base = SPECIES[form.split(".")[0]]
    shape = compose_silhouette(base["silhouette"], form)
    template = APPRENTICES["zi"]
    spec = dict(template, actor=dict(template["actor"], n_outer=shape["n_outer"],
                                     ring_ratio=shape["ring_ratio"],
                                     size=.86*scale*shape["size_bias"]),
                theme=(branch_spec(form) or base)["theme"],
                motion=dict(template["motion"], cruise=1240./STYLES[form][1]))
    return Apprentice(form, center, rng_seed=456+side, spec=spec)


def _sky(w, h):
    """Rounded twilight room. Three little pools of light under the dancers."""
    y, x = np.mgrid[:h, :w].astype(np.float32)
    dist = np.hypot(x-np.clip(x, 26, w-27), y-np.clip(y, 26, h-27))
    alpha = np.clip(26.-dist, 0., 1.)
    u, v = x/w, y/h
    dusk = np.exp(-9*(u-.24)**2-6*(v-.65)**2)
    blue = np.exp(-9*(u-.8)**2-6*(v-.47)**2)
    ring = np.hypot((u-.5)*2.53, (v-.775)*8.)
    floor = np.exp(-ring**2) + np.exp(-((ring-1.)*h*.1)**2)*1.3
    frame = np.empty((h, w, 4), np.uint8)
    frame[..., 0] = (29 + 46*dusk + 47*blue + 37*floor)*alpha
    frame[..., 1] = (12 + 10*dusk + 31*blue + 15*floor)*alpha
    frame[..., 2] = (10 + 28*dusk + 6*blue + 14*floor)*alpha
    frame[..., 3] = alpha*255
    rng = np.random.default_rng(277)
    for i, (sx, sy) in enumerate(rng.uniform(.06, .94, (92, 2))):
        s = 11 if i % 11 == 0 else 5
        _composite(frame, DenRenderer._mote_sprite(s, (.78, .82, 1.)),
                   round(sx*w)-s//2, round(sy*h)-s//2, .26+.08*(i % 7))
    return frame


def _star():
    y, x = np.mgrid[-24:25, -24:25].astype(float)
    gleam = np.clip(3.9 - (np.sqrt(abs(x)) + np.sqrt(abs(y)))*.92, 0., 1.)
    glow = DenRenderer._mote_sprite(49, (1., .57, .17))
    _composite(glow, (gleam[..., None]*[165, 241, 255, 255]).astype(np.uint8), 0, 0)
    return glow


@lru_cache(maxsize=1)
def _lights():
    return (DenRenderer._mote_sprite(12, (.40, .90, 1.)),
            DenRenderer._mote_sprite(14, (1., .77, .35)), _star())


def constellation(frame, move, x0, y0, scale, progress=.5):
    """Trace the familiar move in light during the local hello only."""
    hello = math.sin(math.pi*progress)**2
    ice, gold, star = _lights()
    tip = round(50*((2*progress)%1))
    radius = (25+11*hello)*scale
    for j in range(51):
        p = j/50
        phase = math.tau*p
        if move == "star":
            # Five pointed star, with a light running around the edge.
            a = math.pi/5 * int(p*10)
            b = a + math.pi/5
            r, s = (1., .46) if int(p*10)%2 == 0 else (.46, 1.)
            f = (p*10)%1
            x = r*math.sin(a)*(1-f)+s*math.sin(b)*f
            y = -r*math.cos(a)*(1-f)-s*math.cos(b)*f
        elif move == "bow":
            x, y = 1.42*math.sin(phase), .63*math.sin(2*phase)
        elif move == "loop":
            x = 1.42*math.cos(phase)
            y = .61*math.sin(phase)-.28*x
        else:
            x, y = 3.1*(p-.5), .6-1.24*abs(math.sin(phase))
        cx = round(x0 + radius*x)
        cy = round(y0 + radius*y)
        pulse = .5+.5*math.cos(phase-2*math.tau*progress)
        mote = ice if j < 24 else gold
        half = len(mote)//2
        _composite(frame, mote, cx-half, cy-half, hello*(.42+.58*pulse**4))
        if j == tip:
            head = (cx-24, cy-24)
    _composite(frame, star, *head, hello)


class Playroom:
    def __init__(self, size, players: tuple[Player, Player], *, local=False):
        if len(players) != 2 or any(p.form not in FORMS for p in players):
            raise ValueError("Invalid playdate")
        self.players = players
        self.local = local
        self.w, self.h = size
        self.scale = min(1., self.w/500., self.h/390.)
        self.region = Region([Rect(0, 0, *size)])
        self.seats = [np.array((self.w*x, self.h*y)) for x, y in
                      ((.255, .52), (.745, .52), (.50, .663))]
        self.dots = [_companion(p.form, self.seats[i], self.scale, i)
                     for i, p in enumerate(players)]
        if any(p.zi for p in players):
            zi = Apprentice("zi", self.seats[2])
            zi.size_scale *= self.scale
            zi.body.set_scale(zi.size_scale, instant=True)
            self.dots.append(zi)
        self.renderer = DenRenderer(*size)
        self.actors = [(str(i), {"theme": a.spec["theme"]}, a, 1.)
                       for i, a in enumerate(self.dots)]
        self.sky = _sky(*size)
        self.star = _star()
        self.light = DenRenderer._mote_sprite(14, (1., .77, .35))
        self.trail = deque(maxlen=22)
        self.clock = self.acc = 0.
        self.turn = Cue(0, "wave")
        self.beat = 0
        self.preview = None
        self.pending = None
        self.completed = None
        self.motif = "wave"
        self.making = self.finished_design = None
        self.started = 0.
        self.welcome = self.zi_welcome = False
        self.tradition = self.zi_tradition = None
        self.elapsed = 0.
        self.spark = self._spark()

    def suggest(self, move):
        if not self.local or move not in MOVES or self.pending:
            return False
        self.pending = move
        return True

    def begin(self, cue: Cue):
        if cue.side not in (0, 1) or cue.move not in MOVES:
            raise ValueError("Unknown turn")
        if self.turn.move != "star":
            self.motif = self.turn.move
        elif self.clock < 4.3:
            self.making = None
        if cue.move == "star":
            self.making = Making(self.players, cue.side, self.motif)
            self.started = self.elapsed
        self.turn = cue
        self.clock = 0.
        self.beat += 1
        self.trail.clear()

    def _spark(self):
        if self.turn.move != "star":
            return np.array([self.w*(.5+.18*math.sin(self.clock*1.35)),
                             self.h*(.175+.043*math.cos(self.clock*2.7))])
        # Pass along a parabolic arc. Each leg ends just over the receiver.
        source = self.turn.side
        path = (source, 2, 1-source, source) if len(self.dots) == 3 else (source, 1-source, source)
        progress = min(1., max(0., (self.clock-.35)/3.85)) * (len(path)-1)
        i = min(int(progress), len(path)-2)
        t = progress-i
        a, b = (self.dots[j].body.center for j in path[i:i+2])
        lift = (38 if 2 in path[i:i+2] else 58)*self.scale
        return (1-t)*a + t*b - [0., lift + 4*t*(1-t)*.24*self.h]

    def _greeting(self):
        # Both bodies lean in to say hello. Only a participating Zi who
        # already knows this friend bounds up to meet them.
        if self.welcome and self.turn.move == "wave" and self.elapsed < 3.6:
            return math.sin(math.pi*self.elapsed/3.6)**2
        return 0.

    def _hello_step(self, move, i, hello):
        """A small mirror dance, with Zi answering half a second later."""
        pupil = i == 2
        t = min(1., max(0., (self.elapsed - (.55 if pupil else .08))/2.9))
        reach = self.scale * (26 if pupil else 42)
        sign = -1 if i == 1 else 1
        if move == "star":
            # Take turns catching a falling star, then land together.
            phase = (.46 if pupil else (.24 if i == 0 else .68))
            dx = .5 * math.sin(math.pi*t)
            dy = -1.6 * math.exp(-((t-phase)/.16)**2)
        else:
            dx, dy = gesture_point(move, t, .12)
        # Leave Zi a lane in the middle even at the smallest Den size.
        if pupil:
            inward, lift = dx*reach*.58, self.h*.035
        else:
            inward = min(self.w*.245 - 52., self.w*.084 + dx*reach*.8)
            lift = self.h*.045
        return self.seats[i] + hello*np.array([sign*inward, dy*reach-lift])

    def _target(self, i):
        side, move = self.turn
        pupil = i == 2
        delay = .64 if pupil else (0. if side == i else 1.15)
        sign = -1 if i == 1 else 1
        style = STYLES[self.players[side if pupil else i].form]
        duration = 2.25 if pupil else min(3.15, style[1])
        p = (self.clock-delay)/duration
        if move == "star":
            # Follow the moving light with a small jump on each catch.
            delta = self.spark - self.seats[i]
            near = max(0., 1.-abs(delta[0])/(.21*self.w))
            return self.seats[i] + np.array([np.clip(delta[0]*.18, -24., 24.),
                                              -near*36.])*self.scale
        if not 0. <= p <= 1.:
            dx, dy = .1*math.sin(3*p), .13*math.cos(5*p)
        elif move == "wave":
            dx = .75*math.sin(p*4*math.pi)*math.sin(math.pi*p)
            dy = -.81*math.sin(p*math.pi)
        else:
            dx, dy = gesture_point(move, p, style[3])
        radius = (28. if pupil else 52.)*self.scale*style[2]
        target = self.seats[i] + radius*np.array([sign*dx, dy])
        hello = self._greeting()
        if hello:
            favorite = self.zi_tradition if pupil else self.tradition
            if favorite:
                return self._hello_step(favorite, i, hello)
            if not pupil:
                target += [sign*self.w*.126*hello, -.036*self.h*hello]
            elif self.zi_welcome:
                target += [0., -self.h*.18*hello*abs(math.sin(self.elapsed*3.8))]
        return target

    def advance(self, dt):
        self.acc += max(0., min(.25, dt))
        while self.acc + 1e-10 >= 1/60:
            self.acc -= 1/60
            self.clock += 1/60
            self.elapsed += 1/60
            # The last echo and star return finish by 4.2 seconds.
            if self.clock - 1/60 < 4.3 <= self.clock:
                self.completed = (self.beat, self.turn.move)
                if self.turn.move == "star":
                    self.finished_design = self.making.design
            if self.local and self.clock >= TURN:
                if self.pending:
                    self.begin(Cue(0, self.pending))
                    self.pending = None
                else:
                    lead = 1 - self.turn.side
                    favorite = STYLES[self.players[lead].form][0]
                    self.begin(Cue(lead, ("star", favorite, "wave")[self.beat % 3]))
            self.spark = self._spark()
            self.trail.append(self.spark.copy())
            for i, actor in enumerate(self.dots):
                focus = self.spark if self.turn.move == "star" else self.dots[
                    self.turn.side if i == 2 else 1-i].body.center
                actor.step(1/60, {"region": self.region, "lesson": (self._target(i), focus)})

    def render_into(self, frame, dt):
        frame[:] = self.sky
        self.renderer.render_actors(frame, dt, self.actors)
        hello = self._greeting()
        shine = 1.-hello if self.tradition else 1.
        for i, (x, y) in enumerate(self.trail):
            if i % 2 == 0:
                _composite(frame, self.light, round(x)-7, round(y)-7, .032*(i+1)*shine)
        x, y = self.spark
        _composite(frame, self.star, round(x)-24, round(y)-24, shine)
        if hello and self.tradition:
            constellation(frame, self.tradition, self.w*.5, self.h*.215,
                          self.scale, self.elapsed/3.6)
        elif hello:
            # Draw a fleeting constellation over the returning pair.
            for j in range(27):
                t = j*math.tau/27
                r = (1.4+.9*hello)*self.scale
                hx = self.w*.5 + r*16*math.sin(t)**3
                hy = self.h*.23 - r*(13*math.cos(t)-5*math.cos(2*t)-2*math.cos(3*t)-math.cos(4*t))
                _composite(frame, self.light, round(hx)-7, round(hy)-7,
                           hello*(.56+.34*math.cos(t*3-self.elapsed*6)))
        if self.making:
            self.making.draw(frame, self.dots, self.elapsed-self.started, self.scale)
        # Only the local rendered performance is available to the Nest.
        self.preview = frame[..., 2::-1]
