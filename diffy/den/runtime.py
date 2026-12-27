"""DenRuntime — the Den's orchestrator. Platform-free.

States: closed → meet (first-run scene, when no form is chosen) or
recall → home → closed. The companion's own Sim is handed in by the
app every tick; the runtime never owns it, never copies it, and only
ever talks to it through existing brain seams (attend / stage /
waypoint) plus the same region-swap the app uses for monitor hotplug.

The app owns the actual window: it reads `visible`, `frame_size`,
`origin` and calls `render_into` — everything here would run headless
in tests with a fake surface.
"""

from __future__ import annotations

import logging
import math
import time

import numpy as np

from ..sim import steering as st
from ..sim.brain import State
from ..sim.region import Rect, Region
from .builder import BuildDirector
from .pressing import PressingDirector
from .objects import WEATHER_KIND, ToyWorld
from .render import DenRenderer
from .scene import SceneDirector
from .store import DEFAULT_SIZE, DenStore

log = logging.getLogger("diffy.den")

PLAY_MIN_S = 25.0
PLAY_MAX_S = 60.0
PLAY_BEAT_TTL = 7.0
RECALL_NOTICE_S = 4.0
SETTLE_S = 0.8
ARRIVE_MARGIN = 26.0


class DenRuntime:
    def __init__(self, store: DenStore, clock=time.perf_counter, seed=5):
        self.store = store
        self._clock = clock
        self.enabled = False
        self.state = "closed"             # closed|meet|recall|home
        self.world = store.load()
        self.last_expedition = self.world["toy"].get("last_expedition", 0.)
        self.unseen = list(self.world["toy"].get("unseen") or [])
        self.toy = None
        self.renderer = None
        self.director = None
        self.rect = None                  # Rect, desktop coords
        self._union = None                # Region to restore on release
        self._owns_region = False
        self._recall_phase = None         # notice|travel|settle
        self._recall_blocked_since = None
        self._recall_next_notice = 0.0
        self._settle_at = 0.0
        self._play_next = 0.0
        self._play_until = -1.0
        self._assembled_celebrated = False
        self.builder = None               # BuildDirector while the first
                                          # making is choreographed
        self._build_at = -1.0             # earliest trigger time
        self._build_done_this_session = False
        self.ceremony = None              # TransformationCeremony —
                                          # outranks every other beat
        self._ceremony_reform = None      # app callback: branch -> bool
        self.pressing = None              # PressingDirector while a
                                          # memory crystallizes
        self._pressing_candidate = None   # (entry, texture, born)
        self._pressing_eval_next = 0.0
        self._keepsake_provider = None
        self._keepsake_fade = {}          # kid -> den-time of the press
        self._presence_provider = None
        self._show_next = 0.0
        self._weather_at_open = False     # the toy predates this session
        self._weather_acked = False       # one acknowledgment per visit
        self._ack_at = -1.0
        self._last_now = 0.0
        self._snap_persisted = False
        self._dirty = False
        self._rng = np.random.default_rng(seed)
        self.chooser_requested = False
        self.events = []                  # small strings for the app log
        self._creation_provider = None    # instance-level: unset = legacy
        # the little one — den-native, never a second companion. None
        # until the room is lived-in enough to attract one; the record
        # persists in den.json and the body is rebuilt each opening.
        self.apprentice = None
        self.mentorship = None
        self.lesson = self.lesson_request = None
        self.lesson_result = None
        self.teacher_provider = None
        self._lesson_wait = 0.
        self._actor_acc = 0.0             # fixed-step accumulator, H=1/60
        self._arrive_at = -1.0            # den-time of a pending arrival
        self._session_t = 0.0
        self._assist_started = False
        self._apprentice_form = {"theme": "lagoon"}   # render cache key
        self.playroom = None  # transient visit, never part of world or toy

    # --------------------------------------------------------- geometry
    def _compute_rect(self, monitor_rects):
        """Anchor fractions -> desktop Rect, clamped fully inside the
        host monitor (falling back to the first when the anchored one
        is gone)."""
        w, h = self.world["size"]
        anchor = self.world["anchor"]
        rects = list(monitor_rects) or [Rect(0, 0, 1920, 1080)]
        mon = rects[min(anchor["monitor"], len(rects) - 1)]
        cx = mon.left + anchor["rx"] * mon.width
        cy = mon.top + anchor["ry"] * mon.height
        x = min(max(cx - w / 2, mon.left + 6), mon.right - w - 6)
        y = min(max(cy - h / 2, mon.top + 6), mon.bottom - h - 6)
        return Rect(x, y, x + w, y + h)

    def begin_playdate(self, players, *, local=False):
        """Borrow the Den surface, without opening or populating the private world."""
        from .playroom import Playroom
        self.playroom = Playroom(self.frame_size(), players, local=local)

    def playdate_frame(self, frame, dt, monitors):
        # Only the host window knows the desktop placement.
        self.playroom.advance(dt)
        self.playroom.render_into(frame, dt)
        rect = self._compute_rect(monitors)
        return int(rect.left), int(rect.top)

    def frame_size(self):
        return tuple(self.world["size"])

    def origin(self):
        if self.rect is None:
            return None
        return (int(self.rect.left), int(self.rect.top))

    @property
    def visible(self):
        return self.state != "closed"

    @property
    def owns_region(self):
        return self._owns_region

    # -------------------------------------------------------- lifecycle
    def stored_toy(self):
        """Inspect saved objects without opening, restocking or starting a scene."""
        data = self.world.get("toy") or {}
        if self.toy is None and (data.get("inventions") or data.get("keepsakes")):
            self.toy = ToyWorld.from_dict(*self.world["size"], data)
        return self.toy

    def open(self, sim, union_region, monitor_rects):
        """The user deliberately opens the Den. Idempotent."""
        if not self.enabled or self.state != "closed":
            return
        self.rect = self._compute_rect(monitor_rects)
        w, h = self.world["size"]
        if self.toy is None:
            self.toy = ToyWorld.from_dict(w, h, self.world.get("toy"))
        if not self.toy.pieces and not self.toy.inventions:
            # Keep existing keepsakes and tools when replenishing an empty bench.
            self.toy.pieces = ToyWorld(w, h).pieces
        self._restock_bench()
        if self.builder is None:
            self._build_done_this_session = False
            self._build_at = -1.0
        self._weather_at_open = self.toy.weather_piece() is not None
        if self.renderer is None:
            self.renderer = DenRenderer(w, h)
        self._open_apprentice()
        self._union = union_region
        form = self._form()
        species = self._species()
        # An adopted resident always comes home, even if the Den file
        # has been reset or predates the meeting latch.
        if species is None and (form is None or not self.world.get("meet_done")):
            self.director = SceneDirector(self.rect, self.toy)
            self.chooser_requested = False
            self.state = "meet"
            self.events.append("meet_started")
        else:
            self._begin_recall()
        log.info("den opened at %s state=%s", self.origin(), self.state)

    def close(self, sim):
        """Deliberate close — the resident is released, the surface
        hides, the world is flushed. Safe from any state."""
        if self.state == "closed":
            return
        self._release(sim)
        self._end_visit(sim)
        if self.ceremony is not None:
            self.ceremony = None
        self.director = None
        self.chooser_requested = False
        self.state = "closed"
        self._persist()
        self.events.append("closed")

    def _end_visit(self, sim):
        if self.lesson:
            self.lesson.cancel(sim)
        self.lesson = self.lesson_request = self.lesson_result = None
        if self.toy:
            for item in (*self.toy.pieces, *self.toy.tools):
                item.carried = None
        self._actor_acc = 0.

    def shutdown(self, sim):
        if self.state != "closed":
            self._release(sim)
            self._end_visit(sim)
            self.state = "closed"
        self._persist()

    def reset(self, sim):
        """Forget the world: toy, meet latch, placement — but not the
        chosen form (that's config, the user's pick). The next open
        plays the meeting again."""
        if self.state != "closed":
            self.close(sim)
        self.store.forget()
        self.world = self.store.load()
        self.unseen.clear()
        self.last_expedition = 0.
        self.toy = None
        self.renderer = None
        self.director = None
        self.builder = None
        self.pressing = None
        self._pressing_candidate = None
        self._keepsake_fade = {}
        self._build_at = -1.0
        self._build_done_this_session = False
        self._weather_at_open = False
        self._weather_acked = False
        self._ack_at = -1.0
        self._assembled_celebrated = False
        self.apprentice = None
        self.mentorship = None
        self._arrive_at = -1.0
        self._session_t = 0.0
        self._assist_started = False
        self.events.append("reset")

    # ------------------------------------------------------ apprentice
    def _open_apprentice(self):
        """Rebuild the little one from the persisted record, or evaluate
        whether the room is now lived-in enough to attract one. Arrival
        is scheduled, never instant — he slips in mid-session while
        nobody is making a point of watching the door."""
        self.apprentice = None
        self.mentorship = None
        self._arrive_at = -1.0
        self._session_t = 0.0
        rec = self.world.get("apprentice")
        if isinstance(rec, dict) and rec.get("key"):
            try:
                self._spawn_apprentice(rec["key"], record=rec)
                log.info("apprentice %s home", rec["key"])
                self._maybe_regrow_veins()
            except Exception:
                log.exception("apprentice reconstruction failed — "
                              "the room goes on without him")
                self.apprentice = None
            return
        # no one yet — is this a room worth a little one's while?
        # The making is what attracts: an invention standing in the room
        # says someone here builds things, and a little miner follows
        # that the way downstream follows water.
        if self.toy is not None and self.toy.inventions:
            delay = self.world.get("arrival_remaining") or float(self._rng.uniform(150.0, 420.0))
            self._arrive_at = delay      # den-time seconds into session
            self._session_t = 0.0

    def _spawn_apprentice(self, key, record=None):
        from .actors import Apprentice
        from .mentorship import Mentorship
        w, h = self.world["size"]
        if record is not None:
            cx = self.rect.left + float(record.get("x", 0.5)) * w
            cy = self.rect.top + float(record.get("y", 0.7)) * h
        else:
            cx = self.rect.left + w * 0.5
            cy = self.rect.top + h * 0.75
        ap = Apprentice(key, center=(cx, cy),
                        rng_seed=int(self._rng.integers(1, 1 << 30)))
        if record is not None:
            ap.load_development(record.get("development"))
            ap.alpha = 1.0                  # he was already home
        self.apprentice = ap
        self.mentorship = Mentorship(self._rng)
        self._lesson_wait = 12.
        self.world.pop("arrival_remaining", None)
        # his pickaxe is part of him — if the world doesn't hold it yet,
        # it arrives with him, dropped nearby in the happy disorder of
        # a little creature moving in
        if self.toy is not None and \
                not any(t.owner == key and t.kind == "pickaxe" for t in self.toy.tools):
            from .objects import Tool
            self.toy.tools.append(Tool(
                "tool_%s" % key, "pickaxe",
                cx - self.rect.left + 26.0, cy - self.rect.top + 14.0,
                owner=key, rot=0.7))
        # and the reason he came: crystal in the walls. The room was
        # always stone; now someone small knows what the stone is for.
        # First arrival only — reconstruction must not resurrect veins
        # he honestly spent; regrowth is the slow patient path.
        if record is None and self.toy is not None and not self.toy.outcrops:
            from .objects import Outcrop
            self.toy.outcrops.append(Outcrop(
                "oc_1", w * 0.06, h * 0.82, integrity=4,
                yield_kind="shard"))
            self.toy.outcrops.append(Outcrop(
                "oc_2", w * 0.93, h * 0.78, integrity=3,
                yield_kind="ember"))

    def _maybe_regrow_veins(self):
        """The room is stone, and stone is patient: spent veins very
        occasionally open anew. Evaluated once per opening, seeded from
        the den's own stream — a new vein is a small event in a long
        life, never a faucet. Cap two; most openings nothing happens."""
        if self.toy is None or len(self.toy.outcrops) >= 2:
            return
        if float(self._rng.random()) > 0.35:
            return
        from .objects import Outcrop
        w, h = self.world["size"]
        existing = {o.oid for o in self.toy.outcrops}
        n = 1
        while "oc_%d" % n in existing:
            n += 1
        side = float(self._rng.random())
        x = w * (0.06 if side < 0.5 else 0.93)
        y = h * float(self._rng.uniform(0.72, 0.86))
        kind = "shard" if side < 0.5 else "ember"
        self.toy.outcrops.append(Outcrop(
            "oc_%d" % n, x, y,
            integrity=int(self._rng.integers(2, 5)), yield_kind=kind))
        self.events.append("vein_opened")
        self._dirty = True

    def invite_apprentice(self):
        if (self.apprentice or not self.toy or not self.toy.inventions
                or not self._species() or self.state not in ("recall", "home")):
            return False
        self._arrive_at = self._session_t + 1.5
        self._dirty = True
        self.flush()
        return True

    def request_lesson(self, key, solo=False):
        from .lessons import GESTURES
        ap = self.apprentice
        if (not ap or self.state not in ("home", "recall") or key not in GESTURES
                or self.lesson or self.lesson_request or self.ceremony
                or (solo and key not in ap.development["lessons"])):
            return False
        self.lesson_result = None
        self.lesson_request = (key, solo)
        return True

    def _teach(self, dt, sim):
        """A quiet invitation or spontaneous lesson yields to care and making."""
        from .lessons import Lesson, STYLES, GESTURES
        ap = self.apprentice
        if self.lesson is not None:
            lesson = self.lesson
            if not self.teacher_provider(lesson.requested):
                lesson.cancel(sim)
                self.lesson = None
                self._lesson_wait = 25.
                return
            lesson.step(dt, sim, ap)
            if lesson.done or lesson.failed:
                if lesson.failed:
                    lesson.cancel(sim)
                self.lesson = None
                self._lesson_wait = 90.
                self.lesson_result = (lesson.key, "miss" if lesson.failed else
                                      "practice" if lesson.solo else "learned")
                if lesson.done:
                    lesson.remember(ap)
                    self._dirty = True
                    self.flush()
                    if not lesson.solo:
                        self.events.append("taught_zi:" + lesson.key + ":" + lesson.style)
            return
        if (self.builder or self.pressing or self.ceremony or self.director
                or ap.mind._carrying or ap.mind._assignment or self._play_until > 0):
            return
        self._lesson_wait -= dt
        if not self.lesson_request and (self._lesson_wait > 0 or self._build_at > 0):
            return
        self._lesson_wait = 8.
        requested = bool(self.lesson_request)
        teacher = self.teacher_provider(requested)
        if not teacher:
            return
        style, experience = teacher
        known = ap.development["lessons"]
        if self.lesson_request:
            key, solo = self.lesson_request
            self.lesson_request = None
        else:
            preferred = STYLES[style][0]
            # Once Zi knows a gesture, he sometimes shows it from memory.
            choices = (preferred,) + tuple(k for k in GESTURES if k != preferred)
            key = next((k for k in choices if k not in known), preferred)
            solo = bool(known and (key in known or sum(r["practice"] for r in known.values()) < len(known)))
            if solo:
                key = min(known, key=lambda k: known[k]["practice"])
        if solo:
            style = known[key]["style"]
        self.lesson_result = None
        self.lesson = Lesson(key, style, self.rect, solo=solo, experience=experience)
        self.lesson.requested = requested

    def _tick_apprentice(self, now, dt, sim):
        """One frame of the little one's life: fixed-step the body and
        mind, execute his decided intents against the world, pin what he
        carries, and let the mentorship watch them both. Costs nothing
        when he isn't here — the absent-apprentice invariant is one
        truthy check."""
        if self.apprentice is None:
            # a pending arrival ripens on den-time, not wall-clock —
            # the room's own time is the honest one
            if (self._arrive_at < 0 and self.toy and self.toy.inventions and self._species()
                    and not self.world.get("apprentice")):
                self._arrive_at = float(self._rng.uniform(150., 420.))
            if self._arrive_at > 0.0 and not self.ceremony:
                self._session_t += dt
                self._dirty = True
                if self._session_t >= self._arrive_at:
                    self._arrive_at = -1.0
                    try:
                        self._spawn_apprentice("zi")
                        self.events.append("apprentice_arrived")
                        self._dirty = True
                        self._persist()
                    except Exception:
                        log.exception("apprentice arrival failed")
            return
        if self.state == "home" and sim is not None and self.teacher_provider:
            try:
                self._teach(dt, sim)
            except Exception:
                if self.lesson:
                    self.lesson.cancel(sim)
                self.lesson = self.lesson_request = None
                self._lesson_wait = 90.
                log.exception("lesson interrupted")
        # half the companion's cadence: a small creature's motions are
        # slow enough that 60 Hz resolves them fully, and the fixed
        # step cost of a soft body is dominated by per-step overhead,
        # not per-particle math — this is where the budget lives.
        # Stability under worst-case excitation proven in the soak
        # (tests.test_apprenticeship budget + the phase evidence).
        H = 1.0 / 60.0
        self._actor_acc = min(self._actor_acc + dt, 0.25)
        while self._actor_acc >= H:
            self._actor_acc -= H
            self._step_apprentice_fixed(H, now, sim)
        # arrival fade is render-time, not physics
        if self.apprentice is not None and self.apprentice.alpha < 1.0:
            self.apprentice.alpha = min(
                1.0, self.apprentice.alpha + dt * 0.5)

    def _step_apprentice_fixed(self, H, now, sim):
        ap = self.apprentice
        w, h = self.world["size"]
        ox, oy = self.rect.left, self.rect.top
        # the room as he may know it — desktop coordinates throughout,
        # because his body lives there like the meet actors before him
        pieces = {}
        if self.toy is not None:
            for p in self.toy.pieces:
                pieces[p.pid] = {"x": ox + p.x, "y": oy + p.y,
                                 "carried": p.carried}
        comp = None
        if sim is not None and self.state == "home":
            comp = {"pos": (float(sim.body.center[0]),
                            float(sim.body.center[1])),
                    "speed": float(sim.body.speed)}
        teach = None
        guidance = None
        if self.ceremony and comp and not ap.mind._carrying:
            # Watch the becoming from beside the light, never inside it.
            guidance = ((ox + .82*w, oy + .68*h), comp["pos"])
        elif self.lesson is not None and comp:
            guidance = self.lesson.guidance(comp["pos"])
            if guidance[1] is not None:
                teach = {"kind": "gesture", "focus": comp["pos"]}
        elif self.mentorship is not None and comp and not self.ceremony:
            try:
                teach = self.mentorship.teachable_now(
                    sim, self.builder, self.pressing)
            except Exception:
                teach = None
        out = None
        if self.toy is not None and self.toy.outcrops:
            o = self.toy.outcrops[0]
            out = {"x": ox + o.x, "y": oy + o.y}
        from ..sim.region import Region as _R
        view = {"rect": (ox, oy, w, h), "region": _R([self.rect]),
                "pieces": pieces, "companion": comp, "teachable": teach,
                "outcrop": out, "lesson": guidance}
        tool = self._pickaxe(ap)
        if tool:
            view["pickaxe"] = {"x": ox + tool.x, "y": oy + tool.y,
                               "tid": tool.tid, "held": tool.carried == ap.key}
        try:
            intents = ap.step(H, view)
        except Exception:
            log.exception("apprentice step failed — he sits out a breath")
            return
        if tool and tool.carried == ap.key and ap.mind.state != "harvest":
            tool.carried = None
            tool.rot = .7
            self._dirty = True
        self._execute_intents(ap, intents, now)
        self._pin_carried(ap)
        if self.mentorship is not None:
            try:
                self.mentorship.step(H, now, ap, view, self.toy)
                if teach and ap.mind.state == "observe":
                    self._dirty = True
                if self.builder is not None and \
                        self.builder.phase == "gather":
                    if not self._assist_started:
                        self._assist_started = True
                        n = self.mentorship.begin_assist(
                            self.builder, ap, self.toy,
                            (ox, oy, w, h))
                        if n:
                            for pid in self.mentorship._claims:
                                self.builder.assist_claims[pid] = True
                    self.mentorship.assist_step(
                        H, now, self.builder, ap, self.toy,
                        (ox, oy, w, h))
                    # claims the patience window released rejoin the glide
                    for pid in list(self.builder.assist_claims):
                        if pid not in self.mentorship._claims:
                            del self.builder.assist_claims[pid]
            except Exception:
                log.exception("mentorship step failed")
            # the imitate urge: when the room is quiet and he has
            # watched enough, the director sends him to try it himself
            try:
                urge = None
                if not (self.lesson or self.lesson_request or self.ceremony):
                    urge = self.mentorship.maybe_imitate(now, ap, self.toy, (ox, oy, w, h))
                if urge is not None:
                    ap.mind.assign(urge)
            except Exception:
                pass
        if self.mentorship is not None and self.mentorship.events:
            self.events.extend(self.mentorship.events)
            self.mentorship.events.clear()

    def _execute_intents(self, ap, intents, now):
        """The world's answers to his decisions. Every mutation of the
        room passes through here — the mind decides, the runtime is
        the physics of consequence."""
        if self.toy is None:
            return
        pieces = {p.pid: p for p in self.toy.pieces}
        for ev in intents:
            kind = ev.get("kind")
            try:
                if kind == "grab":
                    p = pieces.get(ev.get("pid"))
                    if p is not None and not p.carried:
                        p.carried = ap.key
                        ap.mind.note_grabbed(p.pid)
                elif kind == "drop":
                    p = pieces.get(ev.get("pid"))
                    if p is not None and p.carried == ap.key:
                        p.carried = None
                        # a dropped piece is a small accident with small
                        # momentum — it rolls a little, honestly
                        p.vx = float(self._rng.uniform(-60.0, 60.0))
                        p.vy = float(self._rng.uniform(-30.0, 20.0))
                        ap.mind.note_dropped()
                        if ev.get("why") == "fumble":
                            self.events.append("apprentice_fumbled")
                            ap.development["fumbles"] = \
                                int(ap.development.get("fumbles", 0)) + 1
                            self._dirty = True
                elif kind == "deliver":
                    p = pieces.get(ev.get("pid"))
                    if p is not None and p.carried == ap.key:
                        p.carried = None
                        p.vx = 0.0
                        p.vy = 0.0
                        ap.mind.note_delivered()
                        self.events.append("apprentice_carried_one")
                elif kind == "take_tool":
                    tool = self._pickaxe(ap)
                    if (tool and not tool.carried and tool.tid == ev.get("tid")
                            and not ap.mind._carrying and math.dist(ap.body.center,
                            (self.rect.left + tool.x, self.rect.top + tool.y)) <= 40.):
                        tool.carried = ap.key
                        self.events.append("apprentice_took_pickaxe")
                elif kind == "strike":
                    self._strike_outcrop(ap, ev)
                elif kind == "visit":
                    self._apprentice_visit(ap, ev, now)
                elif kind == "abort_fetch":
                    pid = ev.get("pid")
                    if self.mentorship is not None and \
                            pid in self.mentorship._claims:
                        del self.mentorship._claims[pid]
            except Exception:
                log.exception("apprentice intent %s failed", kind)

    def _pickaxe(self, ap):
        if self.toy:
            return next((t for t in self.toy.tools if t.owner == ap.key and t.kind == "pickaxe"), None)

    def _strike_outcrop(self, ap, ev):
        if not self.toy.outcrops:
            return
        o = self.toy.outcrops[0]
        tool = self._pickaxe(ap)
        target = (self.rect.left + o.x, self.rect.top + o.y)
        if not tool or tool.carried != ap.key or math.dist(ap.body.center, target) > 50.:
            return
        self._dirty = True
        still_stands = o.strike()
        self.events.append("apprentice_chips")
        if not still_stands:
            # the formation yields one honest piece at its feet and is
            # spent — never a faucet
            from .objects import Piece
            n = 1
            existing = {p.pid for p in self.toy.pieces}
            while "ore_%d" % n in existing:
                n += 1
            self.toy.pieces.append(Piece(
                "ore_%d" % n, o.yield_kind,
                o.x + 14.0, o.y - 10.0,
                rot=float(self._rng.uniform(0.0, 6.28))))
            self.toy.outcrops.remove(o)
            tool.carried = None
            tool.rot = .7
            self.events.append("outcrop_yielded")
            ap.development["harvests"] = \
                int(ap.development.get("harvests", 0)) + 1
            ap.note_skill("harvest", 0.25)
            self._dirty = True
            # the work isn't done until the ore is home — he made this
            # piece, he knows exactly where it fell, and the bench is
            # where bench things go. The errand completes the economy:
            # wall → strike → piece → bench → someday, a made thing.
            w, h = self.world["size"]
            bench = (self.rect.left + w * 0.5, self.rect.top + h * 0.68)
            ap.mind.assign({"act": "fetch", "pid": "ore_%d" % n,
                            "target": bench})

    def _apprentice_visit(self, ap, ev, now):
        """The imitation executed: what he watched, tried by small hands."""
        if ev.get("what") == "invention" and self.toy is not None:
            for inv in self.toy.inventions:
                if inv.iid == ev.get("ref"):
                    try:
                        inv.tap(now)
                    except Exception:
                        return
                    if self.mentorship is not None:
                        self.mentorship.note_imitation(ap)
                        self._dirty = True
                    return

    def _pin_carried(self, ap):
        """A carried piece is where its carrier is — the glide idiom's
        honest inversion: not scripted hands, but small real ones."""
        if self.toy is None:
            return
        ax, ay = ap.carry_anchor()
        ox, oy = self.rect.left, self.rect.top
        for p in self.toy.pieces:
            if p.carried == ap.key:
                p.x = ax - ox
                p.y = ay - oy
                p.vx = 0.0
                p.vy = 0.0
        tool = self._pickaxe(ap)
        if tool and tool.carried == ap.key and self.toy.outcrops:
            o = self.toy.outcrops[0]
            cx, cy = ap.body.center
            angle = math.atan2(oy + o.y - cy, ox + o.x - cx)
            side = 1 if ox + o.x > cx else -1
            windup = min(1., max(0., ap.mind._strike_t/.4))
            angle -= side * windup * 1.3
            tool.x = cx - ox + 24.*math.cos(angle)
            tool.y = cy - oy + 24.*math.sin(angle)
            tool.rot = angle + math.pi/2

    # ------------------------------------------------------------ forms
    def _form(self):
        try:
            return self._form_provider()
        except Exception:
            return None

    _form_provider = staticmethod(lambda: None)
    _species_provider = staticmethod(lambda: None)

    def set_form_provider(self, fn):
        self._form_provider = fn

    def set_species_provider(self, fn):
        """The creature's species, when adopted — identity proper.
        A creature who IS someone never re-meets, whatever the
        costume rack says."""
        self._species_provider = fn

    def _species(self):
        try:
            return self._species_provider()
        except Exception:
            return None

    _creation_provider = None           # None -> legacy inline policy
    _restock_provider = staticmethod(lambda n: ["shard"] * n)

    def set_presence_provider(self, fn):
        """() -> bool — the owner is near enough to show things to.
        The show-off is a discovery surface, and a discovery surface
        with no audience is just a cost."""
        self._presence_provider = fn

    def set_keepsake_provider(self, fn):
        """() -> (entry, texture, born) | None — all selection logic
        (eligibility, cooldown, cap, painting) lives in the app, which
        owns the experience book. The room choreographs and commits;
        it never decides what is worth keeping."""
        self._keepsake_provider = fn

    def set_creation_provider(self, fn):
        """toy -> build plan | None — the creative mind lives in the
        app, which owns species, treasury and history. The room asks;
        it never decides."""
        self._creation_provider = fn

    def _legacy_creation_plan(self):
        """The pre-VITATRIX policy, verbatim: Piv-formed dens build the
        weather machine once, whenever it is absent. Unconfigured
        runtimes — tests, headless reconstructions, legacy saves —
        inherit exactly what the hardcode used to do."""
        if self._form() != "piv" or self.toy is None:
            return None
        if self.toy.weather_piece() is not None:
            return None
        return {"blueprint": "weather_machine",
                "materials": {"shard": 2, "ember": 1},
                "motif": {"type": "arc", "key": None},
                "params": {"warmth": 0.35, "pale": 0.4, "temper": 1.0},
                "created": {}}

    def set_restock_provider(self, fn):
        """count -> [material kinds] — what accretes on the bench over
        time. The creature brings home what its taste runs to."""
        self._restock_provider = fn

    _motif_resolver = staticmethod(lambda key: None)

    def set_motif_resolver(self, fn):
        """key -> normalized contour pts (or None) — the app's bridge
        into the experience treasury. The Den itself never touches
        experience memory; it asks for a shape and draws what comes."""
        self._motif_resolver = fn

    def _restock_bench(self):
        """A lived-in room slowly re-arms the bench: the creature
        brings fragments home. Bounded honesty — never past five loose
        pieces, never during the first meeting, never duplicates."""
        if self.toy is None or (not self.toy.inventions and not self._species()):
            return  # The first meeting supplies its own spark.
        # An adopted resident can come home to a reset or interrupted
        # room with only two shards. Replenish that bench on opening too.
        have = len(self.toy.pieces)
        want = 3
        if have >= want:
            return
        try:
            kinds = list(self._restock_provider(want - have))
        except Exception:
            kinds = ["shard"] * (want - have)
        from .objects import Piece
        import random as _r
        rng = _r.Random(int(self.world.get("toy", {}).get("next_group", 1))
                        + len(self.toy.inventions))
        n = 0
        for kind in kinds[:want - have]:
            # A surviving loose piece can already own the first ID in this
            # group. Find a free one so a partial bench really reaches three.
            while True:
                pid = "drift_%d" % (self.toy._next_group * 10 + n)
                n += 1
                if self.toy.piece(pid) is None:
                    break
            x = self.toy.w * (0.25 + 0.5 * rng.random())
            y = self.toy.h * (0.55 + 0.3 * rng.random())
            self.toy.add_piece(Piece(pid, str(kind), x, y,
                                     rot=rng.random() * 6.28))
        if n:
            self._dirty = True
            self.events.append("bench_restocked")

    # ------------------------------------------------------------ scene
    def replay_meet(self):
        """Replay the meeting. Allowed whenever the Den is open — the
        actors share the room with the resident; choosing a form just
        re-applies presentation."""
        if self.lesson or self.lesson_request or self.ceremony or self.state not in ("meet", "home", "recall"):
            return False
        self.director = SceneDirector(self.rect, self.toy)
        self.chooser_requested = False
        if self.state != "home":
            self.state = "meet"
        self.events.append("meet_replayed")
        return True

    def choose(self, form_key):
        """The chooser picked a form: scatter the actors, remember the
        meeting happened, and bring the companion home."""
        if self.director is not None:
            self.director.choose(form_key)
        self.world["meet_done"] = True
        self._dirty = True
        self.chooser_requested = False
        self.events.append(f"form_chosen:{form_key}")
        if self.state == "meet":
            # the recall begins as soon as the actors have bowed out —
            # the travel reads as the companion answering its name
            self._begin_recall()

    def skip_meet(self):
        if self.director is not None:
            self.director.skip()
        self.chooser_requested = False
        # Let the resident come home without adopting or consuming the
        # invitation. An explicit replay can always start a new meeting.
        if self.state == "meet":
            self._begin_recall()

    # -------------------------------------------------------- expedition
    def forget_inspiration(self):
        """Keep objects, but sever their ties to an erased experience book.

        Entry numbers start over at one. Zero marks a detached painting and
        cannot claim a newly recorded duet or block it from being pressed.
        """
        toy = self.stored_toy()
        if toy:
            for inv in toy.inventions:
                inv.created.pop("inspiration", None)
                inv.created.pop("influences", None)
                inv.motif["key"] = None
            for keepsake in toy.keepsakes:
                keepsake.origin = {"entry_id": 0}
        if self.builder is not None:
            plan = self.builder.plan
            created = plan.get("created") or {}
            created.pop("inspiration", None)
            created.pop("influences", None)
            if plan.get("motif"):
                plan["motif"]["key"] = None
        self._pressing_candidate = None
        self.unseen.clear()
        self.world["keepsake_released"] = []
        self._dirty = True
        self.flush()

    def remember_expedition(self, wall):
        # Pace even a visit interrupted before the first snap.
        self.last_expedition = wall
        self._dirty = True
        self.flush()

    def _made_away(self, key):
        """Latch only genuinely new objects created without an audience."""
        if not self._presence_provider:
            return
        try:
            if not self._presence_provider() and key not in self.unseen:
                self.unseen.append(key)
        except Exception:
            pass

    def seen(self, keys):
        if self.unseen and any(k in keys for k in self.unseen):
            self.unseen = [k for k in self.unseen if k not in keys]
            self._dirty = True
            self.flush()

    def expedition(self, sim, union_region, monitor_rects):
        """The creature's own trip home, self-initiated. Identical
        machinery to an owner-opened recall — the room opens if it
        was closed, the commute is the same honest steering — because
        the magic is not in how it travels but in THAT it chose to.
        Never interrupts the first meeting; never restarts a trip
        already underway."""
        if not self.enabled:
            return False
        was_recall = self.state == "recall"
        if self.state == "closed":
            self.open(sim, union_region, monitor_rects)
        if self.state == "meet":
            return False               # the first meeting is the owner's
        if self.state == "home":
            return True                # already where it meant to be
        if self.state != "recall":
            self._begin_recall()
        if not was_recall:
            # the mark that THIS trip was the creature's own idea —
            # open() may have begun the recall itself; either way the
            # initiative was the creature's
            self.events.append("expedition_started")
        return True

    # ----------------------------------------------------------- recall
    def _begin_recall(self):
        self.state = "recall"
        self._recall_phase = "notice"
        self._recall_next_notice = 0.0
        self.events.append("recall_started")

    def _inside_den(self, pos, margin=ARRIVE_MARGIN):
        return self.rect is not None and \
            self.rect.contains(float(pos[0]), float(pos[1]), margin)

    def _den_entry_point(self):
        return np.array([self.rect.cx, self.rect.cy], dtype=float)

    def _tick_recall(self, now, sim):
        brain = sim.brain
        pos = sim.body.center
        if self._inside_den(pos):
            if not self._owns_region:
                self._adopt_region(sim)
            self._recall_phase = "settle"
            if self._settle_at == 0.0:
                self._settle_at = now + SETTLE_S
            if now >= self._settle_at:
                self.state = "home"
                self._recall_phase = None
                self._play_next = now + self._rng.uniform(6.0, 14.0)
                self._build_at = now + self._rng.uniform(8.0, 14.0)
                self._ack_at = now + self._rng.uniform(9.0, 18.0)
                self.events.append("home")
            return
        self._settle_at = 0.0
        # a soft periodic glance toward the Den keeps the trip honest —
        # cheap (a regard latch, no rng) and never forceful
        if now >= self._recall_next_notice:
            try:
                brain.regard.notice(self._den_entry_point(), brain.t,
                                    salience=0.65)
            except Exception:
                pass
            self._recall_next_notice = now + RECALL_NOTICE_S
        self._recall_phase = "travel"
        # travel is a commute, in two honest layers:
        #
        # 1. the steering backbone — while the creature wanders, its
        #    waypoint *is* the way home, re-pointed every frame with the
        #    deadline renewed so the brain's own sampler never overrides
        #    it. This is the creature's everyday gait: never a sweeping
        #    maneuver, so the window-clearance rule for wild flight does
        #    not apply to it (wander already crosses the room gently all
        #    day), and it cannot be walled — covered or not, the trip
        #    always progresses. It only pauses for genuine creature
        #    business: a spontaneous perform, curiosity at the hand, a
        #    startle — the commute resumes the frame they end.
        # 2. opportunistic swoop hops — when a lane ahead is measurably
        #    clear by the brain's own coverage rule, the creature flies
        #    it. The lane is scored first so a swoop is only *built*
        #    when it can fly: building consumes sim rng, and building a
        #    flight the path check will refuse would distort the
        #    creature's texture for nothing.
        if brain.state == State.WANDER:
            brain.waypoint = np.asarray(self._den_entry_point(),
                                        dtype=float).copy()
            brain.wp_deadline = brain.t + 1.0
        if brain.state in (State.PERFORM, State.STARTLE, State.EVADE) or \
                brain.busy_embodied():
            return
        sp = sim.spatial if sim.spatial is not None and \
            sim.spatial.fresh() else None
        target = self._hop_target(pos, sp)
        if target is None:
            return
        try:
            m = st.make_swoop(pos.copy(), sim.rng, sim.region,
                              scale=float(brain.p.size_scale),
                              at=target)
        except Exception:
            m = None
        if m is not None:
            if brain.stage(m, source="den_recall"):
                log.debug("den recall hop staged from %s toward %s",
                          tuple(int(x) for x in pos),
                          tuple(int(x) for x in target))
            else:
                self._recall_diag(now, "stage-refused", pos)

    def _recall_diag(self, now, why, pos):
        """Rate-limited honesty about a stuck trip — the difference
        between 'the creature won't come home' and knowing exactly which
        state is honestly blocking it. Debug level; off unless asked."""
        since = self._recall_blocked_since
        if since is None:
            self._recall_blocked_since = now
            return
        if now - since >= 5.0:
            log.debug("den recall waiting (%s) at %s for %.0fs",
                      why, tuple(int(x) for x in pos), now - since)
            self._recall_blocked_since = now

    HOP_PX = 420.0

    def _hop_target(self, pos, sp):
        """The next hop toward the Den, chosen the way the brain's own
        path check will judge it: candidate lanes (straight, angled,
        shortened) are scored by the same window coverage that decides
        `stage()`, and only a lane that would actually be accepted is
        returned — so a swoop is never built just to be refused, and no
        sim rng is spent on a doomed flight. With no spatial model the
        straight hop is offered unconditionally (the brain's check is
        advisory-pass then too); with one, a fully covered landscape
        yields None — the steering commute still walks home. Pure
        measurement: consumes no rng of its own."""
        pos = np.asarray(pos, dtype=float)
        entry = self._den_entry_point()
        dvec = entry - pos
        dist = float(np.linalg.norm(dvec))
        if dist < 1.0:
            return None
        if sp is None:
            return entry if dist <= self.HOP_PX else \
                pos + dvec / dist * self.HOP_PX
        base = dvec / dist
        best, best_key = None, None
        for frac in (1.0, 0.55):
            step_len = min(self.HOP_PX * frac, dist)
            for ang in (0.0, -0.5, 0.5, -1.0, 1.0):
                ca, sa = math.cos(ang), math.sin(ang)
                d = np.array([base[0] * ca - base[1] * sa,
                              base[0] * sa + base[1] * ca])
                cand = pos + d * step_len
                cover = sum(
                    1 for i in range(7)
                    if sp.coverage_around(
                        *(pos + (cand - pos) * (i + 0.5) / 7), 45.0) > 0.4)
                # the brain accepts cover <= 2 of 7; among flyable lanes
                # prefer the straightest, then the longest
                key = (cover, abs(ang), -step_len)
                if cover <= 2 and (best_key is None or key < best_key):
                    best, best_key = cand, key
        return best

    def _adopt_region(self, sim):
        """The morph: the companion's world shrinks to the Den. Same
        swap the app performs on monitor hotplug — waypoint dropped so
        no stale pull survives."""
        den_region = Region([self.rect])
        sim.region = den_region
        sim.brain.region = den_region
        sim.brain.waypoint = None
        self._owns_region = True
        self.events.append("region_adopted")

    def _release(self, sim):
        """Back to the wide world — always safe: the Den is inside the
        monitor union, so restoring it never strands the body."""
        if self._owns_region and self._union is not None and sim is not None:
            try:
                sim.region = self._union
                sim.brain.region = self._union
                sim.brain.waypoint = None
            except Exception:
                pass
        self._owns_region = False
        self._recall_phase = None
        self._settle_at = 0.0
        self._play_until = -1.0
        if sim is not None:
            self.events.append("released")

    # ------------------------------------------------------------- tick
    def set_ceremony_reform(self, fn):
        """The app's reform callback: (branch) -> bool. Wired once —
        the moment itself does attain/express/persist outside the den,
        because identity is bigger than the room it happens in."""
        self._ceremony_reform = fn

    def begin_ceremony(self, branch, spec, sim):
        """Arm the transformation. The room must be home and quiet —
        no build, no pressing, no ceremony already. Returns True when
        the beat actually begins; anything else is an honest no."""
        if sim is None or self.state != "home":
            return False
        if self.ceremony or self.builder or self.pressing or self.lesson:
            return False
        if self.rect is None:
            return False
        try:
            from ..evolution.ceremony import TransformationCeremony
            w = self.rect.width if hasattr(self.rect, "width") else 560
            h = self.rect.height if hasattr(self.rect, "height") else 420
            center_local = (w / 2.0, h * 0.42)
            self.ceremony = TransformationCeremony(
                self.rect, branch, spec, center_local)
            self.events.append("ceremony_started")
            return True
        except Exception:
            log.exception("ceremony could not begin")
            self.ceremony = None
            return False

    @property
    def creature_alpha(self):
        """The creature frame's compositing alpha — 1.0 always except
        inside the light phases of a transformation."""
        if self.ceremony is not None:
            try:
                return self.ceremony.creature_alpha
            except Exception:
                pass
        return 1.0

    def tick(self, now, dt, sim):
        if self.playroom or self.state == "closed" or self.rect is None:
            return
        self._last_now = now
        # the transformation — first, always: nothing in the room
        # outranks a becoming, and nothing else may begin during one
        if self.ceremony is not None and sim is not None:
            self.ceremony.step(dt, now, sim.brain,
                               body_center=sim.body.center,
                               body_speed=float(sim.body.speed))
            if "reform" in self.ceremony.events:
                self.ceremony.events.remove("reform")
                ok = False
                try:
                    if self._ceremony_reform is not None:
                        ok = bool(self._ceremony_reform(
                            self.ceremony.branch))
                except Exception:
                    log.exception("ceremony reform callback failed")
                if not ok:
                    # no false emergence — without the reform the light
                    # simply fades and the creature is unchanged
                    self.ceremony.aborted = True
            if self.ceremony.events:
                self.events.extend(self.ceremony.events)
                self.ceremony.events.clear()
            if self.ceremony.finished or self.ceremony.aborted:
                if self.ceremony.finished:
                    self.events.append("ceremony_done")
                self.ceremony = None
        # the first making: choreographed before physics so the scripted
        # glide writes positions this frame's friction then settles
        if self.ceremony is None and self.builder is not None                 and sim is not None:
            self.builder.step(dt, now, sim.brain)
            if self.builder.events:
                self.events.extend(self.builder.events)
                self.builder.events.clear()
            if self.builder.snapped and self.mentorship is not None:
                # hands inside the transformation: a piece he was
                # carrying when the snap took it is delivered in the
                # only way that matters — it is part of what was made.
                # Reconciled before provenance is judged, so honesty
                # flows in both directions: it counts, and he lets go.
                ap = self.apprentice
                if ap is not None and ap.mind._carrying and \
                        self.toy is not None:
                    held = ap.mind._carrying
                    if all(p.pid != held for p in self.toy.pieces):
                        if held in self.mentorship._claims and \
                                held not in self.mentorship._delivered:
                            self.mentorship._delivered.append(held)
                            ap.development["assists"] = int(
                                ap.development.get("assists", 0)) + 1
                            self.events.append("apprentice_delivered")
                        ap.mind.note_delivered()
                note = self.mentorship.assist_note(
                    self.builder, self.toy,
                    (self.rect.left, self.rect.top,
                     self.rect.width, self.rect.height),
                    actor=self.apprentice)
                if note and self.toy is not None and self.toy.inventions:
                    inv = self.toy.inventions[-1]
                    try:
                        inv.created["assisted_by"] = note
                        self.events.append("build_assisted:%s" % note)
                    except Exception:
                        pass
                self.mentorship.end_build()
                self._assist_started = False
            if self.builder.snapped and not self._snap_persisted:
                # the transformation is the moment continuity hinges on —
                # flush it now, not at the cadence: an exit after this
                # tick must reopen with the finished toy, and the atomic
                # write can never hold a half-built mixture
                self._snap_persisted = True
                if self.toy.inventions and self.toy.inventions[-1].created.get("t"):
                    self._made_away(self.toy.inventions[-1].iid)
                self._dirty = True
                self._persist()
            if self.builder.finished:
                self.builder = None
                self._build_done_this_session = True
        # the pressing: quieter than the making and never concurrent
        if self.ceremony is None and self.pressing is not None                 and sim is not None:
            self.pressing.step(dt, now, sim.brain,
                               body_center=sim.body.center)
            if "pressed" in self.pressing.events and \
                    self._pressing_candidate is not None and \
                    self.toy is not None:
                entry, texture, born = self._pressing_candidate
                k = self.toy.press_keepsake(
                    entry, texture, born,
                    prefer=self.pressing.press_at_local)
                self._keepsake_fade[k.kid] = now
                self._made_away(k.kid)
                self.events.append("keepsake:%d" % k.origin["entry_id"])
                self._pressing_candidate = None
                # continuity-critical exactly like the snap: flush now,
                # not at cadence — an exit after this tick reopens with
                # the keepsake standing
                self._dirty = True
                self._persist()
            if self.pressing.events:
                self.pressing.events.clear()
            if self.pressing.finished:
                self.pressing = None
        # actors first — their bodies feed this frame's toy physics
        if self.director is not None:
            self.director.step(dt)
            if self.director.chooser_ready and not self.chooser_requested:
                if self._species():
                    # Replays end in a bow. A second adoption is impossible.
                    self.skip_meet()
                else:
                    self.chooser_requested = True
                    self.events.append("chooser_ready")
            if self.director.finished:
                self.director = None
        # the little one — after the directors whose work he watches,
        # before the physics his small body joins
        if self.state in ("home", "recall"):
            self._tick_apprentice(now, dt, sim)
        # toy physics: every body in the room pushes pieces
        bodies = []
        if self.director is not None:
            for a in self.director.actors.values():
                c = a.center
                bodies.append((c[0] - self.rect.left, c[1] - self.rect.top,
                               float(a.sim.body.speed), 31.0))
        if self.apprentice is not None:
            ac = self.apprentice.body.center
            bodies.append((ac[0] - self.rect.left, ac[1] - self.rect.top,
                           float(self.apprentice.body.speed),
                           31.0 * self.apprentice.size_scale))
        body_local = None
        body_speed = 0.0
        if self.state == "home" and sim is not None:
            c = sim.body.center
            body_local = (c[0] - self.rect.left, c[1] - self.rect.top)
            body_speed = float(sim.body.speed)
        if self.toy is not None:
            before = [(p.x, p.y) for p in self.toy.pieces]
            taps_before = self.toy.weather_tap_count
            self.toy.step(dt, body_local=body_local,
                          body_speed=body_speed, bodies=bodies, now=now)
            if self.toy.weather_tap_count != taps_before and                     "weather_tap" not in self.events:
                # a tap is a tap whether the beat scripted it or his
                # own body answered it — one event, either way
                self.events.append("weather_tap")
            if [(p.x, p.y) for p in self.toy.pieces] != before:
                self._dirty = True
        if self.state == "recall" and sim is not None:
            self._tick_recall(now, sim)
        elif self.state == "home" and sim is not None:
            self._tick_home(now, dt, sim)

    def _tick_home(self, now, dt, sim):
        brain = sim.brain
        if self.lesson or self.ceremony:
            return
        # ---- the pressing. Rarer than the making and always yielding
        # to one: never while a build is pending, running, or still
        # possible this session. The candidate arrives fully selected —
        # the room's only judgment is whether the moment is calm.
        build_pending = self.builder is not None or (
            not self._build_done_this_session and self._build_at > 0 and
            self.toy is not None and len(self.toy.pieces) >= 2)
        if self.pressing is None and not build_pending and \
                self._keepsake_provider is not None and \
                self._play_until < 0 and \
                self.toy is not None and \
                now >= self._pressing_eval_next:
            self._pressing_eval_next = now + 4.0     # 0.25 Hz is plenty
            try:
                cand = self._keepsake_provider()
            except Exception:
                cand = None
            if cand:
                try:
                    entry, texture, born = cand
                    spot = self.toy.keepsake_spot()
                    self._pressing_candidate = (entry, texture, born)
                    self.pressing = PressingDirector(
                        self.rect, self._rng, spot,
                        entry_kind=entry.get("kind"))
                except Exception:
                    self._pressing_candidate = None
                    self.pressing = None
        # ---- the making. Once per homecoming, never replayed within a
        # session: what gets built is the creative mind's plan, or — for
        # pre-adoption dens — the legacy weather machine exactly as it
        # always was. The finished invention in the save IS the latch:
        # a restart never rebuilds what already stands.
        if self.builder is None and self.pressing is None and \
                not self._build_done_this_session and \
                self._build_at > 0 and now >= self._build_at and \
                self._play_until < 0 and \
                self.toy is not None and \
                len(self.toy.pieces) >= 2:
            plan = None
            if self._creation_provider is not None:
                try:
                    plan = self._creation_provider(self.toy)
                except Exception:
                    plan = None
            else:
                plan = self._legacy_creation_plan()
            if plan is not None:
                self.builder = BuildDirector(
                    self.toy, self.rect, self._rng, plan=plan,
                    species=plan.get("created", {}).get("species"))
                self._build_at = -1.0
                self.events.append("build_started")
            else:
                # No plan on this visit. Release the workbench so play
                # and a keepsake can still happen while inspiration grows.
                self._build_at = -1.0
        # ---- the later acknowledgment: coming home to a toy he made
        # before this session earns one brief look — once per visit,
        # never every pass, never a cutscene.
        if self._weather_at_open and not self._weather_acked and \
                self.builder is None and self._ack_at > 0 and \
                now >= self._ack_at and \
                self.toy is not None:
            piece = self.toy.weather_piece()
            if piece is not None:
                at = (self.rect.left + piece.x, self.rect.top + piece.y)
                try:
                    if brain.attend(at, 0.7, "study",
                                    kind="weather", cid="weather_ack"):
                        self._weather_acked = True
                        self._ack_at = -1.0
                        self.events.append("toy_acked")
                except Exception:
                    pass
        # ---- the show-off: a keepsake never yet pointed out earns one
        # brief regard while the creature is home — the discovery
        # surface for memory objects, using the same attention
        # machinery as every other honest notice. The flag persists:
        # shown once is shown forever, however many sessions pass.
        if self.builder is None and self.pressing is None and \
                self.toy is not None and self.state == "home" and \
                self._play_until < 0:
            unshown = [k for k in self.toy.keepsakes if not k.shown]
            # never into an empty room: the presence provider is the
            # app's knowledge of the owner's nearness — no provider
            # means legacy runtimes show whenever, which is what their
            # tests always saw (nothing, since they have no keepsakes)
            present = True
            if self._presence_provider is not None:
                try:
                    present = bool(self._presence_provider())
                except Exception:
                    present = False
            if unshown and present and now >= getattr(self, "_show_next", 0.0):
                self._show_next = now + 30.0     # one regard per half-minute
                k = unshown[0]
                at = (self.rect.left + k.x, self.rect.top + k.y)
                try:
                    if brain.attend(at, 0.65, "study",
                                    kind="keepsake", cid=k.kid):
                        k.shown = True
                        self._dirty = True
                        self.events.append("keepsake_shown:%s" % k.kid)
                except Exception:
                    pass
                    pass
        # play beats: occasionally the odd detail is the toy itself —
        # the same investigate pathway curiosity uses, pointed at a
        # piece. While the beat is live the cursor feed is caged so a
        # flyby can't pull it off the workbench.
        if now >= self._play_until:
            self._play_until = -1.0
        build_due = self._build_at > 0 and now >= self._build_at and \
            self.toy is not None and len(self.toy.pieces) >= 2
        if now >= self._play_next and self._play_until < 0 and \
                not build_due and \
                brain.state in (State.WANDER, State.CURIOUS) and \
                self.toy is not None and self.toy.pieces:
            idx = int(self._rng.integers(0, len(self.toy.pieces)))
            p = self.toy.pieces[idx]
            at = (self.rect.left + p.x, self.rect.top + p.y)
            try:
                if brain.attend(at, 0.55, "investigate", kind="toy",
                                cid=f"toy_{p.pid}"):
                    self._play_until = now + PLAY_BEAT_TTL
                    self.events.append("play_beat")
            except Exception:
                pass
            self._play_next = now + self._rng.uniform(PLAY_MIN_S, PLAY_MAX_S)
        if self.toy is not None and self.toy.is_assembled and \
                not self._assembled_celebrated:
            self._assembled_celebrated = True
            self.events.append("assembled")
        # a piece investigate may retarget a moving piece — refresh the
        # latch target while the beat runs so the study tracks honestly
        if self._play_until > 0 and self.toy is not None and \
                brain._interest is not None and \
                str(brain._interest.get("cid", "")).startswith("toy_"):
            pid = brain._interest["cid"][4:]
            piece = self.toy.piece(pid)
            if piece is not None:
                brain._interest["point"] = np.array(
                    [self.rect.left + piece.x, self.rect.top + piece.y])

    # -------------------------------------------------------- app seams
    def cursor_caged(self):
        """True while a workbench beat owns the resident's attention —
        the app cages the cursor feed for exactly these moments. The
        first making is the longest such beat."""
        return self.state == "home" and \
            (self._play_until > 0 or self.builder is not None or self.lesson is not None)

    def clicks_blocked(self):
        """Position-only policy: while home the companion never reads
        clicks at all (user decision — cursor position only)."""
        return self.state == "home"

    def on_layout_change(self, monitor_rects, sim, union_region):
        """Monitor hotplug while the Den lives: re-anchor, re-adopt —
        or release cleanly when the host monitor is gone entirely."""
        if self.state == "closed":
            return
        self._union = union_region
        anchor = self.world["anchor"]
        if anchor["monitor"] >= len(list(monitor_rects)):
            self.close(sim)
            self.events.append("monitor_lost")
            return
        self.rect = self._compute_rect(monitor_rects)
        if self.lesson:
            self.lesson.cancel(sim)
            self.lesson = None
            self._lesson_wait = 18.
        if self._owns_region and sim is not None:
            self._adopt_region(sim)
        if self.toy is not None:
            w, h = self.world["size"]
            self.toy.w, self.toy.h = float(w), float(h)

    # ----------------------------------------------------------- render
    def portrait(self, key, *, allow_memories):
        toy = self.stored_toy()
        if not toy:
            return None
        if not hasattr(self, "_portrait_renderer"):
            self._portrait_renderer = DenRenderer(90, 90)
        for inv in toy.inventions:
            if inv.iid == key:
                desc = inv.to_dict()
                desc["bp"] = inv.bp
                desc["fx"] = dict(inv.fx(0.), glow=1.)
                if allow_memories and inv.motif.get("type") == "traded":
                    desc["motif_pts"] = self._motif_resolver(inv.motif.get("key"))
                return self._portrait_renderer.portrait(desc)
        for k in toy.keepsakes:
            if k.kid == key:
                fx = dict(k.fx(0.), glow=1.) if allow_memories else {}
                return self._portrait_renderer.portrait({"fx": fx}, keepsake=True)
        return None

    def render_into(self, frame, dt):
        if self.renderer is None or self.rect is None:
            return
        pieces = list(self.toy.pieces) if self.toy is not None else []
        spark = self.director.spark if self.director is not None else None
        actors = self.director.actor_snapshots() \
            if self.director is not None else ()
        if self.apprentice is not None:
            actors = list(actors) + [
                (self.apprentice.key, self._apprentice_form,
                 self.apprentice, self.apprentice.alpha)]
        bursts = list(self.director.bursts) \
            if self.director is not None else []
        if self.builder is not None:
            bursts = bursts + list(self.builder.bursts)
        now = self.director.t if self.director is not None \
            else self._last_now
        fx = None
        if self.toy is not None:
            piece = self.toy.weather_piece()
            if piece is not None and not hasattr(piece, "effect_name"):
                # the legacy loose-piece machine only — inventions draw
                # their own answers through the invention channel
                ints = self.toy.weather_fx(self._last_now)
                if ints["flash"] > 0.0 or ints["cloud"] > 0.0:
                    fx = {"x": piece.x, "y": piece.y, **ints}
        inv_descs = []
        if self.toy is not None:
            for inv in self.toy.inventions:
                motif_pts = None
                if inv.motif.get("type") == "traded" and                         inv.motif.get("key"):
                    try:
                        motif_pts = self._motif_resolver(inv.motif["key"])
                    except Exception:
                        motif_pts = None
                inv_descs.append({
                    "x": inv.x, "y": inv.y, "rot": inv.rot,
                    "bp": inv.bp, "materials": inv.materials,
                    "params": inv.params, "motif": inv.motif,
                    "motif_pts": motif_pts,
                    "fx": inv.fx(self._last_now)})
        keep_descs = []
        if self.toy is not None:
            for k in self.toy.keepsakes:
                fxk = k.fx(self._last_now)
                # the arrival fade: a keepsake pressed this session
                # breathes in over its first moments; one that predates
                # the session simply is there, as memory should be
                t0 = self._keepsake_fade.get(k.kid)
                if t0 is not None:
                    age = max(0.0, self._last_now - t0)
                    fxk["arrive"] = min(1.0, age / 1.6)
                else:
                    fxk["arrive"] = 1.0
                keep_descs.append({"x": k.x, "y": k.y, "fx": fxk})
        cer_desc = None
        if self.ceremony is not None:
            try:
                coc = self.ceremony.cocoon
                if coc is not None:
                    hue = (1.0, 0.9, 0.65)
                    try:
                        from ..render.theme import THEMES
                        th = THEMES.get(str((self.ceremony.spec or {})
                                            .get("theme", "")), None)
                        if th is not None:
                            hue = tuple(th.get("rim", th.get("core")))
                    except Exception:
                        pass
                    cer_desc = dict(coc)
                    cer_desc["dim"] = self.ceremony.room_dim
                    cer_desc["hue"] = hue
            except Exception:
                cer_desc = None
        tools = list(self.toy.tools) if self.toy is not None else []
        outcrops = list(self.toy.outcrops) if self.toy is not None else []
        self.renderer.render_into(
            frame, dt, origin=self.origin(), pieces=pieces, spark=spark,
            actors=actors, bursts=bursts, now=now, fx=fx,
            inventions=inv_descs, keepsakes=keep_descs,
            ceremony=cer_desc, tools=tools, outcrops=outcrops, lesson=self.lesson)

    # ------------------------------------------------------- persistence
    def _persist(self):
        if self.toy is not None:
            self.world["toy"] = self.toy.to_dict()
        if not self.apprentice and self._arrive_at > self._session_t:
            self.world["arrival_remaining"] = self._arrive_at - self._session_t
        if self.last_expedition:
            self.world["toy"]["last_expedition"] = self.last_expedition
        self.world["toy"]["unseen"] = list(self.unseen)
        if self.apprentice is not None and self.rect is not None:
            try:
                self.world["apprentice"] = self.apprentice.to_dict(
                    (self.rect.left, self.rect.top,
                     self.rect.width, self.rect.height))
            except Exception:
                log.exception("apprentice persist failed — he keeps "
                              "living anyway")
        # absence never erases the record: a reconstruction failure is
        # not a departure, and departure — when it exists one day —
        # will be deliberate, never accidental
        if self.store.save(self.world):
            self._dirty = False

    def flush(self):
        if self._dirty:
            self._persist()
