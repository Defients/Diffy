"""The apprentice mind — a small utility loop, never a Brain.

The directive's discipline, held literally: no behavioral director, no
curiosity engine, no spatial model, no glass, no duet. What remains is
the honest minimum a little creature needs — desires scored as data,
arbitrated with hysteresis so he never flaps, and steering primitives
shared with the companion's own body. Everything he does, he does with
his body, in the room, in shared physics.

Determinism: the mind's only randomness draws from its own rng stream
(seeded per actor). It never reads wall-clock, never touches the
companion's rng — the fingerprint anchors cannot drift because of him.

Weight units: desire scores are utility-like numbers, not probabilities
— highest wins, current state holds a loyalty bonus. The registry's
temperament channels scale the urges; development (observation mass,
skill) scales them again. The loop is inspectable: `why` always names
the last arbitration, because reasons-as-data is the house convention.
"""

from __future__ import annotations

import math

import numpy as np

from ...sim import steering as st

# states — the utility loop's vocabulary
IDLE = "idle"
FOLLOW = "follow"
OBSERVE = "observe"
FETCH = "fetch"
CARRY = "carry"
HARVEST = "harvest"
REST = "rest"

# arbitration
LOYALTY = 0.25           # current-state hysteresis bonus
SWAP_MIN_S = 0.9         # never re-arbitrate faster than this


class Gaze:
    """The littlest regard — a focus point, smoothed, with the three
    channels the creature shader reads: direction, openness, interest,
    mode. Implemented small rather than reused because the real Regard
    is woven into the Brain's attention machinery; what the apprentice
    needs is honestly a tenth of it."""

    def __init__(self):
        self.dir = np.array([0.0, 1.0])
        self.openness = 1.0
        self.interest = 0.0
        self.mode = ""               # "" | watch | study | doze
        self._target_dir = np.array([0.0, 1.0])
        self._target_interest = 0.0

    def look(self, frm, at, interest, mode="watch"):
        dx, dy = float(at[0] - frm[0]), float(at[1] - frm[1])
        n = math.hypot(dx, dy)
        if n > 1e-3:
            self._target_dir = np.array([dx / n, dy / n])
        self._target_interest = float(np.clip(interest, 0.0, 1.0))
        self.mode = mode
        self.openness = min(1.0, self.openness + 0.1)

    def settle(self):
        self._target_interest = 0.12
        if self.mode != "doze":
            self.mode = ""

    def doze(self):
        self.mode = "doze"

    def step(self, dt):
        k = min(1.0, dt * 6.5)
        self.dir = self.dir + (self._target_dir - self.dir) * k
        self.interest += (self._target_interest - self.interest) * k
        target_open = 0.25 if self.mode == "doze" else 1.0
        self.openness += (target_open - self.openness) * min(1.0, dt * 2.0)

    def as_dict(self):
        return {"mode": self.mode,
                "dir": (round(float(self.dir[0]), 4),
                        round(float(self.dir[1]), 4)),
                "openness": round(float(self.openness), 3),
                "interest": round(float(self.interest), 3)}


