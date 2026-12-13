// Static layer of the pixel town: ground, river, roads, buildings and trees, drawn once per map /
// season into an offscreen canvas at native resolution (1 unit = 1 screen pixel at zoom 1).
// Buildings are chosen from the location kind and the resources found there, never from names.
import { P, type Season } from "./palette";
import { hash, rng, type Scene } from "./scene";

export const TILE = 16;
const UNIT = 8 * TILE; // one layout unit
const PAD = 6 * TILE;

type Ctx = CanvasRenderingContext2D;
type Rect = { x0: number; y0: number; x1: number; y1: number };

export type Spot = {
  id: string;
  kind: string;
  cx: number;
  cy: number;
  /** Where agents stand or wander while at this location. */
  area: Rect;
  /** Anchor (centre, top) of the name plate. */
  plate: { x: number; y: number };
  resources: string[];
};

export type Terrain = {
  canvas: HTMLCanvasElement;
  w: number;
  h: number;
  spots: Record<string, Spot>;
  /** Polyline along the road for each connected pair, keyed "a|b" (both directions stored). */
  paths: Map<string, [number, number][]>;
  adjacency: Map<string, string[]>;
  windows: [number, number][];
  chimneys: [number, number][];
  mills: [number, number][];
  fountains: [number, number][];
  key: string;
};

export const pick = <T,>(arr: readonly T[], i: number): T => arr[((i % arr.length) + arr.length) % arr.length]!;

function r(c: Ctx, x: number, y: number, w: number, h: number, color: string) {
  c.fillStyle = color;
  c.fillRect(Math.round(x), Math.round(y), Math.round(w), Math.round(h));
}

function box(c: Ctx, x: number, y: number, w: number, h: number, fill: string, line: string = P.outline) {
  r(c, x, y, w, h, line);
  r(c, x + 1, y + 1, w - 2, h - 2, fill);
}

export function terrainKey(scene: Scene, season: Season): string {
  const locs = scene.locations.map((l) => `${l.id}:${l.kind}:${l.x}:${l.y}`).join(",");
  const res = [...new Set(scene.nodes.map((n) => `${n.location}:${n.resource}`))].sort().join(",");
  const st = (scene.structures ?? []).map((s) => `${s.location}:${s.type}`).sort().join(",");
  return `${season}|${locs}|${scene.roads.map((e) => e.join("-")).join(",")}|${res}|${st}`;
}

