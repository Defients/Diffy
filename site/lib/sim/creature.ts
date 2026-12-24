/**
 * Browser behavior for the terrarium.
 *
 * The body is the desktop soft body. What lives here is a smaller director:
 * the four personality presets, pet / poke / drag / beckon / swirl, a scare
 * reflex, and idle wandering. It does not roam a Windows desktop, read
 * windows, or talk to a model.
 */

import { mulberry32 } from "@/lib/rng";
import {
  PERSONALITIES,
  type Personality,
  type PersonalityId,
} from "@/lib/personalities";
import { SoftBody, neutralSomatic, type Bounds, type SomaticState } from "@/lib/sim/body";

export type CreatureEventType = "pet" | "poke" | "drag" | "release" | "beckon" | "swirl" | "scare" | "wander";

export type CreatureEvent = { type: CreatureEventType };

export type CreatureSnapshot = {
  pos: Float64Array;
  radius: Float64Array;
  n: number;
  centerX: number;
  centerY: number;
  velX: number;
  velY: number;
  speed: number;
  deform: number;
  breathPhase: number;
  lookX: number;
  lookY: number;
  interest: number;
  tactile: number;
  energy: number;
  arousal: number;
  engagement: number;
  scale: number;
  ringRadius: number;
  sparkle: number;
  petting: boolean;
  dragging: boolean;
};

const STEP = 1 / 120;

export class Creature {
  readonly body: SoftBody;
  personalityId: PersonalityId = "playful";
  reducedMotion = false;
  demo = false;
  w: number;
  h: number;

  private readonly rand: () => number;
  private readonly events: CreatureEvent[] = [];
  private bounds: Bounds;
  private size = 1;
  private placed = true;

  private external = { x: 0, y: 0, down: false, inside: false, seen: false };
  private pointerQueue: typeof this.external[] = [];
  private px = 0;
  private py = 0;
  private pvx = 0;
  private pvy = 0;
  private down = false;
  private inside = false;
  private hasSample = false;

  private pressedOnBody = false;
  private downX = 0;
  private downY = 0;
  private downAt = 0;
  private hold = 0;
  private dragging = false;
  private petting = false;
  private petLatched = false;

  private beckon: { x: number; y: number } | null = null;
  private wander: { x: number; y: number } | null = null;
  private wanderLeft = 0;
  private untilWander: number;

  private flinch = 0;
  private follow = 0;
  private lastPoke = -10;
  private lastScare = -10;
  private lastSwirl = -10;

  private swirl = 0;
  private swirlAge = 0;
  private lastAngle = 0;
  private hasAngle = false;
  private spinT = 0;
  private spinSign = 1;
  private spinX = 0;
  private spinY = 0;
  private spinR = 40;

  private energy: number;
  private arousal: number;
  private comfort: number;
  private engagement: number;
  private lookX = 0;
  private lookY = -0.2;
  private time = 0;

  private demoT = 0;
  private demoHandX = 0;
  private demoHandY = 0;
  private script: { kind: "pet" | "drag"; t: number } | null = null;
  private dragTarget = { x: 0, y: 0 };
  private onDemo: ((active: boolean) => void) | null = null;

  constructor(width: number, height: number, seed = 7) {
    this.w = Math.max(80, width);
    this.h = Math.max(80, height);
    this.rand = mulberry32(seed);
    this.bounds = inset(this.w, this.h);
    const home = this.homePoint();
    this.body = new SoftBody(home.x, home.y, this.rand);
    const p = this.personality;
    this.untilWander = p.maneuverCooldown * 0.22;
    this.energy = 0.32 + 0.64 * p.activity;
    this.arousal = 0.1 + 0.55 * p.expressiveness;
    this.comfort = 0.62 - 0.35 * p.shyness;
    this.engagement = 0.15 + 0.3 * p.curiosity;
    this.demoHandX = home.x;
    this.demoHandY = home.y;
  }

  get personality(): Personality {
    return PERSONALITIES[this.personalityId];
  }

  setPersonality(id: PersonalityId): void {
    if (this.personalityId === id) return;
    this.personalityId = id;
    this.wander = null;
    this.untilWander = Math.min(this.untilWander, this.personality.maneuverCooldown * 0.2);
  }

