"""Curiosity engine facade: observation -> interpretation -> decision ->
expression, orchestrated per 10 Hz app tick.

Pure with respect to Win32: frames and ocr_words arrive from the
platform layer; everything here is numpy + wall clock. `tick` drains a
bounded event queue; preview events are never produced here and would
never be learned, journaled, or attended. A failure in curiosity must
never take down the body — callers wrap ticks like `_tick_difference`.
"""

from __future__ import annotations

from collections import deque
import os
import time

from . import events as ev
from .attention import Director
from .memory import (AffinityBook, Habituation, ImpressionLog, JournalGate)
from .model import (Candidate, InterestMap, clamp01, effective_weights,
                    gate_candidate, point_dist, score, signal_kind)
from .numbers import NumberTracker, parse_numeric_tokens
from .perception import FrameAnalyzer, window_events
from .predict import NextGlancePredictor
from .settings import DEFAULT_CURIOSITY

_BLOCKED_STATES = ("paused", "hidden", "locked")
_CURSOR_PX = 40.0
_CURSOR_WINDOW_S = 0.5
_SENSITIVE_BLOCK_S = 120.0
_NUMBER_KIND_CATEGORY = {
    "jump": "magnitude", "record": "magnitude", "noisy": "magnitude",
    "new": "magnitude", "progress": "progress", "complete": "progress",
    "countdown": "progress",
}


