/**
 * Soft body — a direct port of diffy/sim/body.py.
 *
 * One heavy core and a ring of lighter particles, tied by radial spokes,
 * ring chords, and a few cross springs. Forces are px/s² · mass. Damping
 * is exp(-c·dt), so a fixed 1/120 s step stays well behaved.
 *
 * The desktop tactile pass writes through a NumPy boolean index that does
 * not always land back on the force buffer. This port applies the same
 * formula directly, which is what the somatic tests assert: a negative
 * brush dimples the nearest skin, a positive brush reaches.
 */

import { gauss } from "@/lib/rng";

export type Bounds = {
  left: number;
  top: number;
  right: number;
  bottom: number;
};

export type SomaticState = {
  breathRate: number;
  breathAmp: number;
  tension: number;
  buoyancyScale: number;
  perchY: number | null;
  cursorX: number | null;
  cursorY: number | null;
  cursorBrush: number;
  anticipateX: number;
  anticipateY: number;
  hasDir: boolean;
  originX: number;
  originY: number;
  hasOrigin: boolean;
  anticipate: number;
  gather: number;
  elongate: number;
};

export function neutralSomatic(): SomaticState {
  return {
    breathRate: 1.9,
    breathAmp: 1,
    tension: 0,
    buoyancyScale: 1,
    perchY: null,
    cursorX: null,
    cursorY: null,
    cursorBrush: 0,
    anticipateX: 1,
    anticipateY: 0,
    hasDir: false,
    originX: 0,
    originY: 0,
    hasOrigin: false,
    anticipate: 0,
    gather: 0,
    elongate: 0,
  };
}

export type BodyParams = {
  nOuter: number;
  coreMass: number;
  outerMass: number;
  coreRadius: number;
  ringRadius: number;
  outerRadius: number;
  kRadial: number;
  kRing: number;
  kCross: number;
  cSpring: number;
  cohesion: number;
  drag: number;
  buoyancy: number;
  wobble: number;
  edgeRestitution: number;
  edgeFriction: number;
  maxSpeed: number;
  maxStretch: number;
};

export function defaultParams(): BodyParams {
  return {
    nOuter: 12,
    coreMass: 2.4,
    outerMass: 1,
    coreRadius: 30,
    ringRadius: 52,
    outerRadius: 22,
    kRadial: 340,
    kRing: 210,
    kCross: 90,
    cSpring: 16,
    cohesion: 60,
    drag: 0.9,
    buoyancy: 26,
    wobble: 8,
    edgeRestitution: 0.55,
    edgeFriction: 0.82,
    maxSpeed: 1100,
    maxStretch: 2.1,
  };
}

function clamp(value: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, value));
}

export class SoftBody {
  static readonly SIZE_MIN = 0.35;
  static readonly SIZE_MAX = 3;
  static readonly RESIZE_DURATION = 0.28;

  readonly params: BodyParams;
  readonly n: number;
  readonly pos: Float64Array;
  readonly vel: Float64Array;
  readonly radius: Float64Array;
  readonly mass: Float64Array;

  breathPhase = 0;
  tactileStrain = 0;
  perched = false;
  sizeScale = 1;
  sizeTarget = 1;

  private readonly base: BodyParams;
  private readonly rand: () => number;
  private readonly phase: Float64Array;
  private readonly force: Float64Array;
  private readonly si: Int16Array;
  private readonly sj: Int16Array;
  private readonly rest0: Float64Array;
  private readonly k0: Float64Array;
  private readonly c0: Float64Array;
  private readonly springCount: number;
  private noiseT = 0;
  private spawnX: number;
  private spawnY: number;
  private appliedScale = 1;
  private scaleFrom = 1;
  private scaleT = 1;

