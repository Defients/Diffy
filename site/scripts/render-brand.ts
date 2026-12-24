import { writeFileSync } from "node:fs";
import { Creature } from "../lib/sim/creature";

// Trace the same metaball threshold as CreaturePainter, from an actual settled body.
const creature = new Creature(400, 400, 11);
creature.setReducedMotion(true);
for (let i = 0; i < 48; i++) creature.step(1 / 120);
const snap = creature.snapshot();
const field = (x: number, y: number) => {
  let total = 0;
  for (let i = 0; i < snap.n; i++) {
    const radius = snap.radius[i] * (i === 0 ? 1.4 : 1.2);
    total += radius * radius / ((x - snap.pos[i * 2]) ** 2 + (y - snap.pos[i * 2 + 1]) ** 2 + 800);
  }
  return total;
};
const points = Array.from({ length: 120 }, (_, i) => {
  const a = i / 120 * Math.PI * 2;
  let lo = 0, hi = 170;
  for (let j = 0; j < 18; j++) {
    const mid = (lo + hi) / 2;
    if (field(snap.centerX + Math.cos(a) * mid, snap.centerY + Math.sin(a) * mid) > 1.25) lo = mid; else hi = mid;
  }
  return [100 + Math.cos(a) * (lo + hi) / 2, 100 + Math.sin(a) * (lo + hi) / 2];
});
const path = points.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(2)},${y.toFixed(2)}`).join("") + "Z";
writeFileSync("lib/render/brand.ts", `/** Traced from the seeded soft-body metaball field. Regenerate with scripts/render-brand.ts. */\nexport const BRAND_SILHOUETTE = ${JSON.stringify(path)};\n`);
const defs = `<defs><radialGradient id="body" cx="43%" cy="33%" r="65%"><stop stop-color="#f4ceff"/><stop offset=".35" stop-color="#c480ff"/><stop offset=".7" stop-color="#8a3ffc"/><stop offset="1" stop-color="#492078"/></radialGradient></defs>`;
writeFileSync("app/icon.svg", `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200">${defs}<path d="${path}" fill="url(#body)" stroke="#d5b2ff" stroke-width="2"/></svg>\n`);
writeFileSync("public/diffy-silhouette.svg", `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200" role="img" aria-label="Dïffy, traced from its soft-body simulation">${defs}<path d="${path}" fill="url(#body)" stroke="#d5b2ff" stroke-width="1"/></svg>\n`);