export function buildTerrain(scene: Scene, season: Season): Terrain {
  const xs = scene.locations.map((l) => l.x), ys = scene.locations.map((l) => l.y);
  const x0 = Math.min(...xs, 0), y0 = Math.min(...ys, 0);
  const x1 = Math.max(...xs, 0), y1 = Math.max(...ys, 0);
  const w = Math.round((x1 - x0) * UNIT + 2 * PAD + 6 * TILE);
  const h = Math.round((y1 - y0) * UNIT + 2 * PAD);
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const c = canvas.getContext("2d")!;
  const t: Terrain = {
    canvas, w, h, spots: {}, paths: new Map(), adjacency: new Map(),
    windows: [], chimneys: [], mills: [], fountains: [], key: terrainKey(scene, season),
  };
  const resAt: Record<string, string[]> = {};
  for (const n of scene.nodes) (resAt[n.location] ??= []).includes(n.resource) || resAt[n.location]!.push(n.resource);
  for (const l of scene.locations) {
    const cx = Math.round(PAD + (l.x - x0) * UNIT), cy = Math.round(PAD + (l.y - y0) * UNIT);
    t.spots[l.id] = {
      id: l.id, kind: l.kind, cx, cy,
      area: { x0: cx - 34, y0: cy - 14, x1: cx + 34, y1: cy + 26 },
      plate: { x: cx, y: cy - 52 },
      resources: resAt[l.id] ?? [],
    };
  }
  const seed = hash(t.key);
  const rand = rng(seed);

  // ground
  const g = P.grass[season];
  r(c, 0, 0, w, h, g[0]!);
  for (let i = 0; i < (w * h) / 40; i++) {
    const x = rand() * w, y = rand() * h;
    r(c, x, y, rand() < 0.5 ? 2 : 1, 1, rand() < 0.5 ? g[1]! : g[2]!);
  }
  if (season !== "winter")
    for (let i = 0; i < (w * h) / 2600; i++) r(c, rand() * w, rand() * h, 1, 1, pick(P.flowers, Math.floor(rand() * 4)));

  // river: in the widest vertical gap between buildings, or past the east edge
  const cols = Object.values(t.spots).map((s) => s.cx).sort((a, b) => a - b);
  let riverX = (cols[cols.length - 1] ?? 0) + 3.5 * TILE, best = 0;
  for (let i = 1; i < cols.length; i++) {
    const gap = cols[i]! - cols[i - 1]!;
    if (gap > best && gap >= 9 * TILE) { best = gap; riverX = (cols[i]! + cols[i - 1]!) / 2; }
  }
  const RW = 2.5 * TILE;
  const riverAt = (y: number) => riverX + Math.round(Math.sin(y / 70) * 10 + Math.sin(y / 23) * 3);
  for (let y = 0; y < h; y += 2) {
    const cx = riverAt(y);
    r(c, cx - RW / 2 - 2, y, RW + 4, 2, P.dirtDark);
    r(c, cx - RW / 2, y, RW, 2, P.water[0]);
    if ((y / 2) % 5 === 0) r(c, cx - RW / 2 + ((y * 7) % (RW - 6)), y, 5, 1, P.water[1]);
    if ((y / 2) % 7 === 3) r(c, cx - RW / 2 + ((y * 13) % (RW - 4)), y, 3, 1, P.foam);
  }

  // roads (L-shaped, 2 tiles wide) with bridges over the river
  const segs: Rect[] = [];
  const RD = 18;
  const addAdj = (a: string, b: string) => {
    (t.adjacency.get(a) ?? t.adjacency.set(a, []).get(a)!).push(b);
  };
  for (const [a, b] of scene.roads) {
    const p = t.spots[a], q = t.spots[b];
    if (!p || !q) continue;
    const pts: [number, number][] = [[p.cx, p.cy], [q.cx, p.cy], [q.cx, q.cy]];
    t.paths.set(`${a}|${b}`, pts);
    t.paths.set(`${b}|${a}`, [...pts].reverse());
    addAdj(a, b);
    addAdj(b, a);
    segs.push({ x0: Math.min(p.cx, q.cx) - RD / 2, y0: p.cy - RD / 2, x1: Math.max(p.cx, q.cx) + RD / 2, y1: p.cy + RD / 2 });
    segs.push({ x0: q.cx - RD / 2, y0: Math.min(p.cy, q.cy) - RD / 2, x1: q.cx + RD / 2, y1: Math.max(p.cy, q.cy) + RD / 2 });
  }
  for (const s of segs) r(c, s.x0 - 1, s.y0 - 1, s.x1 - s.x0 + 2, s.y1 - s.y0 + 2, P.dirtDark);
  for (const s of segs) {
    r(c, s.x0, s.y0, s.x1 - s.x0, s.y1 - s.y0, P.dirt);
    for (let i = 0; i < ((s.x1 - s.x0) * (s.y1 - s.y0)) / 30; i++)
      r(c, s.x0 + rand() * (s.x1 - s.x0 - 2), s.y0 + rand() * (s.y1 - s.y0 - 1), 2, 1, rand() < 0.5 ? P.dirtLight : P.dirtDark);
  }
  for (const s of segs) {
    const horizontal = s.x1 - s.x0 > s.y1 - s.y0;
    const ry = (s.y0 + s.y1) / 2, rx = riverAt(ry);
    if (horizontal && s.x0 < rx - RW / 2 && s.x1 > rx + RW / 2) {
      const bx = rx - RW / 2 - 6, bw = RW + 12;
      r(c, bx, s.y0 - 3, bw, s.y1 - s.y0 + 6, P.plankDark);
      for (let x = bx + 1; x < bx + bw - 1; x += 4) r(c, x, s.y0 - 2, 3, s.y1 - s.y0 + 4, P.plank);
      r(c, bx, s.y0 - 4, bw, 2, P.timber);
      r(c, bx, s.y1 + 2, bw, 2, P.timber);
    }
  }

  // buildings, back to front
  const order = Object.values(t.spots).sort((a, b) => a.cy - b.cy);
  const structuresAt: Record<string, string[]> = {};
  for (const s of scene.structures ?? []) (structuresAt[s.location] ??= []).push(s.type);
  for (const s of order) drawPlace(c, t, s, season, rand);
  for (const s of order) {
    (structuresAt[s.id] ?? []).forEach((_type, i) => {
      const ang = -0.6 + i * 0.9, x = s.cx + Math.cos(ang) * 64, y = s.cy + Math.sin(ang) * 40;
      house(c, t, x - 10, y - 6, 20, 12, 4, false);
    });
  }

  // trees on open grass
  const blocked = (x: number, y: number) =>
    Object.values(t.spots).some((s) => Math.abs(s.cx - x) < 66 && Math.abs(s.cy - y) < 56) ||
    segs.some((s) => x > s.x0 - 12 && x < s.x1 + 12 && y > s.y0 - 20 && y < s.y1 + 6) ||
    Math.abs(riverAt(y) - x) < RW / 2 + 12;
  const trees: [number, number][] = [];
  for (let i = 0; i < (w * h) / 2200; i++) {
    const x = rand() * w, y = rand() * h;
    if (!blocked(x, y)) trees.push([x, y]);
  }
  trees.sort((a, b) => a[1] - b[1]).forEach(([x, y]) => tree(c, x, y, season, rand() < 0.3 ? 1 : 0));
  return t;
}

