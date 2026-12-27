"""den.json — the Den's world state, beside config.json.

Stores only what continuity needs: the meet completion latch, the
monitor-relative anchor, the size, and the toy. Positions are
den-relative or monitor-relative fractions — never desktop coordinates,
so the file carries nothing about the user's workspace layout beyond
which monitor the Den calls home.
"""

from __future__ import annotations

import math
import os
import re

from ..difference.store import _load, atomic_json
from ..migrations import load_migrated

SCHEMA = 3


def _migrate_1_to_2(data):
    """Schema 1 -> 2: the weather machine becomes an invention.

    Bit-for-bit continuity: position, rotation and identity survive;
    the all-shard composition with default parameters reproduces the
    exact legacy appearance; loose pieces are untouched. A den that
    never finished its toy changes nothing but the stamp."""
    out = dict(data)
    toy = dict(out.get("toy") or {})
    pieces = list(toy.get("pieces") or [])
    inventions = list(toy.get("inventions") or [])
    kept = []
    n = len(inventions) + 1
    for piece in pieces:
        if isinstance(piece, dict) and piece.get("kind") == "weather":
            while any(isinstance(i, dict) and
                      i.get("iid") == "inv_%d" % n for i in inventions):
                n += 1
            inventions.append({
                "iid": "inv_%d" % n,
                "blueprint": "weather_machine",
                "x": piece.get("x"), "y": piece.get("y"),
                "rot": piece.get("rot", 0.0),
                "materials": {"shard": 3},
                "motif": {"type": "arc", "key": None},
                # the legacy temper: defaults calibrated so the migrated
                # machine looks and answers exactly as it always did
                "params": {"warmth": 0.35, "pale": 0.4, "temper": 1.0},
                "created": {},
            })
            n += 1
        else:
            kept.append(piece)
    toy["pieces"] = kept
    toy["inventions"] = inventions
    out["toy"] = toy
    return out


def _migrate_2_to_3(data):
    """Schema 2 -> 3: the den becomes a place an apprentice can live.

    Purely additive by amendment 5: tools and outcrops enter the toy
    world as empty lists; no apprentice arrives retroactively — the
    record appears only when a little one actually does. Every piece,
    invention, keepsake and released-moment row carries forward
    untouched."""
    out = dict(data)
    toy = dict(out.get("toy") or {})
    toy.setdefault("tools", [])
    toy.setdefault("outcrops", [])
    out["toy"] = toy
    return out


MIGRATIONS = {1: _migrate_1_to_2, 2: _migrate_2_to_3}
DEFAULT_SIZE = (560, 420)

_DEFAULTS = {
    "schema": SCHEMA,
    "meet_done": False,
    "anchor": {"monitor": 0, "rx": 0.94, "ry": 0.92},   # bottom-right-ish
    "size": list(DEFAULT_SIZE),
    "toy": {"pieces": [], "next_group": 1},
}


def _clean_anchor(row):
    try:
        mon = int(row.get("monitor", 0))
        rx = float(row.get("rx", 0.94))
        ry = float(row.get("ry", 0.92))
    except (TypeError, ValueError, AttributeError):
        return dict(_DEFAULTS["anchor"])
    return {"monitor": max(0, min(mon, 15)),
            "rx": min(max(rx, 0.0), 1.0),
            "ry": min(max(ry, 0.0), 1.0)}


