/** Trail Studio facts verified from diffy/trails. The browser drawings are previews, not the desktop engine. */

export const TRAIL_FACTS = {
  presets: 25,
  collections: 7,
  families: 10,
  maxLayers: 4,
  familiesList: [
    "ribbon",
    "beam",
    "particles",
    "smoke",
    "sparks",
    "segmented",
    "spiral",
    "echo",
    "branching",
    "legacy",
  ],
} as const;

export type SketchKind = "ribbon" | "sparks" | "branch" | "helix" | "echo" | "spiral" | "smoke" | "stars";

export type ShowcasePreset = {
  id: string;
  name: string;
  collection: string;
  family: string;
  line: string;
  stops: readonly string[];
  kind: SketchKind;
};

export const SHOWCASE: readonly ShowcasePreset[] = [
  {
    id: "nebula_silk",
    name: "Nebula Silk",
    collection: "Cosmic",
    family: "Ribbon and stars",
    line: "A wide violet ribbon with cyan dust drifting off it.",
    stops: ["#D896FF", "#7B2CBF", "#48CAE4"],
    kind: "ribbon",
  },
  {
    id: "solar_flare",
    name: "Solar Flare",
    collection: "Elemental",
    family: "Ribbon and sparks",
    line: "A hot coronal ribbon that throws streaks when it accelerates.",
    stops: ["#FFE08A", "#FF7A18", "#FF3D8A"],
    kind: "sparks",
  },
  {
    id: "storm_arc",
    name: "Storm Arc",
    collection: "Elemental",
    family: "Branching",
    line: "A jittered bolt with short forks and a fast halo.",
    stops: ["#E8F7FF", "#7AD7FF", "#6C4CFF"],
    kind: "branch",
  },
  {
    id: "frostwake",
    name: "Frostwake",
    collection: "Elemental",
    family: "Spiral and diamonds",
    line: "Two icy strands, shedding crystals as they turn.",
    stops: ["#E7FBFF", "#8BE9FF", "#6C8CFF"],
    kind: "helix",
  },
  {
    id: "ghost_veil",
    name: "Ghost Veil",
    collection: "Ethereal",
    family: "Echo",
    line: "Hollow afterimages of the body, under a gauze ribbon.",
    stops: ["#F4E9FF", "#C9B6FF", "#7E6BFF"],
    kind: "echo",
  },
  {
    id: "candy_swirl",
    name: "Candy Swirl",
    collection: "Playful",
    family: "Spiral",
    line: "Three pastel strands braided into one sweet helix.",
    stops: ["#FF8AD4", "#FFD36E", "#7CFFD2"],
    kind: "spiral",
  },
  {
    id: "ink_in_water",
    name: "Ink in Water",
    collection: "Experimental",
    family: "Smoke and ribbon",
    line: "A dark tendril that blooms into a luminous edge.",
    stops: ["#1B1240", "#3D2A7A", "#48CAE4"],
    kind: "smoke",
  },
  {
    id: "pixie_dust",
    name: "Pixie Dust",
    collection: "Playful",
    family: "Particles",
    line: "Spinning glitter. No ribbon, just mischief.",
    stops: ["#FFE9A8", "#F2A6FF", "#8AF7FF"],
    kind: "stars",
  },
] as const;

export type CatalogEntry = { name: string; collection: string; note: string };

export const CATALOG: readonly CatalogEntry[] = [
  { collection: "Cosmic", name: "Nebula Silk", note: "Violet ribbon, cyan dust" },
  { collection: "Cosmic", name: "Astral Wake", note: "Wide indigo wake, thin core" },
  { collection: "Cosmic", name: "Stardust", note: "Scattered star particles" },
  { collection: "Cosmic", name: "Event Horizon", note: "Dark core inside a bright rim" },
  { collection: "Elemental", name: "Solar Flare", note: "Corona and prominence streaks" },
  { collection: "Elemental", name: "Frostwake", note: "Icy helix and shards" },
  { collection: "Elemental", name: "Storm Arc", note: "Forked electric spline" },
  { collection: "Elemental", name: "Ember Drift", note: "Smoke under rising cinders" },
  { collection: "Ethereal", name: "Ghost Veil", note: "Body echoes under gauze" },
  { collection: "Ethereal", name: "Aurora Threads", note: "Three waving curtains" },
  { collection: "Ethereal", name: "Moon Mist", note: "Quiet silver vapor" },
  { collection: "Ethereal", name: "Spirit Ribbon", note: "Filament over lavender mist" },
  { collection: "Energetic", name: "Plasma Jet", note: "Hot beam and exhaust" },
  { collection: "Energetic", name: "Ion Pulse", note: "Pulsing beam, ring nodes" },
  { collection: "Energetic", name: "Laser Thread", note: "A thin coherent filament" },
  { collection: "Energetic", name: "Hyperdrive", note: "Stretches hard when it dives" },
  { collection: "Playful", name: "Pixie Dust", note: "High-spin glitter" },
  { collection: "Playful", name: "Bubble Pop", note: "Iridescent rings that rise" },
  { collection: "Playful", name: "Confetti Comet", note: "Streamer and tumbling shards" },
  { collection: "Playful", name: "Candy Swirl", note: "Pastel three-strand braid" },
  { collection: "Experimental", name: "Double Helix", note: "Counter-rotating strands" },
  { collection: "Experimental", name: "Fractal Echo", note: "Branches plus afterimages" },
  { collection: "Experimental", name: "Quantum Scatter", note: "Lattice nodes and shards" },
  { collection: "Experimental", name: "Ink in Water", note: "Contrast ink, cyan edge" },
  { collection: "Legacy", name: "Legacy Zwoop", note: "The original short speed-gated swoosh, kept under its old name" },
];

export function showcaseById(id: string): ShowcasePreset {
  return SHOWCASE.find((preset) => preset.id === id) ?? SHOWCASE[0];
}