  constructor(centerX: number, centerY: number, rand: () => number, params?: BodyParams) {
    this.rand = rand;
    this.base = params ?? defaultParams();
    this.params = { ...this.base };
    this.n = this.params.nOuter + 1;
    this.spawnX = centerX;
    this.spawnY = centerY;

    this.pos = new Float64Array(this.n * 2);
    this.vel = new Float64Array(this.n * 2);
    this.force = new Float64Array(this.n * 2);
    this.mass = new Float64Array(this.n);
    this.radius = new Float64Array(this.n);
    this.phase = new Float64Array(this.n);

    this.mass.fill(this.params.outerMass);
    this.mass[0] = this.params.coreMass;
    this.radius.fill(this.params.outerRadius);
    this.radius[0] = this.params.coreRadius;

    this.pos[0] = centerX;
    this.pos[1] = centerY;
    for (let i = 0; i < this.n; i++) this.phase[i] = rand() * Math.PI * 2;
    for (let i = 1; i < this.n; i++) {
      const angle = (i - 1) * 2 * Math.PI / this.params.nOuter;
      const radius = this.params.ringRadius * (0.94 + rand() * 0.12);
      this.pos[i * 2] = centerX + radius * Math.cos(angle) + (rand() * 8 - 4);
      this.pos[i * 2 + 1] = centerY + radius * Math.sin(angle) + (rand() * 8 - 4);
    }

    const springs: number[][] = [];
    const chord = 2 * this.params.ringRadius * Math.sin(Math.PI / this.params.nOuter);
    for (let i = 1; i < this.n; i++) {
      springs.push([0, i, this.params.ringRadius, this.params.kRadial, this.params.cSpring]);
      const next = 1 + (i % this.params.nOuter);
      springs.push([i, next, chord, this.params.kRing, this.params.cSpring]);
      const opposite = i + Math.floor(this.params.nOuter / 2);
      if (opposite < this.n) {
        springs.push([
          i,
          opposite,
          2 * this.params.ringRadius,
          this.params.kCross,
          this.params.cSpring,
        ]);
      }
    }
    this.springCount = springs.length;
    this.si = new Int16Array(this.springCount);
    this.sj = new Int16Array(this.springCount);
    this.rest0 = new Float64Array(this.springCount);
    this.k0 = new Float64Array(this.springCount);
    this.c0 = new Float64Array(this.springCount);
    for (let s = 0; s < this.springCount; s++) {
      const row = springs[s];
      this.si[s] = row[0];
      this.sj[s] = row[1];
      this.rest0[s] = row[2];
      this.k0[s] = row[3];
      this.c0[s] = row[4];
    }
  }

  center(): { x: number; y: number } {
    let x = 0;
    let y = 0;
    for (let i = 0; i < this.n; i++) {
      x += this.pos[i * 2];
      y += this.pos[i * 2 + 1];
    }
    return { x: x / this.n, y: y / this.n };
  }

  coreSpeed(): number {
    return Math.hypot(this.vel[0], this.vel[1]);
  }

  deformation(): number {
    const ring = this.params.ringRadius;
    let total = 0;
    for (let i = 1; i < this.n; i++) {
      const d = Math.hypot(this.pos[i * 2] - this.pos[0], this.pos[i * 2 + 1] - this.pos[1]);
      total += Math.abs(d - ring);
    }
    return total / (this.n - 1) / ring;
  }

  setScale(target: number, instant = false): void {
    if (!Number.isFinite(target)) return;
    target = clamp(target, SoftBody.SIZE_MIN, SoftBody.SIZE_MAX);
    if (instant) {
      this.scaleFrom = target;
      this.sizeTarget = target;
      this.scaleT = 1;
      this.rescaleNow(target);
      return;
    }
    if (this.scaleT >= 1 && Math.abs(target - this.sizeTarget) < 1e-4) return;
    this.scaleFrom = this.appliedScale;
    this.sizeTarget = target;
    this.scaleT = 0;
  }

  impulse(dvx: number, dvy: number, spread = 0.45): void {
    this.vel[0] += dvx;
    this.vel[1] += dvy;
    for (let i = 1; i < this.n; i++) {
      this.vel[i * 2] += dvx * (0.55 + gauss(this.rand) * spread);
      this.vel[i * 2 + 1] += dvy * (0.55 + gauss(this.rand) * spread);
    }
  }

