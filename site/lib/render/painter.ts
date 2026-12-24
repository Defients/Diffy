/**
 * Metaball skin, adapted from diffy/render/rasterizer.py.
 * Field: F = R² / (|p − c|² + ε). The silhouette is a threshold, not a sprite.
 * Internal resolution stays coarse; the display canvas smooths it back up.
 */

import type { CreatureSnapshot } from "@/lib/sim/creature";
import type { Theme } from "@/lib/themes";
import type { ShowcasePreset } from "@/lib/presets";
import { drawTrail } from "@/lib/render/trails";

type Rgb = readonly [number, number, number];

function smoothstep(e0: number, e1: number, x: number): number {
  const t = Math.min(1, Math.max(0, (x - e0) / (e1 - e0 || 1)));
  return t * t * (3 - 2 * t);
}

function mix(a: Rgb, b: Rgb, t: number): Rgb {
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
}

export class CreaturePainter {
  private canvas: HTMLCanvasElement | null = null;
  private image: ImageData | null = null;
  private field = new Float32Array(0);
  private ring = new Float32Array(0);
  private iw = 0;
  private ih = 0;
  private history: Array<{ x: number; y: number }> = [];
  private time = 0;
  private lastSample = 0;
  private trailId = "";

  clearTrail(): void { this.history.length = 0; }