  setReducedMotion(on: boolean): void {
    if (this.reducedMotion === on) return;
    this.reducedMotion = on;
    if (on) {
      this.wander = null;
      this.spinT = 0;
    }
  }

  setSize(scale: number): void {
    if (!Number.isFinite(scale)) return;
    this.size = clamp(scale, 0.5, 2);
    this.body.setScale(this.size, false);
  }

  setDemoListener(listener: ((active: boolean) => void) | null): void {
    this.onDemo = listener;
  }

  resize(width: number, height: number): void {
    if (!Number.isFinite(width) || !Number.isFinite(height)) return;
    const previousW = this.w, previousH = this.h;
    const changed = Math.abs(width - this.w) > 1 || Math.abs(height - this.h) > 1;
    const center = changed ? this.center() : null;
    if (changed) this.cancelInteraction();
    this.w = Math.max(80, width);
    this.h = Math.max(80, height);
    this.bounds = inset(this.w, this.h);
    if (center) {
      // Translate the existing anatomy; never squeeze particle coordinates into
      // the new aspect ratio. The UI fits its uniform scale separately.
      const margin = Math.min(Math.min(this.w, this.h) * 0.4, this.body.params.ringRadius * 1.6 + 20);
      const x = clamp(center.x / previousW * this.w, margin, this.w - margin);
      const y = clamp(center.y / previousH * this.h, margin, this.h - margin);
      for (let i = 0; i < this.body.n; i++) {
        this.body.pos[i * 2] += x - center.x;
        this.body.pos[i * 2 + 1] += y - center.y;
      }
      if (this.beckon) this.beckon = { x: this.beckon.x / previousW * this.w, y: this.beckon.y / previousH * this.h };
      if (this.wander) this.wander = { x: this.wander.x / previousW * this.w, y: this.wander.y / previousH * this.h };
      this.spinX = this.spinX / previousW * this.w;
      this.spinY = this.spinY / previousH * this.h;
      this.demoHandX = x;
      this.demoHandY = y;
    }
    if (!this.placed) {
      const home = this.homePoint();
      this.body.pos[0] = home.x;
      this.body.pos[1] = home.y;
      this.placed = true;
    }
  }

  setPointer(x: number, y: number, down: boolean, inside: boolean): void {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    if (this.demo && down && !this.external.down) this.stopDemo();
    if (down && this.script) this.script = null;
    const next = { x: clamp(x, -this.w, this.w * 2), y: clamp(y, -this.h, this.h * 2), down, inside, seen: true };
    // Preserve press/release edges even when a complete tap lands between frames.
    if (down !== this.external.down) {
      if (this.pointerQueue.length >= 32) this.cancelInteraction();
      this.pointerQueue.push(next);
    }
    this.external = next;
  }

  clearPointer(): void {
    // A captured release may be followed by pointerleave before the next step.
    // Preserve that release edge so the body can finish and announce its gesture.
    if (this.external.down) this.cancelInteraction();
    else this.external = { ...this.external, inside: false };
  }

  cancelInteraction(): void {
    this.external = { ...this.external, down: false, inside: false };
    this.pointerQueue.length = 0;
    this.down = false;
    this.inside = false;
    this.hasSample = false;
    this.pressedOnBody = false;
    this.dragging = false;
    this.petting = false;
    this.petLatched = false;
    this.hold = 0;
    this.hasAngle = false;
    this.swirl = 0;
    this.script = null;
  }

  startDemo(): void {
    this.script = null;
    this.demo = true;
    this.demoT = 0;
    const c = this.body.center();
    this.demoHandX = c.x + this.body.params.ringRadius * 1.8;
    this.demoHandY = c.y;
    this.px = this.demoHandX;
    this.py = this.demoHandY;
    this.pvx = 0;
    this.pvy = 0;
    this.hasSample = true;
    this.onDemo?.(true);
  }

  stopDemo(): void {
    if (!this.demo) return;
    this.demo = false;
    this.onDemo?.(false);
  }

