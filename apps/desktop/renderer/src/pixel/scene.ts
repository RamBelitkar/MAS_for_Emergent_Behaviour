// What the pixel town draws: a plain copy of what the town service (or the observer) reported.
// The renderer interpolates movement between reports for display only; it never infers state.
export type SceneLocation = { id: string; kind: string; x: number; y: number };
export type SceneNode = { location: string; resource: string; level: number; capacity: number };
export type SceneAgent = {
  id: string;
  name: string;
  role: string;
  location: string;
  activity?: string | null;
  status: string;
  health?: number;
  energy?: number;
};
export type SceneStructure = { location: string; type: string };
export type Scene = {
  tick: number;
  locations: SceneLocation[];
  roads: [string, string][];
  nodes: SceneNode[];
  agents: SceneAgent[];
  structures?: SceneStructure[];
  timeOfDay?: string | null;
  season?: string | null;
  weather?: string | null;
  /** Second line of each building's name plate, e.g. "3 trading". */
  labels?: Record<string, string>;
};

export type Icon = "coin" | "talk" | "food" | "wood" | "stone" | "herbs" | "hammer" | "zzz" | "alert" | "heart" | "down" | "vote" | "flag";

export const placeName = (id: string) =>
  id.replace(/^loc-/, "").replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

/** Stable small hash for picking looks from an id. */
export function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
}

/** Seeded PRNG (mulberry32) so a town looks the same every time it is drawn. */
export function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
