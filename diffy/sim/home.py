"""The Home map — the creature's own memory of familiar places.

Session haunts (`Regard.haunts`) are the working set: a bounded,
fast-decaying grid that dies with the process. HomeMap is the long
memory behind them — where the creature has been tucked, where it
keeps coming back to rest, which windows it keeps seeing. Everything
stored is abstract: monitor-relative ~96 px cells, kind tags, visit
counts, and coarse per-day totals. Never a window rect, a title, an
app name, a cursor trail, or a user value.

Privacy contract (the load-bearing walls):
  * anchor keys are kind-prefixed quantized cells ("p:m0:12:7"),
    computed from monitor-relative cell indices — no raw coordinates
    ever persist
  * window familiarity is opt-in only — the app calls `note_window`
    only while `home.windows_opt_in` is on
  * `forget()` erases live anchors, the day log, the bond, AND the
    persisted file in one call
  * the file lives beside config.json and never leaves the machine

Determinism: no randomness anywhere — tests can attach a map without
consuming simulation rng. All wall-time goes through `self.clock`
(injectable) so decay and episode gaps are testable headless.

Fondness model: `fond` is stored "as of `last`" — effective fondness
at any moment is `fond * 0.5**(age / FOND_HALF_LIFE)`, a pure read.
Decay therefore never compounds across sweeps or restarts, and a
favorite ledge visited daily stays warm while a two-week-absent
spot quietly fades below FLOOR and is evicted.
"""

from __future__ import annotations

import math
import os
import time

from ..difference.store import _load, atomic_json

# Config section — lives here beside the map it tunes, matching the
# other subsystems' `settings.py` convention (config.py imports and
# deep-merges it into DEFAULTS).
DEFAULT_HOME = {
    "enabled": True,         # own-body place memory (perch/haunt notes)
    "persist": True,         # home.json writes; off = session-only
    "windows_opt_in": False, # window-cell familiarity — asks first
    "fondness": True,        # bond accumulation (fed in later phases)
}


def normalize_home(data):
    """Coerce a loaded/hand-edited `home` section into safe bools."""
    out = dict(DEFAULT_HOME)
    if isinstance(data, dict):
        for key in out:
            if isinstance(data.get(key), bool):
                out[key] = data[key]
    return out


def _day_row():
    return {"active_s": 0.0, "rests": 0, "duets": 0, "pets": 0}


def _clean_day(row):
    out = _day_row()
    try:
        out["active_s"] = min(86400.0,
                              max(0.0, float(row.get("active_s", 0.0))))
    except (TypeError, ValueError):
        pass
    for k in ("rests", "duets", "pets"):
        try:
            out[k] = max(0, min(9999, int(row.get(k, 0))))
        except (TypeError, ValueError):
            pass
    return out