  playPet(): void {
    this.stopDemo();
    this.cancelInteraction();
    const c = this.body.center();
    this.demoHandX = c.x + this.body.params.ringRadius * 0.45;
    this.demoHandY = c.y;
    this.px = this.demoHandX;
    this.py = this.demoHandY;
    this.pvx = 0;
    this.pvy = 0;
    this.hasSample = true;
    this.script = { kind: "pet", t: 0 };
  }

  playPoke(): void {
    this.stopDemo();
    this.script = null;
    const c = this.body.center();
    this.pokeAt(c.x + 8, c.y);
  }

  playDrag(): void {
    this.stopDemo();
    this.cancelInteraction();
    const c = this.center();
    this.demoHandX = c.x;
    this.demoHandY = c.y;
    this.px = c.x; this.py = c.y;
    this.hasSample = true;
    this.dragTarget = { x: this.w * (c.x < this.w * 0.5 ? 0.8 : 0.2), y: this.h * 0.42 };
    this.script = { kind: "drag", t: 0 };
  }

  playBeckon(): void {
    this.stopDemo();
    const c = this.body.center();
    const x = c.x < this.w * 0.5 ? this.w * 0.78 : this.w * 0.22;
    const y = this.h * 0.62;
    this.beckonTo(x, y);
  }

  playNudge(x: number, y: number): void {
    this.stopDemo();
    const mag = (160 + 80 * this.personality.expressiveness) * (this.reducedMotion ? 0.45 : 1);
    this.body.impulse(x * mag, y * mag, 0.25);
    this.flinch = 0.12;
  }

  playSwirl(): void {
    this.stopDemo();
    this.beginSpin(1);
    this.events.push({ type: "swirl" });
  }

  beckonTo(x: number, y: number): void {
    this.beckon = {
      x: clamp(x, 36, this.w - 36),
      y: clamp(y, 36, this.h - 36),
    };
    this.wander = null;
    this.events.push({ type: "beckon" });
  }

  reset(): void {
    this.stopDemo();
    this.cancelInteraction();
    this.events.length = 0;
    this.script = null;
    const home = this.homePoint();
    const next = new SoftBody(home.x, home.y, this.rand);
    this.body.setScale(1, true);
    this.body.pos.set(next.pos);
    this.body.vel.fill(0);
    this.body.setScale(this.size, true);
    this.beckon = null;
    this.wander = null;
    this.dragging = false;
    this.petting = false;
    this.petLatched = false;
    this.spinT = 0;
    this.flinch = 0;
    this.follow = 0;
    this.hold = 0;
    this.untilWander = this.personality.maneuverCooldown * 0.35;
  }

  consumeEvents(): CreatureEvent[] {
    return this.events.splice(0, this.events.length);
  }

  center(): { x: number; y: number } {
    return this.body.center();
  }

  step(dt: number): void {
    if (!Number.isFinite(dt) || dt <= 0) return;
    dt = Math.min(dt, 0.05);
    const steps = Math.min(8, Math.max(1, Math.round(dt / STEP)));
    const h = dt / steps;
    for (let i = 0; i < steps; i++) this.stepOnce(Math.min(h, 0.05));
  }

  snapshot(): CreatureSnapshot {
    const c = this.body.center();
    return {
      pos: this.body.pos,
      radius: this.body.radius,
      n: this.body.n,
      centerX: c.x,
      centerY: c.y,
      velX: this.body.vel[0],
      velY: this.body.vel[1],
      speed: this.body.coreSpeed(),
      deform: this.body.deformation(),
      breathPhase: this.body.breathPhase,
      lookX: this.lookX,
      lookY: this.lookY,
      interest: clamp(this.engagement, 0, 1),
      tactile: this.body.tactileStrain,
      energy: this.energy,
      arousal: this.arousal,
      engagement: this.engagement,
      scale: this.body.sizeScale,
      ringRadius: this.body.params.ringRadius,
      sparkle: clamp(this.spinT / 1.4, 0, 1),
      petting: this.petting,
      dragging: this.dragging,
    };
  }

  private stepOnce(dt: number): void {
    this.time += dt;
    this.applyPointer(dt);
    this.resolveGesture(dt);
    this.approachFeelings(dt);
    const drive = this.direct(dt);
    const somatic = this.somatic(drive.brush, drive.dirX, drive.dirY, drive.reaching);
    const margin = Math.min(72, Math.min(this.w, this.h) * 0.12);
    this.body.step(dt, drive.x, drive.y, this.bounds, drive.damp, drive.brace, somatic, margin, 2400);
    this.easeLook(dt, drive.dirX, drive.dirY);
  }

