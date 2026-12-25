"""The first making — a scripted beat, once per toy.

Piv inspects the shards on the bench, draws them together one fit at a
time, snaps them into the weather toy, and tries it: one tap, a tiny
cloud, one flash. Then the beat is over and he goes back to being Piv.

Everything here is a *scripted beat* — no companion rng anywhere.
Attention goes through the brain's rng-free seams (attend / regard /
waypoint), piece motion is a deterministic scripted glide, and the only
noise comes from the den-local rng the runtime hands in. The creature
is never possessed: performs, startles and genuine business pause the
guidance exactly as they pause the commute home, and the beat simply
reads around them.

Persistence honesty: the transformation itself is a single atomic call
(`ToyWorld.assemble_weather`). An exit mid-beat leaves the loose pieces
wherever they physically are — which reloads as the original pieces,
and the beat may play again. An exit after the snap holds the finished
toy, and the beat never plays again.
"""

from __future__ import annotations

import math

import numpy as np

from ..sim.brain import State
from .craft import EFFECTS, STRUCTURES, blueprint as blueprint_spec

INSPECT_S = 4.5          # look at each shard, one after another
GATHER_S = 5.6           # two come together, a held fit, the third joins
GATHER_WAVE2_AT = 2.6    # the held beat — the first fit reads as a try
GLIDE_K = 3.2            # 1/s exponential approach of the scripted glide
TEST_S = 4.2             # watching his own work, then the tap
TEST_TAP_AT = 1.6        # the moment of the first tap inside the test
NOTICE_GAP_S = 1.1       # attention refresh cadence while working

# the bench: where making belongs. Assembly is drawn into this zone even
# when the shards lie elsewhere — he moves the work to the workbench.
BENCH_X = (0.22, 0.78)   # fractions of den width
BENCH_Y = (0.55, 0.85)   # fractions of den height
FORMATION_R = 23.0       # px — the triangle the shards fit into


# species hands in the timing — Que builds briskly, Glim holds every
# beat a little longer, Piv is the reference pace. The rhythm of the
# making is species-visible behavior, not decoration.
SPECIES_PACE = {"que": 0.82, "piv": 1.0, "glim": 1.28}