class HomeMap:
    """Bounded, inspectable, deterministic place memory."""

    CELL_PX = 96.0                    # quantization granularity
    MAX_ANCHORS = 64                  # hard cap — weakest fond evicted
    FOND_HALF_LIFE = 4.0 * 86400.0    # s — a place fades over ~2-3 weeks
    FLOOR = 0.02                      # below this a cell is forgotten
    MAX_DAYS = 45                     # day-log retention
    SWEEP_EVERY = 3600.0              # s between decay sweeps
    BOND_HALF_LIFE = 14.0 * 86400.0   # s — attachment fades slowly

    # Episode gaps: a note after this much quiet counts as a return
    # visit (and re-earns the visit bump). Windows re-observe faster —
    # the feed is one observation per poll while the opt-in is on.
    RETURN_GAP = {"perch": 3600.0, "haunt": 3600.0, "window": 300.0}
    VISIT_FOND = 0.08                 # a return remembered
    GAIN = {"perch": 0.004, "haunt": 0.0025, "window": 0.06}
    KINDS = ("perch", "haunt", "window")
    _PREFIX = {"perch": "p", "haunt": "h", "window": "w"}
    # Familiar-window greeting — an appeared window whose cell is known
    # earns one gentle glance, then a cooldown so a flickering window
    # can't spam the eyes.
    FAMILIAR_WINDOW_MIN = 0.10
    GREET_CD = 90.0
    # Attachment accrual (Phase 4) — small, deterministic feeds at the
    # creature's own shared-moment seams. Weeks of ordinary days to a
    # full bond; a 14-day half-life means absence quietly fades it.
    BOND = {"return": 0.03, "pet": 0.015, "duet": 0.02}

    def __init__(self, path=None, *, clock=None, enabled=True):
        self.path = path
        self.clock = clock or time.time
        self.enabled = bool(enabled)    # cfg home.enabled AND diffy.home
        self.paused = False             # runtime hold — never persisted
        self.persist = True             # file writes; False = session-only
        self.fondness = True            # bond channel gate
        self.anchors = {}               # key -> {k, fond, visits, last, born}
        self.days = {}                  # "YYYY-MM-DD" -> counters
        self.bond = 0.0
        self._bond_last = 0.0
        self._monitors = ()             # ((l, t, r, b), ...)
        self._greeted = {}              # window cell -> last greet t (session)
        self._decay_t = 0.0
        self.dirty = False
        if path:
            self._load()

    # -------------------------------------------------------- writes
    def set_monitors(self, rects):
        """Monitor rects for monitor-relative cells — rect-likes
        (left/top/right/bottom) or 4-sequences; bad entries skipped.
        Called at startup and on display-layout changes."""
        out = []
        for r in rects or ():
            try:
                l, t = float(r.left), float(r.top)
                rr, b = float(r.right), float(r.bottom)
            except (AttributeError, TypeError, ValueError):
                try:
                    l, t, rr, b = (float(v) for v in r)
                except (TypeError, ValueError, IndexError):
                    continue
            if math.isfinite(l) and math.isfinite(t) and \
                    math.isfinite(rr) and math.isfinite(b) and \
                    rr > l and b > t:
                out.append((l, t, rr, b))
        self._monitors = tuple(out[:8])

    def note(self, kind, x, y, weight=0.0):
        """One place observation. Never raises — callers sit inside
        the sim step, so every input is sanitized at this boundary."""
        if not self.enabled or self.paused or kind not in self.GAIN:
            return
        cell = self._cell(x, y)
        if cell is None:
            return
        try:
            w = float(weight)
        except (TypeError, ValueError):
            w = 0.0
        if not math.isfinite(w) or w < 0.0:
            w = 0.0
        try:
            now = float(self.clock())
        except (TypeError, ValueError):
            return
        if not math.isfinite(now):
            return
        akey = self._PREFIX[kind] + ":" + cell
        row = self.anchors.get(akey)
        if row is None:
            if len(self.anchors) >= self.MAX_ANCHORS:
                self._evict(now)
            row = {"k": kind, "fond": 0.0, "visits": 0,
                   "last": now, "born": now}
            self.anchors[akey] = row
        fond = self._fond(row, now)
        if now - row["last"] > self.RETURN_GAP[kind] or fond < 0.05:
            # a fresh spot, or a return after the episode gap (or after
            # the cell faded enough to count as re-discovered)
            row["visits"] = min(9999, row["visits"] + 1)
            fond += self.VISIT_FOND
        row["fond"] = min(1.0, fond + w * self.GAIN[kind])
        row["last"] = now
        self.dirty = True

    def note_window(self, rect):
        """One observed window — the center cell only, kind "window".

        The app calls this per spatial poll ONLY while
        `home.windows_opt_in` is on; the rect itself is never kept,
        so the map knows "a window is often here", never which one.
        """
        try:
            x = (float(rect.left) + float(rect.right)) * 0.5
            y = (float(rect.top) + float(rect.bottom)) * 0.5
        except (AttributeError, TypeError, ValueError):
            return
        self.note("window", x, y, 1.0)

    def note_rest(self):
        """One REST entry — callers detect the transition and bump
        today's counter once per episode."""
        if not self.enabled or self.paused:
            return
        row = self.days.setdefault(self._today(), _day_row())
        row["rests"] = min(9999, row["rests"] + 1)
        self._trim_days()
        self.dirty = True

    def note_pet(self):
        """A felt pet — today's counter plus a small bond. The counter
        is plain history (always kept); the bond stays fondness-gated."""
        if not self.enabled or self.paused:
            return
        row = self.days.setdefault(self._today(), _day_row())
        row["pets"] = min(9999, row["pets"] + 1)
        self._trim_days()
        self.dirty = True
        self.note_bond(self.BOND["pet"])

    def note_duet(self):
        """A traded line completed — counter plus bond, either
        direction (creature answered, or the hand echoed the offer)."""
        if not self.enabled or self.paused:
            return
        row = self.days.setdefault(self._today(), _day_row())
        row["duets"] = min(9999, row["duets"] + 1)
        self._trim_days()
        self.dirty = True
        self.note_bond(self.BOND["duet"])

    def note_return(self):
        """A homecoming noticed — bond only; the welcome is an
        episode, not an accumulation."""
        self.note_bond(self.BOND["return"])

    def note_bond(self, amount):
        """Attachment accrual — the Phase 4 feed. Gated by both the
        map's enable and the `home.fondness` knob."""
        if not self.enabled or self.paused or not self.fondness:
            return
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return
        if not math.isfinite(amount) or amount <= 0.0:
            return
        self.bond = min(1.0, self.bond_score() + amount)
        self._bond_last = self.clock()
        self.dirty = True

    # --------------------------------------------------------- reads
    def familiarity(self, x, y, kinds=KINDS):
        """Strongest effective fond at this point's cell across the
        given kinds — 0..1. Phase 3's read seam for rest picks."""
        hit = self.familiar_anchor(x, y, kinds)
        return 0.0 if hit is None else hit[2]

    def familiar_anchor(self, x, y, kinds=KINDS):
        """(key, row-copy, effective fond) for the strongest anchor in
        the point's cell, or None. Rows are copies — the map owns the
        live ones."""
        if not self.enabled or self.paused:
            return None
        cell = self._cell(x, y)
        if cell is None:
            return None
        now = self.clock()
        best = None
        for kind in kinds:
            akey = self._PREFIX[kind] + ":" + cell
            row = self.anchors.get(akey)
            if row is None:
                continue
            f = self._fond(row, now)
            if best is None or f > best[2]:
                best = (akey, dict(row), f)
        return best

    def anchor_point(self, key):
        """Absolute center-px of an anchor key under the CURRENT
        monitor layout, or None — an anchor whose monitor went away is
        simply unreachable until it returns (spatial-semantic memory,
        not pixel memory)."""
        parts = str(key).split(":")
        if len(parts) == 4:
            parts = parts[1:]            # strip the kind prefix
        if len(parts) != 3:
            return None
        try:
            head, i, j = parts[0], int(parts[1]), int(parts[2])
        except (TypeError, ValueError):
            return None
        half = self.CELL_PX * 0.5
        if head == "g":
            return (i * self.CELL_PX + half, j * self.CELL_PX + half)
        try:
            l, t, _r, _b = self._monitors[int(head[1:])]
        except (ValueError, IndexError):
            return None
        return (l + i * self.CELL_PX + half, t + j * self.CELL_PX + half)

    def best_anchor(self, x, y, max_dist, kinds=KINDS):
        """The strongest-fond anchor of `kinds` within `max_dist` px —
        (key, (ax, ay), effective fond) or None. Mirrors
        `Regard._best_haunt`: strongest affinity in range wins; the
        caller competes it by distance against perches and session
        haunts."""
        if not self.enabled or self.paused:
            return None
        try:
            x, y = float(x), float(y)
            r2 = float(max_dist) ** 2
        except (TypeError, ValueError):
            return None
        now = self.clock()
        best = None
        for key, row in self.anchors.items():
            if row["k"] not in kinds:
                continue
            pt = self.anchor_point(key)
            if pt is None:
                continue
            dx, dy = pt[0] - x, pt[1] - y
            if dx * dx + dy * dy > r2:
                continue
            f = self._fond(row, now)
            if best is None or f > best[2]:
                best = (key, pt, f)
        return best

    def familiar_window(self, rect):
        """An appeared window worth a glance — (cx, cy, fond) when its
        center cell holds a window anchor at/above FAMILIAR_WINDOW_MIN
        and the cell wasn't greeted within GREET_CD. Marks the greet."""
        if not self.enabled or self.paused:
            return None
        try:
            cx = (float(rect.left) + float(rect.right)) * 0.5
            cy = (float(rect.top) + float(rect.bottom)) * 0.5
        except (AttributeError, TypeError, ValueError):
            return None
        cell = self._cell(cx, cy)
        if cell is None:
            return None
        row = self.anchors.get("w:" + cell)
        if row is None:
            return None
        now = self.clock()
        f = self._fond(row, now)
        if f < self.FAMILIAR_WINDOW_MIN:
            return None
        if now - self._greeted.get(cell, -1.0e18) < self.GREET_CD:
            return None
        self._greeted[cell] = now
        if len(self._greeted) > self.MAX_ANCHORS:
            oldest = min(self._greeted, key=self._greeted.get)
            del self._greeted[oldest]
        return (cx, cy, f)

    def bond_score(self):
        """Effective bond — stored value decayed to now."""
        if self._bond_last <= 0 or self.bond <= 0.0:
            return 0.0 if self.bond <= 0.0 else self.bond
        return self.bond * 0.5 ** (
            max(0.0, self.clock() - self._bond_last) / self.BOND_HALF_LIFE)

    def stats(self):
        """Small inspectable summary — for tests now, Studio later."""
        return {
            "enabled": self.enabled,
            "paused": self.paused,
            "persist": self.persist,
            "anchors": len(self.anchors),
            "days": len(self.days),
            "bond": round(self.bond_score(), 4),
            "dirty": self.dirty,
        }

    def describe(self):
        """Inspectable rows for the Nest home page — the same
        privacy boundary as the file: kind names, monitor index,
        cell numbers, fond, visits, ages. Never a coordinate."""
        now = self.clock()
        places = []
        for key, row in self.anchors.items():
            try:
                k, mon, i, j = key.split(":")
                places.append({
                    "key": key, "kind": row["k"], "monitor": mon,
                    "cell": (int(i), int(j)),
                    "fond": round(self._fond(row, now), 4),
                    "visits": int(row["visits"]),
                    "last_age": max(0.0, now - float(row["last"])),
                    "born_age": max(0.0, now - float(row["born"])),
                    "live": self.anchor_point(key) is not None,
                })
            except Exception:
                continue
        places.sort(key=lambda p: -p["fond"])
        days = [{"day": d,
                 "active_s": round(float(r.get("active_s", 0.0)), 1),
                 "rests": int(r.get("rests", 0)),
                 "pets": int(r.get("pets", 0)),
                 "duets": int(r.get("duets", 0))}
                for d, r in
                sorted(self.days.items(), reverse=True)][:14]
        return {
            "enabled": self.enabled, "paused": self.paused,
            "persist": self.persist, "fondness": self.fondness,
            "bond": round(self.bond_score(), 4),
            "places": places, "days": days, "now": now,
        }

    # ------------------------------------------------------- cadence
    def tick(self, dt):
        """Per-frame call while the creature is awake — accrues today's
        active seconds and drives the hourly decay sweep."""
        if not self.enabled or self.paused:
            return
        try:
            dt = float(dt)
        except (TypeError, ValueError):
            return
        if not math.isfinite(dt) or dt <= 0.0:
            return
        row = self.days.setdefault(self._today(), _day_row())
        row["active_s"] = min(86400.0, row["active_s"] + dt)
        self._trim_days()
        self.dirty = True
        self.sweep()

    def sweep(self):
        """Evict anchors faded below FLOOR — at most hourly.

        Idempotent by construction: `fond` is always stored at `last`,
        so the decay factor derives from observation age and never
        compounds across sweeps or restarts."""
        now = self.clock()
        if now - self._decay_t < self.SWEEP_EVERY:
            return
        self._decay_t = now
        for key, row in list(self.anchors.items()):
            if self._fond(row, now) < self.FLOOR:
                del self.anchors[key]
                self.dirty = True

    # -------------------------------------------------- persistence
    def to_dict(self):
        """Serializable, sanitized-by-construction state."""
        bond_last = self._bond_last if self._bond_last > 0 else self.clock()
        return {
            "schema": 1,
            "anchors": {
                k: {"k": r["k"],
                    "fond": round(float(r["fond"]), 4),
                    "visits": int(r["visits"]),
                    "last": float(r["last"]),
                    "born": float(r["born"])}
                for k, r in self.anchors.items()},
            "days": {d: dict(row) for d, row in self.days.items()},
            "bond": round(self.bond_score(), 4),
            "bond_last": bond_last,
        }

    def flush(self):
        """Write only when dirty — and only when persistence is on."""
        if not self.path or not self.persist or not self.dirty:
            return
        try:
            atomic_json(self.path, self.to_dict())
            self.dirty = False
        except Exception:
            # a failed write must never hurt the creature
            pass

    def forget(self):
        """Total erasure in one call — live anchors, the day log, the
        bond, and the persisted file. Session haunts are the caller's
        to clear (`DiffyApp.forget_home` does both)."""
        self.anchors.clear()
        self.days.clear()
        self.bond = 0.0
        self._bond_last = 0.0
        self.dirty = False
        if self.path:
            try:
                os.remove(self.path)
            except OSError:
                pass

    # -------------------------------------------------------- internals
    def _load(self):
        """Defensive load — every field re-validated; malformed rows
        are dropped, never trusted. `_load` quarantines corrupt JSON."""
        data = _load(self.path)
        if not isinstance(data, dict):
            return
        anchors = data.get("anchors")
        if isinstance(anchors, dict):
            for key, row in anchors.items():
                if len(self.anchors) >= self.MAX_ANCHORS:
                    break
                if not isinstance(key, str) or not 0 < len(key) <= 64:
                    continue
                if not isinstance(row, dict) or row.get("k") not in self.GAIN:
                    continue
                try:
                    self.anchors[key] = {
                        "k": row["k"],
                        "fond": min(1.0, max(0.0,
                                             float(row.get("fond", 0.0)))),
                        "visits": max(0, min(9999,
                                             int(row.get("visits", 0)))),
                        "last": float(row.get("last", 0.0)),
                        "born": float(row.get("born", 0.0)),
                    }
                except (TypeError, ValueError):
                    continue
        days = data.get("days")
        if isinstance(days, dict):
            for d in sorted(days)[-self.MAX_DAYS:]:
                row = days.get(d)
                if isinstance(d, str) and len(d) <= 16 and \
                        isinstance(row, dict):
                    self.days[d] = _clean_day(row)
        try:
            self.bond = min(1.0, max(0.0, float(data.get("bond", 0.0))))
            self._bond_last = max(0.0, float(data.get("bond_last", 0.0)))
        except (TypeError, ValueError):
            self.bond, self._bond_last = 0.0, 0.0
        self.dirty = False

    def _cell(self, x, y):
        """Monitor-relative cell key — 'm0:12:7' — or the global
        'g:i:j' fallback when no monitors are registered (headless).
        None when the point isn't quantizable."""
        try:
            x, y = float(x), float(y)
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        if not self._monitors:
            return "g:%d:%d" % (int(x // self.CELL_PX),
                                int(y // self.CELL_PX))
        mi, md = -1, None
        for i, (l, t, r, b) in enumerate(self._monitors):
            if l <= x < r and t <= y < b:
                mi = i
                break
            d = max(l - x, 0.0, x - r) ** 2 + \
                max(t - y, 0.0, y - b) ** 2
            if md is None or d < md:
                mi, md = i, d
        l, t, r, b = self._monitors[mi]
        return "m%d:%d:%d" % (mi, int((x - l) // self.CELL_PX),
                              int((y - t) // self.CELL_PX))

    def _fond(self, row, now):
        """Effective fondness — stored fond decayed by observation age."""
        age = max(0.0, now - row["last"])
        return row["fond"] * 0.5 ** (age / self.FOND_HALF_LIFE)

    def _evict(self, now):
        """Drop the faintest anchor until under the cap — ties break
        toward the older-born (it had the longest chance to grow)."""
        while len(self.anchors) >= self.MAX_ANCHORS:
            victim = min(self.anchors,
                         key=lambda k: (self._fond(self.anchors[k], now),
                                        self.anchors[k]["born"]))
            del self.anchors[victim]

    def _today(self):
        return time.strftime("%Y-%m-%d", time.localtime(self.clock()))

    def _trim_days(self):
        if len(self.days) <= self.MAX_DAYS:
            return
        for d in sorted(self.days)[:len(self.days) - self.MAX_DAYS]:
            del self.days[d]