  private applyPointer(dt: number): void {
    const sample = this.pointerQueue.shift() ?? this.external;
    let x = sample.x;
    let y = sample.y;
    let down = sample.down;
    let inside = sample.seen && sample.inside;
    const virtual = this.virtualPointer(dt);
    if (virtual) {
      x = virtual.x;
      y = virtual.y;
      down = virtual.down;
      inside = virtual.inside;
    }
    if (!this.hasSample) {
      this.px = x;
      this.py = y;
      this.pvx = 0;
      this.pvy = 0;
      this.hasSample = true;
    } else {
      this.pvx = (x - this.px) / dt;
      this.pvy = (y - this.py) / dt;
      this.px = x;
      this.py = y;
    }
    const wasDown = this.down;
    this.down = down;
    this.inside = inside;
    const justDown = down && !wasDown;
    const justUp = !down && wasDown;
    const c = this.body.center();
    const onBody = inside && Math.hypot(x - c.x, y - c.y) < this.hitRadius();

    if (justDown) {
      this.pressedOnBody = onBody;
      this.downX = x;
      this.downY = y;
      this.downAt = this.time;
      this.dragging = false;
    }
    const pulled = Math.hypot(x - this.downX, y - this.downY);
    if (down && this.pressedOnBody && pulled > 18) {
      if (!this.dragging) this.events.push({ type: "drag" });
      this.dragging = true;
      this.petting = false;
      this.hold = 0;
    }
    if (justUp) {
      const moved = Math.hypot(x - this.downX, y - this.downY);
      const held = this.time - this.downAt;
      if (this.dragging) this.events.push({ type: "release" });
      else if (inside && this.pressedOnBody && this.hold < 0.42 && moved < 16 && held < 0.38) {
        this.pokeAt(x, y);
      } else if (!this.pressedOnBody && moved < 14 && inside) {
        this.beckonTo(x, y);
      }
      this.dragging = false;
      this.pressedOnBody = false;
      this.hold = 0;
    }
  }

  private resolveGesture(dt: number): void {
    const speed = Math.hypot(this.pvx, this.pvy);
    const c = this.body.center();
    const dist = Math.hypot(this.px - c.x, this.py - c.y);
    const onSkin = this.inside && dist < this.hitRadius();

    if (this.down && this.pressedOnBody && onSkin && !this.dragging && speed < 120) this.hold += dt;
    else if (!this.script) this.hold = Math.max(0, this.hold - dt * 2);

    const wasPetting = this.petting;
    this.petting = this.hold > 0.46 && this.down && onSkin && !this.dragging;
    if (this.petting && !this.petLatched) {
      this.events.push({ type: "pet" });
      this.petLatched = true;
    }
    if (!this.petting && wasPetting) this.petLatched = false;

    this.trackSwirl(dist, speed, dt);

    const scareR = this.scareRadius();
    if (
      !this.down &&
      !this.dragging &&
      !this.petting &&
      this.inside &&
      speed > 760 &&
      dist < scareR &&
      this.time - this.lastScare > 0.55
    ) {
      this.lastScare = this.time;
      const dx = c.x - this.px;
      const dy = c.y - this.py;
      const mag = Math.hypot(dx, dy) || 1;
      const impulse = (210 + 230 * this.personality.shyness) * (this.reducedMotion ? 0.45 : 1);
      this.body.impulse((dx / mag) * impulse, (dy / mag) * impulse, 0.4);
      this.flinch = 0.22;
      this.wander = null;
      this.beckon = null;
      this.events.push({ type: "scare" });
    }

    if (this.flinch > 0) this.flinch = Math.max(0, this.flinch - dt);
    if (this.follow > 0) this.follow = Math.max(0, this.follow - dt);
    if (this.spinT > 0) this.spinT = Math.max(0, this.spinT - dt);
  }