class ApprenticeMind:
    """One little mind. Constructed with the registry's temperament and
    motion channels; stepped by the actor with a view of the room."""

    def __init__(self, spec, rng):
        self.spec = spec
        self.rng = rng
        temp = spec["temperament"]
        self.eagerness = float(temp["eagerness"])
        self.boldness = float(temp["boldness"])
        self.restlessness = float(temp["restlessness"])
        self.care = float(temp["care"])
        mot = spec["motion"]
        self.cruise = float(mot["cruise"])
        self.slow_radius = float(mot["slow_radius"])
        self.gain = float(mot["gain"])
        self.max_accel = float(mot["max_accel"])
        self.carry_cruise = float(mot["carry_cruise"])
        self.fumble_rate = float(spec["fumble_rate"])

        self.state = IDLE
        self.t_state = 0.0
        self.t = 0.0
        self._swap_at = 0.0
        self.gaze = Gaze()
        self.why = {"state": IDLE, "scores": {}}

        # wander bookkeeping
        self._wp = None
        self._rest_at = self.t + self._restless_gap()
        self._rest_dur = 5.0           # re-latched at every rest entry
        # task bookkeeping
        self._assignment = None      # dict from a director, adopted whole
        self._carrying = None        # pid while in CARRY
        self._carry_target = None
        self._fumble_risk = 0.0
        self._harvest_strikes = 0
        self._strike_t = 0.0
        # development inputs, set by the actor from persisted state
        self.skills = {"carry": 0.0, "harvest": 0.0}
        self.stage = 0               # 0 newcomer 1 observer 2 imitator 3 assistant
        # intents surfaced to the actor each step (consumed, never latched)
        self.intents = []

    # ------------------------------------------------------------ helpers
    def _restless_gap(self):
        return float(self.rng.uniform(6.0, 14.0) / max(0.3, self.restlessness))

    def _enter(self, state):
        self.state = state
        self.t_state = 0.0
        self.why["state"] = state
        if state != CARRY:
            self._fumble_risk = 0.0
        if state == REST:
            self._rest_dur = float(self.rng.uniform(4.0, 7.0)
                                   * (1.5 - self.restlessness))

    def _say(self, kind, **kw):
        ev = {"kind": kind}
        ev.update(kw)
        self.intents.append(ev)

    # ------------------------------------------------------- arbitration
    def _score(self, view):
        """Desires as data. view is the room as the apprentice may know
        it: companion position/activity, loose pieces, the bench, any
        outcrop, and whatever assignment a director has made. Nothing
        here is secret knowledge — proximity and line-of-room only."""
        d = {}
        pos = view["self"]
        comp = view.get("companion")
        teach = view.get("teachable")

        if self._assignment is not None and self._carrying is None:
            d[FETCH] = 0.9
        elif self._carrying is not None:
            d[CARRY] = 1.0                     # finish what you carry
        if teach is not None and self._carrying is None:
            # a teachable moment — distance-decayed curiosity, eagerness-
            # scaled. Watching the master is the whole point of him.
            dx = teach["focus"][0] - pos[0]
            dy = teach["focus"][1] - pos[1]
            near = 1.0 / (1.0 + math.hypot(dx, dy) / 320.0)
            d[OBSERVE] = (0.35 + 0.45 * self.eagerness) * (0.5 + 0.5 * near)
        if (view.get("outcrop") is not None and view.get("pickaxe") and self._carrying is None
                and self.stage >= 1 and self._assignment is None):
            # honest work when there's nothing better — development-
            # gated: the newcomer doesn't yet know what the pickaxe is
            # for; the observer has watched shaping and digging enough
            # to want to try.
            d[HARVEST] = 0.30 + 0.2 * self.skills.get("harvest", 0.0)
        if comp is not None and self._carrying is None:
            dx = comp["pos"][0] - pos[0]
            dy = comp["pos"][1] - pos[1]
            dist = math.hypot(dx, dy)
            # follow when the companion is going somewhere — the farther
            # ahead, the stronger the pull. Boldness shrinks the orbit.
            moving = min(1.0, comp.get("speed", 0.0) / 240.0)
            far = min(1.0, dist / 300.0)
            d[FOLLOW] = (0.10 + 0.30 * self.eagerness) * (0.3 + 0.7 * moving) * far
        if self.t > self._rest_at and self._carrying is None:
            d[REST] = 0.22
        d[IDLE] = 0.08
        return d

    def _arbitrate(self, view):
        scores = self._score(view)
        if self.t < self._swap_at and self.state in scores:
            return                      # hysteresis: commitment is real
        # loyalty is commitment — and idleness is the absence of one.
        # Only a task in progress earns the hysteresis bonus; wander and
        # rest yield to anything genuinely better.
        if self.state in scores and self.state in (FETCH, CARRY, OBSERVE, HARVEST):
            scores[self.state] = scores.get(self.state, 0.0) + LOYALTY
        best = max(scores, key=scores.get)
        self.why["scores"] = {k: round(v, 3) for k, v in scores.items()}
        if best != self.state:
            self._enter(best)
            self._swap_at = self.t + SWAP_MIN_S

    # ------------------------------------------------------------- step
    def step(self, dt, body_center, body_vel, view):
        """One fixed step. Returns (drive, brace, extra_damping) for the
        body; side effects are intents the actor executes against the
        world (grab, drop, strike) — decisions here, physics there."""
        self.t += dt
        self.t_state += dt
        self.intents.clear()
        lesson = view.get("lesson")
        if lesson:
            target, focus = lesson
            state = OBSERVE if focus is not None else "copy"
            if state != self.state:
                self._enter(state)
            self.gaze.look(body_center, focus if focus is not None else target, .97, "study")
            self.gaze.step(dt)
            # Familiar gestures settle more precisely on each turn.
            drive = st.arrive(body_center, body_vel, target, self.cruise,
                              slow_radius=62., gain=self.gain + 2*self.skills.get("gesture", 0.),
                              max_accel=self.max_accel)
            return drive, 0., 0.
        if self.state == "copy":
            self._enter(IDLE)
        self._arbitrate(view)

        drive = np.zeros(2)
        brace = 0.0
        damping = 0.0
        pos = np.asarray(body_center, dtype=float)

        handler = {
            IDLE: self._do_idle, FOLLOW: self._do_follow,
            OBSERVE: self._do_observe, FETCH: self._do_fetch,
            CARRY: self._do_carry, HARVEST: self._do_harvest,
            REST: self._do_rest,
        }[self.state]
        target, speed = handler(pos, view)
        if target is not None:
            drive = st.arrive(pos, body_vel, target, speed,
                              slow_radius=self.slow_radius,
                              gain=self.gain, max_accel=self.max_accel)
        else:
            damping = 1.6
        self.gaze.step(dt)
        return drive, brace, damping

    # ---------------------------------------------------------- states
    def _do_idle(self, pos, view):
        self.gaze.settle()
        rect = view["rect"]
        if self._wp is None or np.linalg.norm(self._wp - pos) < 26.0:
            # a new small somewhere — bounded inside the room's floor
            # band, because little creatures live low
            x0, y0, w, h = rect
            nx = float(self.rng.uniform(x0 + w * 0.15, x0 + w * 0.85))
            ny = float(self.rng.uniform(y0 + h * 0.55, y0 + h * 0.86))
            self._wp = np.array([nx, ny])
        return self._wp, self.cruise * 0.55

    def _do_follow(self, pos, view):
        comp = view.get("companion")
        if comp is None:
            return None, 0.0
        # an eager orbit — boldness sets how close he dares
        orbit = 120.0 - 55.0 * self.boldness
        cp = np.asarray(comp["pos"], dtype=float)
        dvec = pos - cp
        n = np.linalg.norm(dvec)
        if n < 1.0:
            dvec = np.array([1.0, 0.0])
            n = 1.0
        target = cp + dvec / n * orbit
        self.gaze.look(pos, cp, 0.5, "watch")
        # eagerness: he hurries — the overshoot is the comedy, free
        # from the steering numbers themselves
        return target, self.cruise

    def _do_observe(self, pos, view):
        teach = view.get("teachable")
        if teach is None:
            return None, 0.0
        focus = np.asarray(teach["focus"], dtype=float)
        comp = view.get("companion")
        at = np.asarray(comp["pos"], dtype=float) if comp is not None else focus
        # watch from a respectful ring, leaning in — restless ones
        # cannot quite hold still, and the fidget IS the tell
        dvec = pos - at
        n = np.linalg.norm(dvec)
        ring = 95.0 - 30.0 * self.eagerness
        if n < 1.0:
            dvec = np.array([1.0, 0.0])
            n = 1.0
        target = at + dvec / n * ring
        interest = 0.55 + 0.35 * min(1.0, self.eagerness)
        self.gaze.look(pos, focus, interest, "study")
        # fidget: the target drifts a little around the ring
        if self.restlessness > 0.4:
            wob = math.sin(self.t * 2.1) * 14.0 * self.restlessness
            target = target + np.array([wob, 0.0])
        return target, self.cruise * 0.5

    def _do_fetch(self, pos, view):
        a = self._assignment
        if a is None:
            return None, 0.0
        if a.get("act") == "visit":
            # going to try something — no carrying, just the small
            # pilgrimage and the attempt at the end of it
            target = np.asarray(a["target"], dtype=float)
            self.gaze.look(pos, target, 0.65, "watch")
            if np.linalg.norm(target - pos) < 26.0:
                self._say("visit", what=a.get("what"), ref=a.get("ref"))
                self._assignment = None
                self._enter(IDLE)
                return None, 0.0
            return target, self.cruise * 0.8
        piece = view["pieces"].get(a["pid"])
        if piece is None or piece.get("carried"):
            # someone already has it — the errand is done or impossible;
            # release rather than chase forever
            if piece is not None and piece.get("carried") == view.get("self_key"):
                self._enter(CARRY)
                return None, 0.0
            self._say("abort_fetch", pid=a["pid"])
            self._assignment = None
            self._enter(IDLE)
            return None, 0.0
        target = np.array([piece["x"], piece["y"]])
        self.gaze.look(pos, target, 0.6, "watch")
        if np.linalg.norm(target - pos) < 30.0:
            self._say("grab", pid=a["pid"])
        return target, self.cruise

    def _do_carry(self, pos, view):
        if self._carrying is None:
            self._enter(IDLE)
            return None, 0.0
        target = self._carry_target
        if target is None:
            self._say("drop", pid=self._carrying, why="no-target")
            self._carrying = None
            self._enter(IDLE)
            return None, 0.0
        target = np.asarray(target, dtype=float)
        self.gaze.look(pos, target, 0.5, "watch")
        # the fumble: a Poisson hazard — per-step probability rate*dt,
        # so sustained speed means sustained exposure but a careful slow
        # carry is genuinely safe. The comedy is physics, the rate is
        # temperament, the mercy is skill.
        sp = float(np.linalg.norm(np.asarray(view.get("self_vel", (0, 0)))))
        if sp > 120.0:
            skill = self.skills.get("carry", 0.0)
            rate = self.fumble_rate * (1.0 - 0.65 * min(1.0, skill)) \
                * (sp / 300.0) * (1.2 - self.care)
            if self.rng.random() < rate * view["dt"]:
                self._say("drop", pid=self._carrying, why="fumble")
                # mortified half-beat, then twice as eager: the dropped
                # piece becomes the errand again, immediately
                if self._assignment is not None:
                    self._carrying = None
                    self._enter(FETCH)
                    return None, 0.0
        if np.linalg.norm(target - pos) < 34.0:
            self._say("deliver", pid=self._carrying)
        return target, self.carry_cruise

    def _do_harvest(self, pos, view):
        out = view.get("outcrop")
        if out is None:
            self._harvest_strikes = 0
            return None, 0.0
        tool = view.get("pickaxe")
        if not tool:
            return None, 0.
        if not tool["held"]:
            target = np.array([tool["x"], tool["y"]])
            self.gaze.look(pos, target, .82, "study")
            if np.linalg.norm(target - pos) < 32.:
                self._say("take_tool", tid=tool["tid"])
                self._strike_t = .42
            return target, self.cruise
        target = np.array([out["x"], out["y"]])
        dist = np.linalg.norm(target - pos)
        self.gaze.look(pos, target, 0.7, "study")
        if dist > 44.0:
            self._strike_t = .42
            return target, self.cruise
        # in range: strike rhythm — eager rapid little efforts, each
        # one a hop of acceleration the soft body turns into comedy
        self._strike_t -= view["dt"]
        if self._strike_t <= 0.0:
            self._strike_t = 0.55 + 0.25 * self.rng.random()
            self._harvest_strikes += 1
            self._say("strike", at=(float(target[0]), float(target[1])),
                      count=self._harvest_strikes)
        return target + np.array([0.0, 18.0]), self.cruise * 0.3

    def _do_rest(self, pos, view):
        self.gaze.doze()
        if self.t_state > self._rest_dur \
                or self._score(view).get(FETCH, 0) > 0.5:
            self._rest_at = self.t + self._restless_gap()
            self.gaze.mode = ""
            self._enter(IDLE)
        return None, 0.0

    # -------------------------------------------------- director-facing
    def assign(self, task):
        """A director's errand: {"pid": ..., "target": (x, y)}. The mind
        adopts it whole — assignments outrank ambient desires by score,
        never by force."""
        self._assignment = dict(task)
        self._assignment.setdefault("act", "fetch")
        self._carry_target = tuple(task["target"]) if task.get("target") else None

    def clear_assignment(self):
        self._assignment = None

    def note_grabbed(self, pid):
        self._carrying = pid

    def note_dropped(self):
        self._carrying = None

    def note_delivered(self):
        self._carrying = None
        self._assignment = None
        self._enter(IDLE)
