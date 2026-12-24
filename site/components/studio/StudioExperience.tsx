"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { SHOWCASE } from "@/lib/presets";
import { CreatureStage } from "@/components/creature/CreatureStage";
import { TrailSketch } from "@/components/studio/TrailSketch";

export function StudioExperience() {
  const [selected, setSelected] = useState(SHOWCASE[0]);
  const [paused, setPaused] = useState(false);
  const stage = useRef<HTMLDivElement>(null);
  return <>
    <div ref={stage} className="studio-stage-anchor"><CreatureStage variant="studio" initialTrail={selected.id} onTrailChange={id => setSelected(SHOWCASE.find(p => p.id === id) ?? SHOWCASE[0])} /></div>
    <section className="section-block" aria-labelledby="trail-title">
      <div className="section-heading"><div><p className="eyebrow">Light with a little attitude</p><h2 id="trail-title">Find your afterglow.</h2></div>
        <button className="gesture-action" type="button" aria-pressed={paused} onClick={() => setPaused(p => !p)}>{paused ? "Resume previews" : "Pause previews"}</button>
      </div>
      <p className="section-intro">Eight source-inspired effects. One very expressive creature. Choose a trail, then drag Dïffy above to see it follow.</p>
      <div className="trail-gallery" role="group" aria-label="Featured trails">
        {SHOWCASE.map(preset => <article className={`trail-card ${selected.id === preset.id ? "selected" : ""}`} key={preset.id}>
          <TrailSketch preset={preset} paused={paused} />
          <div className="trail-card-copy"><p className="eyebrow">{preset.collection} / {preset.family}</p><h3>{preset.name}</h3><p>{preset.line}</p>
            <div className="trail-card-actions"><button type="button" className="gesture-action" aria-pressed={selected.id === preset.id} onClick={() => {
              setSelected(preset);
              stage.current?.scrollIntoView({ block: "start", behavior: "instant" });
              stage.current?.querySelector<HTMLElement>(".terrarium")?.focus({ preventScroll: true });
            }}>{selected.id === preset.id ? "Selected ✓" : "Apply above"}</button>
              <Link href={`/play?trail=${preset.id}`} className="text-link" aria-label={`Try ${preset.name} in playground`}>Play ↗</Link></div>
          </div>
        </article>)}
      </div>
      <p className="motion-note">Browser adaptations of native palettes and geometry; the Windows renderer supports additional layers and blending. Previews sleep offscreen and stay still with reduced motion.</p>
    </section>
  </>;
}