class BuildDirector:
    """One-shot choreographer for a making. The runtime owns its
    lifetime: created when the resident is home, settled, and the
    bench is ready; dropped when the beat finishes. v2: what gets made
    is the plan the creative mind wrote — blueprint, materials, motif,
    params — and the choreography adapts to it."""

    def __init__(self, toy, rect, rng, plan=None, species=None):
        self.toy = toy
        self.rect = rect                # desktop-space den Rect
        self.rng = rng                  # the den-local rng, never the sim's
        self.plan = dict(plan) if plan else {
            "blueprint": "weather_machine", "materials": {},
            "motif": {"type": "arc", "key": None}, "params": {},
            "created": {}}
        self.species = species
        self.pace = SPECIES_PACE.get(str(species), 1.0)
        self.phase = "inspect"
        self.t = 0.0
        self.finished = False
        self.snapped = False            # the transformation happened
        self.bursts = []                # [(x, y, t0)] desktop coords
        self._notice_next = 0.0
        self._study_idx = 0
        self._assemble_at = None        # den-local bench point
        self._formation = {}            # pid -> (x, y) den-local target
        self.assist_claims = {}         # pid -> True while the little
                                        # one's errand owns the piece;
                                        # the glide honestly waits
        self._tapped = False
        self.events = []

    # ---------------------------------------------------------- helpers
    def _local(self, piece):
        return (float(piece.x), float(piece.y))

    def _desktop(self, x, y):
        return (self.rect.left + x, self.rect.top + y)

    def _centroid_local(self):
        ps = self.toy.pieces
        if not ps:
            return (self.rect.width * 0.5, self.rect.height * 0.7)
        return (sum(p.x for p in ps) / len(ps),
                sum(p.y for p in ps) / len(ps))

    def _bench_point(self, cx, cy):
        w, h = float(self.rect.width), float(self.rect.height)
        return (min(max(cx, w * BENCH_X[0]), w * BENCH_X[1]),
                min(max(cy, h * BENCH_Y[0]), h * BENCH_Y[1]))

    def _guide(self, brain, x, y, salience=0.6):
        """Attention + gentle travel toward a den-local point. All
        rng-free seams; every refusal is fine — the beat reads around
        whatever the creature is honestly doing instead."""
        at = self._desktop(x, y)
        try:
            brain.regard.notice(np.array(at, dtype=float), brain.t,
                                salience=salience)
        except Exception:
            pass
        if brain.state == State.WANDER:
            try:
                brain.waypoint = np.array(at, dtype=float).copy()
                brain.wp_deadline = brain.t + 1.0
            except Exception:
                pass

    def _release_guidance(self, brain):
        try:
            brain.waypoint = None
        except Exception:
            pass

    # ------------------------------------------------------------ stepping
    def step(self, dt, now, brain):
        if self.finished:
            return
        self.t += dt
        ph = self.phase
        if ph == "inspect":
            self._step_inspect(dt, now, brain)
        elif ph == "gather":
            self._step_gather(dt, now, brain)
        elif ph == "snap":
            self._step_snap(now, brain)
        elif ph == "test":
            self._step_test(dt, now, brain)

    def _enter(self, phase):
        self.phase = phase
        self.t = 0.0

    # ---------------------------------------------------------- inspect
    def _step_inspect(self, dt, now, brain):
        ps = self.toy.pieces
        if len(ps) < 2:
            self.finished = True          # nothing to make a toy from
            return
        # study each shard in turn — the odd-detail look, one at a time
        if now >= self._notice_next and ps:
            p = ps[self._study_idx % len(ps)]
            self._study_idx += 1
            at = self._desktop(*self._local(p))
            try:
                brain.attend(at, 0.6, "study", kind="build",
                             cid="build_inspect")
            except Exception:
                pass
            self._notice_next = now + INSPECT_S / (len(ps) + 1)
        cx, cy = self._centroid_local()
        self._guide(brain, cx, cy, salience=0.55)
        if self.t >= INSPECT_S * self.pace:
            self._plan_gather()
            self._enter("gather")
            self.events.append("build_gather")

    # ----------------------------------------------------------- gather
    def _plan_gather(self):
        cx, cy = self._centroid_local()
        self._assemble_at = self._bench_point(cx, cy)
        ax, ay = self._assemble_at
        spec = blueprint_spec(self.plan.get("blueprint"))
        structure = STRUCTURES.get(spec["structure"]) if spec else None
        offsets = structure["formation"] if structure else None
        n = len(self.toy.pieces)
        for i, p in enumerate(self.toy.pieces):
            if offsets and i < len(offsets):
                ox, oy = offsets[i]
                self._formation[p.pid] = (ax + ox * FORMATION_R,
                                          ay + oy * FORMATION_R)
            else:
                # extra pieces beyond the structure's members seat in a
                # quiet outer orbit — they are material too
                ang = -math.pi / 2 + i * (2 * math.pi / max(3, n))
                rr = FORMATION_R * (1.5 if offsets else 1.0)
                self._formation[p.pid] = (
                    ax + math.cos(ang) * rr,
                    ay + math.sin(ang) * rr)

    def _step_gather(self, dt, now, brain):
        ax, ay = self._assemble_at
        self._guide(brain, ax, ay, salience=0.65)
        wave2 = self.t >= GATHER_WAVE2_AT * self.pace
        k = 1.0 - math.exp(-dt * GLIDE_K)
        for i, p in enumerate(self.toy.pieces):
            if i >= 2 and not wave2:
                continue                # the held beat: the first fit waits
            if p.pid in self.assist_claims:
                continue                # the little one's errand — his
                                        # body moves it or it waits for
                                        # the mentor's patience, never
                                        # both at once
            if p.carried:
                continue                # in small hands this frame
            target = self._formation.get(p.pid)
            if target is None:
                continue
            p.x += (target[0] - p.x) * k
            p.y += (target[1] - p.y) * k
            p.vx = 0.0                  # scripted hands are steadier
            p.vy = 0.0                  # than sliding physics
            p.rot += dt * 0.6           # a slow turn as it seats
        if self.t >= GATHER_S * self.pace:
            self._enter("snap")

    # ------------------------------------------------------------- snap
    def _step_snap(self, now, brain):
        # physical truth at the transformation: what joins the making is
        # what is actually AT the bench — loose pieces gathered into
        # formation, plus anything small hands are holding inside the
        # formation circle. A piece the little one is still carrying
        # across the room is not part of what was made; it survives
        # the snap in his hands, and his errand simply becomes one for
        # the bench stock instead.
        participants = None
        ax, ay = self._assemble_at or (None, None)
        if ax is not None:
            participants = set()
            for piece in self.toy.pieces:
                d = math.hypot(piece.x - ax, piece.y - ay)
                if piece.carried:
                    # in-hand pieces join only when the carrier has
                    # truly brought them into the making's heart
                    if d < 120.0:
                        participants.add(piece.pid)
                elif d < 170.0:
                    participants.add(piece.pid)
        made = self.toy.assemble(
            self.plan.get("blueprint", "weather_machine"),
            materials=self.plan.get("materials"),
            motif=self.plan.get("motif"),
            params=self.plan.get("params"),
            created=self.plan.get("created"),
            participants=participants)
        self.snapped = True
        if made is not None:
            self.events.append("build_snap")
            self.events.append("made:%s" % self.plan.get("blueprint"))
            self.bursts.append((self.rect.left + made.x,
                                self.rect.top + made.y, now))
        self._enter("test")
        self.events.append("build_first_test")

    # ------------------------------------------------------------- test
    def _made_piece(self):
        if not self.toy.inventions:
            return None
        return self.toy.inventions[-1]

    def _step_test(self, dt, now, brain):
        piece = self._made_piece() or self.toy.weather_piece()
        if piece is None:
            self.finished = True
            return
        # watch from a little way off — close enough to touch, not
        # standing on it; the first look at what he made
        watch_x = piece.x - 46.0
        watch_y = piece.y - 30.0
        self._guide(brain, watch_x, watch_y, salience=0.7)
        bp_row = blueprint_spec(self.plan.get("blueprint",
                                              "weather_machine")) or {}
        effect = EFFECTS.get(bp_row.get("effect", "weather"))
        interaction = effect["interaction"] if effect else "tap"
        effect_name = bp_row.get("effect", "weather")
        if not self._tapped and self.t >= TEST_TAP_AT * self.pace:
            self._tapped = True
            if interaction == "tap":
                if piece.tap(now):
                    # the legacy event name stays exact for the machine
                    # it has always described; other answers are their own
                    self.events.append(
                        "weather_tap" if effect_name == "weather"
                        else "invention_tested")
                # the tap itself: a tiny physical flinch so the object
                # reads as touched, not spontaneous
                piece.vx += 34.0
                piece.vy -= 22.0
            else:
                # proximity effects are not poked — they are woken:
                # the maker simply stays close, and the lamp answers.
                # The lingering IS the test.
                self.events.append("invention_tested")
            try:
                brain.regard.notice(
                    np.array(self._desktop(piece.x, piece.y), dtype=float),
                    brain.t, salience=0.95)
            except Exception:
                pass
        if interaction != "tap" and self._tapped and piece is not None:
            # hold the close watch through the test — the creature's
            # own nearness feeds the answer it is watching for
            self._guide(brain, piece.x - 30.0, piece.y - 20.0,
                        salience=0.75)
        if self.t >= TEST_S * self.pace:
            self._release_guidance(brain)
            self.finished = True
            self.events.append("build_done")
