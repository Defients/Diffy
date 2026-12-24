"""Regard — where Diffy is looking.

The state machine says what the body is doing. Regard says what has
been noticed. The bright core (the shader's inner light) pools along
this direction before any maneuver commits, so attention reads as
attention: a glance at a new window, a watch on a threat, a slow close
when the creature dozes on a ledge.

Deterministic. No rng. Haunts are a fixed-capacity map of places the
creature itself settled — its own body, never a cursor log, never
written to disk.

Modes
    notice    a short saccade toward something that just became salient
    study     a sustained look at a curiosity target (~2.5 s)
    pursuit   smooth tracking while curious, listening, or ready to ask
    touch     the hand on the skin
    watch     startle / evade — eyes stay on the threat
    intent    look along a committed maneuver
    doze      rest; the light droops and closes
    haunt     tired, and a familiar resting place is nearby
    recall    a difference left on the glass, near enough to look back at
    drift     travel direction, or a slow idle scan
"""

from __future__ import annotations

import math

import numpy as np


# (natural frequency rad/s, damping ratio). Notice is a saccade —
# quick, slightly underdamped. Pursuit is smooth and doesn't overshoot.
_GAINS = {
    "intent":  (10.0, 0.85),
    "watch":   (14.0, 0.70),
    "touch":   (12.0, 0.75),
    "notice":  (16.0, 0.62),
    "pursuit": (6.5, 1.05),
    "study":   (7.5, 0.95),
    "doze":    (2.2, 1.20),
    "haunt":   (3.2, 1.05),
    "recall":  (4.4, 0.92),
    "drift":   (2.8, 1.00),
}

MODES = tuple(_GAINS)


def _vec(v) -> np.ndarray | None:
    if v is None:
        return None
    a = np.asarray(v, dtype=np.float64).reshape(-1)
    if a.shape[0] < 2 or not np.isfinite(a[:2]).all():
        return None
    return a[:2].copy()


