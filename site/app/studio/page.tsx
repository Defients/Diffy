import type { Metadata } from "next";
import { StudioExperience } from "@/components/studio/StudioExperience";
import { CATALOG, TRAIL_FACTS } from "@/lib/presets";

export const metadata: Metadata = {
  title: "Studio", description: "Dïffy's colors, size, and Trail Studio. Twenty-five desktop presets across seven collections, with eight interactive browser adaptations.",
  alternates: { canonical: "/studio" },
};
const collections = [...new Set(CATALOG.map(entry => entry.collection))];
export default function StudioPage() {
  return <main className="page-width inner-page">
    <div className="page-intro"><p className="eyebrow">The appearance studio</p><h1>A very personal<br /><em>kind of peculiar.</em></h1><p>Same little organism. Your colors, your glow, your afterglow. Drag Dïffy to reveal its trail, then find another favorite below.</p></div>
    <StudioExperience />
    <section className="section-block catalog"><p className="eyebrow">The complete desktop collection</p><h2>All {TRAIL_FACTS.presets}. All a little different.</h2><p className="section-intro">The Windows editor has {TRAIL_FACTS.collections} collections, {TRAIL_FACTS.families} geometry families, and up to {TRAIL_FACTS.maxLayers} layers. Alpha, add, screen, and contrast blending. The full editor lives in the desktop app.</p>
      <div className="catalog-grid">{collections.map(collection => <div key={collection}><h3>{collection}</h3><ul>{CATALOG.filter(e => e.collection === collection).map(entry => <li key={entry.name}><strong>{entry.name}</strong><small>{entry.note}</small></li>)}</ul></div>)}</div>
      <p className="motion-note">Geometry families: {TRAIL_FACTS.familiesList.join(", ")}. Legacy Zwoop retains its historic catalog name; the product is Dïffy.</p>
    </section>
  </main>;
}