// ---------------------------------------------------------------- pieces
export function tree(c: Ctx, x: number, y: number, season: Season, big = 0) {
  const leaf = season === "autumn" ? P.leafAutumn : season === "winter" ? P.leafWinter : P.leaf;
  const s = big ? 1.3 : 1;
  r(c, x - 6 * s, y + 1, 12 * s, 3, P.shadow);
  r(c, x - 1.5, y - 4, 3, 6, P.trunk);
  const rows: [number, number][] = [[-14, 6], [-12, 10], [-10, 12], [-8, 14], [-6, 14], [-4, 12], [-2, 8]];
  for (const [dy, wd] of rows) r(c, x - (wd * s) / 2, y + dy * s, wd * s, 2 * s + 0.5, leaf[0]);
  r(c, x - 4 * s, y - 11 * s, 4 * s, 3 * s, leaf[2]);
  r(c, x + 1 * s, y - 6 * s, 4 * s, 3 * s, leaf[1]);
  r(c, x - 6 * s, y - 5 * s, 3 * s, 2 * s, leaf[1]);
}

function roof(c: Ctx, x: number, y: number, w: number, rh: number, colors: readonly string[]) {
  for (let i = 0; i < rh; i++) {
    const inset = Math.round((i / rh) * (w / 2 - 3));
    const yy = y + rh - i - 1;
    r(c, x - 2 + inset, yy, w + 4 - 2 * inset, 1, i % 3 === 0 ? colors[1]! : colors[0]!);
    r(c, x - 3 + inset, yy, 1, 1, P.outline);
    r(c, x + w + 2 - inset, yy, 1, 1, P.outline);
  }
  r(c, x - 2 + Math.round(w / 2 - 3), y - 1, 6, 1, P.outline);
  r(c, x - 3, y + rh, w + 6, 1, P.outline);
}

