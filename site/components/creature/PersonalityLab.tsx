"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { PERSONALITIES, PERSONALITY_IDS } from "@/lib/personalities";
import { Creature } from "@/lib/sim/creature";
import { CreaturePainter } from "@/lib/render/painter";
import { THEMES } from "@/lib/themes";
import { canvasContext, observeCanvas } from "@/lib/render/lifecycle";

/** A controlled comparison: identical seed, scale, start and target, source personalities. */
export function PersonalityLab() {
  const ref = useRef<HTMLCanvasElement>(null);
  const creatures = useRef<Creature[]>([]);
  const elapsed = useRef(0);
  const runRef = useRef(false);
  const [running, setRunning] = useState(false);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const painters = PERSONALITY_IDS.map(() => new CreaturePainter());
    let layout = "";
    return observeCanvas(canvas, (dt, w, h, reduce) => {
      const cols = w < 650 ? 2 : 4, cellW = w / cols, cellH = h / (4 / cols);
      if (layout !== `${w}:${h}`) {
        layout = `${w}:${h}`;
        creatures.current = PERSONALITY_IDS.map(id => {
          const sim = new Creature(cellW, cellH, 31);
          sim.setPersonality(id); sim.setReducedMotion(reduce); sim.setSize(0.65); sim.body.setScale(0.65, true);
          place(sim, cellW * 0.3, cellH * 0.5);
          return sim;
        });
        runRef.current = false; setRunning(false);
      }
      const ctx = canvasContext(canvas, w, h, true);
      if (!ctx) return;
      ctx.clearRect(0, 0, w, h);
      elapsed.current += dt;
      if (runRef.current && elapsed.current > 6) { runRef.current = false; setRunning(false); }
      creatures.current.forEach((sim, i) => {
        sim.setReducedMotion(reduce);
        if (runRef.current && dt) sim.step(dt);
        sim.consumeEvents();
        ctx.save(); ctx.translate((i % cols) * cellW, Math.floor(i / cols) * cellH);
        ctx.beginPath(); ctx.rect(0, 0, cellW, cellH); ctx.clip();
        painters[i].draw(ctx, cellW, cellH, sim.snapshot(), THEMES.cosmos, 1, 0.95, null, true, reduce, dt);
        ctx.fillStyle = "#c77dff"; ctx.beginPath(); ctx.arc(cellW * 0.82, cellH * 0.5, 3, 0, Math.PI * 2); ctx.fill();
        ctx.strokeStyle = "#c77dff55"; ctx.beginPath(); ctx.arc(cellW * 0.82, cellH * 0.5, 13, 0, Math.PI * 2); ctx.stroke();
        ctx.restore();
      });
    }, { paused: () => !runRef.current, fps: 24, onSuspend: () => creatures.current.forEach(c => c.cancelInteraction()) });
  }, []);
  return <div className="personality-lab">
    <div className="lab-top"><p>One invitation. Four very different answers.</p><button className="gesture-action" type="button" onClick={() => {
      runRef.current = !runRef.current;
      setRunning(runRef.current);
      if (runRef.current) {
        elapsed.current = 0;
        creatures.current.forEach(sim => { sim.reset(); place(sim, sim.w * 0.3, sim.h * 0.5); sim.beckonTo(sim.w * 0.82, sim.h * 0.5); });
      }
      ref.current?.dispatchEvent(new Event("habitat-change"));
    }}>{running ? "Pause comparison" : "Call them over ↗"}</button></div>
    <div className="lab-stage"><canvas ref={ref} aria-hidden="true" /><div className="lab-labels">{PERSONALITY_IDS.map(id => <div key={id}><Link href={`/play?personality=${id}`}>{PERSONALITIES[id].label} ↗</Link><small>{id === "chill" ? "Taking its time." : id === "playful" ? "Glad you asked." : id === "hyper" ? "Already on the way." : "From a safe distance."}</small></div>)}</div></div>
    <p className="motion-note">Same starting point. Same call. Speed and stopping distance come from the desktop personality settings. A six-second browser comparison; motion only starts when you ask.</p>
    <p className="sr-only">Chill approaches slowly, Playful eagerly, Hyper most energetically. Shy approaches cautiously and stops farther away.</p>
  </div>;
}
function place(sim: Creature, x: number, y: number) {
  const c = sim.center();
  for (let i = 0; i < sim.body.n; i++) { sim.body.pos[i * 2] += x - c.x; sim.body.pos[i * 2 + 1] += y - c.y; }
}
