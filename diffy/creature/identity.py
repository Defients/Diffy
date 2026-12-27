"""The creature identity record — creature.json beside config.

One file, one individual. What persists is who the creature IS: its
species, its name, when its life as this individual began, and what it
has become. What never persists here: anything about the user, the
desktop, or the world — the identity record is autobiography, not
observation.

Deliberately absent: a forget() method. Memories, journals, maps and
affinities can all be erased because they are records OF the world.
The identity is the creature itself — you don't forget who you are.
(Resetting individuality drift is a Phase 1 concern and lives in the
individuality layer, not here. Deleting the data folder remains the
owner's total-erasure path, as with every other store.)

Pre-adoption creatures (every existing install) run species=None with
full functionality — nothing is taken away, nothing is forced. The
adoption invitation is a Phase 1 experience; this is the machinery
that makes it honest when it arrives.
"""

from __future__ import annotations

from collections.abc import Callable
from copy import copy, deepcopy
import logging
import math
import unicodedata
import time
import uuid

from ..difference.store import _load, atomic_json
from .species import SPECIES_KEYS

SCHEMA = 1
MAX_NAME = 24

DEFAULT_NAME = "Dïffy"


def _clean_name(value, fallback=DEFAULT_NAME):
    if not isinstance(value, str):
        return fallback
    name = " ".join(value.split())
    if any(unicodedata.category(ch) in {"Cc", "Cf", "Cs"} for ch in name):
        return fallback
    if not name:
        return fallback
    return name[:MAX_NAME]


def _new_id():
    return "d-" + uuid.uuid4().hex[:12]


