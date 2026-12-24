import { describe, expect, it } from "vitest";
import { mulberry32 } from "@/lib/rng";
import { SoftBody, neutralSomatic } from "@/lib/sim/body";

function settle(seed = 3, steps = 240): SoftBody {
  const body = new SoftBody(960, 540, mulberry32(seed));
  for (let i = 0; i < steps; i++) body.step(1 / 120);
  return body;
}

describe("soft body", () => {
  it("stays finite and coherent under hard impulses", () => {
    const body = new SoftBody(400, 300, mulberry32(1));
    const bounds = { left: 0, top: 0, right: 800, bottom: 600 };
    for (let i = 0; i < 600; i++) {
      if (i % 40 === 0) body.impulse((i % 80 === 0 ? 1 : -1) * 900, 400, 0.5);
      body.step(1 / 120, 0, 0, bounds);
    }
    for (let i = 0; i < body.n; i++) {
      expect(Number.isFinite(body.pos[i * 2])).toBe(true);
      expect(Number.isFinite(body.pos[i * 2 + 1])).toBe(true);
      expect(body.pos[i * 2]).toBeGreaterThan(-5);
      expect(body.pos[i * 2]).toBeLessThan(805);
    }
    expect(body.deformation()).toBeLessThan(body.params.maxStretch);
  });

  it("dimples the nearest skin when the brush is negative", () => {
    const body = settle();
    const c = body.center();
    const touchX = c.x + body.params.ringRadius * 1.1;
    const touchY = c.y;
    const before = distances(body, touchX, touchY);
    const nearest = argmin(before);
    const som = neutralSomatic();
    som.cursorX = touchX;
    som.cursorY = touchY;
    som.cursorBrush = -1;
    for (let i = 0; i < 60; i++) body.step(1 / 120, 0, 0, null, 0, 0, som);
    const after = distances(body, touchX, touchY);
    expect(after[nearest] - before[nearest]).toBeGreaterThan(4);
    expect(body.tactileStrain).toBeGreaterThan(0.05);
  });

  it("reaches toward a lingering cursor when the brush is positive", () => {
    const body = settle();
    const c = body.center();
    const x = c.x + body.params.ringRadius * 1.9;
    const y = c.y;
    const before = distances(body, x, y);
    const nearest = argmin(before);
    const som = neutralSomatic();
    som.cursorX = x;
    som.cursorY = y;
    som.cursorBrush = 1;
    for (let i = 0; i < 60; i++) body.step(1 / 120, 0, 0, null, 0, 0, som);
    const after = distances(body, x, y);
    expect(before[nearest] - after[nearest]).toBeGreaterThan(4);
  });

  it("round-trips scale without leaving the center behind", () => {
    const body = settle(5, 60);
    const before = body.center();
    body.setScale(1.8, true);
    expect(body.params.ringRadius).toBeCloseTo(52 * 1.8, 5);
    body.setScale(1, true);
    expect(body.params.ringRadius).toBeCloseTo(52, 5);
    expect(body.radius[0]).toBeCloseTo(30, 5);
    const after = body.center();
    expect(Math.hypot(after.x - before.x, after.y - before.y)).toBeLessThan(0.01);
  });

  it("breathes at the somatic rate", () => {
    const body = settle(2, 30);
    const start = body.breathPhase;
    const som = neutralSomatic();
    som.breathRate = 4;
    for (let i = 0; i < 120; i++) body.step(1 / 120, 0, 0, null, 0, 0, som);
    expect(body.breathPhase - start).toBeCloseTo(4, 1);
  });
});

function distances(body: SoftBody, x: number, y: number): number[] {
  const out: number[] = [];
  for (let i = 1; i < body.n; i++) {
    out.push(Math.hypot(body.pos[i * 2] - x, body.pos[i * 2 + 1] - y));
  }
  return out;
}

function argmin(values: number[]): number {
  let index = 0;
  for (let i = 1; i < values.length; i++) if (values[i] < values[index]) index = i;
  return index;
}