class Regard:
    """Continuous gaze. One creature, one look."""

    CELL = 200                 # px — haunt grid
    MAX_HAUNTS = 32
    HAUNT_TAU = 180.0          # s — memory of a resting place
    HAUNT_FLOOR = 0.04         # below this a cell is forgotten
    HAUNT_MIN = 0.22           # affinity before it can draw the eyes
    HAUNT_RANGE = 920.0        # px — won't stare across the whole desktop
    HOME_FOND_TO_AFF = 2.0     # home fond 0.11+ draws the eyes like a haunt
    ENERGY_HAUNT = 0.50        # above this, places don't pull the gaze
    SLEEP_WINDOW = 2.5         # s — a nap can still end in a lift

    def __init__(self, enabled: bool = True):
        self.enabled = bool(enabled)
        # Desktop +Y is down. Start looking slightly upward.
        self.ang = -math.pi / 2
        self.ang_vel = 0.0
        self.dir = np.array([math.cos(self.ang), math.sin(self.ang)])
        self.openness = 0.78          # 0 closed (doze) .. 1 wide
        self.interest = 0.25          # 0 idle .. 1 locked on something
        self.hold = 0.0               # 1 = gaze already on its target
        self.mode = "drift"
        self.focus = None             # world point, or None
        self.haunts: dict[tuple[int, int], float] = {}
        # HomeMap sink — the app wires the long memory in; the sim
        # stays fully valid (and session-only) without it.
        self.home = None

        self._notice_point = None
        self._notice_until = -1.0
        self._notice_salience = 0.0
        self._study_point = None
        self._study_until = -1.0
        self._study_salience = 0.0
        self._stir_pending = False
        self._sleep_mark = -1.0e9     # last time the mode was doze
        self._stirred_for_nap = False

    # -------------------------------------------------------------- API
    def notice(self, point, t: float, salience: float = 1.0) -> None:
        """Latch a short look at `point`. A weaker glance never steals
        a hotter one that is still being held."""
        if not self.enabled:
            return
        p = _vec(point)
        if p is None:
            return
        sal = float(np.clip(salience, 0.0, 1.5))
        if sal < 0.18:
            return
        if t < self._notice_until and sal < self._notice_salience * 0.85:
            return
        self._notice_point = p
        self._notice_salience = sal
        self._notice_until = t + 0.26 + 0.34 * min(sal, 1.0)

    def study(self, point, t: float, until: float,
              salience: float = 1.0) -> None:
        """Latch a sustained look at `point` until `until` — a study
        beat sits just above a casual notice: touch, pursuit, intent,
        and a real threat still outrank it."""
        if not self.enabled:
            return
        p = _vec(point)
        if p is None:
            return
        sal = float(np.clip(salience, 0.0, 1.5))
        if sal < 0.18:
            return
        self._study_point = p
        self._study_salience = sal
        self._study_until = max(float(until), float(t))

    def consume_stir(self) -> bool:
        """True once, when a nap has just ended in a real wake.

        The brain turns that into a small upward velocity. Rng-free —
        the lift must not consume the simulation's random stream.
        """
        fired = self._stir_pending
        self._stir_pending = False
        return fired

    def as_dict(self) -> dict:
        if not self.enabled:
            return {}
        d = self.dir
        focus = None
        if self.focus is not None:
            focus = (round(float(self.focus[0]), 1),
                     round(float(self.focus[1]), 1))
        return {
            "mode": self.mode,
            "dir": (round(float(d[0]), 4), round(float(d[1]), 4)),
            "openness": round(float(self.openness), 3),
            "interest": round(float(self.interest), 3),
            "hold": round(float(self.hold), 3),
            "focus": focus,
            "haunts": len(self.haunts),
        }

    # ------------------------------------------------------------ update
    def update(
        self, dt: float, t: float, *,
        state: str,
        pos,
        vel,
        cursor,
        dist_cursor: float,
        cursor_speed: float,
        interest_radius: float,
        energy: float,
        comfort: float,
        engagement: float,
        perched: bool,
        rest_age: float,
        intent_dir,
        intent_phase: str | None,
        intent_anticipation: float,
        touching: bool,
        cursor_vel=None,
        recall=None,
        nerve: float = 0.0,
        listening: bool = False,
        ledge_goal=None,
        perch_preview=None,
    ) -> None:
        if not self.enabled:
            self._notice_until = -1.0
            self._study_until = -1.0
            self._stir_pending = False
            self.ang_vel = 0.0
            return
        dt = float(dt) if math.isfinite(dt) and dt > 0 else 0.0
        pos_v = _vec(pos)
        vel_v = _vec(vel)
        if pos_v is None:
            return
        if vel_v is None:
            vel_v = np.zeros(2)
        cur = _vec(cursor)
        cvel = _vec(cursor_vel)

        self._decay_haunts(dt)
        self._remember(pos_v, vel_v, state, comfort, perched, rest_age, dt)

        ledge_goal_v = None
        if ledge_goal is not None:
            try:
                ledge_goal_v = (float(ledge_goal[0]),
                                str(ledge_goal[1]))
            except (TypeError, IndexError, ValueError):
                ledge_goal_v = None
        perch_pt = _vec(perch_preview)

        mode, desired, focus, open_t, interest_t = self._choose(
            t, state, pos_v, vel_v, cur, cvel,
            float(dist_cursor), float(cursor_speed),
            float(interest_radius), float(energy), float(engagement),
            float(rest_age), _vec(intent_dir), intent_phase,
            float(intent_anticipation), bool(touching), _vec(recall),
            float(np.clip(nerve, 0.0, 1.0)), bool(listening),
            ledge_goal_v, perch_pt)

        # A distant glance opens the eyes and leaves the body where it
        # is. The lift is reserved for something that came close, or
        # for the creature actually engaging — once per nap. A ledge
        # walk or a perch preview opens the eyes *on the surface* — no
        # hop off the ledge, no squirm out of the carrying hand.
        if mode == "doze":
            self._sleep_mark = t
            self._stirred_for_nap = False
        elif (not self._stirred_for_nap
              and ledge_goal_v is None and perch_pt is None
              and (t - self._sleep_mark) < self.SLEEP_WINDOW
              and self._wake_worthy(
                  mode, cur, float(dist_cursor), float(cursor_speed),
                  float(interest_radius))):
            self._stir_pending = True
            self._stirred_for_nap = True

        self.mode = mode
        self.focus = None if focus is None else _vec(focus)
        omega, zeta = _GAINS[mode]
        if desired is not None:
            n = float(np.linalg.norm(desired))
            if n > 1e-6:
                target_ang = math.atan2(float(desired[1]), float(desired[0]))
                self._integrate(target_ang, omega, zeta, dt)
                self.hold = max(0.0, float(np.dot(self.dir, desired / n)))
            else:
                self.hold *= 0.9
        else:
            self.hold *= 0.9

        self._ease("openness", open_t, dt, fast=open_t > self.openness)
        self._ease("interest", interest_t, dt, fast=True)

    # ------------------------------------------------------- selection
    def _wake_worthy(self, mode, cursor, dist, speed, interest_r) -> bool:
        """Close presence, or a real engagement — not a far glance."""
        if mode in ("touch", "pursuit"):
            return True
        if mode != "notice":
            return False
        return self._close(cursor, dist, speed, interest_r)

    def _close(self, cursor, dist, speed, interest_r) -> bool:
        if cursor is None or interest_r <= 1.0:
            return False
        if dist < interest_r * 0.40:
            return True
        return speed > 50.0 and dist < interest_r * 0.90

    def _choose(
        self, t, state, pos, vel, cursor, cursor_vel,
        dist, cspeed, interest_r, energy, engagement, rest_age,
        intent_dir, intent_phase, intent_anticipation, touching,
        recall, nerve, listening, ledge_goal, perch_preview,
    ):
        # Committed action outranks everything else — the look and the
        # maneuver tell the same story.
        if state == "PERFORM" and intent_dir is not None and (
                intent_phase in ("orient", "anticipate", "flight",
                                 "follow", None)):
            n = float(np.linalg.norm(intent_dir))
            if n > 1e-6:
                d = intent_dir / n
                anti = float(np.clip(intent_anticipation, 0.0, 1.0))
                return ("intent", d, pos + d * 80.0,
                        0.84 + 0.16 * anti, 0.55 + 0.45 * anti)

        if state in ("STARTLE", "EVADE") and cursor is not None:
            return ("watch", cursor - pos, cursor, 1.0, 0.95)

        # Carried slow and calm over a real ledge: glance down at the
        # landing spot — the tuck-in reads before the hand lets go.
        if perch_preview is not None:
            return ("notice", perch_preview - pos, perch_preview,
                    0.90, 0.82)

        if touching and cursor is not None:
            return ("touch", cursor - pos, cursor, 1.0, 0.90)

        # An open turn follows the hand smoothly, even when the reader
        # keeps posting notices. Pursuit does not tow a wandering body.
        if listening and cursor is not None and \
                state in ("WANDER", "CURIOUS", "RECOVER"):
            return ("pursuit", cursor - pos, cursor, 0.92, 0.88)

        # A study latch — a curiosity target worth a held look. It
        # outranks the short notice but nothing above it.
        if t < self._study_until and self._study_point is not None:
            sal = float(np.clip(self._study_salience, 0.0, 1.0))
            return ("study", self._study_point - pos, self._study_point,
                    0.95, max(0.45, sal))

        if t < self._notice_until and self._notice_point is not None:
            sal = float(np.clip(self._notice_salience, 0.0, 1.0))
            return ("notice", self._notice_point - pos, self._notice_point,
                    1.0, max(0.35, sal))

        if nerve >= 0.22 and cursor is not None and \
                state in ("WANDER", "CURIOUS"):
            return ("pursuit", cursor - pos, cursor,
                    0.72 + 0.24 * nerve, 0.45 + 0.45 * nerve)

        if state == "CURIOUS" and cursor is not None and \
                dist < interest_r * 1.25:
            aim = cursor if cursor_vel is None else cursor + cursor_vel * 0.10
            e = float(np.clip(engagement, 0.0, 1.0))
            return ("pursuit", aim - pos, aim,
                    0.70 + 0.30 * e, 0.50 + 0.40 * e)

        close = self._close(cursor, dist, cspeed, interest_r)
        # Can't sleep with something in reach: while resting, a close
        # cursor holds the eyes open. Wandering only glances (the
        # latched notice above) so a parked cursor doesn't tow the body.
        if state == "REST" and close and cursor is not None:
            return ("notice", cursor - pos, cursor, 1.0, 0.85)
        # An active ledge walk keeps the eyes open: a sidle looks along
        # the surface, a watch tracks the hand it is sidling toward, a
        # peek leans its gaze out over the corner. None of them wake the
        # body — the eyelid opens, the feet stay planted.
        if state == "REST" and ledge_goal is not None:
            gx, gkind = ledge_goal
            if gkind == "watch" and cursor is not None:
                return ("pursuit", cursor - pos, cursor, 0.82, 0.72)
            if gkind == "peek":
                d = np.array([1.0 if gx >= pos[0] else -1.0, 0.55])
                return ("notice", d, pos + d * 90.0, 0.92, 0.85)
            if gkind == "sidle" and abs(gx - pos[0]) > 30.0:
                d = np.array([1.0 if gx >= pos[0] else -1.0, -0.08])
                return ("drift", d, np.array([gx, pos[1]]), 0.72, 0.50)
        if state == "REST" and rest_age > 0.85:
            wob = 0.17 * t
            d = np.array([0.18 * math.sin(wob), 1.0])   # droop downward
            return ("doze", d, None, 0.26, 0.12)

        speed = float(np.linalg.norm(vel))
        if energy < self.ENERGY_HAUNT and speed < 180.0 and \
                state in ("WANDER", "RECOVER", "REST"):
            place = self._best_place(pos)
            if place is not None:
                pt, aff = place[0], place[1]
                return ("haunt", pt - pos, pt,
                        0.48 + 0.12 * aff, 0.30 + 0.45 * aff)

        # A difference on the glass. Weaker than a haunt and never a
        # chase: the body only receives a small wander nudge elsewhere.
        if recall is not None and state in ("WANDER", "RECOVER", "REST") and \
                speed < 220.0:
            return ("recall", recall - pos, recall, 0.64, 0.50)

        if speed > 120.0:
            return ("drift", vel, pos + vel, 
                    0.60 + 0.18 * float(np.clip(energy, 0.0, 1.0)),
                    min(0.55, speed / 800.0))

        ang = 0.37 * t
        scan = np.array([math.sin(ang),
                         -0.25 + 0.20 * math.sin(ang * 0.63)])
        e = float(np.clip(energy, 0.0, 1.0))
        return ("drift", scan, None, 0.56 + 0.22 * e, 0.20)

    # ---------------------------------------------------------- motion
    def _integrate(self, target_ang: float, omega: float, zeta: float,
                   dt: float) -> None:
        remain = min(dt, 0.10)
        while remain > 1e-8:
            h = min(0.02, remain)
            err = (target_ang - self.ang + math.pi) % (2 * math.pi) - math.pi
            acc = err * omega * omega - self.ang_vel * (2.0 * zeta * omega)
            self.ang_vel = float(np.clip(self.ang_vel + acc * h, -14.0, 14.0))
            self.ang += self.ang_vel * h
            remain -= h
        self.ang = (self.ang + math.pi) % (2 * math.pi) - math.pi
        self.dir[0] = math.cos(self.ang)
        self.dir[1] = math.sin(self.ang)

    def _ease(self, name: str, target: float, dt: float, fast: bool) -> None:
        cur = float(getattr(self, name))
        target = float(np.clip(target, 0.0, 1.0))
        # Eyes open quickly and close slowly — sleep is a settle,
        # waking is a snap.
        tau = 0.10 if fast else 0.48
        if dt <= 0:
            return
        a = 1.0 - math.exp(-min(dt, 0.1) / tau)
        setattr(self, name, cur + (target - cur) * a)

    # ---------------------------------------------------------- haunts
    def haunt_target(self, pos):
        """The strongest nearby resting place; a fresh point, never a log."""
        place = self.place_target(pos)
        return None if place is None else (place[0], place[1])

    def place_target(self, pos):
        """(point, affinity, origin) — origin "session" (the live haunt
        buffer) or "home" (the long map). Callers that need to tell a
        fresh memory from a familiar place use this; `haunt_target`
        stays a 2-tuple for everyone else."""
        point = _vec(pos)
        if not self.enabled or point is None:
            return None
        return self._best_place(point)

    def _remember(self, pos, vel, state, comfort, perched, rest_age, dt):
        if dt <= 0 or state in ("EVADE", "STARTLE", "PERFORM"):
            return
        speed = float(np.linalg.norm(vel))
        if state == "REST" and (perched or rest_age > 1.0):
            self._note_place(pos, dt * (0.18 if perched else 0.06),
                             "perch" if perched else "haunt")
        elif state in ("WANDER", "CURIOUS", "REST") and \
                speed < 65.0 and comfort > 0.64:
            self._note_place(pos, dt * 0.035, "haunt")

    def settled_at(self, pos, weight: float = 0.5) -> None:
        """The hand deliberately placed the creature here — a stronger
        note than a passive settle, same bounded session-only map."""
        if not self.enabled:
            return
        point = _vec(pos)
        if point is not None:
            self._note_place(point, float(weight), "perch")

    def _note_place(self, pos, amount: float, kind: str = "haunt") -> None:
        if amount <= 0:
            return
        key = (int(math.floor(float(pos[0]) / self.CELL)),
               int(math.floor(float(pos[1]) / self.CELL)))
        self.haunts[key] = min(1.0, self.haunts.get(key, 0.0) + float(amount))
        while len(self.haunts) > self.MAX_HAUNTS:
            victim = min(self.haunts, key=self.haunts.get)
            del self.haunts[victim]
        home = self.home
        if home is not None:
            # the long map records the creature's own place history —
            # a fault there must never interrupt a sim step
            try:
                home.note(kind, float(pos[0]), float(pos[1]), float(amount))
            except Exception:
                pass

    def _decay_haunts(self, dt: float) -> None:
        if not self.haunts or dt <= 0:
            return
        # One multiply, but a stalled frame can't erase the whole map.
        span = min(float(dt), 60.0)
        k = math.exp(-span / self.HAUNT_TAU)
        for key in list(self.haunts):
            a = self.haunts[key] * k
            if a < self.HAUNT_FLOOR:
                del self.haunts[key]
            else:
                self.haunts[key] = a

    def _best_haunt(self, pos):
        if not self.haunts:
            return None
        px, py = float(pos[0]), float(pos[1])
        best = None
        best_a = self.HAUNT_MIN
        r2 = self.HAUNT_RANGE * self.HAUNT_RANGE
        half = self.CELL * 0.5
        for (ix, iy), aff in self.haunts.items():
            if aff <= best_a:
                continue
            cx = ix * self.CELL + half
            cy = iy * self.CELL + half
            if (cx - px) ** 2 + (cy - py) ** 2 > r2:
                continue
            best = (np.array([cx, cy]), float(aff))
            best_a = float(aff)
        return best

    def _best_place(self, pos):
        """Merged place draw: session haunts first (the freshest memory
        wins ties), then familiar spots from the long home map. A home
        anchor's effective fond scales to haunt affinity — a spot has
        to be revisited (fond ≳ 0.11) before it can pull the eyes, and
        genuinely familiar (≳ 0.18) before it can pull the body."""
        best = self._best_haunt(pos)
        out = None if best is None else (best[0], best[1], "session")
        home = self.home
        if home is not None:
            try:
                a = home.best_anchor(float(pos[0]), float(pos[1]),
                                     self.HAUNT_RANGE, ("perch", "haunt"))
            except Exception:
                a = None
            if a is not None:
                aff = min(1.0, a[2] * self.HOME_FOND_TO_AFF)
                if aff > self.HAUNT_MIN and \
                        (out is None or aff > out[1]):
                    out = (np.array([a[1][0], a[1][1]]), aff, "home")
        return out
