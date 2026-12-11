// Procedural pixel people and icons. Looks come from a hash of the agent id (skin, hair) and the
// role (shirt, hat), so the same agent always looks the same in the town app and the observer.
import { P } from "./palette";
import { hash, type Icon } from "./scene";
import { pick } from "./terrain";

export const SPRITE_W = 12, SPRITE_H = 18; // canvas size; feet at (6, 16)

const ROLE_SHIRT: Record<string, number> = {
  generalist: 0, gatherer: 2, builder: 1, trader: 5, researcher: 4, caretaker: 7,
};
const ROLE_HAT: Record<string, "straw" | "helmet" | "cap" | "hood" | undefined> = {
  gatherer: "straw", builder: "helmet", trader: "cap", researcher: "hood",
};

export type Look = { skin: string; hair: string; shirt: string; pants: string; hat?: "straw" | "helmet" | "cap" | "hood" };

export function lookOf(id: string, role: string): Look {
  const h = hash(id);
  const r = role.split(".").pop() ?? role;
  return {
    skin: pick(P.skin, h),
    hair: pick(P.hair, h >>> 3),
    shirt: pick(P.shirts, ROLE_SHIRT[r] ?? (h >>> 6)),
    pants: pick(P.pants, h >>> 9),
    hat: ROLE_HAT[r],
  };
}

const cache = new Map<string, HTMLCanvasElement>();

function px(c: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, color: string) {
  c.fillStyle = color;
  c.fillRect(x, y, w, h);
}

/** One frame of a person: dir 1 = facing right, -1 = left; frame 0/1 = walk cycle; down = lying. */
export function person(look: Look, dir: 1 | -1, frame: 0 | 1, down = false): HTMLCanvasElement {
  const key = `${look.skin}${look.hair}${look.shirt}${look.pants}${look.hat}|${dir}|${frame}|${down}`;
  const hit = cache.get(key);
  if (hit) return hit;
  const cv = document.createElement("canvas");
  cv.width = down ? SPRITE_H : SPRITE_W;
  cv.height = down ? SPRITE_W : SPRITE_H;
  const c = cv.getContext("2d")!;
  if (down) {
    // lying on the ground, greyed
    c.globalAlpha = 0.75;
    px(c, 1, 7, 16, 3, P.outline);
    px(c, 2, 7, 6, 3, look.shirt);
    px(c, 8, 7, 5, 3, look.pants);
    px(c, 13, 6, 4, 4, look.skin);
    px(c, 13, 6, 4, 1, look.hair);
    cache.set(key, cv);
    return cv;
  }
  const O = P.outline;
  // legs
  const l = frame === 0 ? [3, 7] : [4, 6];
  px(c, l[0]! - 1, 11, 4, 6, O);
  px(c, l[1]! - 1, 11, 4, 6, O);
  px(c, l[0]!, 12, 2, 4, look.pants);
  px(c, l[1]!, 12, 2, 4, look.pants);
  // body + arms
  px(c, 2, 6, 8, 7, O);
  px(c, 3, 7, 6, 5, look.shirt);
  px(c, 3, 11, 6, 1, look.pants);
  const arm = frame === 0 ? 0 : 1;
  px(c, 1, 7 + arm, 2, 4, O);
  px(c, 9, 8 - arm, 2, 4, O);
  px(c, 2, 8 + arm, 1, 2, look.skin);
  px(c, 9, 9 - arm, 1, 2, look.skin);
  // head
  px(c, 2, 0, 8, 7, O);
  px(c, 3, 1, 6, 5, look.skin);
  px(c, 3, 1, 6, 2, look.hair);
  px(c, dir === 1 ? 3 : 8, 3, 1, 2, look.hair);
  px(c, dir === 1 ? 7 : 4, 3, 1, 1, O); // eye
  switch (look.hat) {
    case "straw":
      px(c, 0, 1, 12, 1, P.wheat[1]);
      px(c, 3, 0, 6, 1, P.wheat[0]);
      break;
    case "helmet":
      px(c, 2, 0, 8, 2, P.gold);
      break;
    case "cap":
      px(c, 3, 0, 6, 2, P.roofs[1][0]);
      px(c, dir === 1 ? 8 : 1, 1, 3, 1, P.roofs[1][1]);
      break;
    case "hood":
      px(c, 2, 0, 8, 2, P.roofs[3][1]);
      px(c, 2, 2, 1, 3, P.roofs[3][1]);
      px(c, 9, 2, 1, 3, P.roofs[3][1]);
      break;
  }
  cache.set(key, cv);
  return cv;
}

