"use client";

import { useEffect, useRef } from "react";
import type { ShowcasePreset } from "@/lib/presets";
import { canvasContext, observeCanvas } from "@/lib/render/lifecycle";
import { drawTrail } from "@/lib/render/trails";

/** Uses exactly the same browser geometry as the playground. */
export function TrailSketch({ preset, paused = false }: { preset: ShowcasePreset; paused?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const pausedRef = useRef(paused);
  pausedRef.current = paused;
  useEffect(() => { ref.current?.dispatchEvent(new Event("habitat-change")); }, [paused]);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const lite = matchMedia("(pointer: coarse)").matches;
    let time = 0.8;
    return observeCanvas(canvas, (dt, w, h) => {
      time += dt;
      const ctx = canvasContext(canvas, w, h, lite);
      if (!ctx) return;
      ctx.clearRect(0, 0, w, h);
      const count = lite ? 24 : 42;
      const points = Array.from({ length: count }, (_, i) => {
        const u = i / (count - 1);
        return { x: w * (0.08 + u * 0.84), y: h * 0.5 + Math.sin(u * 6 - time * 1.4) * h * 0.16 };
      });
      drawTrail(ctx, points, preset, time, 15, lite);
    }, { paused: () => pausedRef.current, stillWhenReduced: true, fps: 24 });
  }, [preset]);
  return <canvas ref={ref} aria-hidden="true" className="trail-sketch" />;
}
