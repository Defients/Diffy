"""Zwoop soft body — particle/spring model in real units (px, seconds).

Topology preserved from the legacy creature: one heavy core + a ring of
lighter outer particles, joined by radial spokes, ring chords and a few
cross springs. Forces are px/s^2 * mass; velocities px/s. Damping uses
exp(-c*dt) so it is frame-rate independent (fixes legacy bug §4.3).

Deterministic: all randomness flows through an injected
numpy.random.Generator, so seeded replays reproduce exactly.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass

import numpy as np

from .region import Region


@dataclass
class SomaticState:
    """How the creature's inner state physically expresses through the
    soft body (V1.4 Embodied Living Presence).

    Every effect is a *transient per-step* force or rest-length factor —
    the canonical `_p_base` / `_spring_rest_base` are never touched, so
    `set_scale()` round-trips stay perfectly drift-free and the somatic
    path consumes zero rng.

    breath_rate    rad/s radial breathing cadence (rest ~1.1, excited ~3.6)
    breath_amp     multiplier on breathing depth + idle wobble
    tension        -0.25 (settled/relaxed) .. +0.35 (alert/tense) spring bias
    buoyancy_scale 0.20 settles onto a perch; >1 floats more eagerly
    perch_y        world-Y of the ledge surface under the body when resting
    cursor_pos     world-space cursor position (None = no touch field)
    cursor_brush   -1.0 (indent/repel the skin) .. +1.0 (curious reach)

    V1.5 Motion Anticipation (PRELUDE §7) — directional body language:
    anticipate_dir unit vector of the intended action (None = undirected)
    anticipate     0..1 leading-edge reach toward anticipate_dir
    gather         0..1 trailing-side compression ("crouch")
    elongate       -1..1 signed stretch along anticipate_dir (+stretch /
                   -contract); driven by actual velocity in flight and by
                   a decaying oscillation during follow-through

    gaze_dir       unit vector of where the inner light is looking
    gaze_shape     0..1 notice-only rest-length point along gaze_dir.
                   Zero for every other look, so flight, evasion and
                   sleep don't grow a second deformation on top of the
                   one that already belongs to them.
    """
    breath_rate: float = 1.9
    breath_amp: float = 1.0
    tension: float = 0.0
    buoyancy_scale: float = 1.0
    perch_y: float | None = None
    cursor_pos: object = None          # np.ndarray | None
    cursor_brush: float = 0.0
    anticipate_dir: object = None      # np.ndarray | None (unit vector)
    anticipate_origin: object = None   # np.ndarray | None (windup anchor)
    anticipate: float = 0.0
    gather: float = 0.0
    elongate: float = 0.0
    gaze_dir: object = None            # np.ndarray | None
    gaze_shape: float = 0.0


@dataclass
class BodyParams:
    n_outer: int = 12            # ring particles (total = n_outer + 1)
    core_mass: float = 2.4
    outer_mass: float = 1.0
    core_radius: float = 30.0    # px — render/collision radius of core
    ring_radius: float = 52.0    # px — rest distance core->outer
    outer_radius: float = 22.0   # px — render radius of outer particle
    k_radial: float = 340.0      # spring stiffness (px/s^2 per px of stretch)
    k_ring: float = 210.0
    k_cross: float = 90.0
    c_spring: float = 16.0       # axial damping (px/s^2 per px/s)
    cohesion: float = 60.0       # weak pull of outers toward core (px/s^2)
    drag: float = 0.9            # linear drag coefficient (1/s)
    buoyancy: float = 26.0       # px/s^2 upward bias — ethereal float
    wobble: float = 8.0          # idle micro-jiggle amplitude (px/s^2)
    edge_restitution: float = 0.55
    edge_friction: float = 0.82  # tangential velocity retained on bounce
    max_speed: float = 1100.0    # px/s hard clamp
    max_stretch: float = 2.1     # max (dist to core)/ring_radius before clamp


class SoftBody:
    """One creature. Deterministic given the injected rng.

    `self.p` holds *effective* (scaled) geometry. `_p_base` is the canonical
    unscaled baseline; `set_scale` re-derives effective params and rescales
    positions around the centre of mass — never compounds (no drift)."""

    SIZE_MIN = 0.35            # hard floor — below this cohesion destabilizes
    SIZE_MAX = 3.0             # hard cap (UI normal range is 0.5-2.0)
    RESIZE_DURATION = 0.28     # s, smoothstep transition

    def __init__(self, params: BodyParams | None = None,
                 center=(960.0, 540.0), rng: np.random.Generator | None = None):
        self.p = params or BodyParams()
        self._p_base = copy.deepcopy(self.p)
        self.rng = rng or np.random.default_rng()
        n = self.p.n_outer + 1
        self.n = n

        self.pos = np.zeros((n, 2), dtype=np.float64)
        self.vel = np.zeros((n, 2), dtype=np.float64)
        self.force = np.zeros((n, 2), dtype=np.float64)
        self.mass = np.full(n, self.p.outer_mass)
        self.mass[0] = self.p.core_mass
        self.radius = np.full(n, self.p.outer_radius)
        self.radius[0] = self.p.core_radius
        self.phase = self.rng.uniform(0, 2 * math.pi, n)   # idle jiggle phase

        # Lay out ring with slight organic variance
        self.pos[0] = center
        for i in range(1, n):
            a = (i - 1) * 2 * math.pi / self.p.n_outer
            r = self.p.ring_radius * self.rng.uniform(0.94, 1.06)
            self.pos[i] = center + r * np.array(
                [math.cos(a), math.sin(a)]) + self.rng.uniform(-4, 4, 2)

        # Springs: (i, j, rest, k, c)
        sp = []
        chord = 2 * self.p.ring_radius * math.sin(math.pi / self.p.n_outer)
        for i in range(1, n):
            sp.append((0, i, self.p.ring_radius, self.p.k_radial, self.p.c_spring))
            nxt = 1 + (i % self.p.n_outer)
            sp.append((i, nxt, chord, self.p.k_ring, self.p.c_spring))
            opp = i + self.p.n_outer // 2
            if opp < n:
                sp.append((i, opp, 2 * self.p.ring_radius,
                           self.p.k_cross, self.p.c_spring))
        self.springs = np.array(
            [(i, j, r, k, c) for i, j, r, k, c in sp], dtype=np.float64)

        self.noise_t = 0.0
        self.edge_hit = None       # set after step: "left"|"right"|"top"|"bottom"
        self._spawn_center = np.array(center, dtype=np.float64)
        # --- somatic state (V1.4): all transient, never baked into pos --
        self.breath_phase = 0.0    # continuous phase (rate may vary)
        self.tactile_strain = 0.0  # EMA [0,1] of local cursor touch force
        self.perched = False       # resting on a ledge this step

        # --- live body scale ------------------------------------------
        self.size_scale = 1.0        # currently applied scale
        self.size_target = 1.0       # destination of a smooth transition
        self._applied_scale = 1.0    # scale baked into `pos` right now
        self._scale_from = 1.0
        self._scale_t = 1.0          # transition progress; >=1 => settled
        self._spring_rest_base = self.springs[:, 2].copy()

    # ---- queries ------------------------------------------------------
    @property
    def center(self):
        """Visual center: mean of all particles (smoother than raw core)."""
        return self.pos.mean(axis=0)

    @property
    def core(self):
        return self.pos[0]

    @property
    def core_vel(self):
        return self.vel[0]

    @property
    def speed(self):
        return float(np.linalg.norm(self.vel[0]))

    def deformation(self):
        """0 = perfect ring; grows as the body squashes/stretches."""
        d = np.linalg.norm(self.pos[1:] - self.pos[0], axis=1)
        return float(np.abs(d - self.p.ring_radius).mean() / self.p.ring_radius)

    def kinetic_energy(self):
        return float(0.5 * np.sum(self.mass * np.sum(self.vel ** 2, axis=1)))

    # ---- live body scaling ---------------------------------------------
    def set_scale(self, target: float, instant: bool = False) -> None:
        """Request a new body size. `instant` snaps immediately (tests,
        initial spawn); otherwise a ~280 ms smoothstep transition plays."""
        target = float(np.clip(target, self.SIZE_MIN, self.SIZE_MAX))
        if not math.isfinite(target):
            return
        if instant:
            self._scale_from = target
            self.size_target = target
            self._scale_t = 1.0
            self._rescale_now(target)
            return
        if self._scale_t >= 1.0 and abs(target - self.size_target) < 1e-4:
            return
        self._scale_from = self._applied_scale
        self.size_target = target
        self._scale_t = 0.0

    def _rescale_now(self, s: float) -> None:
        """Apply absolute scale `s` to geometry; rescale positions/velocities
        around the centre of mass by the *ratio* s/applied — so repeatedly
        hitting 100% restores exact canonical geometry (no drift)."""
        ratio = s / self._applied_scale
        if abs(ratio - 1.0) > 1e-9:
            c = self.pos.mean(axis=0)
            self.pos[:] = c + (self.pos - c) * ratio
            vc = self.vel.mean(axis=0)
            self.vel[:] = vc + (self.vel - vc) * ratio
        self._applied_scale = s
        self.size_scale = s
        self._apply_geometry(s)

    def _apply_geometry(self, s: float) -> None:
        """Derive effective geometry from canonical baseline * s."""
        p, b = self.p, self._p_base
        p.ring_radius = b.ring_radius * s
        p.core_radius = b.core_radius * s
        p.outer_radius = b.outer_radius * s
        self.springs[:, 2] = self._spring_rest_base * s
        self.radius[0] = p.core_radius
        self.radius[1:] = p.outer_radius
        # Stiffness/mass/speed stay absolute: the creature keeps the same
        # responsiveness and personality at any size (V1.2 §8.5).

    @property
    def resizing(self) -> bool:
        return self._scale_t < 1.0

    # ---- stepping -----------------------------------------------------
    def step(self, dt: float, drive: np.ndarray | None = None,
             region: Region | None = None, edge_margin=90.0,
             edge_strength=2600.0, extra_damping=0.0, brace=0.0,
             somatic: SomaticState | None = None):
        """Advance one fixed step.

        drive: (2,) px/s^2 acceleration applied by the brain to the body
        brace: 0..1 — wind-up compression (springs stiffen, rest shrinks)
        somatic: optional felt-state modulation (breathing, tension,
                 perch settling, cursor touch) — transient forces only.
        """
        p = self.p
        self.force.fill(0.0)
        self.noise_t += dt
        self.breath_phase += dt * (
            float(somatic.breath_rate) if somatic is not None else 1.9)

        # --- in-flight resize transition -------------------------------
        if self._scale_t < 1.0:
            self._scale_t = min(1.0, self._scale_t + dt / self.RESIZE_DURATION)
            u = self._scale_t
            u = u * u * (3.0 - 2.0 * u)          # smoothstep
            self._rescale_now(
                self._scale_from + (self.size_target - self._scale_from) * u)

        # --- springs ---------------------------------------------------
        si = self.springs[:, 0].astype(int)
        sj = self.springs[:, 1].astype(int)
        rest = self.springs[:, 2] * (1.0 - 0.22 * brace)
        k = self.springs[:, 3] * (1.0 + 0.6 * brace)
        c = self.springs[:, 4]

        # --- somatic modulation (V1.4): breathing & felt tension are
        # transient rest/stiffness factors — canonical baselines are
        # never mutated, so set_scale() round-trips stay exact.
        if somatic is not None:
            tension = float(np.clip(somatic.tension, -0.4, 0.5))
            breath = 1.0 + 0.035 * float(somatic.breath_amp) * \
                math.sin(self.breath_phase)
            rest = rest * np.where(si == 0, breath, 1.0)
            k = k * (1.0 + 0.35 * tension)
            # perch settle: bottom radial spokes shorten so the ring
            # squats softly onto the ledge instead of hovering round
            if somatic.perch_y is not None:
                dy_j = self.pos[sj, 1] - self.pos[0, 1]
                low_spoke = (si == 0) & (dy_j > 0.25 * p.ring_radius)
                deep_spoke = (si == 0) & (dy_j > 0.55 * p.ring_radius)
                rest = np.where(low_spoke, rest * 0.88, rest)
                rest = np.where(deep_spoke, rest * 0.82 / 0.88, rest)

            # directional anticipation (V1.5): rest-length shaping, not
            # raw force — springs are internal so the shape skews without
            # dragging the mass. reach stretches leading spokes, gather
            # shortens trailing spokes (the crouch), elongate stretches
            # the axis of travel. Transient; canonical rests untouched.
            adir = getattr(somatic, "anticipate_dir", None)
            reach = float(np.clip(somatic.anticipate, 0.0, 1.0))
            gather = float(np.clip(somatic.gather, 0.0, 1.0))
            elon = float(np.clip(somatic.elongate, -1.0, 1.0))
            if adir is not None and \
                    (reach > 1e-3 or gather > 1e-3 or abs(elon) > 1e-3):
                dd = np.asarray(adir, dtype=np.float64)
                dn = float(np.linalg.norm(dd))
                spk = si == 0
                if dn > 1e-6 and spk.any():
                    dd /= dn
                    rel_j = self.pos[1:] - self.pos[0]
                    ax_j = (rel_j / np.maximum(
                        np.linalg.norm(rel_j, axis=1), 1e-6)[:, None]) @ dd
                    shape = 1.0 \
                        + 0.28 * reach * np.clip(ax_j, 0.0, 1.0) \
                        - 0.30 * gather * np.clip(-ax_j, 0.0, 1.0) \
                        + 0.30 * elon * ax_j
                    idx = np.nonzero(spk)[0]
                    rest[idx] *= shape[sj[idx] - 1]

            # Regard: a milder version of the same trick, and only while
            # noticing. Internal springs — the silhouette points, the
            # mass does not walk off toward whatever it's looking at.
            # Skipped when anticipation is already shaping the body.
            gdir = getattr(somatic, "gaze_dir", None)
            gshape = float(np.clip(getattr(somatic, "gaze_shape", 0.0),
                                   0.0, 1.0))
            if gdir is not None and gshape > 0.40 and reach < 0.12 and \
                    gather < 0.05 and abs(elon) < 0.05:
                gd = np.asarray(gdir, dtype=np.float64)
                gn = float(np.linalg.norm(gd))
                spk = si == 0
                if gn > 1e-6 and spk.any():
                    gd = gd / gn
                    rel_g = self.pos[1:] - self.pos[0]
                    ax_g = (rel_g / np.maximum(
                        np.linalg.norm(rel_g, axis=1), 1e-6)[:, None]) @ gd
                    shape_g = 1.0 + 0.09 * gshape * ax_g
                    idx = np.nonzero(spk)[0]
                    rest[idx] *= shape_g[sj[idx] - 1]

        dvec = self.pos[sj] - self.pos[si]
        dist = np.linalg.norm(dvec, axis=1)
        safe = np.maximum(dist, 1e-6)
        dirv = dvec / safe[:, None]
        relv = (self.vel[sj] - self.vel[si])
        axial = np.einsum("ij,ij->i", relv, dirv)
        fm = (dist - rest) * k + axial * c          # >0 pulls together
        fvec = dirv * fm[:, None]
        np.add.at(self.force, si, fvec)
        np.add.at(self.force, sj, -fvec)

        # --- cohesion: outers drift back toward the core ---------------
        to_core = self.pos[0] - self.pos[1:]
        dcore = np.linalg.norm(to_core, axis=1)
        dir_core = to_core / np.maximum(dcore, 1e-6)[:, None]
        cf = dir_core * (p.cohesion * (0.55 + dcore / p.ring_radius))[:, None]
        self.force[1:] += cf * self.mass[1:, None]

        # --- directional anticipation (V1.5): center-of-mass lean ------
        # A damped spring to a point ~0.3 ring-radii ahead of the windup
        # origin — bounded, so the creature holds the lean instead of
        # drifting. The ring's shape skew is done via rest-length
        # modulation in the spring pass above (internal, drift-free).
        if somatic is not None:
            adir = getattr(somatic, "anticipate_dir", None)
            reach = float(np.clip(somatic.anticipate, 0.0, 1.0))
            origin = getattr(somatic, "anticipate_origin", None)
            if adir is not None and origin is not None and reach > 1e-3:
                adir = np.asarray(adir, dtype=np.float64)
                an = float(np.linalg.norm(adir))
                if an > 1e-6:
                    d = adir / an
                    rr = p.ring_radius
                    tgt = np.asarray(origin, dtype=np.float64) + \
                        d * (reach * rr * 0.30)
                    err = tgt - self.pos[0]
                    self.force[0] += (err * 60.0 - self.vel[0] * 14.0) * \
                        self.mass[0]

        # --- buoyancy + idle wobble (keeps it alive at rest) -----------
        buoy_scale = float(somatic.buoyancy_scale) \
            if somatic is not None else 1.0
        self.force[:, 1] -= p.buoyancy * buoy_scale * self.mass
        wob_amp = float(np.clip(somatic.breath_amp, 0.4, 1.6)) \
            if somatic is not None else 1.0
        wob = p.wobble * (1.0 + 0.6 * brace) * wob_amp
        s = np.sin(self.noise_t * 1.9 + self.phase)
        t = np.cos(self.noise_t * 1.3 + self.phase * 1.7)
        self.force[:, 0] += wob * s * self.mass
        self.force[:, 1] += wob * t * self.mass

        # --- somatic contact (V1.4): perch ledge support + cursor touch
        self.perched = False
        tact = 0.0
        if somatic is not None:
            if somatic.perch_y is not None:
                py = float(somatic.perch_y)
                # ledge sits below the body -> settle: a mild settle-weight
                # presses the ring down onto the ledge, the soft floor
                # pushes penetrators back up, and the lowered ring splays
                # laterally (squashed-droplet silhouette).
                if 0.0 < py - self.center[1] < p.ring_radius * 2.0:
                    self.perched = True
                    # weight: overcome the remaining buoyancy so the body
                    # genuinely rests ON the surface instead of hovering
                    self.force[:, 1] += p.buoyancy * 2.8 * self.mass
                    floor_y = py - 4.0
                    pen = self.pos[1:, 1] - floor_y
                    sinking = pen > 0.0
                    if np.any(sinking):
                        self.force[1:, 1] -= np.where(
                            sinking, pen * 480.0, 0.0) * self.mass[1:]
                    low = self.pos[1:, 1] > self.pos[0, 1] + \
                        0.10 * p.ring_radius
                    if np.any(low):
                        lat = np.sign(self.pos[1:, 0] - self.pos[0, 0])
                        self.force[1:, 0] += np.where(
                            low, lat * 420.0, 0.0) * self.mass[1:]
            cp = somatic.cursor_pos
            brush = float(np.clip(somatic.cursor_brush, -1.0, 1.0))
            if cp is not None and abs(brush) > 1e-3:
                cp = np.asarray(cp, dtype=np.float64)
                rel = self.pos[1:] - cp[None, :]
                di = np.linalg.norm(rel, axis=1)
                tactile_r = p.ring_radius * 2.4
                near = di < tactile_r
                if np.any(near):
                    wgt = (1.0 - di[near] / tactile_r) ** 2
                    dirv = rel[near] / np.maximum(di[near], 1e-6)[:, None]
                    # brush < 0: particles dimple away from the touch;
                    # brush > 0: the facing ring reaches toward the cursor.
                    f_mag = -brush * 1100.0 * wgt
                    self.force[1:][near] += \
                        dirv * (f_mag * self.mass[1:][near])[:, None]
                    tact = float(np.max(wgt)) * abs(brush)
        self.tactile_strain += (tact - self.tactile_strain) * \
            min(1.0, dt * 6.0)

        # --- behavioral drive ------------------------------------------
        if drive is not None:
            self.force[0] += drive * self.mass[0]
            # outers follow at reduced authority -> natural lag deformation
            self.force[1:] += drive[None, :] * self.mass[1:, None] * 0.55

        # --- region edges ----------------------------------------------
        if region is not None:
            for i in range(self.n):
                fx, fy = region.soft_edge_force(
                    self.pos[i, 0], self.pos[i, 1],
                    self.radius[i] * 0.5, edge_margin, edge_strength)
                self.force[i, 0] += fx * self.mass[i]
                self.force[i, 1] += fy * self.mass[i]

        # --- integrate (semi-implicit Euler, exponential damping) ------
        damp = math.exp(-(p.drag + extra_damping) * dt)
        acc = self.force / self.mass[:, None]
        self.vel = (self.vel + acc * dt) * damp
        spd = np.linalg.norm(self.vel, axis=1)
        over = spd > p.max_speed
        if np.any(over):
            self.vel[over] *= (p.max_speed / spd[over])[:, None]
        self.pos += self.vel * dt

        # --- hard edge projection + bounce ------------------------------
        self.edge_hit = None
        if region is not None:
            for i in range(self.n):
                x, y = self.pos[i]
                r = self.radius[i] * 0.5
                if not region.contains(x, y, r):
                    nx, ny = region.project_inside(x, y, r)
                    # bounce off the axis that moved most
                    if abs(nx - x) > abs(ny - y):
                        self.vel[i, 0] = -self.vel[i, 0] * p.edge_restitution
                        self.vel[i, 1] *= p.edge_friction
                        self.edge_hit = "left" if nx < x else "right"
                    else:
                        self.vel[i, 1] = -self.vel[i, 1] * p.edge_restitution
                        self.vel[i, 0] *= p.edge_friction
                        self.edge_hit = "top" if ny < y else "bottom"
                    self.pos[i] = (nx, ny)

        # --- particle-particle separation -------------------------------
        for i in range(self.n):
            for j in range(i + 1, self.n):
                d = self.pos[j] - self.pos[i]
                dist = np.linalg.norm(d)
                mind = (self.radius[i] + self.radius[j]) * 0.55
                if 1e-6 < dist < mind:
                    nrm = d / dist
                    overlap = (mind - dist) * 0.5
                    w_i = self.mass[j] / (self.mass[i] + self.mass[j])
                    w_j = self.mass[i] / (self.mass[i] + self.mass[j])
                    self.pos[i] -= nrm * overlap * w_i
                    self.pos[j] += nrm * overlap * w_j

        # --- coherence clamp: nobody leaves the body --------------------
        rel = self.pos[1:] - self.pos[0]
        drel = np.linalg.norm(rel, axis=1)
        maxr = p.ring_radius * p.max_stretch
        too_far = drel > maxr
        if np.any(too_far):
            idx = np.nonzero(too_far)[0] + 1
            scale = maxr / drel[too_far]
            self.pos[idx] = self.pos[0] + rel[too_far] * scale[:, None]
            # bleed the excess radial velocity
            n = rel[too_far] / drel[too_far][:, None]
            vr = np.einsum("ij,ij->i", self.vel[idx] - self.vel[0], n)
            out = vr > 0
            if np.any(out):
                self.vel[idx[out]] -= n[out] * vr[out][:, None] * 0.8

        # NaN guard — never emit non-finite state
        if not np.isfinite(self.pos).all() or not np.isfinite(self.vel).all():
            bad = ~np.isfinite(self.pos).all(axis=1)
            self.pos[bad] = self._spawn_center
            self.vel[~np.isfinite(self.vel).all(axis=1)] = 0.0

    def impulse(self, dv, spread=0.45):
        """Impulse velocity change: full on core, jittered on outers."""
        dv = np.asarray(dv, dtype=np.float64)
        self.vel[0] += dv
        jit = self.rng.normal(0.0, spread, (self.n - 1, 2))
        self.vel[1:] += dv[None, :] * (0.55 + jit)
