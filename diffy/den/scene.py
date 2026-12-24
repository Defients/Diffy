"""Meet the Dïffies — the scripted first-run scene.

One spark lands. Que bats it. Piv examines where it landed. Glim
catches it with a flourish. The beats are scripted; the wiggles are
not — actors are real soft-bodied sims wandering the Den, and the
spark is a real toy piece once it touches down, so *where* it landed
(and what the catch looks like) is emergent, not choreography.

Actors are previews, never the companion: caged (no cursor feed),
self-quieted (maneuver cooldown effectively infinite — the director
stages every flight), and dissolved when the scene ends. Everything
is deterministic given the per-actor seeds.
"""

from __future__ import annotations

import numpy as np

from ..sim.brain import Params
from ..sim.body import BodyParams
from ..sim import steering as st
from ..sim.region import Region, Rect
from ..sim.world import Sim
from .cast import FORMS
from .objects import Piece

H = 1.0 / 120.0                 # scene sims share the fixed-step canon

# phase clock (seconds of scene time)
DRIFT_S = 2.6
SPARK_IN_S = 2.4                # descent duration after drift
BAT_DETECT_R = 95.0             # que pass distance that transfers the bat
CATCH_R = 70.0                  # glim proximity that closes the catch
CHOOSE_AFTER_S = 1.6            # quiet beat after the catch before chooser
SCATTER_S = 1.6                 # fade-out duration once chosen/skipped


def _targeted_dart(start, at, rng, region, scale=1.0):
    """Que's bat — a dart is normally a directionless notice-hop; the
    scene needs the same sharp silhouette *at* the spark. Built from
    the same bezier primitive steering uses, so it reads as family."""
    start = np.asarray(start, dtype=float)
    at = np.asarray(at, dtype=float)
    # aim *through* the spark, not at it — a bat that ends on the ball
    # arrives slowed; a bat that ends past it barrels through at speed
    chord0 = float(np.linalg.norm(at - start)) or 1.0
    through = at + (at - start) / chord0 * 85.0
    end = np.asarray(region.project_inside(
        float(through[0]), float(through[1]), 60.0), dtype=float)
    chord = float(np.linalg.norm(end - start)) or 1.0
    d = (end - start) / chord
    perp = np.array([-d[1], d[0]]) * chord * 0.12 * rng.choice([-1, 1])
    ctrl = (start + end) / 2 + perp
    dur = float(np.clip(chord / 900.0, 0.3, 0.55))
    from ..sim.steering import Maneuver, bezier
    return Maneuver("dart", duration=dur, windup=0.12,
                    cruise=1150, max_accel=8200,
                    _fn=lambda t: bezier(start, ctrl, end, t))


class Actor:
    """One preview creature: a caged Sim plus its scene dressing."""

    def __init__(self, key, form, center, region):
        bp = BodyParams(n_outer=int(form["actor"]["n_outer"]))
        p = Params(maneuver_cooldown=9999.0,
                   size_scale=float(form["actor"]["size"]))
        p.activity = 0.55
        self.key = key
        self.form = form
        self.sim = Sim(region, p, body_params=bp, center=center,
                       seed=int(form["actor"]["seed"]))
        self.alpha = 0.0            # fade-in/out for the renderer
        self.reacted = False        # beat latch — one reaction each

    @property
    def brain(self):
        return self.sim.brain

    @property
    def center(self):
        return self.sim.body.center