  private direct(dt: number): { x: number; y: number; damp: number; brace: number; brush: number; dirX: number; dirY: number; reaching: boolean } {
    const p = this.personality;
    const c = this.body.center();
    const coreX = this.body.pos[0];
    const coreY = this.body.pos[1];
    let x = 0;
    let y = 0;
    let damp = 0;
    let brush = 0;
    let dirX = 0;
    let dirY = 0;
    let reaching = false;

    if (this.dragging) {
      x = (this.px - coreX) * 15;
      y = (this.py - coreY) * 15;
      damp = 1.7;
      brush = -0.7;
      dirX = this.px - c.x;
      dirY = this.py - c.y;
      reaching = true;
    } else if (this.petting) {
      x = (this.px - c.x) * 1.1;
      y = (this.py - c.y) * 1.1;
      brush = 0.82;
      dirX = this.px - c.x;
      dirY = this.py - c.y;
      reaching = true;
      this.wander = null;
    } else {
      const dist = Math.hypot(this.px - c.x, this.py - c.y);
      const ring = this.body.params.ringRadius;
      if (this.inside && dist < ring * 1.2) brush = -0.32;
      else if (this.inside && dist < ring * 2.15 && Math.hypot(this.pvx, this.pvy) < 70) {
        brush = 0.42 * p.curiosity;
      }

      if (this.spinT > 0) {
        const dx = c.x - this.spinX;
        const dy = c.y - this.spinY;
        const d = Math.hypot(dx, dy) || 1;
        const tx = (-dy / d) * this.spinSign;
        const ty = (dx / d) * this.spinSign;
        const orbit = (200 + 220 * p.expressiveness) * (this.reducedMotion ? 0.4 : 1);
        x += tx * orbit;
        y += ty * orbit;
        x += (this.spinX + (dx / d) * this.spinR - c.x) * 2.4;
        y += (this.spinY + (dy / d) * this.spinR - c.y) * 2.4;
        dirX = tx;
        dirY = ty;
        reaching = true;
      } else if (this.beckon) {
        const dx = this.beckon.x - c.x;
        const dy = this.beckon.y - c.y;
        const d = Math.hypot(dx, dy);
        const stop = this.standoff();
        if (d < stop) this.beckon = null;
        else {
          const accel = this.approachAccel();
          x += (dx / d) * accel;
          y += (dy / d) * accel;
          dirX = dx;
          dirY = dy;
          reaching = true;
        }
      } else if (this.inside && dist < this.interestRadius() && dist > 1) {
        const stop = this.standoff();
        const dx = this.px - c.x;
        const dy = this.py - c.y;
        if (dist > stop * 1.12) {
          const accel = this.approachAccel();
          x += (dx / dist) * accel;
          y += (dy / dist) * accel;
          dirX = dx;
          dirY = dy;
          reaching = true;
          this.wander = null;
        } else if (dist < stop * 0.62 && p.shyness > 0.55) {
          x -= (dx / dist) * 90 * p.shyness;
          y -= (dy / dist) * 90 * p.shyness;
          dirX = -dx;
          dirY = -dy;
          reaching = true;
        }
      }

      if (!reaching && !this.reducedMotion) this.updateWander(dt);

      if (this.wander && !reaching) {
        const dx = this.wander.x - c.x;
        const dy = this.wander.y - c.y;
        const d = Math.hypot(dx, dy);
        this.wanderLeft -= dt;
        if (d < 34 || this.wanderLeft <= 0) this.wander = null;
        else {
          const accel = (48 + 190 * p.activity) * (0.42 + 0.58 * p.expressiveness);
          x += (dx / d) * accel;
          y += (dy / d) * accel;
          dirX = dx;
          dirY = dy;
          reaching = true;
        }
      }

      if (!reaching) {
        const home = this.homePoint();
        x += (home.x - c.x) * 0.85;
        y += (home.y - c.y) * 0.85;
      }
    }

    return {
      x,
      y,
      damp,
      brace: clamp(this.flinch * 1.4, 0, 0.65),
      brush,
      dirX,
      dirY,
      reaching,
    };
  }

