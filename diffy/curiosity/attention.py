"""Attention director: OBSERVE -> ORIENT -> INVESTIGATE -> REACT -> RELEASE.

Pure state machine over ranked candidates + a context dict. Own rng
(seeded) for wander probability and study durations. REST when nothing
clears the floor for a while; hysteresis keeps attention from jittering
between near-equal targets; cooldowns keep it polite.
"""

from __future__ import annotations

from collections import deque
import math

import numpy as np

from . import events as ev
from .model import clamp01, point_dist, rect_contains

OBSERVE, ORIENT, INVESTIGATE, REACT, RELEASE, REST = (
    "observe", "orient", "investigate", "react", "release", "rest")

REST_FLOOR = 0.18
REST_AFTER_S = 20.0
HOLD_MIN_S = 1.2
HYSTERESIS = (1.35, 0.08)        # B > A*1.35 + 0.08 to steal
URGENT_SCORE = 0.85
URGENT_CATS = ("magnitude", "novelty")
GLANCE_GAP_S = 2.5
BURST_GAP_S = 4.0              # per category
RELEASE_S = 0.6
INVESTIGATE_MAX_S = 6.0
LINGER_EXTRA_S = 2.0
CONSTELLATION_GAP_S = 40.0
CONSTELLATION_WINDOW_S = 25.0
EMOTION_DEBOUNCE_S = 0.8
WANDER_MIN_SCORE = 0.22
WANDER_MIN_CURSOR_PX = 250.0

_CATEGORY_EMOTION = {
    "magnitude": "wonder",
    "novelty": "discovery",
    "pattern": "discovery",
    "progress": "anticipation",
    "motion": "investigation",
    "cursor": "investigation",
    "prediction": "anticipation",
    "self": "discovery",
}


