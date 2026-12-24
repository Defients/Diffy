import type { Metadata } from "next";
import { Suspense } from "react";
import { Playground } from "@/components/creature/Playground";

export const metadata: Metadata = {
  title: "Play",
  description:
    "Pet, poke, drag, and beckon a browser Dïffy. Switch between Chill, Playful, Hyper, and Shy, or watch a demonstration.",
  alternates: { canonical: "/play/" },
};

export default function PlayPage() {
  return (
    <main className="page-width inner-page">
      <div className="page-intro">
      <p className="eyebrow">A small space for big feelings</p>
      <h1>Meet the <em>mischief.</em></h1>
      <p>Press and hold to pet. Tap to poke. Drag to stretch. This is the browser creature; the Windows one has your whole desktop to roam.</p>
      </div>
      <div>
        <Suspense fallback={<div className="terrarium min-h-[460px]" />}>
          <Playground />
        </Suspense>
      </div>
    </main>
  );
}