  private somatic(brush: number, dirX: number, dirY: number, reaching: boolean): SomaticState {
    const s = neutralSomatic();
    const calm = this.reducedMotion ? 0.45 : 1;
    s.breathRate = (1.1 + 1.8 * this.arousal + 0.7 * this.energy) * calm;
    s.breathAmp = (0.72 + 0.45 * this.energy) * (this.reducedMotion ? 0.55 : 1);
    s.tension = clamp((this.arousal - 0.32) * 0.6 - (this.comfort - 0.4) * 0.45, -0.25, 0.35);
    if (this.flinch > 0) s.tension = Math.min(0.4, s.tension + 0.25);
    s.buoyancyScale = 0.12 + 0.22 * this.energy;
    const speed = this.body.coreSpeed();
    const idle = !this.dragging && !this.petting && !this.beckon && !this.wander && this.spinT <= 0 && speed < 32;
    if (idle && this.personalityId !== "hyper") {
      const home = this.homePoint();
      s.perchY = home.y + this.body.params.ringRadius * 0.62;
    }
    if (Math.abs(brush) > 0.02 && this.inside) {
      s.cursorX = this.px;
      s.cursorY = this.py;
      s.cursorBrush = brush;
    }
    const dir = Math.hypot(dirX, dirY);
    if (reaching && dir > 1) {
      s.hasDir = true;
      s.anticipateX = dirX / dir;
      s.anticipateY = dirY / dir;
      s.hasOrigin = true;
      s.originX = this.body.pos[0];
      s.originY = this.body.pos[1];
      s.anticipate = 0.25 + 0.45 * this.personality.expressiveness;
      s.gather = this.flinch > 0 ? 0.75 : 0.18 * this.personality.expressiveness;
      const stretch = clamp(speed / 380, 0, 1) * (0.3 + 0.7 * this.personality.expressiveness);
      const wobble = this.follow > 0 ? Math.sin(this.time * 17) * this.follow * 0.8 * this.personality.expressiveness : 0;
      s.elongate = clamp(stretch + wobble, -1, 1);
    } else if (this.flinch > 0) {
      s.gather = 0.8;
      s.tension = Math.min(0.4, s.tension + 0.2);
    }
    return s;
  }

  private approachFeelings(dt: number): void {
    const p = this.personality;
    let energy = 0.3 + 0.66 * p.activity;
    let arousal = 0.08 + 0.58 * p.expressiveness * (1 - 0.48 * p.shyness);
    let comfort = 0.62 - 0.35 * p.shyness;
    let engagement = 0.1 + 0.34 * p.curiosity;
    if (this.petting) {
      comfort = 0.94;
      engagement = 0.9;
      arousal = Math.min(arousal, 0.28);
      energy = 0.48;
    }
    if (this.time - this.lastPoke < 0.7) {
      arousal = 0.92;
      comfort = Math.min(comfort, 0.32);
      engagement = 0.72;
    }
    if (this.time - this.lastScare < 0.9) {
      arousal = 0.96;
      comfort = 0.16;
    }
    if (this.dragging) {
      engagement = 1;
      arousal = 0.62;
      energy = 0.78;
    }
    if (this.reducedMotion) {
      energy *= 0.55;
      arousal *= 0.4;
    }
    const rate = 1 - Math.exp(-dt * 1.6 * (1 - 0.4 * p.shyness));
    this.energy += (energy - this.energy) * rate;
    this.arousal += (arousal - this.arousal) * rate;
    this.comfort += (comfort - this.comfort) * rate;
    this.engagement += (engagement - this.engagement) * rate;
  }

  private updateWander(dt: number): void {
    if (this.reducedMotion) return;
    this.untilWander -= dt;
    if (this.wander || this.untilWander > 0) return;
    const p = this.personality;
    this.untilWander = p.maneuverCooldown * (0.72 + this.rand() * 0.45);
    const home = this.homePoint();
    const reach = Math.min(this.w, this.h) * (0.08 + 0.34 * p.activity);
    const angle = this.rand() * Math.PI * 2;
    const radius = reach * (0.45 + this.rand() * 0.55);
    this.wander = {
      x: clamp(home.x + Math.cos(angle) * radius, 48, this.w - 48),
      y: clamp(home.y + Math.sin(angle) * radius * 0.72, 48, this.h - 48),
    };
    this.wanderLeft = 1.6 + 2.2 * p.activity;
    if (p.id === "hyper" && this.rand() < 0.8) this.hop();
    else if (p.id === "playful" && this.rand() < 0.22) this.hop();
    this.events.push({ type: "wander" });
  }

