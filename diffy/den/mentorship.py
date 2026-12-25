"""Mentorship — the relationship between the companion and the little one.

The directive's model, made literal: teaching is what the companion
already does — point-outs, demonstrations, the making, the pressing —
and learning is the apprentice's attention honestly attending it. This
director is the observer of both: it reads the companion's legible
state each tick (never its internals beyond the render-facing seams),
names the teachable moment when one is live, and accrues the
apprentice's development while he truly watches — near, attending,
uninterrupted.

The progression is the directive's own: observe → imitate → assist.
Observation mass ripens into imitation; one true imitation ripens into
assistance. Assistance is real and never obstructing: pieces the little
one claims are genuinely carried by his body or not at all — and when
they are not, the mentor's patient glide finishes what he could not,
so the build never waits on a fumble. Only pieces he truly delivered
are remembered in the invention's provenance.

Determinism: everything here is a function of the room and the den's
own rng stream. Nothing reads wall-clock; nothing touches the
companion's rng.
"""

from __future__ import annotations

import math

# what counts as teaching: the companion's legible activity, mapped to
# the kind of attention it offers. The sources are the intent-arbiter
# sources already visible in the snapshot; build/pressing arrive from
# the room's own directors.
TEACHABLE_SOURCES = {
    "pointout": "showing",
    "offer": "line-work",
    "gesture_echo": "line-work",
    "gesture_after_you": "line-work",
}

# assistance patience: the glide waits this fraction of the gather for
# the little one's delivery before the mentor quietly takes over — the
# build never waits on a fumble
PATIENCE = 0.62
# how close a delivered piece must rest to its formation slot at the
# snap for the assist to be remembered honestly
DELIVER_TOLERANCE = 46.0
# observation quality: how near counts as truly watching (den-local px)
WATCH_NEAR = 190.0


