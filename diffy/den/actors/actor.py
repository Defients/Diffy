"""The apprentice — a lightweight embodied actor, den-native by design.

Composition, not simulation: the directive forbids a full Brain, so the
apprentice is a SoftBody (the shared physics primitive) stepped directly
by its small utility mind — no Sim, no glass, no behavioral director.
What the room sees is exactly what he is: a small body and a small
mind, honestly coupled.

The render contract is duck-typed at exactly one seam: `snapshot()`,
the only thing the den renderer ever calls. The physical essentials are
real (positions, radii, velocities from the body itself); the aliveness
channels (regard, somatic breath) are honest minimal versions of what
the companion has richly. Nothing is faked: where the apprentice has no
inner machinery for a channel, the channel is absent, and the shader
takes its legacy path — the same courtesy extended to every quiet
creature before him.
"""

from __future__ import annotations

import math

import numpy as np

from ...sim.body import SoftBody, BodyParams
from .mind import ApprenticeMind
from .registry import apprentice as registry_entry

# the view slice the actor renders: same scale as meet actors, whose
# rasterizer caches are shared machinery
VIEW = 176.0


def stage_for(spec, development):
    """The development stage is derived data — observation mass plus
    one honest imitation, against the registry's thresholds. Shared
    between the actor and any surface that reads a bare record (the
    Nest reads development without a live actor half the time)."""
    obs = (development or {}).get("observations") or {}
    try:
        mass = sum(float(v) for v in obs.values())
    except (TypeError, ValueError):
        mass = 0.0
    th = (spec or {}).get("stages") or {"imitate_at": 20.0, "assist_at": 45.0}
    imitations = int((development or {}).get("imitations", 0) or 0)
    stage = 0
    if mass >= float(th["imitate_at"]):
        stage = 1
        if imitations >= 1:
            stage = 2
    if mass >= float(th["assist_at"]):
        stage = max(stage, 2)
        if imitations >= 1:
            stage = 3
    return stage


