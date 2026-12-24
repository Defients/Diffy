/**
 * Desktop personality presets from diffy/config.py PERSONALITIES.
 * Knobs the preset does not set stay at the behavior defaults.
 */

export type PersonalityId = "chill" | "playful" | "hyper" | "shy";

export type Personality = {
  id: PersonalityId;
  label: string;
  /** Short line from The Nest. */
  nest: string;
  line: string;
  activity: number;
  curiosity: number;
  shyness: number;
  expressiveness: number;
  maneuverCooldown: number;
  preferredDistance: number;
  scareRadius: number;
  interestRadius: number;
};

const DEFAULTS = {
  preferredDistance: 160,
  scareRadius: 170,
  interestRadius: 460,
};

export const PERSONALITIES: Record<PersonalityId, Personality> = {
  chill: {
    id: "chill",
    label: "Chill",
    nest: "Low-key drifter. Rarely shows off.",
    line: "Slow breath, short wander, harder to impress.",
    activity: 0.35,
    curiosity: 0.35,
    shyness: 0.35,
    expressiveness: 0.35,
    maneuverCooldown: 14,
    ...DEFAULTS,
  },
  playful: {
    id: "playful",
    label: "Playful",
    nest: "Curious companion. Loves attention.",
    line: "Comes over to see what you're doing.",
    activity: 0.6,
    curiosity: 0.65,
    shyness: 0.3,
    expressiveness: 0.7,
    maneuverCooldown: 7,
    ...DEFAULTS,
  },
  hyper: {
    id: "hyper",
    label: "Hyper",
    nest: "High energy. Big moves, often.",
    line: "Already moving. Will absolutely overdo it.",
    activity: 0.9,
    curiosity: 0.7,
    shyness: 0.15,
    expressiveness: 0.95,
    maneuverCooldown: 3.5,
    ...DEFAULTS,
  },
  shy: {
    id: "shy",
    label: "Shy",
    nest: "Keeps distance. Skittish, gentle.",
    line: "A wider berth, and it flinches sooner.",
    activity: 0.45,
    curiosity: 0.4,
    shyness: 0.8,
    expressiveness: 0.4,
    maneuverCooldown: 12,
    preferredDistance: 230,
    scareRadius: 230,
    interestRadius: 460,
  },
};

export const PERSONALITY_IDS: PersonalityId[] = ["chill", "playful", "hyper", "shy"];

export function isPersonality(value: string | null | undefined): value is PersonalityId {
  return value === "chill" || value === "playful" || value === "hyper" || value === "shy";
}