class CreatureIdentity:
    def __init__(self, path=None, *, clock=None):
        self.path = path
        self.clock = clock or time.time
        # an unwritten individual: present, alive, not yet anyone in
        # particular. Species None is a complete and valid creature.
        self.cid = _new_id()
        self.name = DEFAULT_NAME
        self.species = None
        self.born = self.clock()
        self.seed = uuid.uuid4().int % (2 ** 31)
        self.evolution = {"branch": None, "stage": 0, "attained": []}
        self._persisted = False      # True once the file exists/existed
        self.dirty = False
        if path:
            self._load()

    # --------------------------------------------------------- state
    @property
    def adopted(self):
        """True once a species has been chosen for this creature."""
        return self.species in SPECIES_KEYS

    def adopt(self, species, name=None):
        """Establish the species identity. One-way in normal use: a
        creature is who it is. Re-adoption is possible only before the
        first adoption completes (audition machinery) — afterwards the
        species is permanent, because identity continuity is the point.
        Returns True when the adoption happened."""
        if self.adopted:
            return False
        if species not in SPECIES_KEYS:
            return False
        self.species = species
        if name is not None:
            self.name = _clean_name(name)
        # Choosing a species does not start a second life.
        self.dirty = True
        return True

    def rename(self, name):
        new = _clean_name(name, fallback=self.name)
        if new != self.name:
            self.name = new
            self.dirty = True
            return True
        return False

    def supports(self, branch: str, *, legacy: bool = False) -> bool:
        """Only registry branches of this species can start a ceremony."""
        if not self.adopted or not isinstance(branch, str) or len(branch) > 32:
            return False
        from ..evolution.forms import branch_spec
        spec = branch_spec(branch)
        if spec:
            return spec["species"] == self.species
        # Early records used species_concept keys. Keep previously earned
        # ones readable, without accepting them as pending transformations.
        return legacy and branch.startswith(self.species + "_") and branch.split("_", 1)[1].isalnum()

    def set_pending(self, branch: str | None) -> bool:
        if branch is None:
            self.evolution.pop("pending", None)
        elif self.supports(branch) and branch not in self.evolution["attained"]:
            self.evolution["pending"] = branch
        else:
            return False
        self.dirty = True
        return True

    def complete_evolution(self, branch: str) -> bool:
        from ..evolution.forms import branch_spec
        if (not self.supports(branch) or self.evolution.get("pending") != branch
                or branch in self.evolution["attained"]):
            return False
        self.attain(branch)
        self.express(branch)
        self.evolution["stage"] = branch_spec(branch)["stage"]
        return self.set_pending(None)

    def attain(self, branch):
        """Record an attained evolutionary form (Phase 4 machinery, here
        so the record shape never needs migration for it). Attainment is
        permanent history; which attained form is currently EXPRESSED is
        a separate, non-destructive choice (amendment 2)."""
        if not self.supports(branch, legacy=True):
            return False
        attained = self.evolution.setdefault("attained", [])
        if branch not in attained:
            attained.append(branch)
            self.dirty = True
        return True

    def express(self, branch):
        """Set the currently expressed form — must be null (the base
        species) or an attained one. Presentation follows development,
        never the reverse."""
        if branch is not None and (not self.supports(branch, legacy=True)
                                   or branch not in self.evolution.get("attained", [])):
            return False
        if self.evolution.get("branch") != branch:
            self.evolution["branch"] = branch
            self.dirty = True
        return True

    # --------------------------------------------------- persistence
    def to_dict(self):
        return {"schema": SCHEMA, "id": self.cid, "name": self.name,
                "species": self.species, "born": self.born,
                "seed": self.seed,
                "evolution": {"branch": self.evolution.get("branch"),
                              "stage": int(self.evolution.get("stage", 0)),
                              "attained": list(self.evolution.get("attained", [])),
                              "pending": self.evolution.get("pending")}}

    def commit(self, change: Callable[[CreatureIdentity], bool]) -> bool:
        """Publish a decision only after the candidate record is durable.

        Keep the live instance in place. The Den and other readers may
        already hold it, and shutdown must never commit a failed attempt.
        """
        candidate = copy(self)
        candidate.evolution = deepcopy(self.evolution)
        if not change(candidate) or not candidate.save():
            return False
        self.name, self.species = candidate.name, candidate.species
        self.born, self.evolution = candidate.born, candidate.evolution
        self._persisted, self.dirty = candidate._persisted, candidate.dirty
        return True

    def flush(self) -> bool:
        return not self.dirty or self.save()

    def save(self) -> bool:
        if not self.path:
            return False
        try:
            atomic_json(self.path, self.to_dict())
        except Exception:
            logging.getLogger(__name__).warning("Could not save companion identity")
            return False
        self._persisted = True
        self.dirty = False
        return True

    def describe(self):
        return {"id": self.cid, "name": self.name,
                "species": self.species, "adopted": self.adopted,
                "born": self.born, "age": max(0.0, self.clock() - self.born),
                "evolution": dict(self.evolution,
                                  attained=list(self.evolution.get("attained", []))),
                "persisted": self._persisted}

    def _load(self):
        data = _load(self.path)
        if not isinstance(data, dict) or not data:
            return
        # the file exists — this individual has continuity
        cid = data.get("id")
        if isinstance(cid, str) and 3 <= len(cid) <= 32 and \
                cid.replace("-", "").isalnum():
            self.cid = cid
        self.name = _clean_name(data.get("name"))
        species = data.get("species")
        self.species = species if species in SPECIES_KEYS else None
        try:
            born = float(data.get("born", 0.0))
            if math.isfinite(born) and 0.0 < born <= self.clock() + 86400.0:
                self.born = born
        except (TypeError, ValueError):
            pass
        try:
            seed = int(data.get("seed", self.seed))
            self.seed = seed % (2 ** 31)
        except (TypeError, ValueError):
            pass
        evo = data.get("evolution")
        if isinstance(evo, dict):
            attained = evo.get("attained")
            if isinstance(attained, list):
                self.evolution["attained"] = [
                    b for b in attained[:16] if self.supports(b, legacy=True)]
            branch = evo.get("branch")
            if branch in self.evolution["attained"]:
                self.evolution["branch"] = branch
            try:
                self.evolution["stage"] = max(0, min(8, int(evo.get("stage", 0))))
            except (TypeError, ValueError):
                pass
            pending = evo.get("pending")
            if self.supports(pending) and pending not in self.evolution["attained"]:
                self.evolution["pending"] = pending
        self._persisted = True
        self.dirty = False