class Apprentice:
    """One little creature. Owns body and mind; the runtime owns the
    room and mediates every worldly consequence of his decisions."""

    def __init__(self, key, center, rng_seed=None, spec=None):
        self.key = key
        self.spec = spec if spec is not None else registry_entry(key)
        if self.spec is None:
            raise KeyError("unknown apprentice: %r" % (key,))
        a = self.spec["actor"]
        seed = int(a["seed"] if rng_seed is None else rng_seed)
        self.rng = np.random.default_rng(seed)
        n = int(a["n_outer"])
        rr = float(a.get("ring_ratio", 1.13))
        # young geometry — small rings, small core, proportionally soft
        bp = BodyParams(n_outer=max(6, n),
                        ring_radius=31.0 * rr,
                        core_radius=31.0 * 0.62,
                        outer_radius=31.0 * 0.46)
        self.body = SoftBody(bp, center=tuple(center), rng=self.rng)
        scale = float(a.get("size", 0.5))
        self.body.set_scale(scale, instant=True)
        self.size_scale = scale
        self.mind = ApprenticeMind(self.spec, self.rng)
        self.alpha = 0.0            # arrival fade — render-only
        self.t = 0.0
        # what the runtime mirrors into persistence; the actor never
        # writes the store itself
        self.development = {"observations": {}, "skills": {},
                            "assists": 0, "harvests": 0, "imitations": 0}
        self.last_out = None

    # ------------------------------------------------------------- step
    def step(self, dt, view):
        """One fixed step. `view` is the room as the runtime assembles it
        — see mind.step for the contract. Returns the intents the mind
        decided this step (grab/drop/deliver/strike/abort) for the
        runtime to execute against the world."""
        view = dict(view)
        view["dt"] = dt
        view["self"] = self.body.center
        view["self_vel"] = self.body.vel[0]
        view["self_key"] = self.key
        drive, brace, damping = self.mind.step(
            dt, self.body.center, self.body.vel[0], view)
        self.body.step(dt, drive=drive, region=view.get("region"),
                       edge_margin=46.0, edge_strength=1800.0,
                       extra_damping=damping, brace=brace)
        self.t += dt
        intents = list(self.mind.intents)
        return intents

    # ------------------------------------------------- carry anchoring
    def carry_anchor(self):
        """Where a carried piece sits — low against the body, slightly
        ahead in the gaze direction, so the carrying reads as holding
        rather than collision."""
        c = self.body.center
        d = self.mind.gaze.dir
        return (float(c[0] + d[0] * 12.0), float(c[1] + 20.0 + d[1] * 4.0))

    # ------------------------------------------------------ development
    def note_observation(self, kind, mass):
        obs = self.development["observations"]
        obs[kind] = round(obs.get(kind, 0.0) + mass, 3)

    def note_skill(self, skill, gain):
        sk = self.development["skills"]
        sk[skill] = round(min(1.0, sk.get(skill, 0.0) + gain), 3)
        self.mind.skills = dict(sk)

    def sync_stage(self):
        """Development stage from observation mass — the registry's
        thresholds, read honestly. Returns the stage."""
        stage = stage_for(self.spec, self.development)
        self.mind.stage = stage
        return stage

    # --------------------------------------------------------- snapshot
    def snapshot(self):
        """The render contract — physical truth from the body, aliveness
        from the little regard, breath computed honestly. Absent channels
        are absent: no behavior ctx, no duet, no glass, no intent arbiter
        — the shader's legacy paths carry him exactly as they carried
        every creature before those channels existed."""
        out = self.last_out
        breath = 2.3 if self.mind.state == "rest" else 2.0
        # eagerness is audible in the breath — excited little lungs
        if self.mind.gaze.interest > 0.5:
            breath += 0.6
        return {
            "pos": self.body.pos.copy(),
            "radius": self.body.radius.copy(),
            "vel": self.body.vel.copy(),
            "center": self.body.center.copy(),
            "speed": self.body.speed,
            "deform": self.body.deformation(),
            "energy": self.body.kinetic_energy(),
            "state": self.mind.state.upper(),
            "maneuver": None,
            "intent": {},
            "waypoint": None,
            "edge_hit": self.body.edge_hit,
            "t": self.t,
            "size_scale": self.size_scale,
            "size_target": self.size_scale,
            "body_radius": float(self.body.radius[0]),
            "behavior": {},
            "regard": self.mind.gaze.as_dict(),
            "somatic": {
                "breath_rate": breath,
                "tactile": float(self.body.tactile_strain),
                "perched": bool(self.body.perched),
                "cursor_pos": None,
            },
        }

    # ---------------------------------------------------- persistence
    def to_dict(self, rect):
        """Den-local normalized position + development — privacy-safe by
        the den's own rule: room-relative fractions, never screen
        coordinates."""
        x0, y0, w, h = rect
        c = self.body.center
        return {
            "key": self.key,
            "x": round(float((c[0] - x0) / max(1.0, w)), 4),
            "y": round(float((c[1] - y0) / max(1.0, h)), 4),
            "development": {
                "observations": dict(self.development["observations"]),
                "skills": dict(self.development["skills"]),
                "assists": int(self.development.get("assists", 0)),
                "harvests": int(self.development.get("harvests", 0)),
                "imitations": int(self.development.get("imitations", 0)),
                "fumbles": int(self.development.get("fumbles", 0)),
            },
        }

    def load_development(self, dev):
        if not isinstance(dev, dict):
            return
        obs = dev.get("observations")
        if isinstance(obs, dict):
            self.development["observations"] = {
                str(k): round(float(v), 3) for k, v in list(obs.items())[:16]
                if isinstance(v, (int, float))}
        sk = dev.get("skills")
        if isinstance(sk, dict):
            self.development["skills"] = {
                str(k): round(min(1.0, max(0.0, float(v))), 3)
                for k, v in list(sk.items())[:8]
                if isinstance(v, (int, float))}
        for k in ("assists", "harvests", "imitations", "fumbles"):
            if isinstance(dev.get(k), (int, float)):
                self.development[k] = int(dev[k])
        self.mind.skills = dict(self.development["skills"])
        self.sync_stage()
