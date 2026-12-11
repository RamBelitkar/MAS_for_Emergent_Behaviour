// The pixel town renderer (README_VISUALIZATION §8). Pure canvas, no framework: both the town app and
// the observer dashboard use it. It draws what it is given (setScene); between reports it animates
// agents walking the roads to their new location and idling around where they are. That motion is
// for display only and is never read back as state.
import { P, seasonOf } from "./palette";
import { hash, placeName, rng, type Icon, type Scene, type SceneAgent } from "./scene";
import { bubble, lookOf, person, SPRITE_H, SPRITE_W } from "./sprites";
import { buildTerrain, terrainKey, type Spot, type Terrain } from "./terrain";

type Walker = {
  id: string;
  agent: SceneAgent;
  x: number;
  y: number;
  loc: string;
  path: [number, number][];
  speed: number;
  dir: 1 | -1;
  phase: number;
  idleUntil: number;
  say?: { icon: Icon; until: number };
};

type Smoke = { x: number; y: number; age: number };
type Drop = { x: number; y: number; v: number };

export type PixelOptions = {
  onSelect?(id: string | null): void;
  /** Hovered agent (or null) with its position in CSS pixels relative to the canvas. */
  onHover?(id: string | null, x: number, y: number): void;
};

const DOWN = new Set(["incapacitated", "dead", "removed"]);
const ACTIVITY_ICON: Record<string, Icon> = { craft: "hammer", build: "hammer", rest: "zzz" };
const MIN_Z = 0.5, MAX_Z = 6;

export class PixelTown {
  private ctx: CanvasRenderingContext2D;
  private scene: Scene | null = null;
  private terrain: Terrain | null = null;
  private walkers = new Map<string, Walker>();
  private smoke: Smoke[] = [];
  private drops: Drop[] = [];
  private cam = { x: 0, y: 0, z: 2 };
  private fitted = false;
  private selected: string | null = null;
  private hover: string | null = null;
  private raf = 0;
  private last = 0;
  private dpr = 1;
  private drag: { x: number; y: number; cx: number; cy: number; moved: boolean } | null = null;
  private mini: HTMLCanvasElement | null = null;
  private miniAt = 0;
  private ro: ResizeObserver;
  private rand = rng(7);
  private light = { night: 0, dusk: 0 };
  private lightAt = 0;
  private disposers: (() => void)[] = [];

  constructor(private canvas: HTMLCanvasElement, private opts: PixelOptions = {}) {
    this.ctx = canvas.getContext("2d")!;
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(canvas);
    this.resize();
    this.listen();
    this.raf = requestAnimationFrame((t) => this.frame(t));
  }

  destroy() {
    cancelAnimationFrame(this.raf);
    this.ro.disconnect();
    for (const d of this.disposers) d();
  }

  // ------------------------------------------------------------------ public API
  setScene(scene: Scene) {
    const season = seasonOf(scene.season);
    if (!this.terrain || this.terrain.key !== terrainKey(scene, season)) {
      this.terrain = buildTerrain(scene, season);
      if (!this.fitted) this.home();
    }
    this.scene = scene;
    const seen = new Set<string>();
    const now = performance.now();
    for (const a of scene.agents) {
      seen.add(a.id);
      const w = this.walkers.get(a.id);
      const spot = this.terrain.spots[a.location];
      if (!w) {
        const [x, y] = spot ? this.inside(spot, a.id) : [this.terrain.w / 2, this.terrain.h / 2];
        this.walkers.set(a.id, { id: a.id, agent: a, x, y, loc: a.location, path: [], speed: 0, dir: 1, phase: 0, idleUntil: now + 1000 + (hash(a.id) % 4000) });
        continue;
      }
      w.agent = a;
      if (a.location !== w.loc && spot) {
        const route = this.route(w.loc, a.location);
        route.push(this.inside(spot, `${a.id}${scene.tick}`));
        const len = pathLength([[w.x, w.y], ...route]);
        w.path = route;
        w.speed = Math.max(60, len / 4);
        w.loc = a.location;
      }
    }
    for (const id of [...this.walkers.keys()]) if (!seen.has(id)) this.walkers.delete(id);
  }

