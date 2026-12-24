import { describe, expect, it } from "vitest";
import { PERSONALITIES } from "@/lib/personalities";
import { Creature } from "@/lib/sim/creature";

function run(personality: "chill" | "playful" | "hyper" | "shy", seconds: number, seed = 4): { path: number; creature: Creature } {
  const creature = new Creature(880, 620, seed);
  creature.setPersonality(personality);
  let path = 0;
  let prev = creature.center();
  const steps = Math.round(seconds * 120);
  for (let i = 0; i < steps; i++) {
    creature.step(1 / 120);
    const next = creature.center();
    path += Math.hypot(next.x - prev.x, next.y - prev.y);
    prev = next;
    expect(Number.isFinite(next.x)).toBe(true);
    expect(Number.isFinite(next.y)).toBe(true);
  }
  return { path, creature };
}

describe("creature behavior", () => {
  it("uses the desktop personality numbers", () => {
    expect(PERSONALITIES.chill.activity).toBe(0.35);
    expect(PERSONALITIES.playful.maneuverCooldown).toBe(7);
    expect(PERSONALITIES.hyper.shyness).toBe(0.15);
    expect(PERSONALITIES.shy.preferredDistance).toBe(230);
    expect(PERSONALITIES.shy.scareRadius).toBe(230);
  });

  it("lets hyper travel much farther than chill while idle", () => {
    const chill = run("chill", 8);
    const hyper = run("hyper", 8);
    expect(hyper.path).toBeGreaterThan(chill.path * 1.7);
  });

  it("startles both personalities, and pokes a shy creature harder", () => {
    const scare = (id: "shy" | "hyper") => {
      const creature = new Creature(880, 620, 9);
      creature.setPersonality(id);
      creature.setReducedMotion(true);
      for (let i = 0; i < 40; i++) creature.step(1 / 120);
      const c = creature.center();
      creature.setPointer(c.x + 360, c.y, false, true);
      creature.step(1 / 120);
      creature.setPointer(c.x + 30, c.y, false, true);
      creature.step(1 / 120);
      return creature.consumeEvents().some((event) => event.type === "scare");
    };
    expect(scare("shy")).toBe(true);
    expect(scare("hyper")).toBe(true);

    const poke = (id: "shy" | "playful") => {
      const creature = new Creature(880, 620, 3);
      creature.setPersonality(id);
      creature.setReducedMotion(true);
      creature.body.vel.fill(0);
      creature.playPoke();
      return creature.body.coreSpeed();
    };
    expect(poke("shy")).toBeGreaterThan(poke("playful") + 20);
  });

  it("treats a still hold as a pet and a tap as a poke", () => {
    const creature = new Creature(880, 620, 2);
    for (let i = 0; i < 60; i++) creature.step(1 / 120);
    const c = creature.center();
    creature.setPointer(c.x + 12, c.y, true, true);
    for (let i = 0; i < 80; i++) creature.step(1 / 120);
    const held = creature.consumeEvents();
    expect(held.some((event) => event.type === "pet")).toBe(true);
    expect(held.some((event) => event.type === "poke")).toBe(false);
    expect(creature.snapshot().petting).toBe(true);

    creature.setPointer(c.x + 12, c.y, false, true);
    creature.step(1 / 120);
    creature.consumeEvents();

    const now = creature.center();
    const before = creature.body.coreSpeed();
    creature.setPointer(now.x + 8, now.y, true, true);
    creature.step(1 / 120);
    creature.setPointer(now.x + 8, now.y, false, true);
    creature.step(1 / 120);
    const tapped = creature.consumeEvents();
    expect(tapped.some((event) => event.type === "poke")).toBe(true);
    expect(creature.body.coreSpeed()).toBeGreaterThan(before + 40);
  });

  it("beckons toward an empty click and stops farther away when shy", () => {
    const approach = (id: "shy" | "playful") => {
      const creature = new Creature(880, 620, 6);
      creature.setPersonality(id);
      for (let i = 0; i < 30; i++) creature.step(1 / 120);
      const target = { x: 700, y: 180 };
      creature.setPointer(target.x, target.y, true, true);
      creature.step(1 / 120);
      creature.setPointer(target.x, target.y, false, true);
      creature.step(1 / 120);
      expect(creature.consumeEvents().some((event) => event.type === "beckon")).toBe(true);
      for (let i = 0; i < 360; i++) creature.step(1 / 120);
      const c = creature.center();
      return Math.hypot(c.x - target.x, c.y - target.y);
    };
    expect(approach("shy")).toBeGreaterThan(approach("playful") + 25);
  });

  it("does not wander on its own when motion is reduced", () => {
    const creature = new Creature(880, 620, 4);
    creature.setPersonality("hyper");
    creature.setReducedMotion(true);
    for (let i = 0; i < 8 * 120; i++) creature.step(1 / 120);
    expect(creature.consumeEvents().some((event) => event.type === "wander")).toBe(false);
  });

  it("recognizes a whole quick tap delivered between simulation frames", () => {
    const c = new Creature(640, 480);
    const center = c.center();
    c.setPointer(center.x + 8, center.y, true, true);
    c.setPointer(center.x + 8, center.y, false, true);
    c.step(1 / 30);
    expect(c.consumeEvents().map(e => e.type)).toContain("poke");
  });

  it("recognizes the accessible pet action at every personality and supported size", () => {
    for (const id of ["chill", "playful", "hyper", "shy"] as const) {
      for (const size of [0.5, 1, 1.7, 2]) {
        const c = new Creature(800, 600, 11);
        c.setPersonality(id); c.setSize(size); c.body.setScale(size, true);
        c.playPet();
        for (let i = 0; i < 180; i++) c.step(1 / 120);
        expect(c.consumeEvents().some(e => e.type === "pet"), `${id} at ${size}`).toBe(true);
      }
    }
  });

  it("accepts a deliberate slow drag without a speed threshold", () => {
    const c = new Creature(640, 480);
    const start = c.center();
    c.setPointer(start.x, start.y, true, true);
    for (let i = 0; i < 90; i++) {
      c.setPointer(start.x + i * 0.4, start.y, true, true);
      c.step(1 / 120);
    }
    expect(c.snapshot().dragging).toBe(true);
    expect(c.consumeEvents().filter(e => e.type === "drag")).toHaveLength(1);
  });

  it("preserves captured release when pointerleave arrives before the next frame", () => {
    const c = new Creature(640, 480);
    const p = c.center();
    c.setPointer(p.x, p.y, true, true); c.step(1 / 120);
    c.setPointer(p.x + 60, p.y, true, true); c.step(1 / 120);
    expect(c.snapshot().dragging).toBe(true);
    c.consumeEvents();
    c.setPointer(700, 200, false, false);
    c.clearPointer();
    c.step(1 / 120);
    expect(c.consumeEvents().map(e => e.type)).toContain("release");
    expect(c.snapshot().dragging).toBe(false);
  });

  it("cancels holds, queued taps, and resize interactions without false gestures", () => {
    const c = new Creature(640, 480);
    const p = c.center();
    c.setPointer(p.x, p.y, true, true);
    c.cancelInteraction();
    c.step(1 / 30);
    expect(c.consumeEvents()).toEqual([]);
    c.setPointer(p.x, p.y, true, true);
    for (let i = 0; i < 80; i++) c.step(1 / 120);
    expect(c.snapshot().petting).toBe(true);
    c.consumeEvents();
    c.resize(340, 280);
    c.step(1 / 30);
    expect(c.snapshot().petting).toBe(false);
    expect(c.snapshot().dragging).toBe(false);
    expect(c.consumeEvents().filter(e => ["poke", "beckon"].includes(e.type))).toEqual([]);
  });

  it("never turns a hold begun on empty habitat into a pet", () => {
    const c = new Creature(640, 480);
    c.setPointer(10, 10, true, true); c.step(1 / 120);
    const p = c.center();
    c.setPointer(p.x, p.y, true, true);
    for (let i = 0; i < 100; i++) c.step(1 / 120);
    expect(c.consumeEvents().some(e => e.type === "pet")).toBe(false);
  });

  it("adds real tangential momentum to the skin when spun", () => {
    const c = new Creature(640, 480);
    c.body.vel.fill(0);
    c.playSwirl();
    const center = c.center();
    let angularMomentum = 0;
    for (let i = 1; i < c.body.n; i++) {
      angularMomentum += (c.body.pos[i * 2] - center.x) * c.body.vel[i * 2 + 1]
        - (c.body.pos[i * 2 + 1] - center.y) * c.body.vel[i * 2];
    }
    expect(angularMomentum).toBeGreaterThan(10000);
    for (let i = 0; i < 240; i++) c.step(1 / 120);
    expect(c.body.deformation()).toBeLessThan(c.body.params.maxStretch);
  });

  it("runs the accessible stretch through the real drag/release recognizer", () => {
    const c = new Creature(640, 480);
    c.playDrag();
    for (let i = 0; i < 240; i++) c.step(1 / 120);
    const events = c.consumeEvents().map(e => e.type);
    expect(events).toContain("drag");
    expect(events).toContain("release");
    expect(events).not.toContain("poke");
    expect(c.snapshot().dragging).toBe(false);
  });

  it("recognizes an actual circular pointer gesture as a swirl", () => {
    const c = new Creature(640, 480);
    for (let i = 0; i < 180; i++) {
      const p = c.center(), a = i / 90 * Math.PI * 2, r = c.body.params.ringRadius * 1.7;
      c.setPointer(p.x + Math.cos(a) * r, p.y + Math.sin(a) * r, false, true);
      c.step(1 / 120);
    }
    expect(c.consumeEvents().some(e => e.type === "swirl")).toBe(true);
  });

  it("rejects nonfinite input and discards excessive suspension time", () => {
    const a = new Creature(640, 480, 7), b = new Creature(640, 480, 7);
    a.setPointer(NaN, Infinity, true, true); a.setSize(NaN); a.resize(Infinity, NaN);
    a.step(Infinity); a.step(-1); a.step(3600); b.step(0.05);
    expect([...a.body.pos]).toEqual([...b.body.pos]);
  });

  it("translates the intact body into a narrow habitat and reprojects its target", () => {
    const c = new Creature(1000, 600);
    c.beckonTo(850, 300);
    const before = c.center();
    const distances = Array.from({ length: c.body.n }, (_, i) => Math.hypot(c.body.pos[i * 2] - before.x, c.body.pos[i * 2 + 1] - before.y));
    c.resize(300, 240);
    const after = c.center();
    expect(after.x).toBeCloseTo(before.x / 1000 * 300, 4);
    expect(after.y).toBeCloseTo(before.y / 600 * 240, 4);
    for (let i = 0; i < c.body.n; i++) expect(Math.hypot(c.body.pos[i * 2] - after.x, c.body.pos[i * 2 + 1] - after.y)).toBeCloseTo(distances[i], 5);
    for (let i = 0; i < 600; i++) c.step(1 / 120);
    expect(c.center().x).toBeLessThan(260);
    expect([...c.body.pos].every(Number.isFinite)).toBe(true);
  });

  it("stays finite through long idle, repeated extreme input, and narrow resizes", () => {
    const c = new Creature(880, 620, 9);
    c.setPersonality("hyper");
    for (let i = 0; i < 120 * 120; i++) {
      if (i % 180 === 0) c.playSwirl();
      if (i % 67 === 0) c.playPoke();
      if (i % 120 === 0) c.resize(i % 240 ? 300 : 1100, i % 240 ? 290 : 620);
      c.step(1 / 120); c.consumeEvents();
    }
    expect([...c.body.pos, ...c.body.vel].every(Number.isFinite)).toBe(true);
    expect(c.body.deformation()).toBeLessThan(c.body.params.maxStretch);
    c.reset();
    c.step(1 / 30);
    expect(c.snapshot().dragging).toBe(false);
    expect(c.snapshot().petting).toBe(false);
  });
});