  private hop(): void {
    const p = this.personality;
    const mag = (70 + 150 * p.expressiveness) * (this.reducedMotion ? 0.3 : 1);
    this.body.impulse((this.rand() * 2 - 1) * mag, -(40 + 90 * p.activity), 0.2);
    this.follow = 0.45;
  }

  private pokeAt(x: number, y: number): void {
    const c = this.body.center();
    const dx = Math.abs(c.x - x) + Math.abs(c.y - y) < 0.01 ? -1 : c.x - x;
    const dy = c.y - y;
    const mag = Math.hypot(dx, dy) || 1;
    const impulse = (230 + 190 * this.personality.shyness) * (this.reducedMotion ? 0.48 : 1);
    this.body.impulse((dx / mag) * impulse, (dy / mag) * impulse, 0.45);
    this.flinch = 0.26;
    this.follow = 0.75;
    this.lastPoke = this.time;
    this.wander = null;
    this.events.push({ type: "poke" });
  }

  private trackSwirl(dist: number, speed: number, dt: number): void {
    const ring = this.body.params.ringRadius;
    const band = dist > ring * 0.75 && dist < ring * 2.7;
    if (this.inside && band && !this.dragging && speed > 70) {
      const angle = Math.atan2(this.py - this.body.pos[1], this.px - this.body.pos[0]);
      if (this.hasAngle) {
        let delta = angle - this.lastAngle;
        if (delta > Math.PI) delta -= Math.PI * 2;
        if (delta < -Math.PI) delta += Math.PI * 2;
        this.swirl += delta;
      }
      this.lastAngle = angle;
      this.hasAngle = true;
      this.swirlAge = 0;
    } else {
      this.swirlAge += dt;
      if (this.swirlAge > 0.45) {
        this.swirl *= Math.exp(-dt * 3);
        this.hasAngle = false;
      }
    }
    if (Math.abs(this.swirl) > 5.1 && this.time - this.lastSwirl > 1.4) {
      this.beginSpin(Math.sign(this.swirl) || 1);
      this.swirl = 0;
      this.events.push({ type: "swirl" });
    }
  }

  private beginSpin(sign: number): void {
    const c = this.body.center();
    this.spinT = (0.9 + 0.8 * this.personality.expressiveness) * (this.reducedMotion ? 0.45 : 1);
    this.spinSign = sign;
    this.spinX = c.x - this.body.params.ringRadius * 0.4;
    this.spinY = c.y;
    this.spinR = this.body.params.ringRadius * (0.28 + 0.45 * this.personality.expressiveness);
    this.lastSwirl = this.time;
    this.wander = null;
    // Tangential particle momentum rotates the deformable body itself.
    const angular = sign * (2.2 + this.personality.expressiveness * 2) * (this.reducedMotion ? 0.3 : 1);
    for (let i = 1; i < this.body.n; i++) {
      const dx = this.body.pos[i * 2] - c.x;
      const dy = this.body.pos[i * 2 + 1] - c.y;
      this.body.vel[i * 2] += -dy * angular;
      this.body.vel[i * 2 + 1] += dx * angular;
    }
  }

  private easeLook(dt: number, dirX: number, dirY: number): void {
    let tx = Math.cos(this.time * 0.4);
    let ty = Math.sin(this.time * 0.27) * 0.45 - 0.15;
    if (this.inside) {
      tx = this.px - this.body.pos[0];
      ty = this.py - this.body.pos[1];
    } else if (Math.hypot(dirX, dirY) > 1) {
      tx = dirX;
      ty = dirY;
    }
    const mag = Math.hypot(tx, ty) || 1;
    tx /= mag;
    ty /= mag;
    const rate = 1 - Math.exp(-dt * 6);
    this.lookX += (tx - this.lookX) * rate;
    this.lookY += (ty - this.lookY) * rate;
  }