class Director:
    def __init__(self, seed=None):
        self.rng = np.random.default_rng(seed)
        self.state = OBSERVE
        self.target = None           # Candidate being attended
        self.mode = ""
        self.state_t = 0.0
        self.orient_until = 0.0
        self.study_until = 0.0
        self.release_until = 0.0
        self.selected_t = 0.0
        self.investigate_started = False
        self.lingered = False
        self._done = None            # pending investigation_done outcome
        self._quiet_since = 0.0
        self._last_step = None
        self.cooldown_until = 0.0
        self.glance_until = 0.0
        self._selections: dict[str, deque] = {}
        self.last_targets = deque(maxlen=8)
        self._bursts: dict[str, float] = {}
        self._emotion = ""
        self._emotion_t = -EMOTION_DEBOUNCE_S
        self._constellation_t = -CONSTELLATION_GAP_S

    @property
    def emotion(self) -> str:
        return self._emotion

    # ---- helpers ------------------------------------------------------
    def repetition(self, cid: str, now: float) -> float:
        q = self._selections.get(cid)
        if not q:
            return 0.0
        while q and now - q[0] > 120.0:
            q.popleft()
        n = len(q)
        if not q:
            self._selections.pop(cid, None)
        if len(self._selections) > 256:
            for k in list(self._selections):
                if not self._selections[k]:
                    self._selections.pop(k, None)
        return min(0.9, 0.35 * n)

    def _select_min(self, freq: float) -> float:
        return 0.62 + (0.32 - 0.62) * clamp01(freq)

    def _set_emotion(self, now: float, emotion: str, out: list):
        if emotion and emotion != self._emotion \
                and now - self._emotion_t >= EMOTION_DEBOUNCE_S:
            self._emotion = emotion
            self._emotion_t = now
            out.append(ev.CuriosityEvent(topic=ev.EMOTION, t=now,
                                         emotion=emotion))

    def _mode(self, c, ctx) -> str:
        blocked = (ctx.get("focus_mode") or ctx.get("game_live")
                   or ctx.get("covered") or ctx.get("brain_busy")
                   or ctx.get("reduced_motion"))
        cx, cy = c.center
        cp = ctx.get("creature_pos") or (0.0, 0.0)
        near = point_dist((cx, cy), cp) <= 1100.0
        fr = ctx.get("focused_rect")
        protected = (fr is not None and rect_contains(tuple(fr), cx, cy)
                     and ctx.get("user_idle_s", 0.0) < 2.5)
        if ctx.get("investigate_allowed") and not blocked and near \
                and not protected:
            return "investigate"
        return "study" if c.score >= 0.45 else "glance"

    def _emit_burst(self, now: float, c, out: list):
        emotion = c.emotion or _CATEGORY_EMOTION.get(c.category,
                                                   "investigation")
        if c.score >= 0.8 and emotion in ("wonder", "discovery"):
            emotion = "excitement"
        last = self._bursts.get(c.category, -BURST_GAP_S)
        if now - last >= BURST_GAP_S:
            self._bursts[c.category] = now
            out.append(ev.CuriosityEvent(
                topic=ev.BURST, t=now, pos=c.center, rect=tuple(c.rect),
                category=c.category, emotion=emotion,
                salience=clamp01(c.score * c.confidence),
                confidence=c.confidence, cid=c.cid))
        if self.mode in ("investigate", "study") and c.score >= 0.4:
            out.append(ev.CuriosityEvent(
                topic=ev.RESIDUE, t=now, rect=tuple(c.rect),
                category=c.category, emotion=emotion,
                salience=clamp01(c.score), cid=c.cid))
        self._set_emotion(now, emotion, out)

    def _constellation(self, now: float, out: list):
        if now - self._constellation_t < CONSTELLATION_GAP_S:
            return
        recent = [t for t in self.last_targets
                  if now - t["t"] <= CONSTELLATION_WINDOW_S
                  and t["mode"] in ("investigate", "study")]
        if len(recent) < 3:
            return

        def related(a, b):
            if a.get("window") and a["window"] == b.get("window"):
                return True
            if a["category"] == b["category"]:
                return True
            return point_dist(a["center"], b["center"]) <= 700.0

        group = None
        for i in range(len(recent)):
            for j in range(i + 1, len(recent)):
                for k in range(j + 1, len(recent)):
                    trio = (recent[i], recent[j], recent[k])
                    if (related(*trio[:2]) and related(trio[0], trio[2])
                            and related(trio[1], trio[2])):
                        group = set((i, j, k))
                        break
                if group:
                    break
            if group:
                break
        if not group:
            return
        extra = [t for n, t in enumerate(recent)
                 if n not in group
                 and all(related(t, recent[m]) for m in group)]
        points = ([recent[m] for m in sorted(group)] + extra)[:5]
        strengths = []
        for p in points:
            recency = math.exp(-(now - p["t"]) / CONSTELLATION_WINDOW_S)
            share = sum(1 for q in points if q is not p and related(p, q))
            strengths.append(round(clamp01(
                recency * (0.4 + 0.6 * share / max(1, len(points) - 1))), 3))
        self._constellation_t = now
        out.append(ev.CuriosityEvent(
            topic=ev.CONSTELLATION, t=now,
            detail={"points": [tuple(p["center"]) for p in points],
                    "strengths": strengths}))

    def _end_target(self, now: float, outcome: str, out: list):
        c = self.target
        if c is not None and self.investigate_started:
            out.append(ev.CuriosityEvent(
                topic=ev.INVESTIGATE_END, t=now, rect=tuple(c.rect),
                pos=c.center, category=c.category, cid=c.cid,
                salience=clamp01(c.score), confidence=c.confidence,
                detail={"outcome": outcome, "mode": self.mode,
                        "category": c.category, "score": round(c.score, 3),
                        "confidence": round(c.confidence, 3)}))
            self.last_targets.append({
                "cid": c.cid, "center": c.center, "t": now,
                "category": c.category, "mode": self.mode,
                "window": tuple(c.window) if c.window else None})
        elif c is not None and outcome == "vanished":
            out.append(ev.CuriosityEvent(
                topic=ev.INVESTIGATE_END, t=now, rect=tuple(c.rect),
                pos=c.center, category=c.category, cid=c.cid,
                detail={"outcome": "vanished", "mode": self.mode}))
        self.target = None
        self.investigate_started = False
        self.lingered = False

    def _begin(self, now: float, c, ctx, out: list):
        self.target = c
        self.selected_t = now
        self.investigate_started = False
        self.lingered = False
        self._done = None
        self.mode = self._mode(c, ctx)
        if self.mode in ("investigate", "study") and now < self.cooldown_until:
            self.mode = "glance"
        if self.mode == "glance" and now < self.glance_until:
            self.target = None
            return False
        self.glance_until = now + GLANCE_GAP_S
        q = self._selections.setdefault(c.cid, deque())
        q.append(now)
        self.state = ORIENT
        self.state_t = now
        self.orient_until = now + 0.5 + 0.4 * (1.0 - clamp01(c.score))
        out.append(ev.CuriosityEvent(
            topic=ev.SELECTED, t=now, pos=c.center, rect=tuple(c.rect),
            category=c.category, salience=clamp01(c.score),
            confidence=c.confidence, cid=c.cid,
            emotion=c.emotion or _CATEGORY_EMOTION.get(c.category, "")))
        out.append(ev.CuriosityEvent(
            topic=ev.IMPULSE, t=now, pos=c.center, category=c.category,
            salience=clamp01(c.score), confidence=c.confidence,
            cid=c.cid, detail={"mode": self.mode}))
        self._set_emotion(now, "investigation", out)
        return True

    def investigation_done(self, now: float, outcome: str = "arrived"):
        if self.state == INVESTIGATE and self.target is not None:
            self._done = str(outcome or "arrived")

    def _alive(self, c, ranked_ids) -> bool:
        return c is not None and c.eligible and c.cid in ranked_ids \
            and c.score > 0.05

    # ---- main step ----------------------------------------------------
    def step(self, now: float, ranked: list, ctx: dict) -> list:
        out = []
        s = ctx.get("settings") or {}
        freq = clamp01(s.get("frequency", 0.5))
        balance = clamp01(s.get("balance", 0.5))
        cooldown = float(s.get("cooldown_s", 10.0))
        select_min = self._select_min(freq)
        dt = 0.1 if self._last_step is None else min(1.0, max(0.0, now - self._last_step))
        self._last_step = now
        ranked = sorted((c for c in ranked if c.eligible),
                        key=lambda c: c.score, reverse=True)
        ranked_ids = {c.cid for c in ranked}
        best = ranked[0] if ranked else None

        # pending external completion (app reported PERFORM ended)
        if self._done is not None:
            outcome, self._done = self._done, None
            self._finish(now, outcome, ctx, out, cooldown)
            return out

        if self.state in (ORIENT, INVESTIGATE):
            c = self.target
            if not self._alive(c, ranked_ids):
                vanished_fast = now - self.selected_t < 1.0
                self._end_target(now, "vanished", out)
                if vanished_fast:
                    self._set_emotion(now, "confusion", out)
                self.state, self.state_t = RELEASE, now
                self.release_until = now + RELEASE_S
                return out
            # hysteresis: a much better or urgent candidate steals
            if best is not None and best.cid != c.cid:
                urgent = best.score >= URGENT_SCORE \
                    and best.category in URGENT_CATS
                steals = (now - self.selected_t >= HOLD_MIN_S
                          and best.score > c.score * HYSTERESIS[0]
                          + HYSTERESIS[1])
                if urgent or steals:
                    self._end_target(now, "superseded", out)
                    if not self._begin(now, best, ctx, out):
                        self.state, self.state_t = OBSERVE, now
                    return out
            if self.state == ORIENT and now >= self.orient_until:
                self.state = INVESTIGATE
                self.state_t = now
                self.investigate_started = True
                if self.mode == "study":
                    self.study_until = now + float(
                        self.rng.uniform(1.5, 3.0))
                elif self.mode == "glance":
                    self.study_until = now + 0.8
                else:
                    self.study_until = now + INVESTIGATE_MAX_S
                out.append(ev.CuriosityEvent(
                    topic=ev.INVESTIGATE_START, t=now, pos=c.center,
                    rect=tuple(c.rect), category=c.category, cid=c.cid,
                    salience=clamp01(c.score), confidence=c.confidence,
                    detail={"mode": self.mode, "category": c.category}))
            elif self.state == INVESTIGATE:
                limit = self.study_until
                if self.mode == "investigate" and not self.lingered \
                        and now >= limit and c.score >= 0.6 \
                        and now - c.seen < 0.5:
                    self.lingered = True
                    self.study_until = now + LINGER_EXTRA_S
                    limit = self.study_until
                if now >= limit:
                    self._finish(now, "done" if self.mode != "investigate"
                                 else "timeout", ctx, out, cooldown)
            return out

        if self.state == RELEASE:
            if now >= self.release_until:
                self.state, self.state_t = OBSERVE, now
            return out

        # OBSERVE / REST: pick a target
        if best is not None and best.score >= select_min:
            if self._begin(now, best, ctx, out):
                self._quiet_since = now
                return out
        # wander curiosity
        p = 0.04 * freq * (1.0 - balance) * dt
        if p > 0 and self.rng.random() < p:
            cursor = ctx.get("cursor") or (0.0, 0.0)
            modest = [c for c in ranked
                      if c.score >= WANDER_MIN_SCORE
                      and point_dist(c.center, cursor) > WANDER_MIN_CURSOR_PX]
            if modest and self._begin(now, modest[0], ctx, out):
                self._quiet_since = now
                return out
        # rest bookkeeping
        interesting = best is not None and best.score >= REST_FLOOR
        if interesting:
            self._quiet_since = now
        elif self._quiet_since == 0.0:
            self._quiet_since = now
        brain_rest = ctx.get("brain_state") == "rest" \
            and (best is None or best.score < 0.5)
        if self.state != REST and (now - self._quiet_since >= REST_AFTER_S
                                   or brain_rest):
            self.state, self.state_t = REST, now
            self._set_emotion(now, "rest", out)
        elif self.state == REST and interesting and best.score >= 0.5:
            self.state, self.state_t = OBSERVE, now
        return out

    def _finish(self, now: float, outcome: str, ctx: dict, out: list,
                cooldown: float):
        c = self.target
        self._end_target(now, outcome, out)
        if c is not None:
            self._emit_burst(now, c, out)
            if outcome in ("arrived", "done", "timeout"):
                self._constellation(now, out)
        if self.mode in ("investigate", "study"):
            self.cooldown_until = now + max(2.0, cooldown)
        self.state, self.state_t = RELEASE, now
        self.release_until = now + RELEASE_S
