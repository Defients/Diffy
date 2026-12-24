"""Curiosity memory: habituation, affinities, impressions, journal gate.

Privacy contract: affinity keys are abstract features (categories, hue
bins, kinds) — never identifiers of content. Impressions carry scores,
kinds and ratios, never screen text or raw numbers. Persistence is a
single curiosity.json written atomically and only while `persist` is on.
"""

from __future__ import annotations

from collections import OrderedDict, deque
import json
import math
import os

from ..difference.store import atomic_json
from .model import clamp01

HAB_TAU = 90.0
HAB_MAX = 256
AFFINITY_MAX = 64
AFFINITY_HALF_LIFE_S = 3.0 * 86400.0
IMPRESSIONS_MAX = 40
JOURNAL_PER_CATEGORY_S = 180.0
JOURNAL_PER_DAY = 20


def _clamp(v, lo, hi):
    return min(hi, max(lo, v))


class Habituation:
    """Session-only exposure map. factor = 0.25 + 0.75*exp(-0.8*exposure);
    exposure decays with tau 90 s."""

    def __init__(self):
        self._map: OrderedDict[str, list] = OrderedDict()  # cid -> [exposure, t]

    def _entry(self, cid: str, now: float):
        e = self._map.get(cid)
        if e is None:
            e = [0.0, now]
            self._map[cid] = e
            self._map.move_to_end(cid)
            if len(self._map) > HAB_MAX:
                self._map.popitem(last=False)
        else:
            self._map.move_to_end(cid)
            e[0] *= math.exp(-(now - e[1]) / HAB_TAU)
            e[1] = now
        return e

    def factor(self, cid: str, now: float) -> float:
        e = self._entry(cid, now)
        return 0.25 + 0.75 * math.exp(-0.8 * e[0])

    def bump(self, cid: str, now: float, amount: float = 1.0):
        self._entry(cid, now)[0] += amount

    def recover(self, cid: str, now: float):
        """Signature meaningfully changed: halve exposure."""
        self._entry(cid, now)[0] *= 0.5

    def top(self, n: int = 8, now: float = 0.0) -> list:
        rows = []
        for cid, e in self._map.items():
            exposure = e[0] * math.exp(-max(0.0, now - e[1]) / HAB_TAU)
            rows.append({"cid": cid, "factor": round(
                0.25 + 0.75 * math.exp(-0.8 * exposure), 3)})
        rows.sort(key=lambda r: r["factor"])
        return rows[:n]


class AffinityBook:
    """Learned likes/dislikes keyed by abstract feature keys."""

    def __init__(self, path: str | None):
        self.path = path
        self.data = {"schema": 1, "keys": {}}
        self._decay_t = None
        if path:
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    loaded = json.load(handle)
                keys = loaded.get("keys") if isinstance(loaded, dict) else {}
                if isinstance(keys, dict):
                    self.data["keys"] = {
                        str(k)[:64]: {
                            "value": _clamp(float(v.get("value", 0.0)),
                                            -1.0, 1.0),
                            "evidence": max(0, int(v.get("evidence", 0))),
                            "updated": float(v.get("updated", 0.0)),
                        }
                        for k, v in keys.items() if isinstance(v, dict)}
            except (OSError, ValueError, TypeError):
                self.data = {"schema": 1, "keys": {}}
        self.dirty = False

    def _decay(self, now: float):
        # applied on load (per-row, from its own `updated` stamp) and
        # then at most hourly while the engine runs
        if self._decay_t is not None and now - self._decay_t < 3600.0:
            return
        self._decay_t = now
        for row in self.data["keys"].values():
            dt = max(0.0, now - row["updated"])
            if dt:
                row["value"] *= 0.5 ** (dt / AFFINITY_HALF_LIFE_S)
                row["updated"] = now
                self.dirty = True

    def multiplier(self, keys, now: float = 0.0) -> float:
        if not keys:
            return 1.0
        self._decay(now)
        vals = [self.data["keys"][k]["value"] for k in keys
                if k in self.data["keys"]]
        if not vals:
            return 1.0
        return _clamp(1.0 + 0.35 * (sum(vals) / len(vals)), 0.7, 1.35)

    def adjust(self, keys, delta: float, now: float):
        for k in (keys or ())[:8]:
            k = str(k)[:64]
            if not k:
                continue
            row = self.data["keys"].get(k)
            if row is None:
                if len(self.data["keys"]) >= AFFINITY_MAX:
                    oldest = min(self.data["keys"],
                                 key=lambda x: self.data["keys"][x]["updated"])
                    del self.data["keys"][oldest]
                row = {"value": 0.0, "evidence": 0, "updated": now}
                self.data["keys"][k] = row
            row["value"] = _clamp(row["value"] + delta, -1.0, 1.0)
            row["evidence"] += 1
            row["updated"] = now
            self.dirty = True

    def feedback(self, action: str, keys, now: float):
        if action == "more":
            self.adjust(keys, 0.25, now)
        elif action == "less":
            self.adjust(keys, -0.35, now)

    def forget(self, key: str) -> bool:
        if self.data["keys"].pop(key, None) is not None:
            self.dirty = True
            self.flush()
            return True
        return False

    def reset(self):
        self.data = {"schema": 1, "keys": {}}
        self.dirty = True
        if self.path:
            try:
                os.remove(self.path)
            except OSError:
                pass
            self.dirty = False

    def rows(self) -> list:
        return [{"key": k, "value": round(v["value"], 3),
                 "evidence": v["evidence"], "updated": v["updated"],
                 "label": k.replace(":", " ", 1)}
                for k, v in sorted(
                    self.data["keys"].items(),
                    key=lambda kv: -abs(kv[1]["value"]))]

    def flush(self):
        if self.path and self.dirty:
            atomic_json(self.path, self.data)
            self.dirty = False

    def __len__(self):
        return len(self.data["keys"])


