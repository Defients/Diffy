import type { ShowcasePreset } from "@/lib/presets";

export type TrailPoint = { x: number; y: number };

/** Focused Canvas adaptations of source trail geometry, shared by gallery and habitat. */
export function drawTrail(
  ctx: CanvasRenderingContext2D, points: readonly TrailPoint[], preset: ShowcasePreset,
  time: number, width = 16, lite = false,
) {
  if (points.length < 2) return;
  ctx.save();
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  const color = (i: number) => preset.stops[i % preset.stops.length];
  const stroke = (offset: (i: number) => number, size: number, ink: string, alpha: number) => {
    ctx.beginPath();
    points.forEach((p, i) => {
      const prev = points[Math.max(0, i - 1)], next = points[Math.min(points.length - 1, i + 1)];
      const dx = next.x - prev.x, dy = next.y - prev.y, d = Math.hypot(dx, dy) || 1;
      const off = offset(i);
      const x = p.x - dy / d * off, y = p.y + dx / d * off;
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.lineWidth = size;
    ctx.strokeStyle = ink;
    ctx.globalAlpha = alpha;
    ctx.stroke();
  };
  if (preset.kind === "helix" || preset.kind === "spiral") {
    const strands = preset.kind === "helix" ? 2 : 3;
    for (let s = 0; s < strands; s++) {
      stroke(i => Math.sin(i * 0.5 - time * 2.5 + s * Math.PI * 2 / strands) * width * 0.85, 2.5, color(s), 0.85);
    }
    if (preset.kind === "helix") points.forEach((p, i) => {
      if (i % 5) return;
      ctx.globalAlpha = 0.7;
      ctx.fillStyle = color(0);
      ctx.beginPath();
      ctx.moveTo(p.x, p.y - 5); ctx.lineTo(p.x + 3, p.y); ctx.lineTo(p.x, p.y + 5); ctx.lineTo(p.x - 3, p.y); ctx.fill();
    });
  } else if (preset.kind === "branch") {
    const jitter = (i: number) => Math.sin(i * 19.2 + Math.floor(time * 9)) * width * 0.45;
    stroke(jitter, 6, color(2), 0.22);
    stroke(jitter, 1.6, color(0), 0.95);
    points.forEach((p, i) => {
      if (i % 6) return;
      ctx.strokeStyle = color(1); ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.moveTo(p.x, p.y + jitter(i));
      ctx.lineTo(p.x + 5, p.y - width); ctx.lineTo(p.x + 13, p.y - width * 1.6); ctx.stroke();
    });
  } else if (preset.kind === "echo" || preset.kind === "smoke") {
    points.forEach((p, i) => {
      if (i % (lite ? 4 : 3)) return;
      const u = (i + 1) / points.length;
      ctx.globalAlpha = u * (preset.kind === "echo" ? 0.5 : 0.24);
      ctx.strokeStyle = color(1); ctx.fillStyle = color(i);
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      const r = width * (0.55 + (1 - u) * 1.1);
      if (preset.kind === "echo") {
        // Rounded lobes echo the source metaball silhouette, with a hollow center.
        for (let j = 0; j <= 48; j++) {
          const a = j / 48 * Math.PI * 2, rr = r * (1 + Math.sin(a * 6) * 0.09);
          const x = p.x + Math.cos(a) * rr, y = p.y + Math.sin(a) * rr;
          if (!j) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.closePath(); ctx.stroke();
      } else {
        ctx.arc(p.x, p.y + Math.sin(i + time) * width * 0.4, r, 0, Math.PI * 2); ctx.fill();
      }
    });
    stroke(() => 0, 1.2, color(2), 0.45);
  } else if (preset.kind !== "stars") {
    for (let i = 1; i < points.length; i++) {
      const u = i / points.length;
      ctx.globalAlpha = 0.12 + u * 0.55;
      ctx.strokeStyle = color(0); ctx.lineWidth = width * (0.1 + u * 0.8);
      ctx.beginPath(); ctx.moveTo(points[i - 1].x, points[i - 1].y); ctx.lineTo(points[i].x, points[i].y); ctx.stroke();
    }
    stroke(() => 0, 1.5, color(2), 0.8);
  }
  if (["stars", "ribbon", "sparks"].includes(preset.kind)) {
    points.forEach((p, i) => {
      if (i % (lite ? 4 : 2)) return;
      const scatter = Math.sin(i * 7.3 + time) * width * (preset.kind === "stars" ? 1.6 : 0.9);
      const x = p.x + Math.cos(i * 3.7) * width * 0.4, y = p.y + scatter;
      ctx.globalAlpha = 0.25 + i / points.length * 0.65;
      ctx.fillStyle = color(i); ctx.strokeStyle = color(i); ctx.lineWidth = 1.5;
      ctx.beginPath();
      if (preset.kind === "sparks") {
        ctx.moveTo(x, y); ctx.lineTo(x - 7, y + scatter * 0.3); ctx.stroke();
      } else {
        const r = preset.kind === "stars" ? 2.8 : 1.6;
        ctx.moveTo(x, y - r); ctx.lineTo(x + r * 0.5, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r * 0.5, y); ctx.fill();
      }
    });
  }
  ctx.restore();
}