  step(
    dt: number,
    driveX = 0,
    driveY = 0,
    bounds: Bounds | null = null,
    extraDamping = 0,
    brace = 0,
    somatic: SomaticState | null = null,
    edgeMargin = 90,
    edgeStrength = 2600,
  ): void {
    const p = this.params;
    this.force.fill(0);
    this.noiseT += dt;
    this.breathPhase += dt * (somatic ? somatic.breathRate : 1.9);

    if (this.scaleT < 1) {
      this.scaleT = Math.min(1, this.scaleT + dt / SoftBody.RESIZE_DURATION);
      const u = this.scaleT;
      const smooth = u * u * (3 - 2 * u);
      this.rescaleNow(this.scaleFrom + (this.sizeTarget - this.scaleFrom) * smooth);
    }

    const tension = somatic ? clamp(somatic.tension, -0.4, 0.5) : 0;
    const breath = somatic ? 1 + 0.035 * somatic.breathAmp * Math.sin(this.breathPhase) : 1;
    const reach = somatic ? clamp(somatic.anticipate, 0, 1) : 0;
    const gather = somatic ? clamp(somatic.gather, 0, 1) : 0;
    const elongate = somatic ? clamp(somatic.elongate, -1, 1) : 0;
    let dirX = 0;
    let dirY = 0;
    let hasDir = false;
    if (somatic?.hasDir && (reach > 1e-3 || gather > 1e-3 || Math.abs(elongate) > 1e-3)) {
      const mag = Math.hypot(somatic.anticipateX, somatic.anticipateY);
      if (mag > 1e-6) {
        dirX = somatic.anticipateX / mag;
        dirY = somatic.anticipateY / mag;
        hasDir = true;
      }
    }

    for (let s = 0; s < this.springCount; s++) {
      const i = this.si[s];
      const j = this.sj[s];
      let rest = this.rest0[s] * this.appliedScale * (1 - 0.22 * brace);
      let k = this.k0[s] * (1 + 0.6 * brace);
      if (somatic) {
        if (i === 0) rest *= breath;
        k *= 1 + 0.35 * tension;
        if (somatic.perchY != null && i === 0) {
          const dy = this.pos[j * 2 + 1] - this.pos[1];
          if (dy > 0.55 * p.ringRadius) rest *= 0.82;
          else if (dy > 0.25 * p.ringRadius) rest *= 0.88;
        }
        if (hasDir && i === 0) {
          const rx = this.pos[j * 2] - this.pos[0];
          const ry = this.pos[j * 2 + 1] - this.pos[1];
          const rn = Math.hypot(rx, ry) || 1e-6;
          const axialShape = (rx / rn) * dirX + (ry / rn) * dirY;
          const shape =
            1 +
            0.28 * reach * clamp(axialShape, 0, 1) -
            0.3 * gather * clamp(-axialShape, 0, 1) +
            0.3 * elongate * axialShape;
          rest *= shape;
        }
      }
      const dx = this.pos[j * 2] - this.pos[i * 2];
      const dy = this.pos[j * 2 + 1] - this.pos[i * 2 + 1];
      const dist = Math.hypot(dx, dy);
      const safe = Math.max(dist, 1e-6);
      const ux = dx / safe;
      const uy = dy / safe;
      const rvx = this.vel[j * 2] - this.vel[i * 2];
      const rvy = this.vel[j * 2 + 1] - this.vel[i * 2 + 1];
      const axial = rvx * ux + rvy * uy;
      const fm = (dist - rest) * k + axial * this.c0[s];
      const fx = ux * fm;
      const fy = uy * fm;
      this.force[i * 2] += fx;
      this.force[i * 2 + 1] += fy;
      this.force[j * 2] -= fx;
      this.force[j * 2 + 1] -= fy;
    }

    for (let i = 1; i < this.n; i++) {
      const dx = this.pos[0] - this.pos[i * 2];
      const dy = this.pos[1] - this.pos[i * 2 + 1];
      const dist = Math.hypot(dx, dy);
      const inv = 1 / Math.max(dist, 1e-6);
      const gain = p.cohesion * (0.55 + dist / p.ringRadius);
      this.force[i * 2] += dx * inv * gain * this.mass[i];
      this.force[i * 2 + 1] += dy * inv * gain * this.mass[i];
    }

    if (somatic?.hasDir && somatic.hasOrigin && reach > 1e-3) {
      const mag = Math.hypot(somatic.anticipateX, somatic.anticipateY);
      if (mag > 1e-6) {
        const dx = somatic.anticipateX / mag;
        const dy = somatic.anticipateY / mag;
        const targetX = somatic.originX + dx * (reach * p.ringRadius * 0.3);
        const targetY = somatic.originY + dy * (reach * p.ringRadius * 0.3);
        const errX = targetX - this.pos[0];
        const errY = targetY - this.pos[1];
        this.force[0] += (errX * 60 - this.vel[0] * 14) * this.mass[0];
        this.force[1] += (errY * 60 - this.vel[1] * 14) * this.mass[0];
      }
    }

    const buoy = (somatic ? somatic.buoyancyScale : 1) * p.buoyancy;
    const wobAmp = somatic ? clamp(somatic.breathAmp, 0.4, 1.6) : 1;
    const wobble = p.wobble * (1 + 0.6 * brace) * wobAmp;
    for (let i = 0; i < this.n; i++) {
      this.force[i * 2 + 1] -= buoy * this.mass[i];
      const s = Math.sin(this.noiseT * 1.9 + this.phase[i]);
      const t = Math.cos(this.noiseT * 1.3 + this.phase[i] * 1.7);
      this.force[i * 2] += wobble * s * this.mass[i];
      this.force[i * 2 + 1] += wobble * t * this.mass[i];
    }

    this.perched = false;
    let tact = 0;
    if (somatic) {
      if (somatic.perchY != null) {
        const ledge = somatic.perchY;
        const c = this.center();
        if (ledge - c.y > 0 && ledge - c.y < p.ringRadius * 2) {
          this.perched = true;
          const floorY = ledge - 4;
          for (let i = 0; i < this.n; i++) {
            this.force[i * 2 + 1] += p.buoyancy * 2.8 * this.mass[i];
          }
          for (let i = 1; i < this.n; i++) {
            const pen = this.pos[i * 2 + 1] - floorY;
            if (pen > 0) this.force[i * 2 + 1] -= pen * 480 * this.mass[i];
            if (this.pos[i * 2 + 1] > this.pos[1] + 0.1 * p.ringRadius) {
              const lat = Math.sign(this.pos[i * 2] - this.pos[0]) || 0;
              this.force[i * 2] += lat * 420 * this.mass[i];
            }
          }
        }
      }
      const brush = clamp(somatic.cursorBrush, -1, 1);
      if (somatic.cursorX != null && somatic.cursorY != null && Math.abs(brush) > 1e-3) {
        const tactileR = p.ringRadius * 2.4;
        for (let i = 1; i < this.n; i++) {
          const dx = this.pos[i * 2] - somatic.cursorX;
          const dy = this.pos[i * 2 + 1] - somatic.cursorY;
          const dist = Math.hypot(dx, dy);
          if (dist < tactileR) {
            const weight = (1 - dist / tactileR) ** 2;
            const inv = 1 / Math.max(dist, 1e-6);
            const magnitude = -brush * 1100 * weight;
            this.force[i * 2] += dx * inv * magnitude * this.mass[i];
            this.force[i * 2 + 1] += dy * inv * magnitude * this.mass[i];
            tact = Math.max(tact, weight * Math.abs(brush));
          }
        }
      }
    }
    this.tactileStrain += (tact - this.tactileStrain) * Math.min(1, dt * 6);

    if (driveX !== 0 || driveY !== 0) {
      this.force[0] += driveX * this.mass[0];
      this.force[1] += driveY * this.mass[0];
      for (let i = 1; i < this.n; i++) {
        this.force[i * 2] += driveX * this.mass[i] * 0.55;
        this.force[i * 2 + 1] += driveY * this.mass[i] * 0.55;
      }
    }

    if (bounds) {
      for (let i = 0; i < this.n; i++) {
        const [fx, fy] = softEdge(
          this.pos[i * 2],
          this.pos[i * 2 + 1],
          this.radius[i] * 0.5,
          edgeMargin,
          edgeStrength,
          bounds,
        );
        this.force[i * 2] += fx * this.mass[i];
        this.force[i * 2 + 1] += fy * this.mass[i];
      }
    }

    const damp = Math.exp(-(p.drag + extraDamping) * dt);
    for (let i = 0; i < this.n; i++) {
      const ax = this.force[i * 2] / this.mass[i];
      const ay = this.force[i * 2 + 1] / this.mass[i];
      let vx = (this.vel[i * 2] + ax * dt) * damp;
      let vy = (this.vel[i * 2 + 1] + ay * dt) * damp;
      const speed = Math.hypot(vx, vy);
      if (speed > p.maxSpeed) {
        const scale = p.maxSpeed / speed;
        vx *= scale;
        vy *= scale;
      }
      this.vel[i * 2] = vx;
      this.vel[i * 2 + 1] = vy;
      this.pos[i * 2] += vx * dt;
      this.pos[i * 2 + 1] += vy * dt;
    }

    if (bounds) {
      for (let i = 0; i < this.n; i++) {
        const x = this.pos[i * 2];
        const y = this.pos[i * 2 + 1];
        const r = this.radius[i] * 0.5;
        if (x >= bounds.left + r && x < bounds.right - r && y >= bounds.top + r && y < bounds.bottom - r) {
          continue;
        }
        const nx = clamp(x, bounds.left + r, bounds.right - r);
        const ny = clamp(y, bounds.top + r, bounds.bottom - r);
        if (Math.abs(nx - x) > Math.abs(ny - y)) {
          this.vel[i * 2] = -this.vel[i * 2] * p.edgeRestitution;
          this.vel[i * 2 + 1] *= p.edgeFriction;
        } else {
          this.vel[i * 2 + 1] = -this.vel[i * 2 + 1] * p.edgeRestitution;
          this.vel[i * 2] *= p.edgeFriction;
        }
        this.pos[i * 2] = nx;
        this.pos[i * 2 + 1] = ny;
      }
    }

    for (let i = 0; i < this.n; i++) {
      for (let j = i + 1; j < this.n; j++) {
        const dx = this.pos[j * 2] - this.pos[i * 2];
        const dy = this.pos[j * 2 + 1] - this.pos[i * 2 + 1];
        const dist = Math.hypot(dx, dy);
        const minDist = (this.radius[i] + this.radius[j]) * 0.55;
        if (dist > 1e-6 && dist < minDist) {
          const ux = dx / dist;
          const uy = dy / dist;
          const overlap = (minDist - dist) * 0.5;
          const wi = this.mass[j] / (this.mass[i] + this.mass[j]);
          const wj = this.mass[i] / (this.mass[i] + this.mass[j]);
          this.pos[i * 2] -= ux * overlap * wi;
          this.pos[i * 2 + 1] -= uy * overlap * wi;
          this.pos[j * 2] += ux * overlap * wj;
          this.pos[j * 2 + 1] += uy * overlap * wj;
        }
      }
    }

    const maxR = p.ringRadius * p.maxStretch;
    for (let i = 1; i < this.n; i++) {
      const rx = this.pos[i * 2] - this.pos[0];
      const ry = this.pos[i * 2 + 1] - this.pos[1];
      const dist = Math.hypot(rx, ry);
      if (dist > maxR) {
        const scale = maxR / dist;
        this.pos[i * 2] = this.pos[0] + rx * scale;
        this.pos[i * 2 + 1] = this.pos[1] + ry * scale;
        const nx = rx / dist;
        const ny = ry / dist;
        const vr = (this.vel[i * 2] - this.vel[0]) * nx + (this.vel[i * 2 + 1] - this.vel[1]) * ny;
        if (vr > 0) {
          this.vel[i * 2] -= nx * vr * 0.8;
          this.vel[i * 2 + 1] -= ny * vr * 0.8;
        }
      }
    }

    for (let i = 0; i < this.n; i++) {
      const x = this.pos[i * 2];
      const y = this.pos[i * 2 + 1];
      const vx = this.vel[i * 2];
      const vy = this.vel[i * 2 + 1];
      if (!Number.isFinite(x) || !Number.isFinite(y)) {
        this.pos[i * 2] = this.spawnX;
        this.pos[i * 2 + 1] = this.spawnY;
      }
      if (!Number.isFinite(vx) || !Number.isFinite(vy)) {
        this.vel[i * 2] = 0;
        this.vel[i * 2 + 1] = 0;
      }
    }
  }