  draw(
    ctx: CanvasRenderingContext2D,
    cssW: number,
    cssH: number,
    snap: CreatureSnapshot,
    theme: Theme,
    glow: number,
    opacity: number,
    trail: ShowcasePreset | null,
    lite: boolean,
    reduced: boolean,
    dt = 1 / 30,
  ): void {
    const quality = lite ? 0.42 : 0.58;
    const iw = Math.max(48, Math.round(cssW * quality));
    const ih = Math.max(48, Math.round(cssH * quality));
    this.ensure(iw, ih);
    const off = this.canvas;
    if (!off) return;
    const q = iw / cssW;
    this.field.fill(0);
    this.ring.fill(0);

    const epsScale = (snap.radius[0] / 30) ** 2;
    const eps = 800 * epsScale * q * q;
    let minX = iw;
    let minY = ih;
    let maxX = 0;
    let maxY = 0;

    for (let i = 0; i < snap.n; i++) {
      const px = snap.pos[i * 2] * q;
      const py = snap.pos[i * 2 + 1] * q;
      const rad = snap.radius[i] * (i === 0 ? 1.4 : 1.2) * q;
      const r2 = rad * rad;
      const reach = Math.sqrt(Math.max(16, r2 / 0.09 - eps));
      const x0 = Math.max(0, Math.floor(px - reach));
      const x1 = Math.min(iw - 1, Math.ceil(px + reach));
      const y0 = Math.max(0, Math.floor(py - reach));
      const y1 = Math.min(ih - 1, Math.ceil(py + reach));
      minX = Math.min(minX, x0);
      minY = Math.min(minY, y0);
      maxX = Math.max(maxX, x1);
      maxY = Math.max(maxY, y1);
      const reach2 = reach * reach;
      for (let y = y0; y <= y1; y++) {
        const dy = y + 0.5 - py;
        const dy2 = dy * dy;
        const row = y * iw;
        for (let x = x0; x <= x1; x++) {
          const dx = x + 0.5 - px;
          const d2 = dx * dx + dy2;
          if (d2 > reach2) continue;
          const add = r2 / (d2 + eps);
          this.field[row + x] += add;
          if (i !== 0) this.ring[row + x] += add;
        }
      }
    }

    if (maxX < minX || maxY < minY) return;
    const image = this.image;
    if (!image) return;
    const data = image.data;
    data.fill(0);
    const thr = 1.25;
    const effects = glow < 0.34 ? 0 : glow < 1.2 ? 1 : 2;
    const coreLo = Math.min(2, Math.max(1.2, 2 - 0.3 * snap.engagement - 0.15 * snap.arousal));
    const breath = 1 + 0.05 * Math.sin(snap.breathPhase);
    const speedHeat = Math.min(1, snap.speed / 850) * 0.35 + Math.min(1, snap.deform * 1.6) * 0.25;
    const cx = snap.centerX * q;
    const cy = snap.centerY * q;
    const lookX = snap.lookX;
    const lookY = snap.lookY;
    const flowPhase = snap.breathPhase * 0.55;

    for (let y = minY; y <= maxY; y++) {
      const row = y * iw;
      for (let x = minX; x <= maxX; x++) {
        const field = this.field[row + x];
        if (field < thr - 0.5) continue;
        const alphaMask = smoothstep(thr - 0.42, thr + 0.3, field) * opacity * 0.9;
        if (alphaMask < 0.012) continue;
        const inner = smoothstep(thr, thr + 1.4, field);
        const depth = Math.min(1, field * 0.33);
        let rgb = mix(theme.deep, theme.mid, depth);
        const side = ((x + 0.5 - cx) * lookX + (y + 0.5 - cy) * lookY) / (snap.ringRadius * q * 0.85 || 1);
        const gaze = smoothstep(0, 1, side) * (0.35 + 0.65 * snap.interest);
        const coreMask = smoothstep(coreLo, 3.4, field + gaze * 0.85);
        rgb = mix(rgb, theme.core, coreMask);

        if (effects >= 2 && !lite) {
          const rim = smoothstep(0.9, 1.25, field) * (1 - smoothstep(1.25, 1.7, field));
          const worldX = (x + 0.5) / q;
          const worldY = (y + 0.5) / q;
          const flow = reduced
            ? 0.5
            : (Math.sin(worldX * 0.021 + flowPhase * 1.1) * Math.cos(worldY * 0.017 - flowPhase * 0.9) +
                Math.sin((worldX + worldY) * 0.013 + flowPhase * 0.5)) *
                0.5 +
              0.5;
          rgb = add(rgb, theme.rim, rim * 0.7);
          rgb = add(rgb, theme.spark, (flow - 0.5) * 0.28 * inner);
          const rfield = this.ring[row + x];
          const caus = smoothstep(0.55, 1.15, rfield) * (1 - smoothstep(1.15, 2.1, rfield));
          rgb = add(rgb, theme.rim, caus * (0.35 + 0.65 * flow) * 0.16 * inner);
          if (snap.tactile > 0.02) {
            const lit = smoothstep(0, 1, side);
            rgb = add(rgb, theme.spark, lit * snap.tactile * 0.55 * inner);
          }
          const top = Math.min(1, Math.max(-1, (y - cy) / (-snap.ringRadius * q * 1.3 || -1))) * 0.1;
          rgb = add(rgb, theme.rim, top * inner);
          rgb = mix(rgb, theme.spark, speedHeat * inner);
          if (gaze > 0.05) rgb = add(rgb, theme.core, gaze * inner * 0.22);
          const catchD = Math.hypot(x + 0.5 - (cx + lookX * snap.ringRadius * q * 0.22), y + 0.5 - (cy + lookY * snap.ringRadius * q * 0.22));
          const catchlight = Math.exp(-(catchD * catchD) / (Math.max(6, snap.scale * 18) ** 2));
          rgb = add(rgb, theme.spark, catchlight * inner * (0.35 + 0.4 * snap.interest));
          rgb = scaleRgb(rgb, breath);
        } else if (effects >= 1) {
          rgb = mix(rgb, theme.core, coreMask * 0.85);
        }

        const o = (row + x) * 4;
        data[o] = Math.round(Math.min(1, Math.max(0, rgb[0])) * 255);
        data[o + 1] = Math.round(Math.min(1, Math.max(0, rgb[1])) * 255);
        data[o + 2] = Math.round(Math.min(1, Math.max(0, rgb[2])) * 255);
        data[o + 3] = Math.round(Math.min(1, alphaMask) * 255);
      }
    }

    const octx = off.getContext("2d");
    if (!octx) return;
    octx.clearRect(0, 0, iw, ih);
    octx.putImageData(image, 0, 0);

    ctx.clearRect(0, 0, cssW, cssH);
    this.time += dt;
    this.drawTrail(ctx, snap, trail, reduced, lite, dt);
    this.drawShadow(ctx, snap);

    if (effects >= 1 && !reduced) {
      ctx.save();
      ctx.filter = `blur(${lite ? 10 : 16}px)`;
      ctx.globalAlpha = 0.45 + glow * 0.08;
      ctx.drawImage(off, 0, 0, cssW, cssH);
      ctx.restore();
    }
    ctx.drawImage(off, 0, 0, cssW, cssH);
    if (snap.sparkle > 0.05 && !reduced) this.drawSparkle(ctx, snap, theme);
  }