function house(c: Ctx, t: Terrain, x: number, y: number, w: number, h: number, roofIdx: number, chimney = true, stone = false) {
  r(c, x - 1, y + h, w + 2, 3, P.shadow);
  box(c, x, y, w, h, stone ? P.stone : P.wall);
  r(c, x + 1, y + h - 3, w - 2, 2, stone ? P.stoneDark : P.wallShade);
  if (!stone) for (let i = 4; i < w - 2; i += 8) r(c, x + i, y + 1, 1, h - 2, P.timber);
  const rh = Math.round(w * 0.45);
  roof(c, x, y - rh, w, rh, pick(P.roofs, roofIdx));
  const dw = 5;
  r(c, x + w / 2 - dw / 2, y + h - 8, dw, 7, P.door);
  for (const wx of [x + 3, x + w - 7]) {
    if (wx + 4 > x + w / 2 - dw / 2 && wx < x + w / 2 + dw / 2) continue;
    r(c, wx, y + 3, 4, 4, P.window);
    t.windows.push([wx, y + 3]);
  }
  if (chimney) {
    r(c, x + w - 7, y - rh + 1, 4, 6, P.stoneDark);
    t.chimneys.push([x + w - 5, y - rh]);
  }
}

function plaza(c: Ctx, x: number, y: number, w: number, h: number, rand: () => number, colors: readonly string[] = [P.cobble, P.cobbleDark, P.cobbleLight]) {
  r(c, x - 1, y - 1, w + 2, h + 2, colors[1]!);
  r(c, x, y, w, h, colors[0]!);
  for (let yy = y + 1; yy < y + h - 1; yy += 3)
    for (let xx = x + ((yy / 3) % 2) * 2; xx < x + w - 2; xx += 5) r(c, xx, yy, 3, 2, rand() < 0.5 ? colors[2]! : colors[0]!);
}

