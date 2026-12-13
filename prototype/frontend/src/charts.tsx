// Charts (README_VISUALIZATION §3, dataviz method): one y-axis, 2px lines, recessive grid, a legend
// for ≥2 series plus direct end labels when there are ≤4, a crosshair tooltip on hover. Series
// colours follow the town (fixed order), never its rank.
import { useMemo, useRef, useState } from "react";

export type Series = { key: string; label: string; slot: number; points: [number, number][] };

const W = 300, H = 120, ML = 34, MR = 8, MT = 8, MB = 18;

export function LineChart({ title, series, format = (v) => v.toFixed(2), domain }: {
  title: string; series: Series[]; format?(v: number): string; domain?: [number, number];
}) {
  const [hover, setHover] = useState<number | null>(null);
  const box = useRef<SVGSVGElement>(null);
  const all = series.flatMap((s) => s.points);
  const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const [y0, y1] = domain ?? [Math.min(0, ...ys), Math.max(...ys, 1e-9)];
  const sx = (x: number) => ML + ((x - x0) / Math.max(1e-9, x1 - x0)) * (W - ML - MR);
  const sy = (y: number) => H - MB - ((y - y0) / Math.max(1e-9, y1 - y0)) * (H - MT - MB);
  const ticks = [y0, (y0 + y1) / 2, y1];
  const hoverX = useMemo(() => {
    if (hover == null || !xs.length) return null;
    const t = x0 + ((hover - ML) / (W - ML - MR)) * (x1 - x0);
    return xs.reduce((b, x) => (Math.abs(x - t) < Math.abs(b - t) ? x : b), xs[0]!);
  }, [hover, xs, x0, x1]);
  if (!all.length) return <div className="chart"><div className="chart-title">{title}</div><div className="px-empty">no data yet</div></div>;
  return (
    <div className="chart">
      <div className="chart-title">{title}</div>
      <svg ref={box} viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={title}
        onMouseMove={(e) => { const b = box.current!.getBoundingClientRect(); setHover(((e.clientX - b.left) / b.width) * W); }}
        onMouseLeave={() => setHover(null)}>
        {ticks.map((t, i) => (
          <g key={i}>
            <line x1={ML} x2={W - MR} y1={sy(t)} y2={sy(t)} stroke="var(--px-grid)" strokeWidth={1} />
            <text x={ML - 4} y={sy(t) + 3} textAnchor="end" className="axis">{format(t)}</text>
          </g>
        ))}
        <text x={ML} y={H - 4} className="axis">{x0}</text>
        <text x={W - MR} y={H - 4} textAnchor="end" className="axis">tick {x1}</text>
        {series.map((s) => (
          <polyline key={s.key} fill="none" stroke={`var(--series-${s.slot})`} strokeWidth={2} strokeLinejoin="round"
            points={s.points.map(([x, y]) => `${sx(x)},${sy(y)}`).join(" ")} />
        ))}
        {hoverX != null && <line x1={sx(hoverX)} x2={sx(hoverX)} y1={MT} y2={H - MB} stroke="var(--px-axis)" strokeWidth={1} />}
        {hoverX != null && series.map((s) => {
          const p = s.points.find((q) => q[0] === hoverX);
          return p ? <circle key={s.key} cx={sx(p[0])} cy={sy(p[1])} r={4} fill={`var(--series-${s.slot})`} stroke="var(--px-panel-2)" strokeWidth={2} /> : null;
        })}
      </svg>
      {hoverX != null && (
        <div className="tooltip">
          <div><b>tick {hoverX}</b></div>
          {series.map((s) => {
            const p = s.points.find((q) => q[0] === hoverX);
            return p ? <div key={s.key} className="row"><span className="dot" style={{ background: `var(--series-${s.slot})` }} />{s.label} <b>{format(p[1])}</b></div> : null;
          })}
        </div>
      )}
    </div>
  );
}