  private drawShadow(ctx: CanvasRenderingContext2D, snap: CreatureSnapshot): void {
    const y = snap.centerY + snap.ringRadius * 0.92;
    const gradient = ctx.createRadialGradient(snap.centerX, y, 2, snap.centerX, y, snap.ringRadius * 1.25);
    gradient.addColorStop(0, "rgba(88, 48, 160, 0.28)");
    gradient.addColorStop(1, "rgba(88, 48, 160, 0)");
    ctx.fillStyle = gradient;
    ctx.beginPath();
    ctx.ellipse(snap.centerX, y, snap.ringRadius * 1.05, snap.ringRadius * 0.24, 0, 0, Math.PI * 2);
    ctx.fill();
  }

  private drawTrail(
    ctx: CanvasRenderingContext2D,
    snap: CreatureSnapshot,
    trail: ShowcasePreset | null,
    reduced: boolean,
    lite: boolean,
    dt: number,
  ): void {
    if (reduced || !trail || this.trailId !== trail.id) {
      this.history.length = 0;
      this.trailId = trail?.id ?? "";
    }
    if (reduced || !trail) return;
    if (dt > 0 && this.time - this.lastSample > 0.028) {
      this.lastSample = this.time;
      if (snap.speed > 70) {
        this.history.push({ x: snap.centerX, y: snap.centerY });
        if (this.history.length > (lite ? 20 : 32)) this.history.shift();
      } else if (this.history.length > 0) this.history.shift();
    }
    drawTrail(ctx, this.history, trail, this.time, snap.ringRadius * 0.25, lite);
  }

  private drawSparkle(ctx: CanvasRenderingContext2D, snap: CreatureSnapshot, theme: Theme): void {
    const color = `rgba(${Math.round(theme.spark[0] * 255)}, ${Math.round(theme.spark[1] * 255)}, ${Math.round(theme.spark[2] * 255)}, ${0.35 + snap.sparkle * 0.4})`;
    ctx.fillStyle = color;
    for (let i = 0; i < 5; i++) {
      const a = snap.breathPhase * 3 + i * 1.25;
      const r = snap.ringRadius * (0.9 + (i % 3) * 0.15);
      ctx.beginPath();
      ctx.arc(snap.centerX + Math.cos(a) * r, snap.centerY + Math.sin(a) * r * 0.72, 2.2, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  private ensure(iw: number, ih: number): void {
    if (this.iw === iw && this.ih === ih && this.canvas) return;
    this.iw = iw;
    this.ih = ih;
    this.field = new Float32Array(iw * ih);
    this.ring = new Float32Array(iw * ih);
    this.image = new ImageData(iw, ih);
    if (typeof document === "undefined") return;
    const canvas = document.createElement("canvas");
    canvas.width = iw;
    canvas.height = ih;
    this.canvas = canvas;
  }
}

function add(rgb: Rgb, color: Rgb, amount: number): Rgb {
  return [rgb[0] + color[0] * amount, rgb[1] + color[1] * amount, rgb[2] + color[2] * amount];
}

function scaleRgb(rgb: Rgb, scale: number): Rgb {
  return [rgb[0] * scale, rgb[1] * scale, rgb[2] * scale];
}
