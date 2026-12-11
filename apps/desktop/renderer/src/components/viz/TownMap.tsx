// 2D town map (README_VISUALIZATION §2): locations as labelled nodes at their layout coordinates,
// roads as edges, agents as dots around the location they are at. Click a dot to select the agent.
import { useMemo, useState } from "react";
import type { AgentSummary, WorldView } from "../../generated";
import { fmt } from "../../lib/format";

const W = 640, H = 420, M = 48;
const KIND_SLOT: Record<string, number> = { public: 1, market: 2, resource_area: 6, residential: 7, gate: 5, workshop_area: 4 };

export function TownMap({ world, agents, selected, onSelect }: {
  world: WorldView; agents: AgentSummary[]; selected: string | null; onSelect(id: string): void;
}) {
  const [hover, setHover] = useState<{ x: number; y: number; text: string[] } | null>(null);
  const pos = useMemo(() => {
    const xs = world.locations.map((l) => l.x), ys = world.locations.map((l) => l.y);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const sx = (W - 2 * M) / Math.max(1, x1 - x0), sy = (H - 2 * M) / Math.max(1, y1 - y0);
    return Object.fromEntries(world.locations.map((l) => [l.location_id, { x: M + (l.x - x0) * sx, y: M + (l.y - y0) * sy, kind: l.kind }]));
  }, [world.locations]);

  const byLoc = useMemo(() => {
    const m: Record<string, AgentSummary[]> = {};
    for (const a of agents) (m[a.location] ??= []).push(a);
    return m;
  }, [agents]);
  const nodesAt = useMemo(() => {
    const m: Record<string, string[]> = {};
    for (const n of world.nodes) (m[n.location] ??= []).push(`${n.resource} ${fmt(n.level)}/${fmt(n.capacity)}`);
    return m;
  }, [world.nodes]);
  const kinds = [...new Set(world.locations.map((l) => l.kind))];

  return (
    <div className="chart" style={{ height: "100%", display: "flex", flexDirection: "column" }}>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" style={{ flex: 1, minHeight: 0 }} role="img" aria-label="Town map" onMouseLeave={() => setHover(null)}>
        {world.edges.map(([a, b], i) => {
          const p = pos[String(a)], q = pos[String(b)];
          return p && q ? <line key={i} x1={p.x} y1={p.y} x2={q.x} y2={q.y} stroke="var(--axis)" strokeWidth={2} /> : null;
        })}
        {Object.entries(pos).map(([id, p]) => (
          <g key={id}
            onMouseEnter={() => setHover({ x: p.x, y: p.y, text: [`${id} (${p.kind})`, `${byLoc[id]?.length ?? 0} agents here`, ...(nodesAt[id] ?? [])] })}>
            <circle cx={p.x} cy={p.y} r={18} fill="var(--surface)" stroke={`var(--series-${KIND_SLOT[p.kind] ?? 3})`} strokeWidth={2} />
            <text x={p.x} y={p.y + 32} textAnchor="middle" fontSize={11} fill="var(--ink-2)">{id.replace(/^loc-/, "").replace(/[_-]/g, " ")}</text>
          </g>
        ))}
        {Object.entries(byLoc).flatMap(([loc, list]) => {
          const p = pos[loc];
          if (!p) return [];
          return list.map((a, i) => {
            const ang = (i / Math.max(list.length, 1)) * Math.PI * 2;
            const r = list.length === 1 ? 0 : 10 + (i % 2) * 5;
            const cx = p.x + Math.cos(ang) * r, cy = p.y + Math.sin(ang) * r;
            const isSel = a.agent_id === selected;
            return (
              <circle key={a.agent_id} cx={cx} cy={cy} r={isSel ? 6 : 4.5}
                fill={isSel ? "var(--accent)" : "var(--ink)"} stroke="var(--surface)" strokeWidth={2} style={{ cursor: "pointer" }}
                onClick={() => onSelect(a.agent_id)}
                onMouseEnter={() => setHover({ x: cx, y: cy, text: [a.name, `${a.activity ?? "idle"} · ${loc}`, `energy ${a.energy.toFixed(2)} · health ${a.health.toFixed(2)}`] })}>
                <title>{a.name}</title>
              </circle>
            );
          });
        })}
      </svg>
      <div className="legend">
        {kinds.map((k) => (
          <span key={k}><span className="dot" style={{ background: `var(--series-${KIND_SLOT[k] ?? 3})` }} />{k.replace(/_/g, " ")}</span>
        ))}
        <span><span className="dot" style={{ background: "var(--ink)" }} />agent</span>
      </div>
      {hover && (
        <div className="tooltip" style={{ left: `${(hover.x / W) * 100}%`, top: `${(hover.y / H) * 100}%`, transform: "translate(12px, -50%)" }}>
          {hover.text.map((t, i) => <div key={i} className={i ? "muted" : undefined}>{t}</div>)}
        </div>
      )}
    </div>
  );
}