  private virtualPointer(dt: number): { x: number; y: number; down: boolean; inside: boolean } | null {
    if (this.script) {
      this.script.t += dt;
      if (this.script.kind === "drag") {
        const t = this.script.t;
        if (t > 0.15) this.moveHand(this.dragTarget.x, this.dragTarget.y, 280, dt);
        if (t > 1.5) this.script = null;
        return { x: this.demoHandX, y: this.demoHandY, down: t < 1.3, inside: true };
      }
      const c = this.body.center();
      const ring = this.body.params.ringRadius;
      const targetX = c.x + ring * 0.45;
      const targetY = c.y + ring * 0.05;
      const traveling = this.script.t < 0.28;
      this.moveHand(targetX, targetY, traveling ? 160 : 18, dt);
      const down = this.script.t > 0.26 && this.script.t < 1.25;
      if (this.script.t > 1.35) this.script = null;
      return { x: this.demoHandX, y: this.demoHandY, down, inside: true };
    }
    if (!this.demo) return null;
    if (this.external.down) return null;
    this.demoT += dt;
    const phase = this.demoT % 9.6;
    const c = this.body.center();
    const ring = this.body.params.ringRadius;
    let tx = c.x + ring;
    let ty = c.y;
    let down = false;
    let speed = 80;
    let inside = true;
    if (phase < 1.2) {
      tx = c.x + ring * 0.48;
      ty = c.y;
      speed = 140;
    } else if (phase < 2.5) {
      tx = c.x + ring * 0.42;
      ty = c.y + ring * 0.04;
      down = true;
      speed = 16;
    } else if (phase < 2.85) {
      tx = c.x + ring * 0.42;
      ty = c.y;
      down = false;
      speed = 20;
    } else if (phase < 3.2) {
      tx = c.x + 4;
      ty = c.y - 2;
      down = phase > 2.95 && phase < 3.1;
      speed = 30;
    } else if (phase < 4.5) {
      tx = this.w * 0.22;
      ty = this.h * 0.66;
      down = phase > 4.05 && phase < 4.2;
      speed = 200;
    } else {
      inside = false;
      speed = 0;
      tx = this.demoHandX;
      ty = this.demoHandY;
    }
    if (speed > 0) this.moveHand(tx, ty, speed, dt);
    return { x: this.demoHandX, y: this.demoHandY, down, inside };
  }

  private moveHand(x: number, y: number, speed: number, dt: number): void {
    const dx = x - this.demoHandX;
    const dy = y - this.demoHandY;
    const dist = Math.hypot(dx, dy);
    const step = Math.min(dist, speed * dt);
    if (dist > 1e-4) {
      this.demoHandX += (dx / dist) * step;
      this.demoHandY += (dy / dist) * step;
    }
  }

  private approachAccel(): number {
    const p = this.personality;
    const shy = p.shyness > 0.6 ? 0.55 : 1;
    return (70 + 160 * p.curiosity) * (0.45 + 0.55 * p.expressiveness) * shy * (this.reducedMotion ? 0.55 : 1);
  }

  private standoff(): number {
    const room = Math.min(this.w, this.h);
    const fit = room < 560 ? room / 560 : 1;
    return Math.max(48, this.personality.preferredDistance * fit);
  }

  private scareRadius(): number {
    const room = Math.min(this.w, this.h);
    const fit = room < 560 ? room / 560 : 1;
    return this.personality.scareRadius * fit;
  }

  private interestRadius(): number {
    return Math.min(this.personality.interestRadius, Math.max(this.w, this.h) * 0.92);
  }

  private hitRadius(): number {
    return this.body.params.ringRadius * 1.22;
  }

  private homePoint(): { x: number; y: number } {
    if (this.personalityId === "shy") return { x: this.w * 0.3, y: this.h * 0.66 };
    if (this.personalityId === "chill") return { x: this.w * 0.5, y: this.h * 0.64 };
    if (this.personalityId === "hyper") return { x: this.w * 0.52, y: this.h * 0.46 };
    return { x: this.w * 0.5, y: this.h * 0.58 };
  }
}

function inset(w: number, h: number): Bounds {
  // The metaball field extends beyond the collision particles. Leave its skin
  // room at the habitat edge without changing particle anatomy or springs.
  const padding = Math.min(32, Math.min(w, h) * 0.07);
  return { left: padding, top: padding, right: Math.max(padding + 10, w - padding), bottom: Math.max(padding + 10, h - padding) };
}

function clamp(value: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, value));
}