export function Legend({ items }: { items: { label: string; slot: number }[] }) {
  return (
    <div className="legend">
      {items.map((i) => <span key={i.label} className="row"><span className="dot" style={{ background: `var(--series-${i.slot})` }} />{i.label}</span>)}
    </div>
  );
}

type GNode = { id: string; label: string; slot: number; down: boolean };
type GEdge = { a: string; b: string; w: number; kind: "coop" | "conflict" | "talk" };

export function ForceGraph({ nodes, edges, height = 420 }: { nodes: GNode[]; edges: GEdge[]; height?: number }) {
  const [hover, setHover] = useState<string | null>(null);
  const width = 640;
  const pos = useMemo(() => {
    const p: Record<string, { x: number; y: number; vx: number; vy: number }> = {};
    nodes.forEach((n, i) => {
      const a = (i / Math.max(1, nodes.length)) * Math.PI * 2;
      p[n.id] = { x: width / 2 + Math.cos(a) * 150 + n.slot * 7, y: height / 2 + Math.sin(a) * 150, vx: 0, vy: 0 };
    });
    for (let it = 0; it < 260; it++) {
      for (const a of nodes) for (const b of nodes) {
        if (a.id >= b.id) continue;
        const pa = p[a.id]!, pb = p[b.id]!;
        const dx = pa.x - pb.x, dy = pa.y - pb.y, d2 = Math.max(25, dx * dx + dy * dy);
        const f = 2600 / d2, d = Math.sqrt(d2);
        pa.vx += (dx / d) * f; pa.vy += (dy / d) * f; pb.vx -= (dx / d) * f; pb.vy -= (dy / d) * f;
      }
      for (const e of edges) {
        const pa = p[e.a], pb = p[e.b];
        if (!pa || !pb) continue;
        const dx = pb.x - pa.x, dy = pb.y - pa.y, d = Math.max(1, Math.hypot(dx, dy));
        const f = (d - 70) * 0.004 * Math.min(4, 1 + Math.log(e.w));
        pa.vx += (dx / d) * f; pa.vy += (dy / d) * f; pb.vx -= (dx / d) * f; pb.vy -= (dy / d) * f;
      }
      for (const n of nodes) {
        const q = p[n.id]!;
        q.vx += (width / 2 - q.x) * 0.003; q.vy += (height / 2 - q.y) * 0.003;
        q.x = Math.max(16, Math.min(width - 16, q.x + q.vx * 0.6)); q.y = Math.max(16, Math.min(height - 16, q.y + q.vy * 0.6));
        q.vx *= 0.5; q.vy *= 0.5;
      }
    }
    return p;
  }, [nodes, edges, height]);
  const near = hover ? new Set(edges.filter((e) => e.a === hover || e.b === hover).flatMap((e) => [e.a, e.b])) : null;
  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" role="img" aria-label="Society interaction graph">
      {edges.map((e, i) => {
        const a = pos[e.a], b = pos[e.b];
        if (!a || !b) return null;
        const dim = near && !(near.has(e.a) && near.has(e.b));
        return <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y} strokeWidth={Math.min(5, 1 + Math.log(e.w))}
          stroke={e.kind === "conflict" ? "var(--status-critical)" : "var(--px-edge-hi)"} strokeDasharray={e.kind === "talk" ? "3 3" : undefined}
          opacity={dim ? 0.12 : 0.55} />;
      })}
      {nodes.map((n) => {
        const q = pos[n.id]!;
        return (
          <g key={n.id} onMouseEnter={() => setHover(n.id)} onMouseLeave={() => setHover(null)}>
            <circle cx={q.x} cy={q.y} r={hover === n.id ? 8 : 6} fill={`var(--series-${n.slot})`} stroke="var(--px-panel-2)" strokeWidth={2} opacity={n.down ? 0.4 : 1} />
            {(hover === n.id || near?.has(n.id)) && <text x={q.x + 9} y={q.y - 8} className="graph-label">{n.label}</text>}
          </g>
        );
      })}
    </svg>
  );
}