class ImpressionLog:
    """Bounded session log of what was attended and how it went."""

    def __init__(self):
        self.entries = deque(maxlen=IMPRESSIONS_MAX)

    def add(self, *, t, category, kind="", emotion="", score=0.0,
            confidence=0.0, mode="", outcome="", prediction="",
            ratio=0.0, cid="", rect=None):
        self.entries.append({
            "t": round(t, 2), "category": str(category)[:24],
            "kind": str(kind)[:24], "emotion": str(emotion)[:24],
            "score": round(clamp01(score), 3),
            "confidence": round(clamp01(confidence), 3),
            "mode": str(mode)[:16], "outcome": str(outcome)[:24],
            "prediction": str(prediction)[:60],
            "ratio": round(float(ratio or 0.0), 1),
            "cid": str(cid)[:64],
            "rect": tuple(rect) if rect else None})

    def list(self, limit: int = 40) -> list:
        return list(self.entries)[-limit:]


_WHAT_CHANGED = {
    "jump": "jumped about {ratio}× its recent value",
    "record": "reached a new high",
    "progress": "moved toward completion",
    "complete": "progress finished",
    "countdown": "counted down",
    "novelty": "a new window appeared",
    "pattern": "a familiar pattern returned",
    "motion": "kept moving",
    "cursor": "followed fast movement",
    "prediction": "a next-glance guess played out",
}

_OBSERVATION = {
    "magnitude": "A number on screen changed sharply.",
    "novelty": "Something new appeared on the desktop.",
    "pattern": "A familiar pattern returned.",
    "motion": "Something kept moving on screen.",
    "progress": "A progress indicator advanced.",
    "prediction": "A next-glance guess was checked.",
    "cursor": "Quick cursor movement was noticed.",
    "self": "The creature noticed its own sparkle.",
}


class JournalGate:
    """Rate-limited formatter turning impressions into Journal.add
    payloads. Writes only for investigated, confident impressions."""

    def __init__(self, enabled_provider=lambda: False):
        self._enabled = enabled_provider
        self._per_category: dict[str, float] = {}
        self._day = ""
        self._day_count = 0

    def entry(self, imp: dict, now: float,
              wall_day: str = "") -> dict | None:
        if not self._enabled():
            return None
        if imp.get("mode") != "investigate":
            return None
        if imp.get("score", 0.0) < 0.7 or imp.get("confidence", 0.0) < 0.6:
            return None
        if imp.get("preview"):
            return None
        day = wall_day or str(int(now // 86400))
        if day != self._day:
            self._day, self._day_count = day, 0
        if self._day_count >= JOURNAL_PER_DAY:
            return None
        cat = str(imp.get("category") or "")
        if now - self._per_category.get(cat, -JOURNAL_PER_CATEGORY_S) \
                < JOURNAL_PER_CATEGORY_S:
            return None
        self._per_category[cat] = now
        self._day_count += 1
        conf = ("High" if imp["confidence"] >= 0.8 else
                "Medium" if imp["confidence"] >= 0.6 else "Low")
        what = _WHAT_CHANGED.get(imp.get("kind") or cat,
                                 "something changed")
        if "{ratio}" in what:
            ratio = imp.get("ratio") or 0.0
            what = what.format(ratio=f"{ratio:g}" if ratio else "?")
        return {
            "category": f"curiosity_{cat}",
            "kind": str(imp.get("kind") or "")[:24],
            "observation": _OBSERVATION.get(cat, "Something changed."),
            "what_changed": what,
            "confidence": conf,
            "action": str(imp.get("mode") or ""),
            "source": "curiosity",
            "evidence": {
                "score": imp.get("score", 0.0),
                "prediction": imp.get("prediction", ""),
                "outcome": imp.get("outcome", ""),
            },
        }
