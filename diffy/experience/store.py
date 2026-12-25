"""The ExperienceBook — bounded, inspectable, deterministic.

Same disciplines as HomeMap: no randomness anywhere, injectable clock,
atomic dirty-gated writes, defensive load with quarantine, one-call
total erasure. Unlike HomeMap the memory is two-tiered: episodes are
transient detail with a 90-day retention, milestones are enduring
autobiographical history — firsts, creations, transformations — that
time alone never erases (VITATRIX amendment 1). Even the milestone
safety-valve eviction (256 deep, years of life) takes the least
significant first, and never a first-of-its-kind while any lesser
milestone remains.

`counts` — the total number of times each kind has EVER happened — is
kept independently of the entries themselves, so episode eviction can
never erase how much of a life has been lived.
"""

from __future__ import annotations

import math
import os
import time

from ..difference.store import _load, atomic_json
from ..migrations import load_migrated
from .model import (EPISODE_CAP, EPISODE_MAX_AGE, MILESTONE_CAP,
                    MAX_MOTIFS, clean_motif, clean_refs, kind_spec,
                    motif_key, drift_multipliers, drift_evidence)

SCHEMA = 2


def _migrate_1_to_2(data):
    """Schema 1 -> 2: the drift baseline arrives. Nothing needed to be
    fabricated — a missing baseline simply means no reset has ever
    happened, which is already the truth of every schema-1 file."""
    out = dict(data)
    out["baseline"] = {}
    return out


MIGRATIONS = {1: _migrate_1_to_2}