function drawPlace(c: Ctx, t: Terrain, s: Spot, season: Season, rand: () => number) {
  const { cx, cy } = s;
  const roofIdx = hash(s.id) % P.roofs.length;
  switch (s.kind) {
    case "public": {
      plaza(c, cx - 56, cy - 24, 112, 64, rand);
      house(c, t, cx - 30, cy - 52, 60, 26, 1, false, true); // hall
      r(c, cx - 1, cy - 92, 2, 18, P.outline);
      r(c, cx + 1, cy - 92, 9, 6, P.flag);
      // fountain
      box(c, cx - 11, cy + 4, 22, 14, P.stoneLight);
      r(c, cx - 9, cy + 6, 18, 10, P.water[0]);
      r(c, cx - 2, cy + 1, 4, 8, P.stone);
      t.fountains.push([cx, cy + 2]);
      s.area = { x0: cx - 50, y0: cy - 18, x1: cx + 50, y1: cy + 36 };
      s.plate = { x: cx, y: cy - 98 };
      break;
    }
    case "market": {
      plaza(c, cx - 52, cy - 20, 104, 56, rand, [P.dirtLight, P.dirt, P.wall]);
      for (let i = 0; i < 3; i++) {
        const x = cx - 46 + i * 33, y = cy - 22;
        const aw = pick(P.awning, i);
        r(c, x, y + 8, 1, 14, P.timber);
        r(c, x + 25, y + 8, 1, 14, P.timber);
        for (let k = 0; k < 26; k += 4) r(c, x + k, y, 4, 9, k % 8 === 0 ? aw[0]! : aw[1]!);
        r(c, x, y + 9, 26, 1, P.outline);
        box(c, x + 1, y + 16, 24, 8, P.crate);
        r(c, x + 4, y + 14, 4, 3, pick(P.wheat, i));
        r(c, x + 12, y + 14, 4, 3, pick(P.leaf, i));
        r(c, x + 19, y + 14, 3, 3, P.gold);
      }
      for (const [x, y] of [[cx + 44, cy + 18], [cx - 50, cy + 20], [cx + 36, cy + 24]] as const) box(c, x, y, 9, 8, P.crate);
      s.area = { x0: cx - 46, y0: cy + 6, x1: cx + 46, y1: cy + 32 };
      s.plate = { x: cx, y: cy - 34 };
      break;
    }
    case "residential": {
      plaza(c, cx - 6, cy - 40, 12, 80, rand, [P.dirtLight, P.dirt, P.dirtLight]);
      house(c, t, cx - 50, cy - 34, 34, 22, roofIdx);
      house(c, t, cx + 14, cy - 36, 36, 22, roofIdx + 1);
      house(c, t, cx - 48, cy + 14, 32, 20, roofIdx + 2);
      house(c, t, cx + 16, cy + 12, 34, 22, roofIdx + 3);
      box(c, cx - 5, cy - 2, 10, 8, P.stone); // well
      r(c, cx - 3, cy, 6, 4, P.water[2]);
      s.area = { x0: cx - 12, y0: cy - 30, x1: cx + 12, y1: cy + 30 };
      s.plate = { x: cx, y: cy - 66 };
      break;
    }
    case "workshop_area": {
      plaza(c, cx - 50, cy - 10, 100, 44, rand, [P.dirtLight, P.dirt, P.cobbleLight]);
      house(c, t, cx - 40, cy - 40, 52, 28, roofIdx, true);
      house(c, t, cx + 18, cy - 30, 28, 20, roofIdx + 2, true, true);
      box(c, cx - 4, cy + 6, 12, 5, P.stoneDark); // anvil
      r(c, cx - 1, cy + 11, 6, 4, P.stoneDark);
      for (const [x, y] of [[cx + 30, cy + 10], [cx + 40, cy + 14]] as const) box(c, x, y, 8, 8, P.crate);
      r(c, cx - 46, cy + 12, 14, 4, P.plank);
      r(c, cx - 46, cy + 17, 14, 4, P.plankDark);
      s.area = { x0: cx - 40, y0: cy, x1: cx + 30, y1: cy + 30 };
      s.plate = { x: cx, y: cy - 70 };
      break;
    }
    case "gate": {
      const wy = cy - 14;
      for (let x = cx - 70; x < cx + 70; x += 8) box(c, x, wy, 8, 16, x % 16 === 0 ? P.stone : P.stoneLight, P.stoneDark);
      for (let x = cx - 70; x < cx + 70; x += 8) r(c, x + 1, wy - 4, 5, 4, P.stoneDark);
      for (const tx of [cx - 30, cx + 14]) {
        box(c, tx, wy - 22, 16, 40, P.stone, P.stoneDark);
        for (let k = 0; k < 4; k++) r(c, tx + k * 4, wy - 26, 3, 4, P.stoneDark);
        r(c, tx + 6, wy - 12, 4, 6, P.outline);
        r(c, tx + 7, wy - 40, 1, 14, P.outline);
        r(c, tx + 8, wy - 40, 7, 5, P.flag);
      }
      r(c, cx - 14, wy + 1, 28, 15, P.dirtDark); // gateway
      r(c, cx - 12, wy + 2, 24, 14, P.dirt);
      s.area = { x0: cx - 26, y0: cy + 8, x1: cx + 26, y1: cy + 30 };
      s.plate = { x: cx, y: cy - 62 };
      break;
    }
    case "resource_area": {
      const res = s.resources.length ? s.resources : ["meadow"];
      res.forEach((kind, i) => resourcePlace(c, t, s, kind, season, rand, i, res.length));
      break;
    }
    default: {
      house(c, t, cx - 20, cy - 30, 40, 24, roofIdx);
      s.plate = { x: cx, y: cy - 54 };
    }
  }
}