  select(id: string | null) {
    this.selected = id;
  }

  /** Short-lived bubble over an agent, e.g. a coin when a trade commits. */
  say(id: string, icon: Icon, ms = 2600) {
    const w = this.walkers.get(id);
    if (w) w.say = { icon, until: performance.now() + ms };
  }

  focus(id: string) {
    const w = this.walkers.get(id);
    if (w) this.centre(w.x, w.y);
  }

  zoom(by: number) {
    const { width, height } = this.canvas;
    this.zoomAt(width / this.dpr / 2, height / this.dpr / 2, by);
  }

  fit() {
    const t = this.terrain;
    if (!t) return;
    const cw = this.canvas.width / this.dpr, ch = this.canvas.height / this.dpr;
    if (!cw || !ch) return;
    this.fitted = true;
    this.cam.z = clamp(Math.min(cw / t.w, ch / t.h) * 1.05, MIN_Z, MAX_Z);
    this.centre(t.w / 2, t.h / 2);
  }

  /** Close-up on the town centre (the public place, else the middle): the first view. */
  home() {
    const t = this.terrain;
    if (!t) return;
    const cw = this.canvas.width / this.dpr, ch = this.canvas.height / this.dpr;
    if (!cw || !ch) return;
    this.fitted = true;
    const centre = Object.values(t.spots).find((s) => s.kind === "public");
    this.cam.z = clamp(Math.min(cw / t.w, ch / t.h) * 2, 1.5, 3);
    this.centre(centre?.cx ?? t.w / 2, (centre?.cy ?? t.h / 2) + 20);
  }

  attachMinimap(mini: HTMLCanvasElement | null) {
    this.mini = mini;
    if (!mini) return;
    const go = (e: PointerEvent) => {
      const t = this.terrain;
      if (!t || !(e.buttons & 1)) return;
      const b = mini.getBoundingClientRect();
      const s = Math.min(b.width / t.w, b.height / t.h);
      const ox = (b.width - t.w * s) / 2, oy = (b.height - t.h * s) / 2;
      this.centre((e.clientX - b.left - ox) / s, (e.clientY - b.top - oy) / s);
    };
    mini.addEventListener("pointerdown", go);
    mini.addEventListener("pointermove", go);
    this.disposers.push(() => {
      mini.removeEventListener("pointerdown", go);
      mini.removeEventListener("pointermove", go);
    });
  }

  // ------------------------------------------------------------------ geometry
  private inside(s: Spot, salt: string): [number, number] {
    const h = hash(salt + s.id);
    const a = s.area;
    return [a.x0 + (h % 1000) / 1000 * (a.x1 - a.x0), a.y0 + ((h >>> 10) % 1000) / 1000 * (a.y1 - a.y0)];
  }

  private route(from: string, to: string): [number, number][] {
    const t = this.terrain!;
    const prev = new Map<string, string>([[from, from]]);
    const q = [from];
    while (q.length) {
      const v = q.shift()!;
      if (v === to) break;
      for (const n of t.adjacency.get(v) ?? []) if (!prev.has(n)) { prev.set(n, v); q.push(n); }
    }
    if (!prev.has(to)) return [];
    const hops: string[] = [to];
    while (hops[0] !== from) hops.unshift(prev.get(hops[0]!)!);
    const pts: [number, number][] = [];
    for (let i = 1; i < hops.length; i++) pts.push(...(t.paths.get(`${hops[i - 1]}|${hops[i]}`) ?? []));
    return pts;
  }

  private centre(x: number, y: number) {
    const cw = this.canvas.width / this.dpr, ch = this.canvas.height / this.dpr;
    this.cam.x = x - cw / 2 / this.cam.z;
    this.cam.y = y - ch / 2 / this.cam.z;
  }

  private zoomAt(sx: number, sy: number, by: number) {
    const z = clamp(this.cam.z * by, MIN_Z, MAX_Z);
    const wx = this.cam.x + sx / this.cam.z, wy = this.cam.y + sy / this.cam.z;
    this.cam.z = z;
    this.cam.x = wx - sx / z;
    this.cam.y = wy - sy / z;
  }