class Mentorship:
    """One relationship, stepped inside the den's tick. Holds no actors
    itself — the runtime owns them; this director only sees and says."""

    def __init__(self, rng):
        self.rng = rng
        self.events = []
        self._claims = {}            # pid -> {"target": (x,y), "at": tau}
        self._delivered = []         # pids truly carried to formation
        self._gathering = False
        self._imitate_next = 0.0     # den-time of the next imitation urge
        self._taught_kinds = set()   # first-of-kind latches for events

    # ------------------------------------------------- teachable moments
    def teachable_now(self, sim, builder, pressing):
        """The room's teaching, if any, as (kind, focus) in desktop
        coordinates. Reads only the legible seams: the snapshot's intent
        and shared-attention channels, and the den's own directors."""
        if builder is not None and sim is not None:
            # the making is the greatest lesson there is — the focus is
            # the assembly point when the gather has one, else the
            # worker himself
            at = getattr(builder, "_assemble_at", None)
            rect = getattr(builder, "rect", None)
            if at is not None and rect is not None:
                return {"kind": "making",
                        "focus": (float(rect.left + at[0]),
                                  float(rect.top + at[1]))}
            c = sim.body.center
            return {"kind": "making",
                    "focus": (float(c[0]), float(c[1]))}
        if pressing is not None and sim is not None:
            c = sim.body.center
            return {"kind": "pressing",
                    "focus": (float(c[0]), float(c[1]))}
        if sim is None:
            return None
        try:
            snap = sim.snapshot()
        except Exception:
            return None
        shared = snap.get("shared_attention") or {}
        if shared.get("phase") == "pointing":
            c = sim.body.center
            return {"kind": "showing",
                    "focus": (float(c[0]), float(c[1]))}
        intent = snap.get("intent") or {}
        src = intent.get("source")
        if src in TEACHABLE_SOURCES:
            c = sim.body.center
            return {"kind": TEACHABLE_SOURCES[src],
                    "focus": (float(c[0]), float(c[1]))}
        duet = snap.get("duet") or {}
        if duet.get("phase") in ("asking", "offering", "echo", "answering"):
            c = sim.body.center
            return {"kind": "line-work",
                    "focus": (float(c[0]), float(c[1]))}
        return None

    # --------------------------------------------------------- stepping
    def step(self, dt, now, actor, view, toy):
        """Accrue development while the little one truly watches. Called
        each fixed step after the actor's own step, with the same view.
        Quality is attention times proximity times the moment being
        live — never mere co-presence."""
        if actor is None:
            return
        teach = view.get("teachable")
        if teach is not None and actor.mind.state == "observe":
            fx, fy = teach["focus"]
            # convert: the actor works in desktop coords, the view's
            # focus already does too
            cx, cy = actor.body.center
            near = 1.0 / (1.0 + math.hypot(fx - cx, fy - cy) / WATCH_NEAR)
            engaged = min(1.0, actor.mind.gaze.interest)
            mass = dt * near * (0.4 + 0.6 * engaged)
            if mass > 0:
                before = sum(actor.development["observations"].values())
                actor.note_observation(teach["kind"], mass)
                after = sum(actor.development["observations"].values())
                # first true attention of each kind is a small event —
                # the room noticing itself learn
                kindmass = actor.development["observations"].get(
                    teach["kind"], 0.0)
                if teach["kind"] not in self._taught_kinds and kindmass > 0.05:
                    self._taught_kinds.add(teach["kind"])
                    self.events.append("apprentice_watches:%s" % teach["kind"])
                th = actor.spec["stages"]
                if before < float(th["imitate_at"]) <= after:
                    self.events.append("apprentice_ready_to_try")
                if before < float(th["assist_at"]) <= after:
                    self.events.append("apprentice_ready_to_help")
        actor.sync_stage()

    # ------------------------------------------------------- imitation
    def maybe_imitate(self, now, actor, toy, rect):
        """When the room is quiet and the little one has watched enough,
        he tries it himself. Imitation is concrete: the invention he
        watched being made gets a small visiting nudge — the same
        interaction the master showed, attempted by small hands.
        Returns an assignment dict for the mind, or None."""
        if actor is None or toy is None or not toy.inventions:
            return None
        if actor.mind.stage < 1 or actor.mind._assignment is not None:
            return None
        if actor.mind.state not in ("idle", "follow", "rest"):
            return None
        if now < self._imitate_next:
            return None
        self._imitate_next = now + float(self.rng.uniform(45.0, 110.0))
        inv = toy.inventions[0]
        # a spot beside the invention — he doesn't climb on it, he
        # visits it the way he saw the master do
        x0, y0, w, h = rect
        tx = x0 + inv.x + 30.0
        ty = y0 + inv.y + 26.0
        return {"act": "visit", "target": (tx, ty),
                "what": "invention", "ref": inv.iid}

    def note_imitation(self, actor):
        actor.development["imitations"] = \
            int(actor.development.get("imitations", 0)) + 1
        self.events.append("apprentice_tries_it")
        actor.sync_stage()

    # ------------------------------------------------------- assistance
    def begin_assist(self, builder, actor, toy, rect):
        """The gather is starting — claim pieces for the little one if
        he is ready. Returns how many pieces were claimed. Honest
        scope: one or two pieces, the nearest to him — the apprentice's
        contribution is real and small, exactly like him."""
        self._claims.clear()
        self._delivered = []
        self._gathering = False
        if actor is None or builder is None or toy is None:
            return 0
        if actor.mind.stage < 2:
            return 0
        formation = getattr(builder, "_formation", None)
        if not formation:
            return 0
        # eager little helpers take the nearest pieces — no strategy,
        # just the nearest thing they can carry
        cx, cy = actor.body.center
        x0, y0 = rect[0], rect[1]
        cands = []
        for p in toy.pieces:
            if p.carried:
                continue
            pid = p.pid
            if pid not in formation:
                continue
            d = math.hypot(p.x + x0 - cx, p.y + y0 - cy)
            cands.append((d, pid, p))
        cands.sort()
        take = 2 if actor.mind.stage >= 3 else 1
        claimed = 0
        for d, pid, p in cands[:take]:
            tgt = formation[pid]
            self._claims[pid] = {"target": (x0 + tgt[0], y0 + tgt[1]),
                                 "at": 0.0, "delivered": False}
            claimed += 1
        if claimed:
            self._gathering = True
            self.events.append("apprentice_joins_the_build")
        return claimed

    def assist_step(self, dt, now, builder, actor, toy, rect):
        """Drive the errands of the claimed pieces. Called each fixed
        step while the gather runs. The mentor's patience is finite and
        kind: unclaimed-in-spirit pieces revert to the glide, which is
        why a fumble can never obstruct the making."""
        if not self._gathering or actor is None or builder is None:
            return
        from . import builder as _b
        dur = max(1e-3, float(_b.GATHER_S) * float(builder.pace))
        tau = min(1.0, float(builder.t) / dur)
        pieces = {p.pid: p for p in toy.pieces}
        x0, y0 = rect[0], rect[1]
        for pid, claim in list(self._claims.items()):
            if claim.get("delivered"):
                continue
            p = pieces.get(pid)
            if p is None:
                del self._claims[pid]
                continue
            # patience: past the window, the mentor's glide takes over —
            # the claim simply ends and the piece glides like the others
            if tau > PATIENCE and not p.carried:
                del self._claims[pid]
                continue
            # already being carried — by him or (somehow) another: wait
            if p.carried:
                continue
            # resting near target — the errand fulfilled
            tx, ty = claim["target"]
            if math.hypot(p.x + x0 - tx, p.y + y0 - ty) < DELIVER_TOLERANCE \
                    and actor.mind._carrying is None \
                    and actor.mind._assignment is None:
                claim["delivered"] = True
                self._delivered.append(pid)
                actor.development["assists"] = \
                    int(actor.development.get("assists", 0)) + 1
                self.events.append("apprentice_delivered")
                continue
            # ensure the errand is assigned
            a = actor.mind._assignment
            if a is None or a.get("pid") != pid:
                if actor.mind._carrying is None and \
                        (a is None or a.get("act") != "fetch"):
                    actor.mind.assign({"act": "fetch", "pid": pid,
                                       "target": claim["target"]})

    def assist_note(self, builder, toy, rect, actor=None):
        """At the snap: which claimed pieces truly rest at their slots?
        Returns the assistant's key when at least one does — the only
        provenance honesty allows — or None."""
        if not self._delivered or toy is None:
            self._gathering = False
            self._claims.clear()
            return None
        # delivery was verified at rest near the slot when it happened;
        # the snap's honour is that we recorded it then, not that we
        # re-measure now
        honest = len(self._delivered) > 0
        self._gathering = False
        self._claims.clear()
        self._delivered = []
        key = getattr(actor, "key", None) if actor is not None else None
        return key if (honest and key) else None

    def end_build(self):
        self._gathering = False
        self._claims.clear()
        self._delivered = []
