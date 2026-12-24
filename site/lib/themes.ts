/** Color identity from diffy/render/theme.py. RGB channels are 0..1. */

export type Rgb = readonly [number, number, number];

export type ThemeId =
  | "cosmos"
  | "orchid"
  | "lagoon"
  | "ember"
  | "solar"
  | "verdant"
  | "crimson"
  | "arctic"
  | "sakura"
  | "prism";

export type Theme = {
  id: ThemeId;
  name: string;
  deep: Rgb;
  mid: Rgb;
  core: Rgb;
  rim: Rgb;
  spark: Rgb;
};

export const THEMES: Record<ThemeId, Theme> = {
  cosmos: {
    id: "cosmos",
    name: "Cosmos",
    deep: [0.3, 0.08, 0.62],
    mid: [0.62, 0.18, 0.95],
    core: [0.93, 0.55, 1],
    rim: [0.72, 0.8, 1],
    spark: [0.3, 0.95, 1],
  },
  orchid: {
    id: "orchid",
    name: "Orchid",
    deep: [0.42, 0.07, 0.55],
    mid: [0.85, 0.22, 0.85],
    core: [1, 0.66, 0.98],
    rim: [1, 0.75, 0.9],
    spark: [0.55, 0.85, 1],
  },
  lagoon: {
    id: "lagoon",
    name: "Lagoon",
    deep: [0.05, 0.32, 0.55],
    mid: [0.15, 0.65, 0.9],
    core: [0.6, 0.98, 1],
    rim: [0.65, 0.9, 1],
    spark: [0.75, 0.6, 1],
  },
  ember: {
    id: "ember",
    name: "Ember",
    deep: [0.48, 0.1, 0.4],
    mid: [0.92, 0.3, 0.62],
    core: [1, 0.7, 0.8],
    rim: [1, 0.82, 0.65],
    spark: [0.4, 0.9, 1],
  },
  solar: {
    id: "solar",
    name: "Solar",
    deep: [0.5, 0.2, 0.02],
    mid: [0.95, 0.55, 0.1],
    core: [1, 0.85, 0.45],
    rim: [1, 0.9, 0.6],
    spark: [1, 0.95, 0.4],
  },
  verdant: {
    id: "verdant",
    name: "Verdant",
    deep: [0.04, 0.28, 0.1],
    mid: [0.15, 0.72, 0.3],
    core: [0.65, 1, 0.6],
    rim: [0.55, 0.95, 0.7],
    spark: [0.55, 1, 0.8],
  },
  crimson: {
    id: "crimson",
    name: "Crimson",
    deep: [0.38, 0.03, 0.08],
    mid: [0.82, 0.1, 0.2],
    core: [1, 0.55, 0.6],
    rim: [1, 0.68, 0.7],
    spark: [1, 0.75, 0.35],
  },
  arctic: {
    id: "arctic",
    name: "Arctic",
    deep: [0.05, 0.16, 0.45],
    mid: [0.35, 0.65, 1],
    core: [0.85, 0.97, 1],
    rim: [0.8, 0.95, 1],
    spark: [0.55, 0.9, 1],
  },
  sakura: {
    id: "sakura",
    name: "Sakura",
    deep: [0.48, 0.1, 0.28],
    mid: [0.95, 0.4, 0.58],
    core: [1, 0.8, 0.88],
    rim: [1, 0.85, 0.92],
    spark: [0.85, 0.65, 1],
  },
  prism: {
    id: "prism",
    name: "Prism",
    deep: [0.15, 0.08, 0.42],
    mid: [0.55, 0.25, 0.95],
    core: [1, 0.85, 0.95],
    rim: [1, 0.8, 0.5],
    spark: [0.35, 1, 0.75],
  },
};

export const THEME_IDS = Object.keys(THEMES) as ThemeId[];

export function themeHex(rgb: Rgb): string {
  const hex = rgb
    .map((channel) =>
      Math.round(Math.min(1, Math.max(0, channel)) * 255)
        .toString(16)
        .padStart(2, "0"),
    )
    .join("");
  return `#${hex}`;
}
