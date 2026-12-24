import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { observeCanvas } from "./lifecycle";

describe("canvas lifecycle", () => {
  let frames: Map<number, FrameRequestCallback>;
  let intersect: IntersectionObserverCallback;
  let doc: EventTarget & { hidden: boolean };
  let media: EventTarget & { matches: boolean };
  let canvas: HTMLCanvasElement;
  let frameId: number;
  beforeEach(() => {
    frameId = 0; frames = new Map();
    doc = Object.assign(new EventTarget(), { hidden: false });
    media = Object.assign(new EventTarget(), { matches: false });
    canvas = Object.assign(new EventTarget(), { clientWidth: 640, clientHeight: 480 }) as unknown as HTMLCanvasElement;
    vi.stubGlobal("document", doc);
    vi.stubGlobal("matchMedia", () => media);
    vi.stubGlobal("requestAnimationFrame", (fn: FrameRequestCallback) => { frames.set(++frameId, fn); return frameId; });
    vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
    vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
    vi.stubGlobal("IntersectionObserver", class {
      constructor(cb: IntersectionObserverCallback) { intersect = cb; }
      observe() {} disconnect() {}
    });
  });
  afterEach(() => vi.unstubAllGlobals());
  const visibility = (visible: boolean) => intersect([{ isIntersecting: visible } as IntersectionObserverEntry], {} as IntersectionObserver);
  function tick(now: number) {
    const queued = [...frames.values()]; frames.clear(); queued.forEach(fn => fn(now));
  }

  it("paints one initial still and runs no offscreen or hidden frames", () => {
    const draw = vi.fn();
    const cleanup = observeCanvas(canvas, draw);
    expect(draw).toHaveBeenCalledTimes(1);
    expect(frames.size).toBe(0);
    visibility(true); tick(100); tick(140);
    const before = draw.mock.calls.length;
    visibility(false); tick(200);
    expect(draw).toHaveBeenCalledTimes(before);
    expect(frames.size).toBe(0);
    visibility(true);
    doc.hidden = true; doc.dispatchEvent(new Event("visibilitychange"));
    expect(frames.size).toBe(0);
    doc.hidden = false; doc.dispatchEvent(new Event("visibilitychange"));
    tick(100000);
    expect(draw.mock.lastCall?.[0]).toBe(0);
    cleanup(); expect(frames.size).toBe(0);
  });

  it("caps suspended delta and freezes when explicitly paused", () => {
    let paused = false;
    const draw = vi.fn();
    const cleanup = observeCanvas(canvas, draw, { paused: () => paused });
    visibility(true); tick(100); tick(100000);
    expect(draw.mock.lastCall?.[0]).toBe(0.05);
    paused = true; canvas.dispatchEvent(new Event("habitat-change"));
    expect(draw.mock.lastCall?.[0]).toBe(0);
    expect(frames.size).toBe(0);
    cleanup();
  });

  it("keeps reduced-motion previews static and responds to preference changes", () => {
    media.matches = true;
    const draw = vi.fn();
    const cleanup = observeCanvas(canvas, draw, { stillWhenReduced: true });
    visibility(true);
    expect(draw.mock.lastCall?.[3]).toBe(true);
    expect(frames.size).toBe(0);
    media.matches = false; media.dispatchEvent(new Event("change"));
    expect(frames.size).toBe(1);
    cleanup();
    canvas.dispatchEvent(new Event("habitat-change"));
    expect(frames.size).toBe(0);
  });
});
