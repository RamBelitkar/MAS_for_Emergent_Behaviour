// Small force-directed graph (README_VISUALIZATION §4): nodes = agents, edges weighted by the chosen
// interaction count. A plain spring/repulsion layout, recomputed at most once per second by the caller.
import { useEffect, useMemo, useRef, useState } from "react";

export type GraphNode = { id: string; label: string };
export type GraphEdge = { a: string; b: string; w: number };

const W = 640, H = 360;

function layout(nodes: GraphNode[], edges: GraphEdge[], prev: Map<string, { x: number; y: number }>) {
  const p = new Map(nodes.map((n, i) => [n.id, prev.get(n.id) ?? { x: W / 2 + Math.cos(i * 2.4) * 120, y: H / 2 + Math.sin(i * 2.4) * 100 }]));
  const maxW = Math.max(1, ...edges.map((e) => e.w));
  for (let it = 0; it < 120; it++) {
    const f = new Map(nodes.map((n) => [n.id, { x: 0, y: 0 }]));
    for (let i = 0; i < nodes.length; i++)
      for (let j = i + 1; j < nodes.length; j++) {
        const a = p.get(nodes[i]!.id)!, b = p.get(nodes[j]!.id)!;
        const dx = a.x - b.x, dy = a.y - b.y, d2 = Math.max(dx * dx + dy * dy, 25);
        const k = 12000 / d2;
        f.get(nodes[i]!.id)!.x += dx * k / Math.sqrt(d2); f.get(nodes[i]!.id)!.y += dy * k / Math.sqrt(d2);
        f.get(nodes[j]!.id)!.x -= dx * k / Math.sqrt(d2); f.get(nodes[j]!.id)!.y -= dy * k / Math.sqrt(d2);
      }
    for (const e of edges) {
      const a = p.get(e.a), b = p.get(e.b);
      if (!a || !b) continue;
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.max(Math.hypot(dx, dy), 1);
      const k = (d - 110) * 0.01 * (0.5 + e.w / maxW);
      f.get(e.a)!.x += (dx / d) * k; f.get(e.a)!.y += (dy / d) * k;
      f.get(e.b)!.x -= (dx / d) * k; f.get(e.b)!.y -= (dy / d) * k;
    }
    for (const n of nodes) {
      const q = p.get(n.id)!, g = f.get(n.id)!;
      q.x = Math.min(W - 20, Math.max(20, q.x + Math.max(-8, Math.min(8, g.x + (W / 2 - q.x) * 0.005))));
      q.y = Math.min(H - 20, Math.max(20, q.y + Math.max(-8, Math.min(8, g.y + (H / 2 - q.y) * 0.005))));
    }
  }
  return p;
}

export function ForceGraph({ nodes, edges, selected, onSelect, unit }: {
  nodes: GraphNode[]; edges: GraphEdge[]; selected: string | null; onSelect(id: string): void; unit: string;
}) {
  const prev = useRef(new Map<string, { x: number; y: number }>());
  const pos = useMemo(() => {
    const p = layout(nodes, edges, prev.current);
    return p;
  }, [nodes, edges]);
  useEffect(() => { prev.current = pos; }, [pos]);
  const [hover, setHover] = useState<string | null>(null);
  const maxW = Math.max(1, ...edges.map((e) => e.w));
  const degree = useMemo(() => {
    const d: Record<string, number> = {};
    for (const e of edges) { d[e.a] = (d[e.a] ?? 0) + e.w; d[e.b] = (d[e.b] ?? 0) + e.w; }
    return d;
  }, [edges]);
  const focus = hover ?? selected;

  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img" aria-label={`Relationship graph by ${unit}`}>
        {edges.map((e) => {
          const a = pos.get(e.a), b = pos.get(e.b);
          if (!a || !b) return null;
          const on = focus && (e.a === focus || e.b === focus);
          return <line key={`${e.a}|${e.b}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y}
            stroke={on ? "var(--accent)" : "var(--axis)"} strokeOpacity={focus && !on ? 0.35 : 1}
            strokeWidth={1 + (3 * e.w) / maxW}><title>{`${e.a} – ${e.b}: ${e.w} ${unit}`}</title></line>;
        })}
        {nodes.map((n) => {
          const q = pos.get(n.id)!;
          const isSel = n.id === selected;
          return (
            <g key={n.id} style={{ cursor: "pointer" }} onClick={() => onSelect(n.id)}
              onMouseEnter={() => setHover(n.id)} onMouseLeave={() => setHover(null)}>
              <circle cx={q.x} cy={q.y} r={isSel ? 8 : 4 + Math.min(4, Math.sqrt(degree[n.id] ?? 0) / 2)}
                fill={isSel ? "var(--accent)" : "var(--series-1)"} stroke="var(--surface)" strokeWidth={2} />
              {(isSel || hover === n.id || nodes.length <= 20) && (
                <text x={q.x + 9} y={q.y + 4} fontSize={11} fill="var(--ink)">{n.label}</text>
              )}
              <title>{`${n.label}: ${degree[n.id] ?? 0} ${unit}`}</title>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