def normalize_world(data):
    """Defensive normalize of a loaded/hand-edited den.json payload."""
    md = (data or {}).get("meet_done", False)
    out = {"schema": SCHEMA,
           "meet_done": md if isinstance(md, bool) else False,
           "anchor": _clean_anchor((data or {}).get("anchor") or {}),
           "size": list(DEFAULT_SIZE),
           "toy": {"pieces": [], "next_group": 1}}
    size = (data or {}).get("size")
    if isinstance(size, (list, tuple)) and len(size) == 2:
        try:
            w, h = int(size[0]), int(size[1])
            if 320 <= w <= 1600 and 240 <= h <= 1200:
                out["size"] = [w, h]
        except (TypeError, ValueError):
            pass
    out["toy"]["inventions"] = []
    out["toy"]["keepsakes"] = []
    out["toy"]["tools"] = []
    out["toy"]["outcrops"] = []
    out["keepsake_released"] = []
    out["apprentice"] = None
    toy = (data or {}).get("toy")
    if isinstance(toy, dict):
        # Optional schema-3 fields. Older rooms have no pending greeting.
        try:
            last = float(toy.get("last_expedition", 0))
            if math.isfinite(last) and last > 0:
                out["toy"]["last_expedition"] = last
        except (ValueError, TypeError, OverflowError):
            pass
        pending = toy.get("unseen")
        if isinstance(pending, list):
            out["toy"]["unseen"] = list(dict.fromkeys(
                key for key in pending[:24] if isinstance(key, str)
                and re.fullmatch(r"(?:inv|keep)_[0-9]{1,12}", key)))
        pieces = toy.get("pieces")
        if isinstance(pieces, list):
            out["toy"]["pieces"] = [
                p for p in pieces[:12] if isinstance(p, dict)]
        try:
            out["toy"]["next_group"] = max(1, int(toy.get("next_group", 1)))
        except (TypeError, ValueError):
            pass
        from .craft import MAX_INVENTIONS
        invs = toy.get("inventions")
        if isinstance(invs, list):
            out["toy"]["inventions"] = [
                i for i in invs[:MAX_INVENTIONS] if isinstance(i, dict)]
        keeps = toy.get("keepsakes")
        if isinstance(keeps, list):
            out["toy"]["keepsakes"] = [
                k for k in keeps[:12] if isinstance(k, dict)]
        tls = toy.get("tools")
        if isinstance(tls, list):
            out["toy"]["tools"] = [
                t for t in tls[:4] if isinstance(t, dict)]
        ocs = toy.get("outcrops")
        if isinstance(ocs, list):
            out["toy"]["outcrops"] = [
                o for o in ocs[:3] if isinstance(o, dict)]
    rel = (data or {}).get("keepsake_released")
    if isinstance(rel, list):
        clean_rel = []
        for x in rel[:24]:
            try:
                clean_rel.append(int(x))
            except (TypeError, ValueError):
                continue
        out["keepsake_released"] = clean_rel
    ap = (data or {}).get("apprentice")
    if isinstance(ap, dict) and isinstance(ap.get("key"), str)             and len(ap["key"]) <= 24:
        try:
            ax = min(1.0, max(0.0, float(ap.get("x", 0.5))))
            ay = min(1.0, max(0.0, float(ap.get("y", 0.7))))
        except (TypeError, ValueError):
            ax, ay = 0.5, 0.7
        from .lessons import clean_development
        dev = clean_development(ap.get("development"))
        try:
            arrived = float(ap.get("arrived", 0.0))
            if not math.isfinite(arrived) or arrived < 0:
                arrived = 0.0
        except (TypeError, ValueError):
            arrived = 0.0
        out["apprentice"] = {"key": ap["key"][:24],
                             "x": round(ax, 4), "y": round(ay, 4),
                             "arrived": arrived,
                             "development": dev}
    if not out["apprentice"] and out["toy"]["inventions"]:
        delay = data.get("arrival_remaining")
        if type(delay) in (int, float) and 0 < delay <= 420:
            out["arrival_remaining"] = float(delay)
    return out


class DenStore:
    """Load/save/forget for den.json — atomic writes, quarantined
    corrupt loads, and total erasure in one call."""

    def __init__(self, path):
        self.path = path

    def load(self):
        if not self.path or not os.path.exists(self.path):
            return normalize_world(dict(_DEFAULTS))
        data, _info = load_migrated(self.path, SCHEMA, MIGRATIONS)
        if not isinstance(data, dict):
            return normalize_world(dict(_DEFAULTS))
        return normalize_world(data)

    def save(self, world: dict) -> bool:
        if not self.path:
            return False
        try:
            atomic_json(self.path, normalize_world(world))
            return True
        except Exception:
            return False       # a failed write must never hurt the creature

    def forget(self):
        if self.path:
            try:
                os.remove(self.path)
            except OSError:
                pass
