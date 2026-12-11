// Town views from the observer's own copy (state samples + events): the same pixel renderer as the
// town app, so a researcher can watch any town without connecting to it.
import { useEffect, useMemo, useRef, useState } from "react";
import { describe, type FeedEvent } from "@pixel/feed";
import { PixelTown } from "@pixel/renderer";
import { placeName, type Scene } from "@pixel/scene";
import { api, type Summary, type TownView } from "../api";
import type { Outputs } from "../App";
import { Empty, Panel, PxIcon, shortAgent } from "../ui";

const DOWN = new Set(["incapacitated", "dead", "removed"]);

function toScene(v: TownView): Scene | null {
  if (!v.locations) return null;
  const agents = Object.entries(v.agents);
  const labels: Record<string, string> = {};
  for (const id of Object.keys(v.locations)) {
    const here = agents.filter(([, a]) => a.location === id && a.status === "active").length;
    const nodes = Object.values(v.nodes).filter((n) => n.location === id).map((n) => `${n.resource} ${Math.round(n.level)}/${Math.round(n.capacity)}`);
    labels[id] = [...nodes.slice(0, 2), here ? `${here} here` : "empty"].join(" · ");
  }
  return {
    tick: v.tick,
    locations: Object.entries(v.locations).map(([id, l]) => ({ id, kind: l.kind, x: l.x, y: l.y })),
    roads: v.roads,
    nodes: Object.values(v.nodes),
    agents: agents.map(([id, a]) => ({ id, name: a.name, role: a.role, location: a.location, status: a.status, health: a.health, energy: a.energy })),
    labels,
  };
}

export function Towns({ sim, summary, out }: { sim: string; summary: Summary; out: Outputs }) {
  const towns = Object.keys(summary.towns).sort();
  const [town, setTown] = useState(towns[0] ?? "");
  const [view, setView] = useState<TownView | null>(null);
  const [events, setEvents] = useState<FeedEvent[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const mini = useRef<HTMLCanvasElement>(null);
  const pixel = useRef<PixelTown | null>(null);

  useEffect(() => {
    const t = new PixelTown(canvas.current!, { onSelect: setSel });
    t.attachMinimap(mini.current);
    pixel.current = t;
    return () => t.destroy();
  }, [town]);
  useEffect(() => {
    if (!town) return;
    let live = true;
    const load = async () => {
      try {
        const [v, evs] = await Promise.all([
          api.town(sim, town),
          fetch(`/api/runs/${sim}/events?town=${town}&limit=400&types=trade.committed,communication.message_sent,economy.theft_succeeded,agent.status_changed,institution.founded,governance.proposal_created,world.structure_built,economy.transfer_made`).then((r) => r.json() as Promise<FeedEvent[]>),
        ]);
        if (!live) return;
        setView(v);
        setEvents(evs);
      } catch { /* the header shows connection errors */ }
    };
    void load();
    const t = setInterval(load, 2000);
    return () => { live = false; clearInterval(t); };
  }, [sim, town]);
  const scene = useMemo(() => (view ? toScene(view) : null), [view]);
  useEffect(() => { if (scene) pixel.current?.setScene(scene); }, [scene]);
  useEffect(() => { pixel.current?.select(sel); }, [sel]);

  const name = (id: string) => view?.agents[id]?.name ?? shortAgent(id);
  const feed = events.slice().reverse().map((e) => describe(e, name)).filter(Boolean).slice(0, 40);
  const a = sel ? view?.agents[sel] : undefined;
  const patterns = out.pattern.filter((p) => p.scope.town_id === town).slice(-5).reverse();

  return (
    <div className="towns">
      <div className="row town-tabs">
        {towns.map((t) => (
          <button key={t} className="px-btn" aria-pressed={t === town} onClick={() => { setTown(t); setSel(null); }}>{summary.towns[t]?.name ?? t}</button>
        ))}
        <span className="px-dim">Drawn from the observer's copy (state samples every 10 ticks), not from the town.</span>
      </div>
      <div className="town-body">
        <div className="px-frame px-center">
          <div className="px-stage">
            <canvas ref={canvas} className="px-canvas" role="img" aria-label={`Pixel map of ${summary.towns[town]?.name ?? town}`} />
            {!scene && <div className="px-empty overlay">Waiting for the first state sample with the map…</div>}
            <div className="px-mini px-frame"><div className="px-title">Town map</div><canvas ref={mini} aria-label="Minimap" /></div>
          </div>
        </div>
        <div className="town-side">
          <Panel title={a ? a.name : "Agent"}>
            {a && sel ? (
              <div className="px-kv">
                <span>Id</span><b>{shortAgent(sel)}</b>
                <span>Role</span><b>{a.role.split(".").pop()}</b>
                <span>Status</span><b className={DOWN.has(a.status) ? "px-bad" : undefined}>{a.status}</b>
                <span>At</span><b>{placeName(a.location)}</b>
                <span>Health</span><b>{a.health.toFixed(2)}</b>
                <span>Energy</span><b>{a.energy.toFixed(2)}</b>
                <span>Model</span><b>{a.model || "—"}</b>
                {Object.entries(a.items).filter(([, n]) => n > 0).map(([r, n]) => [<span key={r}>{r}</span>, <b key={`${r}v`}>{n}</b>])}
              </div>
            ) : <Empty>Click an agent on the map.</Empty>}
          </Panel>
          <Panel title="Patterns here">
            {patterns.length ? patterns.map((p) => <div key={p.id} className="px-text small">tick {p.tick}: {p.explanation.replace(/agent-town-[a-z0-9]+-\d+/g, shortAgent)}</div>) : <Empty>None yet.</Empty>}
          </Panel>
          <Panel title="Activity" className="grow-panel">
            <div className="px-list">
              {feed.map((l) => l && (
                <button key={l.id} className={`px-line ${l.tone === "bad" ? "px-bad" : ""}`} onClick={() => l.who && setSel(l.who)}>
                  <PxIcon icon={l.icon} /><span>{l.text}</span>
                </button>
              ))}
            </div>
          </Panel>
        </div>
      </div>
    </div>
  );
}