// 7×7 icons; letters map to palette colours
const ICON_COLORS: Record<string, string> = {
  o: P.outline, y: P.gold, w: P.bubble, g: P.leaf[0], G: P.leaf[2], b: P.trunk, B: P.plank,
  s: P.stone, S: P.stoneLight, r: P.critical, k: P.wheat[0], K: P.wheat[1], p: P.flowers[1], l: P.window, c: P.water[1],
};
const ICONS: Record<Icon, string[]> = {
  coin: [" oooo  ", "oyyyyo ", "oyoyyyo", "oyoyyyo", "oyyyyyo", " oyyyo ", "  ooo  "],
  talk: ["       ", " ooooo ", "o.....o", "o.o.o.o", "o.....o", " ooooo ", " o     "],
  food: ["   g   ", "  kgk  ", " kKkKk ", " kkKkk ", " KkkkK ", "  kKk  ", "   b   "],
  wood: ["       ", " BBBBo ", "oBbBbBo", "oBBBBBo", "obBbBbo", " ooooo ", "       "],
  stone: ["       ", "  ooo  ", " oSsso ", "oSssSso", "osSssso", " ooooo ", "       "],
  herbs: ["  p p  ", " pgpgp ", "  ggg  ", " G g G ", "  ggg  ", "   g   ", "   g   "],
  hammer: [" ooooo ", " osssso", " ooooo ", "   ob  ", "   ob  ", "   ob  ", "   oo  "],
  zzz: ["  oooo ", "    o  ", "   o   ", "  oooo ", "oooo   ", "  o    ", "oooo   "],
  alert: ["  ooo  ", "  oro  ", "  oro  ", "  oro  ", "  ooo  ", "  oro  ", "  ooo  "],
  heart: ["       ", " oo oo ", "orrorro", "orrrrro", " orrro ", "  oro  ", "   o   "],
  down: ["o     o", " o   o ", "  o o  ", "   o   ", "  o o  ", " o   o ", "o     o"],
  vote: ["   ooo ", "  oyyo ", " ooooo ", "oSSSSSo", "oSSSSSo", "oSSSSSo", "ooooooo"],
  flag: [" o     ", " orrro ", " orrrro", " orrro ", " o     ", " o     ", " o     "],
};

/** Speech bubble with an icon, bottom-centre at (x, y), in native pixels. */
export function bubble(c: CanvasRenderingContext2D, x: number, y: number, icon: Icon) {
  const bx = Math.round(x - 6), by = Math.round(y - 13);
  px(c, bx, by, 13, 11, P.outline);
  px(c, bx + 1, by + 1, 11, 9, P.bubble);
  px(c, bx + 5, by + 11, 3, 1, P.outline);
  px(c, bx + 6, by + 12, 1, 1, P.outline);
  px(c, bx + 5, by + 10, 3, 1, P.bubble);
  const rows = ICONS[icon];
  rows.forEach((row, j) => {
    for (let i = 0; i < row.length; i++) {
      const ch = row[i]!;
      const col = ch === "." ? P.outline : ICON_COLORS[ch];
      if (col && ch !== " ") px(c, bx + 3 + i, by + 2 + j, 1, 1, col);
    }
  });
}

/** Large portrait for the agent card. */
export function drawPortrait(canvas: HTMLCanvasElement, id: string, role: string, down = false) {
  const c = canvas.getContext("2d")!;
  c.imageSmoothingEnabled = false;
  c.fillStyle = P.grass.summer[1];
  c.fillRect(0, 0, canvas.width, canvas.height);
  c.fillStyle = P.grass.summer[2];
  c.fillRect(0, canvas.height * 0.72, canvas.width, canvas.height * 0.28);
  const spr = person(lookOf(id, role), 1, 0, down);
  const s = Math.floor(Math.min(canvas.width / spr.width, canvas.height / spr.height) * 0.85);
  c.drawImage(spr, Math.round((canvas.width - spr.width * s) / 2), Math.round((canvas.height - spr.height * s) / 2), spr.width * s, spr.height * s);
}

/** A bare 7×7 icon at (x, y), scaled by s (for HUD chips). */
export function drawIcon(c: CanvasRenderingContext2D, icon: Icon, x = 0, y = 0, s = 2) {
  ICONS[icon].forEach((row, j) => {
    for (let i = 0; i < row.length; i++) {
      const ch = row[i]!;
      const col = ch === "." ? P.outline : ICON_COLORS[ch];
      if (col && ch !== " ") px(c, x + i * s, y + j * s, s, s, col);
    }
  });
}