  private rescaleNow(scale: number): void {
    const ratio = scale / this.appliedScale;
    if (Math.abs(ratio - 1) > 1e-9) {
      const c = this.center();
      let vx = 0;
      let vy = 0;
      for (let i = 0; i < this.n; i++) {
        vx += this.vel[i * 2];
        vy += this.vel[i * 2 + 1];
      }
      vx /= this.n;
      vy /= this.n;
      for (let i = 0; i < this.n; i++) {
        this.pos[i * 2] = c.x + (this.pos[i * 2] - c.x) * ratio;
        this.pos[i * 2 + 1] = c.y + (this.pos[i * 2 + 1] - c.y) * ratio;
        this.vel[i * 2] = vx + (this.vel[i * 2] - vx) * ratio;
        this.vel[i * 2 + 1] = vy + (this.vel[i * 2 + 1] - vy) * ratio;
      }
    }
    this.appliedScale = scale;
    this.sizeScale = scale;
    this.params.ringRadius = this.base.ringRadius * scale;
    this.params.coreRadius = this.base.coreRadius * scale;
    this.params.outerRadius = this.base.outerRadius * scale;
    this.radius[0] = this.params.coreRadius;
    for (let i = 1; i < this.n; i++) this.radius[i] = this.params.outerRadius;
  }
}

function softEdge(
  x: number,
  y: number,
  radius: number,
  margin: number,
  strength: number,
  bounds: Bounds,
): [number, number] {
  const m = margin + radius;
  let fx = 0;
  let fy = 0;
  const edges: Array<[number, number, number]> = [
    [x - bounds.left, -1, 0],
    [bounds.right - x, 1, 0],
    [y - bounds.top, 0, -1],
    [bounds.bottom - y, 0, 1],
  ];
  for (const [distance, nx, ny] of edges) {
    if (distance < m) {
      const push = (m - Math.max(distance, 0)) / m;
      const force = strength * push * push;
      fx += -nx * force;
      fy += -ny * force;
    }
  }
  return [fx, fy];
}