function resourcePlace(c: Ctx, t: Terrain, s: Spot, kind: string, season: Season, rand: () => number, i: number, n: number) {
  const ox = n > 1 ? (i === 0 ? -30 : 34) : 0;
  const cx = s.cx + ox, cy = s.cy;
  switch (kind) {
    case "food": {
      for (const [fx, fy] of [[cx - 50, cy - 6], [cx + 4, cy - 6]] as const) {
        box(c, fx, fy, 44, 30, P.soil, P.timber);
        for (let yy = fy + 3; yy < fy + 28; yy += 4) {
          r(c, fx + 2, yy, 40, 1, P.soilDark);
          if (season !== "winter")
            for (let xx = fx + 3; xx < fx + 41; xx += 3)
              r(c, xx, yy - 2, 2, 2, season === "spring" ? pick(P.crops, xx) : pick(P.wheat, xx + yy));
        }
      }
      house(c, t, cx - 44, cy - 42, 30, 20, 0, false); // barn
      // windmill tower; the blades are drawn animated by the renderer
      box(c, cx + 18, cy - 44, 14, 30, P.wall);
      r(c, cx + 22, cy - 22, 6, 8, P.door);
      roof(c, cx + 18, cy - 52, 14, 8, P.roofs[4]);
      t.mills.push([cx + 25, cy - 40]);
      s.area = { x0: cx - 46, y0: cy - 2, x1: cx + 44, y1: cy + 22 };
      s.plate = { x: s.cx, y: cy - 70 };
      break;
    }
    case "wood": {
      const pts: [number, number][] = [];
      for (let k = 0; k < 9; k++) pts.push([cx - 40 + rand() * 80, cy - 34 + rand() * 30]);
      pts.sort((a, b) => a[1] - b[1]).forEach(([x, y]) => tree(c, x, y, season, 1));
      for (let k = 0; k < 3; k++) box(c, cx - 16, cy + 10 + k * 4, 26, 4, k % 2 ? P.plank : P.plankDark, P.timber);
      box(c, cx + 18, cy + 14, 8, 6, P.plank, P.timber); // stump
      s.area = { x0: cx - 36, y0: cy + 4, x1: cx + 36, y1: cy + 28 };
      s.plate = { x: s.cx, y: cy - 66 };
      break;
    }
    case "stone": {
      for (let k = 0; k < 7; k++) {
        const x = cx - 44 + k * 13, y = cy - 30 + ((k * 7) % 12);
        box(c, x, y, 20, 18, pick(P.rock, k), P.stoneDark);
        r(c, x + 3, y + 3, 6, 3, P.rock[2]);
      }
      r(c, cx - 8, cy - 22, 16, 14, P.outline); // mine entrance
      r(c, cx - 10, cy - 24, 20, 3, P.timber);
      r(c, cx - 10, cy - 22, 3, 14, P.timber);
      r(c, cx + 7, cy - 22, 3, 14, P.timber);
      r(c, cx - 4, cy - 8, 1, 30, P.timber);
      r(c, cx + 3, cy - 8, 1, 30, P.timber);
      box(c, cx - 7, cy + 8, 14, 8, P.stoneDark); // cart
      r(c, cx - 5, cy + 6, 10, 3, P.rock[0]);
      s.area = { x0: cx - 40, y0: cy, x1: cx + 40, y1: cy + 26 };
      s.plate = { x: s.cx, y: cy - 46 };
      break;
    }
    case "herbs": {
      for (let k = 0; k < 3; k++) {
        const x = cx - 24 + k * 18, y = cy + 4;
        box(c, x, y, 14, 18, P.soil, P.timber);
        if (season !== "winter")
          for (let yy = y + 3; yy < y + 16; yy += 4) {
            r(c, x + 3, yy, 2, 2, pick(P.leaf, k));
            r(c, x + 8, yy + 1, 2, 2, pick(P.flowers, k + yy));
          }
      }
      s.area = { x0: cx - 30, y0: cy + 2, x1: cx + 30, y1: cy + 30 };
      break;
    }
    default: {
      for (let k = 0; k < 10; k++) r(c, cx - 30 + rand() * 60, cy - 10 + rand() * 30, 2, 2, pick(P.flowers, k));
    }
  }
}
