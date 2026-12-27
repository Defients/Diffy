"""Short, repeatable demonstrations. No live inputs, clocks or owner state."""

from __future__ import annotations

import numpy as np

from ..creature.species import SPECIES, apply_species_baseline, body_params, channels
from ..curiosity.model import Candidate, effective_weights, score
from ..curiosity.settings import DEFAULT_CURIOSITY
from ..sim import steering
from ..sim.brain import Params, State
from ..sim.region import Rect, Region
from ..sim.world import Sim
from .scene import _targeted_dart

WIDTH, HEIGHT = 520, 380
HZ = 120
DURATION = 5.2
CUES = {"wave": "Wave", "pause": "Go still", "invite": "Invite", "explore": "Explore"}
# Three equally salient, imaginary signals. No observers, learning or journal.
CLUES = {"motion": (116, 108), "novelty": (260, 85), "pattern": (404, 108)}
CLUE_NAMES = {"motion": "Motion", "novelty": "New star", "pattern": "Pattern"}


def favorite(key: str) -> str:
    settings = DEFAULT_CURIOSITY
    weights = effective_weights(settings["weights"], settings["balance"])
    _, taste = channels(key)

    def interest(kind):
        x, y = CLUES[kind]
        c = Candidate(kind, kind, (x-8, y-8, x+8, y+8), "pixels", 0, 0, 1,
                      novelty=.72, confidence=1.)
        return score(c, weights, affinity_mult=1., habituation=1., repetition=0.,
                     intensity=.6, taste=taste)

    return max(CLUES, key=interest)


class Response:
    """One starter on its own stage. All three run on the same timeline."""

    def __init__(self, key: str, cue: str, at=None):
        if cue not in CUES:
            raise ValueError(cue)
        self.key, self.cue = key, cue
        spec = SPECIES[key]
        self.delay = spec["reaction_s"]
        self.clue = favorite(key) if cue == "explore" else None
        region = Region([Rect(0, 0, WIDTH, HEIGHT)])
        start = (260, 242) if cue in ("wave", "explore") else (140, 210)
        target = {"wave": (260, 72), "pause": (382, 205),
                  "invite": at if at is not None else (380, 138),
                  "explore": CLUES.get(self.clue)}[cue]
        self.target = np.array(region.project_inside(*target, 60.), dtype=float)
        params = apply_species_baseline(Params(), key)
        self.sim = Sim(region, params, body_params(key), center=start, seed=1701)
        self.steps = 0
        self.sim.brain.attend(self.target, .85, "study")
        move = self._move()
        self.action = move.name
        if not self.sim.brain.stage(move, source="scene"):
            raise RuntimeError(f"Cannot stage {key} for {cue}")

    def _move(self):
        sim = self.sim
        start = sim.body.center.copy()
        args = (start, sim.rng, sim.region)
        if self.cue == "wave":
            return steering.make_wave(*args, at=self.target, scale=1. + sim.p.expressiveness)
        if self.cue == "pause":
            # A cautious look and retreat toward a still pointer.
            return steering.make_peek(*args, at=self.target)
        if self.key == "que":
            return _targeted_dart(start, self.target, sim.rng, sim.region)
        if self.key == "piv":
            return steering.make_peek(*args, at=.8*self.target + .2*start, stay=True)
        return steering.make_swoop(*args, at=self.target)

    def advance(self, elapsed: float):
        end = round((min(elapsed, DURATION) - self.delay) * HZ)
        while self.steps < end and self.sim.brain.state == State.PERFORM:
            self.sim.step(1 / HZ)
            self.steps += 1