class SceneDirector:
    """Drives the meeting. `step(dt)` advances scene time, the actor
    sims (fixed-step internally), the spark's scripted descent and the
    beat latches. The owning runtime handles toy physics, rendering
    and the chooser — the director only exposes state."""

    def __init__(self, den_rect: Rect, toy, seed=5):
        self.rect = den_rect
        self.toy = toy                       # the Den's ToyWorld
        self.region = Region([den_rect])
        self.t = 0.0
        self.phase = "drift"
        self.actors = {}
        self.spark = None                    # (x, y) while descending
        self.spark_landed = False
        self.caught = False
        self.catch_pos = None
        self.bursts = []                     # [(x, y, t0)] for the renderer
        self.finished = False
        self.chosen = None
        self._acc = 0.0
        self._beat_t = {}                    # phase -> scene t entered
        self._land_at = (float(den_rect.left) + den_rect.width * 0.52,
                         float(den_rect.top) + den_rect.height * 0.58)
        self._spark_from = (float(den_rect.left) + den_rect.width * 0.30,
                            float(den_rect.top) - 30.0)
        self._seed = seed
        w, h = den_rect.width, den_rect.height
        spawns = {
            "que": (den_rect.left + w * 0.22, den_rect.top + h * 0.42),
            "piv": (den_rect.left + w * 0.80, den_rect.top + h * 0.35),
            "glim": (den_rect.left + w * 0.52, den_rect.top + h * 0.16),
        }
        for key in ("que", "piv", "glim"):
            self.actors[key] = Actor(key, FORMS[key], spawns[key],
                                     self.region)

    # ------------------------------------------------------------ flow
    @property
    def chooser_ready(self):
        return self.phase == "choose"

    def choose(self, form_key):
        if form_key in FORMS:
            self.chosen = form_key
        self._enter("scatter")

    def skip(self):
        self._enter("scatter")

    def _enter(self, phase):
        if self.phase != phase:
            self._beat_t[phase] = self.t
            self.phase = phase

    def _since(self, phase):
        return self.t - self._beat_t.get(phase, 0.0)

    # ------------------------------------------------------------ step
    def step(self, dt):
        if self.finished:
            return
        self.t += dt
        self._acc += dt
        n = 0
        while self._acc >= H and n < 30:
            for a in self.actors.values():
                a.sim.step(H)
            self._acc -= H
            n += 1
        if self._acc > H * 30:
            self._acc = 0.0
        self._phase_step(dt)
        self._fades(dt)

    def _fades(self, dt):
        for a in self.actors.values():
            if self.phase in ("scatter",):
                a.alpha = max(0.0, a.alpha - dt / SCATTER_S)
            else:
                a.alpha = min(1.0, a.alpha + dt / 1.2)
        if self.phase == "scatter" and \
                all(a.alpha <= 0.0 for a in self.actors.values()):
            self.finished = True

    def _phase_step(self, dt):
        ph = self.phase
        if ph == "drift":
            if self.t >= DRIFT_S:
                self._enter("spark_in")
        elif ph == "spark_in":
            f = min(1.0, self._since("spark_in") / SPARK_IN_S)
            # ease-out descent with a gentle sway — a falling mote,
            # not a dropped stone
            e = 1.0 - (1.0 - f) ** 2.2
            x0, y0 = self._spark_from
            x1, y1 = self._land_at
            sway = np.sin(f * 5.2) * 26.0 * (1.0 - f)
            self.spark = (x0 + (x1 - x0) * e + sway,
                          y0 + (y1 - y0) * e)
            if f >= 1.0:
                # touchdown: the spark becomes a real toy piece wherever
                # it landed — everything after is physics, not script.
                # The toy world is den-local; the scene thinks in
                # desktop coordinates, so convert at the seam.
                self.toy.add_piece(Piece("spark", "spark",
                                         x1 - self.rect.left,
                                         y1 - self.rect.top,
                                         rot=1.1))
                self.spark_landed = True
                self.spark = None
                self._enter("react")
        elif ph == "react":
            self._react_que()
        elif ph == "examine":
            self._react_piv()
        elif ph == "flourish":
            self._react_glim()
        elif ph == "caught":
            if self._since("caught") >= CHOOSE_AFTER_S:
                self._enter("choose")

    # ------------------------------------------------------------ beats
    def _spark_piece(self):
        return self.toy.piece("spark")

    def _spark_desktop(self):
        """The spark piece in desktop coordinates (the toy is den-local,
        the actors live in desktop space like everything else)."""
        p = self._spark_piece()
        if p is None:
            return None
        return np.array([self.rect.left + p.x, self.rect.top + p.y])

    def _react_que(self):
        que = self.actors["que"]
        at = self._spark_desktop()
        if at is None:
            self._enter("examine")
            return
        if not que.reacted and \
                self._since("react") >= que.form["reaction_s"]:
            m = _targeted_dart(que.center.copy(), at, que.sim.rng,
                               self.region,
                               scale=float(que.form["actor"]["size"]))
            if que.brain.stage(m, source="scene"):
                que.reacted = True
                que.brain.attend(at, 0.7, "glance")
        d = float(np.linalg.norm(que.center - at))
        if que.reacted and d < BAT_DETECT_R:
            self._enter("examine")
        elif que.reacted and self._since("react") > 4.0:
            self._enter("examine")        # whiffed bat still moves on

    def _react_piv(self):
        piv = self.actors["piv"]
        at = self._spark_desktop()
        if at is None:
            self._enter("flourish")
            return
        if not piv.reacted and \
                self._since("examine") >= piv.form["reaction_s"]:
            # a cautious approach to a stand-off, then a held study of
            # the exact spot the spark skittered to — the odd detail
            toward = piv.center - at
            n = float(np.linalg.norm(toward)) or 1.0
            stand = at + toward / n * 105.0
            try:
                m = st.make_peek(piv.center.copy(), piv.sim.rng,
                                 self.region,
                                 scale=float(piv.form["actor"]["size"]),
                                 at=stand, stay=True)
            except Exception:
                m = None
            if m is not None and piv.brain.stage(m, source="scene"):
                piv.reacted = True
                piv.brain.attend(at, 0.85, "study")
        if piv.reacted:
            # hold the gaze on the piece as long as the beat lasts —
            # the study refreshes while it keeps skittering to a stop
            if int(self.t * 2) % 2 == 0:
                piv.brain.attend(at, 0.6, "study")
        if self._since("examine") >= piv.form["reaction_s"] + 3.2:
            self._enter("flourish")

    def _react_glim(self):
        glim = self.actors["glim"]
        at = self._spark_desktop()
        if at is None:
            self._catch(glim, None)
            return
        if not glim.reacted and \
                self._since("flourish") >= glim.form["reaction_s"]:
            # the wait is the point: a theatrical swoop that arrives
            # *at* the spark — the reveal, not the chase
            try:
                m = st.make_swoop(glim.center.copy(), glim.sim.rng,
                                  self.region,
                                  scale=float(glim.form["actor"]["size"]),
                                  at=at)
            except Exception:
                m = None
            if m is not None and glim.brain.stage(m, source="scene"):
                glim.reacted = True
                glim.brain.attend(at, 0.9, "glance")
        d = float(np.linalg.norm(glim.center - at))
        if glim.reacted and d < CATCH_R:
            self._catch(glim, at)
        elif glim.reacted and self._since("flourish") > 6.0:
            self._catch(glim, at)          # the show must end somewhere

    def _catch(self, glim, at):
        if self.caught:
            return
        self.caught = True
        pos = at if at is not None else glim.center.copy()
        self.catch_pos = (float(pos[0]), float(pos[1]))
        self.bursts.append((self.catch_pos[0], self.catch_pos[1], self.t))
        self._enter("caught")

    # ------------------------------------------------------------ read
    def actor_snapshots(self):
        """(key, form, sim, alpha) tuples for the renderer."""
        return [(a.key, a.form, a.sim, a.alpha)
                for a in self.actors.values()]
