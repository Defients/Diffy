"use client";

import { useSearchParams } from "next/navigation";
import { CreatureStage } from "@/components/creature/CreatureStage";
import { isPersonality } from "@/lib/personalities";
import { showcaseById } from "@/lib/presets";

export function Playground() {
  const params = useSearchParams();
  const requested = params.get("personality");
  const initial = isPersonality(requested) ? requested : "playful";
  const trail = showcaseById(params.get("trail") ?? "").id;
  return <CreatureStage key={`${initial}-${trail}`} variant="play" initialPersonality={initial} initialTrail={trail} />;
}