  private toWorld(e: { clientX: number; clientY: number }): [number, number, number, number] {
    const b = this.canvas.getBoundingClientRect();
    const sx = e.clientX - b.left, sy = e.clientY - b.top;
    return [this.cam.x + sx / this.cam.z, this.cam.y + sy / this.cam.z, sx, sy];
  }

  private agentAt(wx: number, wy: number): Walker | null {
    let best: Walker | null = null, bd = (8 / this.cam.z + 6) ** 2;
    for (const w of this.walkers.values()) {
      const d = (w.x - wx) ** 2 + (w.y - 7 - wy) ** 2;
      if (d < bd) { bd = d; best = w; }
    }
    return best;
  }

  private resize() {
    this.dpr = window.devicePixelRatio || 1;
    const b = this.canvas.getBoundingClientRect();
    this.canvas.width = Math.max(1, Math.round(b.width * this.dpr));
    this.canvas.height = Math.max(1, Math.round(b.height * this.dpr));
    if (!this.fitted) this.home();
  }

  private listen() {
    const c = this.canvas;
    const down = (e: PointerEvent) => {
      c.setPointerCapture(e.pointerId);
      this.drag = { x: e.clientX, y: e.clientY, cx: this.cam.x, cy: this.cam.y, moved: false };
    };
    const move = (e: PointerEvent) => {
      if (this.drag) {
        const dx = e.clientX - this.drag.x, dy = e.clientY - this.drag.y;
        if (Math.abs(dx) + Math.abs(dy) > 4) this.drag.moved = true;
        if (this.drag.moved) {
          this.cam.x = this.drag.cx - dx / this.cam.z;
          this.cam.y = this.drag.cy - dy / this.cam.z;
        }
        return;
      }
      const [wx, wy, sx, sy] = this.toWorld(e);
      const w = this.agentAt(wx, wy);
      const id = w?.id ?? null;
      if (id !== this.hover) {
        this.hover = id;
        c.style.cursor = id ? "pointer" : "grab";
      }
      this.opts.onHover?.(id, sx, sy);
    };
    const up = (e: PointerEvent) => {
      const d = this.drag;
      this.drag = null;
      if (d && !d.moved) {
        const [wx, wy] = this.toWorld(e);
        const w = this.agentAt(wx, wy);
        this.selected = w?.id ?? null;
        this.opts.onSelect?.(this.selected);
      }
    };
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const [, , sx, sy] = this.toWorld(e);
      this.zoomAt(sx, sy, e.deltaY < 0 ? 1.15 : 1 / 1.15);
    };
    const leave = () => {
      this.hover = null;
      this.opts.onHover?.(null, 0, 0);
    };
    c.addEventListener("pointerdown", down);
    c.addEventListener("pointermove", move);
    c.addEventListener("pointerup", up);
    c.addEventListener("pointerleave", leave);
    c.addEventListener("wheel", wheel, { passive: false });
    c.style.cursor = "grab";
    c.style.touchAction = "none";
    this.disposers.push(() => {
      c.removeEventListener("pointerdown", down);
      c.removeEventListener("pointermove", move);
      c.removeEventListener("pointerup", up);
      c.removeEventListener("pointerleave", leave);
      c.removeEventListener("wheel", wheel);
    });
  }

  // ------------------------------------------------------------------ animation
  private step(dt: number, now: number) {
    const t = this.terrain;
    if (!t) return;
    for (const w of this.walkers.values()) {
      const a = w.agent;
      if (DOWN.has(a.status)) { w.path = []; continue; }
      if (!w.path.length && now > w.idleUntil && !(a.activity && a.activity in ACTIVITY_ICON)) {
        const spot = t.spots[w.loc];
        if (spot) {
          w.path = [this.inside(spot, `${w.id}${Math.floor(now / 1000)}`)];
          w.speed = 14 + (hash(w.id) % 10);
        }
        w.idleUntil = now + 2500 + this.rand() * 5000;
      }
      const target = w.path[0];
      if (!target) { w.phase = 0; continue; }
      const dx = target[0] - w.x, dy = target[1] - w.y;
      const d = Math.hypot(dx, dy);
      const stepLen = w.speed * dt;
      if (d <= stepLen) {
        w.x = target[0];
        w.y = target[1];
        w.path.shift();
      } else {
        w.x += (dx / d) * stepLen;
        w.y += (dy / d) * stepLen;
      }
      if (Math.abs(dx) > 0.5) w.dir = dx > 0 ? 1 : -1;
      w.phase += dt * (w.speed > 30 ? 8 : 5);
    }
    // chimney smoke
    if (this.rand() < dt * 3 && t.chimneys.length) {
      const [x, y] = t.chimneys[Math.floor(this.rand() * t.chimneys.length)]!;
      this.smoke.push({ x, y, age: 0 });
    }
    for (const s of this.smoke) { s.age += dt; s.y -= dt * 8; s.x += dt * 3; }
    this.smoke = this.smoke.filter((s) => s.age < 2.5);
    // weather in screen space
    const weather = this.scene?.weather ?? "clear";
    const snowing = weather === "cold" || (this.scene?.season === "winter" && weather !== "clear");
    const raining = weather === "rain" || weather === "storm";
    const cw = this.canvas.width / this.dpr, ch = this.canvas.height / this.dpr;
    const want = raining ? (weather === "storm" ? 260 : 150) : snowing ? 120 : 0;
    while (this.drops.length < want) this.drops.push({ x: this.rand() * cw, y: this.rand() * ch, v: 0.6 + this.rand() * 0.6 });
    if (this.drops.length > want) this.drops.length = want;
    for (const d of this.drops) {
      if (snowing) { d.y += dt * 30 * d.v; d.x += Math.sin((now / 700) + d.v * 9) * dt * 12; }
      else { d.y += dt * 420 * d.v; d.x -= dt * 90 * d.v; }
      if (d.y > ch) { d.y = -4; d.x = this.rand() * (cw + 60); }
      if (d.x < -10) d.x = cw + 10;
    }
  }

  private frame(time: number) {
    const dt = Math.min(0.1, (time - (this.last || time)) / 1000);
    this.last = time;
    this.step(dt, time);
    this.draw(time);
    if (this.mini && time - this.miniAt > 250) { this.miniAt = time; this.drawMini(); }
    this.raf = requestAnimationFrame((t) => this.frame(t));
  }

  // ------------------------------------------------------------------ drawing
  private draw(now: number) {
    const c = this.ctx, t = this.terrain, z = this.cam.z, dpr = this.dpr;
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.imageSmoothingEnabled = false;
    c.fillStyle = P.grass.summer[2];
    c.fillRect(0, 0, this.canvas.width, this.canvas.height);
    if (!t || !this.scene) return;
    c.setTransform(z * dpr, 0, 0, z * dpr, -this.cam.x * z * dpr, -this.cam.y * z * dpr);
    c.drawImage(t.canvas, 0, 0);

    const tod = this.scene.timeOfDay ?? "midday";
    this.canvas.dataset.light = this.light.night > 0.2 ? "night" : "day"; // for UI tests
    const dark = this.light.night > 0.2;
    if (dark) for (const [x, y] of t.windows) { c.fillStyle = P.windowLit; c.fillRect(x, y, 4, 4); }
    // fountain sparkle, windmill blades, smoke
    const blink = Math.floor(now / 300) % 2;
    for (const [x, y] of t.fountains) {
      c.fillStyle = P.foam;
      c.fillRect(x - 1 + blink * 2, y - 3 - blink, 1, 1);
      c.fillRect(x + 1 - blink * 2, y - 2, 1, 1);
    }
    for (const [x, y] of t.mills) {
      c.fillStyle = P.outline;
      c.fillRect(x - 1, y - 1, 3, 3);
      c.fillStyle = P.wall;
      if (Math.floor(now / 350) % 2 === 0) {
        c.fillRect(x - 13, y, 12, 2); c.fillRect(x + 2, y - 1, 12, 2);
        c.fillRect(x - 1, y - 13, 2, 12); c.fillRect(x, y + 2, 2, 12);
      } else {
        for (let i = 2; i < 11; i++) {
          c.fillRect(x + i, y + i, 2, 2); c.fillRect(x - i - 1, y - i - 1, 2, 2);
          c.fillRect(x + i, y - i - 1, 2, 2); c.fillRect(x - i - 1, y + i, 2, 2);
        }
      }
    }
    c.fillStyle = P.smoke;
    for (const s of this.smoke) {
      c.globalAlpha = Math.max(0, 0.7 - s.age / 3.5);
      const size = 2 + Math.floor(s.age * 1.5);
      c.fillRect(Math.round(s.x), Math.round(s.y), size, size);
    }
    c.globalAlpha = 1;

    // agents, back to front
    const list = [...this.walkers.values()].sort((a, b) => a.y - b.y);
    for (const w of list) {
      const a = w.agent;
      const isDown = DOWN.has(a.status);
      const spr = person(lookOf(a.id, a.role), w.dir, w.path.length && Math.floor(w.phase) % 2 ? 1 : 0, isDown);
      const x = Math.round(w.x), y = Math.round(w.y);
      c.fillStyle = P.shadow;
      c.fillRect(x - 4, y - 1, 9, 2);
      if (w.id === this.selected) {
        c.fillStyle = P.select;
        c.fillRect(x - 6, y - 1, 13, 1); c.fillRect(x - 6, y + 1, 13, 1);
        c.fillRect(x - 7, y, 1, 1); c.fillRect(x + 7, y, 1, 1);
      }
      if (isDown) c.drawImage(spr, x - SPRITE_H / 2, y - SPRITE_W + 2);
      else c.drawImage(spr, x - SPRITE_W / 2, y - 16);
    }
    for (const w of list) {
      const a = w.agent, x = Math.round(w.x), y = Math.round(w.y);
      const said = w.say && w.say.until > now ? w.say.icon : undefined;
      const icon: Icon | undefined = said ?? (DOWN.has(a.status) ? "down" : a.activity ? ACTIVITY_ICON[a.activity] : undefined);
      if (icon && z >= 0.9) bubble(c, x, y - 17, icon);
      if (w.id === this.selected) {
        const bob = Math.floor(now / 250) % 2;
        c.fillStyle = P.outline;
        c.fillRect(x - 4, y - 33 - bob, 9, 2);
        c.fillStyle = P.select;
        c.fillRect(x - 3, y - 33 - bob, 7, 1); c.fillRect(x - 2, y - 32 - bob, 5, 1); c.fillRect(x - 1, y - 31 - bob, 3, 1);
      }
    }

    // light and weather (screen space)
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    const cw = this.canvas.width / dpr, ch = this.canvas.height / dpr;
    // light fades between times of day instead of switching
    const want = { night: tod === "night" ? 0.5 : tod === "evening" ? 0.15 : 0, dusk: tod === "evening" ? 0.14 : tod === "morning" ? 0.06 : 0 };
    const k = Math.min(1, (now - this.lightAt) / 500);
    this.lightAt = now;
    this.light.night += (want.night - this.light.night) * k;
    this.light.dusk += (want.dusk - this.light.dusk) * k;
    if (this.light.dusk > 0.005) { c.globalAlpha = this.light.dusk; c.fillStyle = P.dusk; c.fillRect(0, 0, cw, ch); }
    if (this.light.night > 0.005) { c.globalAlpha = this.light.night; c.fillStyle = P.night; c.fillRect(0, 0, cw, ch); }
    if (this.scene.weather === "storm" && Math.floor(now / 97) % 61 === 0) { c.globalAlpha = 0.35; c.fillStyle = P.snow; c.fillRect(0, 0, cw, ch); }
    c.globalAlpha = 1;
    const snowing = this.scene.weather === "cold" || (this.scene.season === "winter" && this.scene.weather !== "clear");
    c.fillStyle = snowing ? P.snow : P.rain;
    for (const d of this.drops) {
      if (snowing) c.fillRect(Math.round(d.x), Math.round(d.y), 2, 2);
      else { c.fillRect(Math.round(d.x), Math.round(d.y), 1, 4); c.fillRect(Math.round(d.x) - 1, Math.round(d.y) + 4, 1, 3); }
    }

    // name plates (crisp text, constant size)
    if (z >= 0.45) for (const s of Object.values(t.spots)) this.plate(s, dark, z < 1);
    // hovered agent name
    const hv = this.hover ? this.walkers.get(this.hover) : undefined;
    if (hv) {
      const sx = (hv.x - this.cam.x) * z, sy = (hv.y - this.cam.y) * z - 22 * z - 8;
      this.tag(sx, sy, hv.agent.name);
    }
  }

  private plate(s: Spot, dark: boolean, compact = false) {
    const c = this.ctx, z = this.cam.z;
    const sx = (s.plate.x - this.cam.x) * z, sy = (s.plate.y - this.cam.y) * z;
    const name = placeName(s.id);
    const sub = compact ? undefined : this.scene?.labels?.[s.id];
    c.font = "bold 12px ui-monospace, Menlo, Consolas, monospace";
    const w1 = c.measureText(name).width;
    c.font = "11px ui-monospace, Menlo, Consolas, monospace";
    const w2 = sub ? c.measureText(sub).width : 0;
    const w = Math.ceil(Math.max(w1, w2)) + 14, h = sub ? 32 : 19;
    const x = Math.round(sx - w / 2), y = Math.round(sy - h);
    c.fillStyle = P.outline;
    c.fillRect(x - 1, y - 1, w + 2, h + 2);
    c.fillStyle = P.labelBg;
    c.fillRect(x, y, w, h);
    c.fillStyle = dark ? P.windowLit : P.gold;
    c.fillRect(x, y, w, 2);
    c.textAlign = "center";
    c.textBaseline = "top";
    c.fillStyle = P.labelInk;
    c.font = "bold 12px ui-monospace, Menlo, Consolas, monospace";
    c.fillText(name, Math.round(sx), y + 4);
    if (sub) {
      c.fillStyle = P.labelSub;
      c.font = "11px ui-monospace, Menlo, Consolas, monospace";
      c.fillText(sub, Math.round(sx), y + 18);
    }
  }

  private tag(sx: number, sy: number, text: string) {
    const c = this.ctx;
    c.font = "bold 11px ui-monospace, Menlo, Consolas, monospace";
    const w = Math.ceil(c.measureText(text).width) + 10;
    const x = Math.round(sx - w / 2), y = Math.round(sy - 16);
    c.fillStyle = P.outline;
    c.fillRect(x - 1, y - 1, w + 2, 18);
    c.fillStyle = P.bubble;
    c.fillRect(x, y, w, 16);
    c.fillStyle = P.outline;
    c.textAlign = "center";
    c.textBaseline = "top";
    c.fillText(text, Math.round(sx), y + 3);
  }

  private drawMini() {
    const m = this.mini, t = this.terrain;
    if (!m || !t) return;
    const b = m.getBoundingClientRect();
    const dpr = this.dpr;
    if (m.width !== Math.round(b.width * dpr)) { m.width = Math.round(b.width * dpr); m.height = Math.round(b.height * dpr); }
    const c = m.getContext("2d")!;
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.imageSmoothingEnabled = true;
    c.fillStyle = P.outline;
    c.fillRect(0, 0, b.width, b.height);
    const s = Math.min(b.width / t.w, b.height / t.h);
    const ox = (b.width - t.w * s) / 2, oy = (b.height - t.h * s) / 2;
    c.drawImage(t.canvas, ox, oy, t.w * s, t.h * s);
    for (const w of this.walkers.values()) {
      c.fillStyle = w.id === this.selected ? P.select : DOWN.has(w.agent.status) ? P.critical : P.bubble;
      const size = w.id === this.selected ? 4 : 2;
      c.fillRect(ox + w.x * s - size / 2, oy + w.y * s - size / 2, size, size);
    }
    const cw = this.canvas.width / dpr / this.cam.z, ch = this.canvas.height / dpr / this.cam.z;
    c.strokeStyle = P.select;
    c.lineWidth = 1.5;
    c.strokeRect(ox + this.cam.x * s, oy + this.cam.y * s, cw * s, ch * s);
  }
}

function clamp(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}

function pathLength(pts: [number, number][]) {
  let d = 0;
  for (let i = 1; i < pts.length; i++) d += Math.hypot(pts[i]![0] - pts[i - 1]![0], pts[i]![1] - pts[i - 1]![1]);
  return d;
}
