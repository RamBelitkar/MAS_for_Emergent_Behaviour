// Pixel-art palette (README_DESIGN_SYSTEM §9). The pixel town is an illustration, not a chart, so its
// colours live here instead of tokens.css; this is the only file exempt from the raw-colour rule
// (scripts/check-tokens.mjs). Data marks drawn over the map (selection, status) still use the
// status colours, repeated here because the canvas cannot read CSS variables cheaply per frame.
export const P = {
  outline: "#2b1d16",
  shadow: "#00000040",
  // ground, per season
  grass: {
    spring: ["#5fa83f", "#6db849", "#548f39"],
    summer: ["#5a9e3a", "#68ad45", "#4d8a33"],
    autumn: ["#9a9a3c", "#b0a445", "#857f34"],
    winter: ["#dfe8ec", "#eef3f5", "#c9d6dc"],
  },
  flowers: ["#f2d64b", "#ee7fac", "#ffffff", "#9887ef"],
  dirt: "#b88a55",
  dirtDark: "#9a6f42",
  dirtLight: "#cfa36b",
  cobble: "#a8a29a",
  cobbleDark: "#8a847d",
  cobbleLight: "#c4beb5",
  water: ["#3d8fd6", "#4fa3e6", "#2f78bd"],
  foam: "#bfe3ff",
  plank: "#8a5a34",
  plankDark: "#6b4426",
  // building materials
  wall: "#e8d3a8",
  wallShade: "#cdb486",
  timber: "#6b4426",
  stone: "#9c9a96",
  stoneDark: "#7a7874",
  stoneLight: "#bdbab4",
  roofs: [
    ["#c8553d", "#a3402c"],
    ["#3f6fb5", "#2f548c"],
    ["#4f8a3c", "#3c6c2d"],
    ["#8a4fb5", "#6b3c8c"],
    ["#c88a2d", "#a06c1f"],
  ],
  window: "#5a7fa8",
  windowLit: "#ffd86b",
  door: "#5a3a22",
  awning: [
    ["#e24d4d", "#f5f0e6"],
    ["#3f8fd6", "#f5f0e6"],
    ["#e2a33d", "#f5f0e6"],
  ],
  crate: "#a0703f",
  wheat: ["#e8c547", "#d4ad2f"],
  crops: ["#6fb34a", "#4f8f35"],
  soil: "#7a5233",
  soilDark: "#61401f",
  leaf: ["#3f8a35", "#2f6e28", "#52a043"],
  leafAutumn: ["#d0782d", "#b85c22", "#e0a03d"],
  leafWinter: ["#e9f0f2", "#cfdce2", "#ffffff"],
  trunk: "#6b4426",
  rock: ["#8f8c87", "#6f6c68", "#b1aea8"],
  flag: "#e24d4d",
  gold: "#f2c230",
  // people
  skin: ["#f2c9a0", "#d9a47a", "#b07a52", "#7d5236"],
  hair: ["#2b1d16", "#6b4426", "#c8a04a", "#a3402c", "#e8e2d6", "#3a3a3a"],
  shirts: ["#3f8fd6", "#e2733d", "#4f9a3c", "#c8553d", "#8a4fb5", "#d4ad2f", "#3fa89a", "#d8689a"],
  pants: ["#3b4a6b", "#5a4632", "#46464f"],
  // overlays
  night: "#0b1440",
  dusk: "#f08a3c",
  fog: "#e6eef2",
  rain: "#a8c8ff",
  snow: "#ffffff",
  smoke: "#d8d8d8",
  // HUD marks drawn on the canvas
  select: "#f2c230",
  labelBg: "#2b1d16e0",
  labelInk: "#f5ecd8",
  labelSub: "#e8c98a",
  good: "#0aac23",
  warning: "#fbb315",
  critical: "#dc3c3d",
  bubble: "#fffaf0",
} as const;

export type Season = keyof typeof P.grass;
export const seasonOf = (s: string | null | undefined): Season =>
  s === "spring" || s === "summer" || s === "autumn" || s === "winter" ? s : "summer";