class ExperienceBook:
    def __init__(self, path=None, *, clock=None, enabled=True):
        self.path = path
        self.clock = clock or time.time
        self.enabled = bool(enabled)
        self.persist = True
        self.entries = []          # list of row dicts, oldest first
        self.counts = {}           # kind -> total ever recorded
        self.baseline = {}         # drift zero-point snapshot (schema 2)
        self.motifs = {}           # key -> {"t", "pts", "uses"}
        self.permissions = {}      # dotted key -> bool (backstop gate)
        self._next_id = 1
        self.dirty = False
        if path:
            self._load()

    # -------------------------------------------------------- gating
    def set_permissions(self, perms):
        """Snapshot of the dotted config keys kinds declare. Missing
        keys read as False — a kind inherits permission only when its
        whole chain is explicitly on."""
        self.permissions = dict(perms) if isinstance(perms, dict) else {}

    def _permitted(self, kind):
        spec = kind_spec(kind)
        if spec is None:
            return False
        for key in spec[2]:
            if not self.permissions.get(key, False):
                return False
        return True

    # -------------------------------------------------------- drift
    def drift(self):
        """The individuality multipliers — how the life lived since the
        last reset shades behavior. All-neutral when nothing has been
        lived or right after a reset."""
        return drift_multipliers(self.counts, self.baseline)

    def drift_rows(self):
        """Inspectable evidence for the Trust ledger — per channel: the
        multiplier, the count feeding it, the kinds that count."""
        mults = self.drift()
        ev = drift_evidence(self.counts, self.baseline)
        return {param: {"mult": mults[param],
                        "count": ev[param]["count"],
                        "kinds": ev[param]["kinds"]}
                for param in mults}

    def reset_drift(self):
        """Re-zero the individuality layer WITHOUT erasing a single
        memory: the life lived so far becomes the new neutral. The
        configured personality shows exactly, and development continues
        from here — not a forgetting, a fresh starting line."""
        self.baseline = dict(self.counts)
        self.dirty = True

    # -------------------------------------------------------- writes
    def note(self, kind, t=None, refs=None):
        """Record a moment. Returns the entry id, or None when the kind
        is unknown, the book is off, or permission inheritance blocks
        it. Never raises — a memory must never hurt the creature."""
        if not self.enabled or not self._permitted(kind):
            return None
        spec = kind_spec(kind)
        try:
            stamp = float(t) if t is not None else self.clock()
        except (TypeError, ValueError):
            return None
        if not math.isfinite(stamp) or stamp <= 0.0:
            return None
        tier, sig = spec[0], spec[1]
        clean = clean_refs(refs or {})
        first = int(self.counts.get(kind, 0)) == 0
        if first:
            tier = "milestone"      # firsts are developmental history
            clean["first"] = True
        row = {"id": self._next_id, "t": stamp, "kind": kind,
               "tier": tier, "sig": sig, "refs": clean}
        self._next_id += 1
        self.entries.append(row)
        self.counts[kind] = int(self.counts.get(kind, 0)) + 1
        self._enforce_caps()
        self.dirty = True
        return row["id"]

    def note_motif(self, points, t=None):
        """File a traded contour in the creative treasury. Returns the
        motif key — entries reference it as refs["motif"]. Re-noting an
        existing key just refreshes its use count."""
        if not self.enabled:
            return None
        pts = clean_motif(points)
        if pts is None:
            return None
        key = motif_key(pts)
        try:
            stamp = float(t) if t is not None else self.clock()
        except (TypeError, ValueError):
            stamp = self.clock()
        row = self.motifs.get(key)
        if row is None:
            while len(self.motifs) >= MAX_MOTIFS:
                # evict the least-used, then oldest — the treasury keeps
                # what the creature keeps using
                victim = min(self.motifs,
                             key=lambda k: (self.motifs[k]["uses"],
                                            self.motifs[k]["t"]))
                del self.motifs[victim]
            self.motifs[key] = {"t": stamp, "pts": pts, "uses": 1}
        else:
            row["uses"] = min(9999, int(row["uses"]) + 1)
            row["t"] = max(float(row["t"]), stamp)
        self.dirty = True
        return key

    def motif(self, key):
        row = self.motifs.get(key)
        if row is None:
            return None
        return [list(p) for p in row["pts"]]

    # -------------------------------------------------------- reads
    def count(self, kind):
        return int(self.counts.get(kind, 0))

    def recent(self, limit=20, kinds=None):
        rows = self.entries
        if kinds is not None:
            rows = [r for r in rows if r["kind"] in kinds]
        return [dict(r, refs=dict(r["refs"])) for r in rows[-limit:]]

    def milestones(self):
        return [dict(r, refs=dict(r["refs"]))
                for r in self.entries if r["tier"] == "milestone"]

    def has(self, kind):
        return self.count(kind) > 0

    def stats(self):
        episodes = sum(1 for r in self.entries if r["tier"] == "episode")
        return {"enabled": self.enabled, "entries": len(self.entries),
                "episodes": episodes,
                "milestones": len(self.entries) - episodes,
                "kinds": len(self.counts), "motifs": len(self.motifs),
                "dirty": self.dirty}

    def describe(self):
        """Inspectable rows for the Nest — kind names, ages, significances,
        counts. Same privacy contract as the file: there is nothing else
        to show."""
        now = self.clock()
        rows = []
        for r in self.entries:
            rows.append({"id": r["id"], "kind": r["kind"],
                         "tier": r["tier"], "sig": r["sig"],
                         "age": max(0.0, now - float(r["t"])),
                         "first": bool(r["refs"].get("first", False)),
                         "refs": dict(r["refs"])})
        rows.sort(key=lambda x: x["age"])   # youngest first
        return {"enabled": self.enabled, "now": now,
                "entries": rows,
                "counts": dict(self.counts),
                "motifs": {k: {"uses": v["uses"],
                               "age": max(0.0, now - float(v["t"]))}
                           for k, v in self.motifs.items()}}

    # ------------------------------------------------------ retention
    def sweep(self):
        """Apply time-based episode retention. Milestones are exempt by
        design — developmental history is not detail."""
        now = self.clock()
        before = len(self.entries)
        self.entries = [r for r in self.entries
                        if r["tier"] == "milestone"
                        or now - float(r["t"]) <= EPISODE_MAX_AGE]
        if len(self.entries) != before:
            self.dirty = True

    def _enforce_caps(self):
        # fast path: a tier can only exceed its cap when the whole
        # memory exceeds the smaller cap — below it, enforcement is
        # provably a no-op and costs one comparison instead of two
        # scans of the whole life per note
        if len(self.entries) <= MILESTONE_CAP:
            return
        episodes = [i for i, r in enumerate(self.entries)
                    if r["tier"] == "episode"]
        if len(episodes) > EPISODE_CAP:
            drop = len(episodes) - EPISODE_CAP
            victims = set(episodes[:drop])      # oldest episodes first
            self.entries = [r for i, r in enumerate(self.entries)
                            if i not in victims]
        miles = [i for i, r in enumerate(self.entries)
                 if r["tier"] == "milestone"]
        while len(miles) > MILESTONE_CAP:
            # the safety valve: lowest significance, then oldest — but a
            # first-of-kind is protected while any non-first remains
            def rank(i):
                r = self.entries[i]
                return (bool(r["refs"].get("first", False)),
                        float(r["sig"]), float(r["t"]))
            victim = min(miles, key=rank)
            del self.entries[victim]
            miles = [i for i, r in enumerate(self.entries)
                     if r["tier"] == "milestone"]

    # --------------------------------------------------- persistence
    def to_dict(self):
        return {"schema": SCHEMA,
                "next_id": self._next_id,
                "entries": [
                    {"id": r["id"], "t": r["t"], "kind": r["kind"],
                     "tier": r["tier"], "sig": r["sig"],
                     "refs": dict(r["refs"])}
                    for r in self.entries],
                "counts": dict(self.counts),
                "baseline": {str(k)[:24]: max(0, min(1000000, int(v)))
                             for k, v in list(self.baseline.items())[:32]
                             if isinstance(k, str)},
                "motifs": {k: {"t": v["t"], "pts": [list(p) for p in v["pts"]],
                               "uses": v["uses"]}
                           for k, v in self.motifs.items()}}

    def flush(self):
        if not self.path or not self.persist or not self.dirty:
            return
        try:
            atomic_json(self.path, self.to_dict())
            self.dirty = False
        except Exception:
            pass  # a failed write must never hurt the creature

    def forget(self):
        """Total erasure in one call — entries, counts, motifs, file."""
        self.entries.clear()
        self.counts.clear()
        self.baseline.clear()
        self.motifs.clear()
        self._next_id = 1
        self.dirty = False
        if self.path:
            try:
                os.remove(self.path)
            except OSError:
                pass

    def _load(self):
        data, _info = load_migrated(self.path, SCHEMA, MIGRATIONS)
        if not isinstance(data, dict):
            return
        try:
            self._next_id = max(1, int(data.get("next_id", 1)))
        except (TypeError, ValueError):
            self._next_id = 1
        entries = data.get("entries")
        if isinstance(entries, list):
            for row in entries[-(EPISODE_CAP + MILESTONE_CAP):]:
                if not isinstance(row, dict):
                    continue
                kind = row.get("kind")
                if kind_spec(kind) is None:
                    continue
                if row.get("tier") not in ("episode", "milestone"):
                    continue
                try:
                    stamp = float(row.get("t", 0.0))
                    sig = float(row.get("sig", 0.0))
                    rid = int(row.get("id", 0))
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(stamp) or stamp <= 0.0 or rid <= 0:
                    continue
                if not math.isfinite(sig):
                    continue
                self.entries.append(
                    {"id": rid, "t": stamp, "kind": kind,
                     "tier": row["tier"],
                     "sig": max(0.0, min(1.0, sig)),
                     "refs": clean_refs(row.get("refs"))})
                self._next_id = max(self._next_id, rid + 1)
        baseline = data.get("baseline")
        if isinstance(baseline, dict):
            for kind, n in baseline.items():
                if kind_spec(kind) is None:
                    continue
                try:
                    self.baseline[kind] = max(0, min(1000000, int(n)))
                except (TypeError, ValueError):
                    continue
        counts = data.get("counts")
        if isinstance(counts, dict):
            for kind, n in counts.items():
                if kind_spec(kind) is None:
                    continue
                try:
                    self.counts[kind] = max(0, min(1000000, int(n)))
                except (TypeError, ValueError):
                    continue
        motifs = data.get("motifs")
        if isinstance(motifs, dict):
            for key, row in list(motifs.items())[:MAX_MOTIFS]:
                if not isinstance(key, str) or not key.startswith("m"):
                    continue
                if not isinstance(row, dict):
                    continue
                pts = clean_motif(row.get("pts"))
                if pts is None:
                    continue
                # a hand-edited file could mislabel a contour — the key
                # must be the contour's own hash, or the row is dropped
                if motif_key(pts) != key:
                    continue
                try:
                    stamp = float(row.get("t", 0.0))
                    uses = max(1, min(9999, int(row.get("uses", 1))))
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(stamp) or stamp <= 0.0:
                    continue
                self.motifs[key] = {"t": stamp, "pts": pts, "uses": uses}
        self.entries.sort(key=lambda r: (float(r["t"]), int(r["id"])))
        self.dirty = False