class CuriosityEngine:
    def __init__(self, settings_provider, *, data_dir=None,
                 clock=time.perf_counter, seed=None):
        self.taste = {}
        self._provider = settings_provider
        self._clock = clock
        self.data_dir = data_dir
        self.journal_enabled = lambda: False   # app overrides (diffy.journal_enabled)
        self.queue = ev.EventQueue()
        self.map = InterestMap()
        self.analyzer = FrameAnalyzer()
        self.tracker = NumberTracker()
        self.predictor = NextGlancePredictor(0.5)
        self.director = Director(seed=seed)
        self.habituation = Habituation()
        self.impressions = ImpressionLog()
        self.journal = JournalGate(self._journal_on)
        self.journal_out = deque(maxlen=8)      # journal payloads for the app
        self._persist_on = False
        self.affinities = self._new_book(False)
        self._cursor_hist = deque(maxlen=8)
        self._prev_windows = []
        self._prev_focused = None
        self._meta = {}                        # cid -> {kind, ratio, prediction}
        self._ocr_interest = deque(maxlen=8)   # (t, priority, rect)
        self._sensitive_until = -1.0
        self._ignored = []                     # session "ignore region" rects
        self._ticks = 0
        self._ocr_observes = 0

    # ---- settings -----------------------------------------------------
    def _s(self) -> dict:
        try:
            s = self._provider() or {}
        except Exception:
            s = {}
        merged = dict(DEFAULT_CURIOSITY)
        merged.update({k: v for k, v in s.items() if k in merged})
        for k in ("weights", "sensitivity", "screen", "exclusions"):
            base = dict(DEFAULT_CURIOSITY[k])
            if isinstance(s.get(k), dict):
                base.update(s[k])
            merged[k] = base
        return merged

    def _journal_on(self) -> bool:
        try:
            return bool(self._s().get("journal")) and bool(
                self.journal_enabled())
        except Exception:
            return False

    def _new_book(self, persist: bool) -> AffinityBook:
        path = (os.path.join(self.data_dir, "curiosity.json")
                if persist and self.data_dir else None)
        return AffinityBook(path)

    # ---- candidates ---------------------------------------------------
    def _qrect(self, rect) -> str:
        return ",".join(str(int(v // 48)) for v in rect)

    def _post(self, ev_):
        self.queue.post(ev_)

    def _add(self, c: Candidate, meta=None):
        old = self.map.get(c.cid)
        self.map.upsert(c)
        if old is not None:
            self.habituation.bump(c.cid, c.seen, 0.1)
        if meta:
            if len(self._meta) > 128:
                for k in list(self._meta)[: len(self._meta) - 96]:
                    self._meta.pop(k, None)
            self._meta[c.cid] = meta

    def _window_candidates(self, now, windows, focused, monitors):
        obs = window_events(self._prev_windows, windows,
                            self._prev_focused, focused, monitors)
        new_rects = []
        for o in obs:
            rect = tuple(o["rect"])
            cid = f"{o['kind']}:{self._qrect(rect)}"
            c = Candidate(cid=cid, category=o["category"], rect=rect,
                          source=o["source"], t=now, seen=now, ttl=5.0,
                          novelty=o["novelty"], context=o["context"],
                          confidence=0.6,
                          affinity_keys=(f"cat:{o['category']}",
                                         f"kind:{o['kind']}"))
            self._add(c, {"kind": o["kind"],
                          "keys": list(c.affinity_keys)})
            self._post(ev.CuriosityEvent(
                topic=ev.CANDIDATE, t=now, rect=rect,
                category=o["category"], salience=o["novelty"],
                confidence=0.6, cid=cid, source=o["source"]))
            if o["category"] == "novelty":
                new_rects.append(rect)
        self._prev_windows = [tuple(w) for w in (windows or ())][-64:]
        self._prev_focused = tuple(focused) if focused is not None else None
        return new_rects

    @staticmethod
    def _window_of(rect, windows):
        cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
        best = None
        for w in windows or ():
            w = tuple(w)
            if w[0] <= cx <= w[2] and w[1] <= cy <= w[3]:
                if best is None or ((w[2] - w[0]) * (w[3] - w[1])
                                    < (best[2] - best[0])
                                    * (best[3] - best[1])):
                    best = w
        return best

    def _frame_candidates(self, now, frames, own_rects, excluded, sens,
                          windows=()):
        blobs = []
        for frame in list(frames or ())[-4:]:
            blobs.extend(self.analyzer.analyze(
                frame, own_rects=own_rects, excluded_rects=excluded,
                sens=sens))
        for b in blobs:
            cx, cy = (b.rect[0] + b.rect[2]) / 2, (b.rect[1] + b.rect[3]) / 2
            key = f"{int(cx // 96)},{int(cy // 96)}"
            cid = f"{b.category}:{key}"
            if b.kind == "novel" and self.map.get(cid) is not None:
                self.habituation.recover(cid, now)
            keys = (f"cat:{b.category}", f"hue:{b.hue}", f"kind:{b.kind}")
            c = Candidate(
                cid=cid, category=b.category, rect=tuple(b.rect),
                source="pixels", t=now, seen=now,
                ttl=2.0 if b.kind != "transition" else 3.0,
                novelty=b.novelty, context=b.prominence, confidence=0.6,
                affinity_keys=keys,
                window=self._window_of(b.rect, windows))
            self._add(c, {"kind": b.kind, "keys": list(keys)})
            self._post(ev.CuriosityEvent(
                topic=ev.CANDIDATE, t=now, rect=tuple(b.rect),
                category=b.category, salience=b.novelty, confidence=0.6,
                cid=cid, source="pixels"))
            if b.texty:
                self._ocr_interest.append((now, 1, tuple(b.rect)))
        return [tuple(b.rect) for b in blobs], \
            [tuple(b.rect) for b in blobs if b.kind != "motion"]

    def _number_candidates(self, now, ocr_words, focused, sens):
        tokens, sensitive = parse_numeric_tokens(ocr_words)
        if sensitive:
            self._sensitive_until = now + _SENSITIVE_BLOCK_S
            return []
        if now < self._sensitive_until:
            return []
        self._ocr_observes += 1
        events = self.tracker.observe(tokens, now, window=focused,
                                      sens=sens)
        for e in events:
            cat = _NUMBER_KIND_CATEGORY.get(e.kind, "magnitude")
            cid = f"{cat}:{e.slot}"
            keys = [f"cat:{cat}", f"kind:{e.kind}"]
            if e.kind == "record":
                keys.append("kind:record")
            if e.kind in ("progress", "countdown"):
                keys.append("kind:progress")
            c = Candidate(cid=cid, category=cat, rect=tuple(e.rect),
                          source="ocr", t=now, seen=now, ttl=6.0,
                          magnitude=e.magnitude,
                          context=max(0.35, e.prominence),
                          confidence=e.confidence,
                          affinity_keys=tuple(keys),
                          emotion=e.emotion,
                          window=tuple(focused) if focused else None)
            self._add(c, {"kind": e.kind, "ratio": e.ratio,
                          "keys": keys})
            self._post(ev.CuriosityEvent(
                topic=ev.NUMBER, t=now, rect=tuple(e.rect), category=cat,
                salience=e.magnitude, confidence=e.confidence, cid=cid,
                source="ocr", emotion=e.emotion,
                detail={"kind": e.kind, "ratio": e.ratio}))
        return events

    def _cursor_candidate(self, now, cursor):
        if cursor is None:
            return None
        self._cursor_hist.append((now, (float(cursor[0]),
                                        float(cursor[1]))))
        moved = 0.0
        for t, p in self._cursor_hist:
            if now - t <= _CURSOR_WINDOW_S:
                moved = max(moved, point_dist(p, self._cursor_hist[-1][1]))
        if moved <= _CURSOR_PX:
            return None
        x, y = self._cursor_hist[-1][1]
        c = Candidate(cid="cursor", category="cursor",
                      rect=(x - 30, y - 30, x + 30, y + 30),
                      source="cursor", t=now, seen=now, ttl=0.8,
                      cursor=1.0, confidence=0.5,
                      affinity_keys=("cat:cursor",))
        self._add(c)
        return c

    def _predict_candidates(self, now, preds):
        for p in preds:
            cx, cy = p.center
            cid = f"prediction:{p.kind}:{int(cx // 96)},{int(cy // 96)}"
            p.announced = True
            c = Candidate(cid=cid, category="prediction",
                          rect=tuple(p.rect), source="predict", t=now,
                          seen=now, ttl=p.ttl + 0.5, predicted=p.conf,
                          confidence=p.conf,
                          affinity_keys=("cat:prediction",))
            self._add(c, {"kind": p.kind, "keys": ["cat:prediction"],
                          "prediction": "a next-glance guess"})
            self._post(ev.CuriosityEvent(
                topic=ev.ANTICIPATE_START, t=now, pos=p.center,
                rect=tuple(p.rect), category="prediction",
                salience=p.conf, confidence=p.conf, cid=cid,
                source="predict", detail={"kind": p.kind}))

    # ---- main tick ----------------------------------------------------
    def tick(self, now, *, cursor, cursor_vel, creature_pos, windows,
             focused, own_rects, foreground_app, brain_state, brain_busy,
             energy, user_idle_s, focus_mode, game_live, covered,
             reduced_motion, frames=(), ocr_words=()) -> list:
        self._ticks += 1
        s = self._s()
        if not s["enabled"]:
            return []
        if s["persist"] != self._persist_on:
            self._persist_on = s["persist"]
            self.affinities = self._new_book(self._persist_on)
        blocked = bool(covered) or str(brain_state) in _BLOCKED_STATES
        watch = bool(s["screen"].get("watch"))
        excluded = [tuple(r) for r in s["exclusions"].get("regions") or ()]
        excluded += [tuple(r) for r in self._ignored]
        excluded_apps = s["exclusions"].get("apps") or ()
        own = [tuple(r) for r in (own_rects or ())]

        blob_rects, confirm_rects = [], []
        new_rects = self._window_candidates(now, windows, focused, ())
        if not blocked and watch:
            blob_rects, confirm_rects = self._frame_candidates(
                now, frames, own, excluded, s["sensitivity"]["novelty"],
                windows)
        if not blocked and watch and s["screen"].get("numbers"):
            self._number_candidates(now, ocr_words, focused,
                                    s["sensitivity"]["numbers"])
        for rect, _conf in self.tracker.progress_slots(now):
            self._ocr_interest.append((now, 2, rect))

        preds = self.predictor_update(now, cursor,
                                      cursor_vel or (0.0, 0.0), focused,
                                      new_rects)
        self._predict_candidates(now, preds)
        # A "hit" means something genuinely new arrived in the guessed
        # region — pure motion churn (loops, video) must not confirm a
        # prediction or the hits counter flatters the guesser.
        for pred, outcome in self.predictor.resolve(now, cursor,
                                                    confirm_rects):
            cid = f"prediction:{pred.kind}:" \
                f"{int(pred.center[0] // 96)},{int(pred.center[1] // 96)}"
            self._post(ev.CuriosityEvent(
                topic=ev.ANTICIPATE_END, t=now, pos=pred.center,
                category="prediction", confidence=pred.conf, cid=cid,
                source="predict",
                detail={"outcome": outcome, "kind": pred.kind}))
            if outcome == "confirmed" and s["learning"]:
                self.affinities.adjust(("cat:prediction",), 0.02, now)
        self._cursor_candidate(now, cursor)

        self.map.expire(now)
        for c in self.map.candidates.values():
            c.eligible, c.reason = True, ""
            gate_candidate(c, own_rects=own, excluded_rects=excluded,
                           foreground_app=str(foreground_app or ""),
                           excluded_apps=excluded_apps,
                           watch=watch, session_blocked=blocked)
            if c.source == "ocr" and c.eligible and not s["screen"].get("numbers"):
                c.eligible, c.reason = False, "numbers off"
        w_eff = effective_weights(s["weights"], s["balance"])
        for c in self.map.candidates.values():
            c.score = score(
                c, w_eff,
                affinity_mult=self.affinities.multiplier(
                    c.affinity_keys, now) if s["learning"] else 1.0,
                habituation=self.habituation.factor(c.cid, now),
                repetition=self.director.repetition(c.cid, now),
                intensity=s["intensity"], taste=self.taste)
        ranked = sorted(self.map.candidates.values(),
                        key=lambda c: c.score, reverse=True)
        ctx = {"brain_state": brain_state, "brain_busy": brain_busy,
               "energy": energy, "user_idle_s": user_idle_s,
               "focus_mode": focus_mode, "game_live": game_live,
               "covered": covered, "reduced_motion": reduced_motion,
               "investigate_allowed": bool(s["investigate"]),
               "creature_pos": creature_pos, "cursor": cursor,
               "focused_rect": focused, "settings": s}
        for e in self.director.step(now, ranked, ctx):
            self._post(e)
            if e.topic == ev.SELECTED and not e.preview:
                self.habituation.bump(e.cid, now, 1.0)
            elif e.topic == ev.INVESTIGATE_END and not e.preview:
                self._impression(e)
        # attention sustains its target: an attended candidate is kept
        # from expiring while the director holds it
        target = self.director.target
        if target is not None:
            held = self.map.get(target.cid)
            if held is not None:
                held.seen = now
        return self.queue.drain()

    def predictor_update(self, now, cursor, cursor_vel, focused,
                         new_rects):
        self.predictor.sens = clamp01(
            self._s()["sensitivity"].get("prediction", 0.5))
        return self.predictor.update(
            now, cursor, cursor_vel, focused, new_rects,
            self.tracker.progress_slots(now))

    def _impression(self, e):
        meta = self._meta.get(e.cid) or {}
        imp = {
            "t": e.t, "category": e.category,
            "kind": meta.get("kind") or e.detail.get("category", ""),
            "emotion": e.emotion or "",
            "score": e.detail.get("score", e.salience),
            "confidence": e.detail.get("confidence", e.confidence),
            "mode": e.detail.get("mode", ""),
            "outcome": e.detail.get("outcome", ""),
            "prediction": meta.get("prediction", ""),
            "ratio": meta.get("ratio", 0.0),
            "cid": e.cid, "rect": e.rect,
        }
        self.impressions.add(**imp)
        # a meaningful investigated event with a confirmed outcome is
        # evidence the target was worth attention (+0.03)
        if imp["mode"] == "investigate" and imp["outcome"] in (
                "arrived", "done") and self._s().get("learning"):
            self.affinities.adjust(meta.get("keys") or
                                   (f"cat:{e.category}",), 0.03, e.t)
        entry = self.journal.entry(imp, e.t)
        if entry:
            self.journal_out.append(entry)

    # ---- app API ------------------------------------------------------
    def ocr_requests(self) -> list:
        """Rects worth OCR: tracked number slots, then texty blobs.
        At most 2, highest priority first."""
        now = self._clock()
        fresh = [(p, r) for t, p, r in self._ocr_interest
                 if now - t <= 2.0]
        fresh.sort(key=lambda x: -x[0])
        out = []
        for _, r in fresh:
            if r not in out:
                out.append(r)
            if len(out) >= 2:
                break
        return out

    def investigation_done(self, now, outcome="arrived"):
        self.director.investigation_done(now, outcome)

    def feedback(self, action, cid=None):
        now = self._clock()
        s = self._s()
        if action in ("more", "less"):
            keys = ()
            c = self.map.get(cid) if cid else None
            if c is not None:
                keys = c.affinity_keys
            elif cid:
                # candidate expired (e.g. an inspector row for an old
                # impression): still honest feedback — its category key
                cat = str(cid).split(":", 1)[0]
                if cat:
                    keys = (f"cat:{cat}",)
            elif self.director.target is not None:
                keys = self.director.target.affinity_keys
            if keys and s["learning"]:
                self.affinities.feedback(action, keys, now)
                self.affinities.flush()
        elif action == "ignore_region":
            c = self.map.get(cid) if cid else self.director.target
            rect = tuple(c.rect) if c is not None else None
            if rect is None and cid:
                for imp in reversed(self.impressions.entries):
                    if imp.get("cid") == cid and imp.get("rect"):
                        rect = tuple(imp["rect"])
                        break
            if rect is not None and len(self._ignored) < 24:
                self._ignored.append(rect)
        elif action == "forget":
            self.affinities.forget(str(cid or ""))
        elif action == "reset":
            self.affinities.reset()
            self.habituation = Habituation()
            self.impressions = ImpressionLog()
        self._post(ev.CuriosityEvent(topic=ev.PREFERENCE, t=now,
                                     cid=str(cid or ""),
                                     detail={"action": str(action)}))

    def inspector(self) -> dict:
        s = self._s()
        d = self.director
        target = None
        if d.target is not None:
            c = d.target
            target = {
                "cid": c.cid, "category": c.category,
                "score": round(c.score, 3),
                "signal": signal_kind(c),
                "preference": self.taste.get(signal_kind(c), 1.0) if c.eligible else 1.0,
                "confidence": round(c.confidence, 3),
                "components": {k: round(getattr(c, k), 3)
                               for k in ("novelty", "magnitude",
                                         "context", "predicted", "cursor")},
                "weights": {k: round(v, 3) for k, v in
                            effective_weights(s["weights"],
                                              s["balance"]).items()},
                "eligible": c.eligible, "reason": c.reason,
            }
        return {
            "enabled": bool(s["enabled"]),
            "state": d.state, "mode": d.mode,
            "emotion": d.emotion,
            "now": self._clock(),
            "target": target,
            "gates": {"watch": bool(s["screen"].get("watch")),
                      "excluded_regions":
                          len(s["exclusions"].get("regions") or ())
                          + len(self._ignored),
                      "excluded_apps":
                          len(s["exclusions"].get("apps") or ())},
            "impressions": self.impressions.list(12),
            "affinities": self.affinities.rows(),
            "habituated": self.habituation.top(8, self._clock()),
            "predictor": {"hits": self.predictor.hits,
                          "misses": self.predictor.misses},
            "perception": {
                "watch": bool(s["screen"].get("watch")),
                "cells": self.analyzer.stats()["cells"],
                "frames": self.analyzer.stats()["frames"],
                "ocr_observes": self._ocr_observes,
                "status": self.status(),
            },
            "number_slots": len(self.tracker),
            "candidates": len(self.map),
            "status": self.status(),
        }

    @property
    def emotion(self) -> str:
        """The director's current debounced emotion ("" when none)."""
        return self.director.emotion

    @property
    def last_ignored(self):
        """Most recent session ignore-region rect, or None."""
        return tuple(self._ignored[-1]) if self._ignored else None

    def status(self) -> str:
        s = self._s()
        if not s["enabled"]:
            return "Curiosity is off."
        if self.director.state == "rest":
            return "Curiosity is resting."
        if self.director.target is not None:
            return (f"Curious about {self.director.target.category} "
                    f"({self.director.state}).")
        if s["screen"].get("watch"):
            return "Watching the screen for novelty (low-res, in memory)."
        return "Curious about window changes."

    def shutdown(self):
        if self._persist_on:
            try:
                self.affinities.flush()
            except Exception:
                pass
