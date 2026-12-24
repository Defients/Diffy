"""A pocket rehearsal of the real cursor language, with no desktop I/O.

The examples feed raw input through Sim.feed_cursor/feed_click and never
inject gesture events or force an answer. A lesson may stage its ask — a
practice mark pressed on the glass, or the point-out that shows it — the
way `offer` pre-warms trust, but recognition and response are always
earned. A fresh, seeded creature makes lessons repeatable; both are
reported separately. All history is bounded.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import time

import numpy as np

from .sim.brain import Params, Percept, State
from .sim.region import Rect, Region
from .sim.spatial import SpatialSnapshot
from .sim.world import Sim


@dataclass(frozen=True)
class Lesson:
    key: str
    title: str
    instruction: str
    hint: str
    response: str
    touch: bool = False        # the lesson's answer needs the button


LESSONS = (
    Lesson("wave", "Hello", "Swing back and forth beside the creature. Keep off its skin.",
           "Use a few brisk swings; a single pass is just passing by.", "A wave back, or a little hop."),
    Lesson("beckon", "Come here", "From farther away, pump toward the creature and away again.",
           "Keep the call distant. Nearby slow pushes ask for space instead.", "A look, then a swoop toward your hand."),
    Lesson("duet", "Your line", "Draw one smooth loop around it, then hold your hand still.",
           "Take about three seconds. Finish the whole loop before the pause.", "It watches, then flies your contour."),
    Lesson("lead", "After you", "Finish a loop, then move outward instead of pausing.",
           "A deliberate retreat gives it the lead. Avoid a fast flick.", "It invents a line and waits for your turn."),
    Lesson("echo", "Its line", "Let it invent a line, then draw that contour back.",
           "Watch where its line flies first — your echo can land anywhere.", "A little dance when it recognizes its line — sometimes a riff to answer again."),
    Lesson("offer", "It asks", "Stay near and still — it may fly a line of its own. Draw that contour back.",
           "A calm hand nearby is asked more often. Answer it like Its line.", "A line it started, heard and answered."),
    Lesson("space", "Give me space", "Push slowly outward twice, returning between the pushes.",
           "Slow and deliberate, beside the body. A beckon welcomes it back.", "A gentle retreat and thirty seconds of distance."),
    Lesson("place", "Take it somewhere", "Hold the button on its skin, lift, and set it gently above the glowing bar.",
           "Carry calmly and let go slowly — a fling is a throw, a calm set-down is a placement.",
           "It finds its feet and stands on the ledge you gave it.", touch=True),
    Lesson("remember", "Remember this", "Circle the gold impression, then pause beside it.",
           "Address the mark away from the body. Its light returns briefly.", "Shared attention and a bloom of remembered light."),
    Lesson("shown", "It shows you", "It may point out a mark and wait beside it. Circle the beckoning light it shows you.",
           "The ask is voluntary — circle while it points, or it politely lets it go.", "Its chime, then shared attention and a bloom of remembered light."),
)
LESSON_BY_KEY = {lesson.key: lesson for lesson in LESSONS}


class Rehearsal:
    WIDTH, HEIGHT = 1920, 1080
    DT = 1 / 120
    DEMO_SECONDS = 10.0

    def __init__(self, lesson="duet"):
        self.reset(lesson)

    def reset(self, lesson=None, mode="ready"):
        key = lesson if lesson is not None else self.lesson.key
        if key not in LESSON_BY_KEY or mode not in ("ready", "demo", "practice"):
            raise ValueError("Unknown rehearsal lesson or mode")
        self.lesson = LESSON_BY_KEY[key]
        self.mode = mode
        self.sim = Sim(Region([Rect(0, 0, self.WIDTH, self.HEIGHT)]),
                       Params(), seed=2 if key == "beckon" else 1)
        self.sim.brain.t_since_maneuver = 2.0
        self.anchor = self.sim.body.center.copy()
        self.hand = None
        self.down = False                # current button state (input latch)
        self.trace = deque(maxlen=128)
        self.flight = deque(maxlen=128)
        self.recognized = self.answered = self.finished = False
        self._answer_t = None            # sim time the answer landed
        self.phases = set()
        self._trace_t = -1.0
        self.mark = None
        self.ledge_rect = None           # the placement lesson's stage
        self._demo_grab = None
        self._demo_t0 = 0.0
        self._demo_hand = None           # world-locked demo cursor
        self._demo_hold = None           # arrival time over the ledge
        self.echo_reading = None         # how the last answer read
        self._echo_seen = -1.0
        self.demo_limit = 30.0 if key == "offer" else \
            15.0 if key == "place" else \
            13.0 if key == "echo" else \
            12.0 if key == "shown" else self.DEMO_SECONDS
        self._echo_start = None
        self._echo_pts = None
        self._echo_from = None
        if key == "offer":
            # The practice creature already trusts you and has gathered
            # its nerve — the ask's natural rarity would otherwise make
            # the lesson mostly waiting.
            self.sim.brain.ctx.comfort = 0.85
            self.sim.brain.ctx.energy = 0.90
            self.sim.brain._near_calm = 8.0
        if key == "place":
            # A window bar to stand on. The observation is refreshed in
            # step() so fast-forwarded lessons never read it as stale.
            self.ledge_rect = Rect(1100, 640, 1750, 1000)
            self.sim.spatial.enabled = True
            self.sim.spatial.update(SpatialSnapshot(
                t=time.perf_counter(), windows=(self.ledge_rect,)))
            # And it already trusts your hands — a first tap on a
            # stranger reads as a recoil, not an invitation to carry.
            self.sim.brain.ctx.comfort = 0.78
            self.sim.brain.ctx.energy = 0.85
        if key == "remember":
            self.sim.glass.press_difference(
                category="return_visit", action="journal", score=0.8,
                fact="A practice impression.", signature="practice", pos=(1410, 540), t=0)
            self.mark = self.sim.glass.items[-1]
        if key == "shown":
            self.sim.glass.press_difference(
                category="return_visit", action="journal", score=0.8,
                fact="It noticed you came back.", signature="practice",
                pos=(1410, 540), t=0)
            self.mark = self.sim.glass.items[-1]
            self.mark.born -= 2.0        # full presence at the start
            # A grand mark: the creature stands well clear of the light
            # it is showing, so the answering circle never brushes it.
            self.mark.radius = 230.0
            if mode != "ready":
                # Staging, not answering: the point-out is the ask; the
                # circle that completes it is still the hand's.
                self.sim.brain._commit_pointout(
                    self.sim.body.center,
                    Percept(cursor_pos=np.array([1500.0, 660.0])),
                    self.mark)

    def set_hand(self, point):
        """Panel-local input only. Leaving releases the cursor; no capture."""
        if self.mode != "practice":
            return
        if point is None:
            self.hand = None
            self.trace.clear()
            # Leaving releases everything — cursor and button alike.
            self.down = False
            self.sim.feed_click(False)
            # Release the percept immediately, even while paused.
            self.sim.feed_cursor(None)
            return
        try:
            p = np.asarray(point, dtype=float)
        except (TypeError, ValueError):
            self.set_hand(None)
            return
        if p.shape != (2,) or not np.isfinite(p).all() or not (
                0 <= p[0] <= self.WIDTH and 0 <= p[1] <= self.HEIGHT):
            self.set_hand(None)
            return
        self.hand = p.copy()

    def set_button(self, down):
        """Panel-local button state — a practice input, latched like the
        desktop's click seam. Only a lesson that answers a carry needs it."""
        if self.mode != "practice":
            return
        self.down = bool(down)
        self.sim.feed_click(self.down)

    def _demo_button(self):
        """The example's own button: held from the grab to the gentle
        set-down, in the placement lesson only."""
        if self.lesson.key != "place" or self.sim.t < 1.6:
            return False
        if self._demo_hold is not None:
            return self.sim.t < self._demo_hold + 1.2
        # Keep holding through the carry; if a grip never seats, the
        # release still lands before the lesson's cap runs out.
        return self.sim.t < self.demo_limit - 3.0

    def _demo_move(self, target, vmax):
        """One continuous hand. Every beat of a demo glides toward its
        target at a capped speed — a jump would read as a lunge
        (`cursor_sudden`) and startle the very creature it's holding."""
        if self._demo_hand is None:
            self._demo_hand = np.asarray(target, dtype=float).copy()
            return self._demo_hand
        d = np.asarray(target, dtype=float) - self._demo_hand
        n = float(np.linalg.norm(d))
        if n > 1e-6:
            self._demo_hand = self._demo_hand + \
                d / n * min(n, vmax * self.DT)
        return self._demo_hand

    def _demo_point(self):
        t = self.sim.t
        key = self.lesson.key
        c = self.sim.body.center
        if self.answered and key in ("wave", "beckon", "space"):
            return self.hand
        if key in ("wave", "beckon"):
            if t > 2.6:
                return self.hand
            if key == "wave":
                # Constant-speed legs avoid the acceleration spikes that a
                # brisk sine wave produces in the real cursor tracker.
                leg = (t * 390) % 200
                return self.anchor + (350, (leg if leg <= 100 else 200 - leg) - 50)
            return c + (620 + 110 * math.sin(2 * math.pi * 1.8 * t), 0)
        if key == "space":
            if t < 0.4:
                radius = 225 + 90 * t / 0.4
            elif t < 0.8:
                radius = 315 - 90 * (t - 0.4) / 0.4
            else:
                radius = 225 + 90 * min(1, (t - 0.8) / 0.4)
            return c + (radius, 0)
        if key == "remember":
            a = 2 * math.pi * min(1, t / 2.2)
            return np.array((self.mark.x + 80 * math.cos(a), self.mark.y + 80 * math.sin(a)))
        if key == "shown":
            # The ask lands first — the hand only enters when it is time
            # to answer, arriving on the rim the way Remember teaches.
            if t < 3.4:
                return None
            a = 2 * math.pi * min(1, (t - 3.4) / 2.4)
            return np.array((self.mark.x + 80 * math.cos(a),
                             self.mark.y + 80 * math.sin(a)))
        if key == "place":
            land = np.array(
                (1450.0, float(self.ledge_rect.top) - 60.0))
            if t < 1.6:
                # Approach and hover beside the skin.
                return self._demo_move(c + np.array((95.0, -15.0)), 260.0)
            if self._demo_grab is None or (
                    not self.sim.brain._dragging and
                    self._demo_hold is None):
                # A slipped grip seats itself again — the carry path
                # only walks while the latch is real.
                self._demo_grab = None
                if not self.sim.brain._dragging:
                    if t < 2.6:
                        # The press eases on from beside the skin — a
                        # held hand, not a tap (a poke) or a lunge.
                        target = c + np.array((12.0, 0.0))
                    else:
                        # Seating the grip — a small shift on the skin
                        # keeps the motion the latch listens for.
                        a = (t - 2.6) * 6.0
                        target = c + np.array(
                            (math.cos(a), math.sin(a))) * 20.0
                    return self._demo_move(target, 170.0)
                self._demo_grab = np.asarray(self.hand, dtype=float).copy()
                self._demo_t0 = t
            if self._demo_hold is None:
                # A carry is a lead, not a sprint — an eased path the
                # pulled body can actually track: slow start, gentle
                # cruise, slow stop over the bar.
                u = min(1.0, (t - self._demo_t0) / 7.0)
                u = u * u * (3 - 2 * u)
                target = self._demo_grab + (land - self._demo_grab) * u
                if u >= 1.0 and np.linalg.norm(c - land) < 70.0:
                    self._demo_hold = t      # arrived above the bar
                return self._demo_move(target, 170.0)
            if t < self._demo_hold + 1.2:
                # A calm hold over the ledge — slow enough to tuck in.
                return self._demo_move(land, 120.0)
            return self._demo_move(land + (80.0, -140.0), 260.0)
        if key in ("echo", "offer"):
            b = self.sim.brain
            if self.sim.snapshot()["duet"]["phase"] == "your_turn" \
                    and b.duet.offered is not None:
                if self._echo_start is None:
                    self._echo_start = t
                    self._echo_from = np.asarray(
                        self.hand if self.hand is not None
                        else c + (350.0, 0.0), dtype=float)
                    # The offered contour replayed on the hand's side —
                    # the match is position/scale invariant, but a loop
                    # drawn across the body is a touch, not an answer.
                    c2 = self.sim.body.center
                    side = -1.0 if self._echo_from[0] < c2[0] else 1.0
                    anchor = np.clip(c2 + (side * 520.0, -60.0),
                                     [360.0, 330.0],
                                     [self.WIDTH - 360.0, self.HEIGHT - 330.0])
                    # Kept small and slow: a lower-rate UI resamples this
                    # path piecewise, and no kink may read as a threat.
                    raw = b.duet.offered.points * 0.5 + anchor
                    arc = np.r_[0.0, np.cumsum(np.linalg.norm(
                        np.diff(raw, axis=0), axis=1))]
                    knots = np.linspace(0, arc[-1], 140)
                    self._echo_pts = np.column_stack(
                        [np.interp(knots, arc, raw[:, axis]) for axis in (0, 1)])
                el = t - self._echo_start
                if el < 1.2:
                    u = (el / 1.2) ** 2 * (3 - 2 * el / 1.2)
                    return self._echo_from \
                        + (self._echo_pts[0] - self._echo_from) * u
                u = min(1.0, (el - 1.2) / 3.0)
                u = u * u * (3 - 2 * u)     # eased hand speed, no jerks
                return self._echo_pts[int(u * (len(self._echo_pts) - 1))]
            self._echo_start = None
            self._echo_pts = None
            if key == "offer":
                # A still nearby hand is the creature's opening: it asks
                # first, then the same echo exchange answers it.
                self.anchor += (c - self.anchor) * 0.02
                return self.anchor + (430.0, -40.0)
            u = min(1, t / 3)
            a = 2 * math.pi * u * u * (3 - 2 * u)
            if u < 1:
                self.anchor += (c - self.anchor) * 0.035
                return self.anchor + (210 * math.cos(a), 180 * math.sin(a))
            return self.anchor + (210 + min(140, (t - 3) * 230), 0)
        u = min(1, t / 3)
        a = 2 * math.pi * u * u * (3 - 2 * u)
        if u < 1:
            self.anchor += (c - self.anchor) * 0.035
            return self.anchor + (210 * math.cos(a), 180 * math.sin(a))
        if key == "lead":
            return self.anchor + (210 + min(140, (t - 3) * 230), 0)
        return self.hand

    def step(self, *, sample=True):
        if self.mode == "ready" or self.finished:
            return
        if self.mode == "demo":
            self.hand = self._demo_point()
            down = self._demo_button()
            if down != self.down:
                self.down = down
                self.sim.feed_click(down)
        if sample or self.mode == "demo":
            self.sim.feed_cursor(self.hand)
        if self.ledge_rect is not None:
            # The stage's window is a live observation — refreshing its
            # clock keeps fast-forwarded lessons from going stale.
            self.sim.spatial.obs_t = time.perf_counter()
        self.sim.step(self.DT)
        b = self.sim.brain
        intent = b.intent_arb.active
        source = intent.source if intent is not None and b.state == State.PERFORM else ""
        phase = self.sim.snapshot()["duet"]["phase"]
        self.phases.add(phase)
        rd = b.duet.last_reading
        if isinstance(rd, dict) and rd.get("t", -1.0) != self._echo_seen:
            self._echo_seen = rd.get("t", -1.0)
            self.echo_reading = rd
        key = self.lesson.key
        if key in ("wave", "beckon"):
            self.recognized |= any(e[1] == key for e in b.ctx.events)
            self.answered |= source == "gesture_" + key
        elif key in ("duet", "lead"):
            self.recognized |= b.duet.listening
            self.answered |= source == ("gesture_duet" if key == "duet" else "gesture_after_you")
        elif key == "echo":
            self.recognized |= phase in ("offering", "your_turn", "echo")
            self.answered |= source == "gesture_echo" or phase == "echo" \
                or any(e[1] == "echo" for e in b.ctx.events)
        elif key == "offer":
            self.recognized |= phase in ("asking", "your_turn") \
                or b.duet.offered is not None
            self.answered |= source == "gesture_echo" or phase == "echo" \
                or any(e[1] == "echo" for e in b.ctx.events)
        elif key == "space":
            self.answered |= b.keeping_space()
            self.recognized |= self.answered
        elif key == "place":
            self.recognized |= b._dragging or self.answered
            self.answered |= b._ledge is not None
        elif key == "shown":
            self.recognized |= b._pointout_mark is not None or self.answered
            self.answered |= self.sim.glass.shared_target() is not None
        else:
            self.answered |= self.sim.glass.shared_target() is not None
            self.recognized |= b.remember_gesture.active or self.answered
        if self.sim.t - self._trace_t >= 0.025:
            self._trace_t = self.sim.t
            if self.hand is not None:
                self.trace.append(tuple(self.hand))
            if source:
                self.flight.append(tuple(self.sim.body.center))
        if self.answered and self._answer_t is None:
            self._answer_t = self.sim.t
        if self.mode == "demo" and self.sim.t >= self.demo_limit:
            self.finished = True
        if key == "offer" and self.mode == "demo" and self.answered and \
                self._echo_seen > 0 and self.sim.t - self._echo_seen > 2.0:
            # The offer's demo ends once the exchange has landed — the
            # cap only bounds an offer that never came.
            self.finished = True
        if key in ("place", "shown") and self.mode == "demo" and \
                self.answered and \
                self.sim.t - self._answer_t > 1.4:
            # Same grace: once the answer lands the lesson has shown
            # its whole point; the cap only bounds an unanswered run.
            self.finished = True

    def advance(self, steps):
        """Integrate one UI frame, resampling its hand segment at 120 Hz.

        Interpolation distributes the latest local pointer movement over
        the elapsed steps. Holding then jumping at each render frame would
        manufacture acceleration spikes and make a calm wave a startle.
        Missing input is never interpolated across a leave/re-entry.
        """
        steps = max(0, min(8, int(steps)))
        if self.mode == "ready" or self.finished:
            return
        start = self.sim.last_percept.cursor_pos
        end = self.hand
        for i in range(steps):
            if self.mode == "practice":
                point = end if start is None or end is None else start + (end - start) * ((i + 1) / steps)
                self.sim.feed_cursor(point)
            self.step(sample=False)

    @property
    def status(self):
        if self.mode == "ready":
            return "Watch an exchange, or choose Try it."
        if self.finished:
            return "Example complete. Try the movement yourself." if self.answered else "Example complete. Recognition is not a promise of a show."
        b = self.sim.brain
        if b.state in (State.STARTLE, State.EVADE):
            return "A little gentler. Give it room to recover."
        if self.lesson.key == "place":
            if self.answered:
                return "It stands on the ledge you gave it."
            if self.recognized:
                return "In your hand — carry calmly and let go gently."
            if self.mode == "practice":
                return "Hold the button on its skin, carry to the bar, release gently."
        if self.lesson.key == "shown" and b._pointout_mark is not None:
            return "It is showing you a mark — circle the beckoning light."
        phase = self.sim.snapshot()["duet"]["phase"]
        if phase == "answering":
            return "Your pause gave it a turn. It is flying your line."
        if phase == "offering":
            if b.duet.offered_riff:
                return "It riffs on your line. Watch the new shape."
            return "It has the lead. Watch the line it invents."
        if phase == "asking":
            if b.duet.offered_motif:
                return "It brings back your line — watch its shape."
            return "It offers a line it made — watch where it flies."
        if phase == "echo":
            return "It recognized its line."
        if phase == "your_turn":
            if b.duet.offered_riff:
                return "It changed the line — draw the new one back."
            if self.lesson.key in ("echo", "offer"):
                return "Now your turn — draw its line back."
            return "Now your turn. Offer another loop if you like."
        if self.lesson.key in ("echo", "offer") and self.answered \
                and self.echo_reading is not None:
            return self._echo_verdict(self.echo_reading)
        if b.duet.listening:
            return "It is watching. Finish the loop, then pause or retreat."
        if self.sim.glass.shared_target() is not None:
            return "Remembering together. The mark keeps its original age."
        if b.keeping_space():
            return "Boundary accepted. It is keeping a wider distance."
        if self.answered:
            return "It answered. Reset for a fresh exchange."
        if self.recognized:
            return "It noticed your invitation. Give it a moment to answer."
        if self.lesson.key == "offer" and not self.recognized:
            return "Waiting for it to ask — keep your hand near and calm."
        if self.mode == "practice" and self.hand is None:
            return "Move into the stage to begin. No click needed."
        return "Watch the hand and the creature." if self.mode == "demo" else self.lesson.hint

    @staticmethod
    def _echo_verdict(rd):
        """Qualitative fidelity — the playground teaches feel, not scores."""
        score = float(rd.get("score", 1.0))
        tempo = float(rd.get("tempo", 1.0))
        if score < 0.16:
            fidelity = "It heard its line — faithful."
        elif score < 0.30:
            fidelity = "A cousin of its line — still an answer it heard."
        else:
            fidelity = "A new line — it heard the shape differently."
        if tempo < 0.8:
            pace = "You answered quicker than it flew."
        elif tempo > 1.25:
            pace = "You answered slower than it flew."
        else:
            pace = "You answered at its pace."
        return fidelity + " " + pace

    def guide(self):
        """An illustrative route, not input to the simulation."""
        c = self.sim.body.center
        key = self.lesson.key
        if key in ("echo", "offer") and self._echo_pts is not None:
            return [(p[0], p[1]) for p in self._echo_pts]
        if key == "offer":
            return []                # nothing to draw until it asks
        if key in ("duet", "lead", "echo", "remember", "shown"):
            origin, rx, ry = (c, 210, 180) \
                if key not in ("remember", "shown") else \
                ((self.mark.x, self.mark.y), 80, 80)
            return [(origin[0] + rx * math.cos(a), origin[1] + ry * math.sin(a))
                    for a in np.linspace(0, 2 * math.pi, 65)]
        if key == "wave":
            return [(c[0] + 350, c[1] - 50), (c[0] + 350, c[1] + 50)]
        if key == "place" and self.ledge_rect is not None:
            r = self.ledge_rect
            return [(r.left + 60.0, r.top - 4.0), (r.right - 60.0, r.top - 4.0)]
        low, high = (510, 730) if key == "beckon" else (225, 315)
        return [(c[0] + low, c[1]), (c[0] + high, c[1])]
