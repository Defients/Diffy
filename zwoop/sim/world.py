"""Sim — wires Region + SoftBody + Brain into one deterministic creature.

    sim = Sim(region, params, seed=7)
    sim.step(dt, percept)         # fixed-step update
    snap = sim.snapshot(alpha)    # interpolated render state

Everything here is platform-free: percept inputs come from a CursorTracker
fed by Win32 code in production, or by scripted paths in tests/replays.
"""

from __future__ import annotations

import numpy as np

from .body import SoftBody, BodyParams
from .brain import Brain, Params, Percept, State
from .region import Region
from .perception import CursorTracker
from .spatial import SpatialModel


class Sim:
    def __init__(self, region: Region, params: Params | None = None,
                 body_params: BodyParams | None = None,
                 center=None, seed: int | None = None):
        self.rng = np.random.default_rng(seed)
        self.region = region
        self.p = params or Params()
        if center is None:
            host = region.rects[0]
            center = (host.cx, host.cy)
        # BodyParams are the *canonical* unscaled baseline — SoftBody keeps a
        # deep copy and derives effective geometry via set_scale(), so runtime
        # resizing never compounds (no double-scaling, no drift).
        self.body = SoftBody(body_params or BodyParams(), center=center,
                             rng=self.rng)
        if self.p.size_scale != 1.0:
            self.body.set_scale(self.p.size_scale, instant=True)
        self.brain = Brain(region, self.p, rng=self.rng)
        # V1.3 spatial awareness: platform-free model fed by the app's
        # Win32 observer. The brain shares it for spatial intent (M7).
        self.spatial = SpatialModel(enabled=False)
        self.brain.spatial = self.spatial
        self.tracker = CursorTracker()
        self.cursor_ok = True
        self.last_percept = Percept()
        self.last_out = None            # most recent brain Output
        self.t = 0.0

    def feed_cursor(self, pos):
        """Feed a raw cursor sample (or None) at the current sim time."""
        frag = self.tracker.update(self.t, pos) if pos is not None else None
        c = self.body.center
        if frag is None:
            self.last_percept = Percept(user_idle_s=self.last_percept.user_idle_s)
            return
        d = float(np.linalg.norm(frag["pos"] - c))
        self.last_percept = Percept(
            cursor_pos=frag["pos"], cursor_vel=frag["vel"],
            cursor_speed=frag["speed"], dist_cursor=d,
            cursor_sudden=frag["sudden"],
            user_idle_s=self.last_percept.user_idle_s)

    def set_user_idle(self, seconds: float):
        self.last_percept.user_idle_s = seconds

    def set_size_scale(self, s: float, instant: bool = False) -> float:
        """Runtime body-size control. Updates `Params.size_scale` (brain
        maneuver geometry reads it live) and drives a smooth, drift-free
        soft-body resize. Returns the applied target after clamping."""
        s = float(np.clip(s, SoftBody.SIZE_MIN, SoftBody.SIZE_MAX))
        self.p.size_scale = s
        self.body.set_scale(s, instant=instant)
        return s

    def step(self, dt):
        out = self.brain.update(dt, self.body, self.last_percept)
        self.body.step(dt, drive=out.drive, region=self.region,
                       extra_damping=out.extra_damping, brace=out.brace)
        self.t += dt
        self.last_out = out
        return out

    def snapshot(self):
        """Render-facing state (positions are fixed-step; caller may
        interpolate between successive snapshots)."""
        return {
            "pos": self.body.pos.copy(),
            "radius": self.body.radius.copy(),
            "vel": self.body.vel.copy(),
            "center": self.body.center.copy(),
            "speed": self.body.speed,
            "deform": self.body.deformation(),
            "energy": self.body.kinetic_energy(),
            "state": self.brain.state.name,
            "maneuver": self.last_out.maneuver if self.last_out else None,
            "waypoint": None if self.brain.waypoint is None else
                        self.brain.waypoint.copy(),
            "edge_hit": self.body.edge_hit,
            "t": self.t,
            "size_scale": self.body.size_scale,
            "size_target": self.body.size_target,
            "body_radius": float(self.body.radius[0]),
            # V1.3: continuous behavioral context for trails reactivity and
            # diagnostics — {} when the adaptive layer is disabled.
            "behavior": self.brain.ctx.as_dict(),
            # V1.3: desktop spatial awareness — window coverage at the
            # creature's center + observed topology for diagnostics/M7+.
            "spatial": {
                "enabled": self.spatial.enabled,
                "stale": self.spatial.is_stale(),
                "windows": len(self.spatial.windows),
                "covered": self.spatial.covered(
                    self.body.center[0], self.body.center[1]),
            },
        }
