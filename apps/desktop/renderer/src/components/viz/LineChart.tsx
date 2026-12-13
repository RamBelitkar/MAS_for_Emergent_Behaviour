// Multi-series line chart (README_VISUALIZATION §3): 2px lines, one y-axis, recessive grid,
// crosshair + tooltip, legend for >= 2 series and direct end labels for <= 4. Table view toggle.
import { useMemo, useState } from "react";
import type { Point } from "../../lib/store";
import { fmt } from "../../lib/format";

const W = 560, H = 200, PAD = { l: 44, r: 90, t: 8, b: 22 };

function ticks(max: number, n = 4): number[] {
  if (max <= 0) return [0];
  const step = 10 ** Math.floor(Math.log10(max / n));
  const nice = [1, 2, 5, 10].map((m) => m * step).find((s) => max / s <= n) ?? step * 10;
  return Array.from({ length: Math.floor(max / nice) + 1 }, (_, i) => i * nice);
}

export function LineChart({ data, series, unit = "", height = H, decimals }: { data: Point[]; series: string[]; unit?: string; height?: number; decimals?: number }) {
  const dp = decimals ?? (unit ? 1 : 0);
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const { x, y, yTicks } = useMemo(() => {
    const t0 = data[0]?.tick ?? 0, t1 = Math.max(data[data.length - 1]?.tick ?? 1, t0 + 1);
    const max = Math.max(1, ...data.flatMap((p) => series.map((s) => p.values[s] ?? 0)));
    const yt = ticks(max);
    const top = Math.max(max, yt[yt.length - 1] ?? max);
    return {
      x: (t: number) => PAD.l + ((t - t0) / (t1 - t0)) * (W - PAD.l - PAD.r),
      y: (v: number) => PAD.t + (1 - v / top) * (height - PAD.t - PAD.b),
      yTicks: yt,
    };
  }, [data, series, height]);

  if (data.length < 2) return <div className="empty small">Collecting data… (charts start when the window opens)</div>;
  const color = (i: number) => `var(--series-${(i % 8) + 1})`;
  const hp = hover != null ? data[hover] : null;
  const labelEnds = series.length <= 4;
  const last = data[data.length - 1]!;
  // end labels: keep at least 13px apart so series ending at the same value stay readable
  const labelY: Record<string, number> = {};
  {
    const order = series.map((s) => ({ s, y: y(last.values[s] ?? 0) })).sort((a, b) => a.y - b.y);
    let prev = -Infinity;
    for (const o of order) { const v = Math.max(o.y, prev + 13); labelY[o.s] = v; prev = v; }
    const over = prev - (height - PAD.b + 4);
    if (over > 0) for (const o of order) labelY[o.s] = labelY[o.s]! - over;
  }

  return (
    <div className="chart">
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 4 }}>
        {series.length >= 2 ? (
          <div className="legend">
            {series.map((s, i) => (
              <span key={s}><span className="dot" style={{ background: color(i) }} />{s}</span>
            ))}
          </div>
        ) : <span />}
        <button className="small" onClick={() => setTable(!table)}>{table ? "Chart" : "Table"}</button>
      </div>
      {table ? (
        <div className="scroll" style={{ maxHeight: height }}>
          <table className="small">
            <thead><tr><th className="num">tick</th>{series.map((s) => <th key={s} className="num">{s}</th>)}</tr></thead>
            <tbody>
              {[...data].reverse().slice(0, 200).map((p) => (
                <tr key={p.tick}><td className="num">{p.tick}</td>{series.map((s) => <td key={s} className="num">{fmt(p.values[s], dp)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <svg
          viewBox={`0 0 ${W} ${height}`} width="100%" role="img" aria-label={`Line chart of ${series.join(", ")}`}
          onMouseLeave={() => setHover(null)}
          onMouseMove={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            const px = ((e.clientX - r.left) / r.width) * W;
            let best = 0;
            data.forEach((p, i) => { if (Math.abs(x(p.tick) - px) < Math.abs(x(data[best]!.tick) - px)) best = i; });
            setHover(best);
          }}
        >
          {yTicks.map((t) => (
            <g key={t}>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(t)} y2={y(t)} stroke="var(--grid)" />
              <text x={PAD.l - 6} y={y(t) + 4} textAnchor="end" fontSize={11} fill="var(--ink-2)">{fmt(t)}</text>
            </g>
          ))}
          <line x1={PAD.l} x2={W - PAD.r} y1={height - PAD.b} y2={height - PAD.b} stroke="var(--axis)" />
          <text x={PAD.l} y={height - 6} fontSize={11} fill="var(--ink-2)">tick {data[0]!.tick}</text>
          <text x={W - PAD.r} y={height - 6} fontSize={11} fill="var(--ink-2)" textAnchor="end">tick {last.tick}</text>
          {series.map((s, i) => (
            <path key={s} fill="none" stroke={color(i)} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round"
              d={data.map((p, j) => `${j ? "L" : "M"}${x(p.tick).toFixed(1)},${y(p.values[s] ?? 0).toFixed(1)}`).join("")} />
          ))}
          {labelEnds && series.map((s, i) => (
            <text key={s} x={W - PAD.r + 6} y={(labelY[s] ?? y(last.values[s] ?? 0)) + 4} fontSize={11} fill="var(--ink)">
              <tspan fill={color(i)}>●</tspan> {s}
            </text>
          ))}
          {hp && (
            <g>
              <line x1={x(hp.tick)} x2={x(hp.tick)} y1={PAD.t} y2={height - PAD.b} stroke="var(--axis)" />
              {series.map((s, i) => (
                <circle key={s} cx={x(hp.tick)} cy={y(hp.values[s] ?? 0)} r={4} fill={color(i)} stroke="var(--surface)" strokeWidth={2} />
              ))}
            </g>
          )}
        </svg>
      )}
      {hp && !table && (
        <div className="tooltip" style={{ left: `${(x(hp.tick) / W) * 100}%`, top: 24 }}>
          <div className="muted">tick {hp.tick}</div>
          {series.map((s, i) => (
            <div key={s} className="row"><span className="dot" style={{ background: color(i) }} />{s}<span className="grow" /> <b>{fmt(hp.values[s], dp)}{unit}</b></div>
          ))}
        </div>
      )}
    </div>
  );
}
