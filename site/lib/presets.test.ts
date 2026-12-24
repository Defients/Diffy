import { describe, expect, it } from "vitest";
import { CATALOG, SHOWCASE, TRAIL_FACTS } from "@/lib/presets";

describe("trail studio facts", () => {
  it("matches the desktop catalog", () => {
    expect(TRAIL_FACTS.presets).toBe(25);
    expect(TRAIL_FACTS.collections).toBe(7);
    expect(TRAIL_FACTS.families).toBe(10);
    expect(TRAIL_FACTS.maxLayers).toBe(4);
    expect(CATALOG).toHaveLength(25);
    expect(new Set(CATALOG.map((entry) => entry.collection)).size).toBe(7);
    expect(SHOWCASE.length).toBeGreaterThanOrEqual(6);
  });
});
