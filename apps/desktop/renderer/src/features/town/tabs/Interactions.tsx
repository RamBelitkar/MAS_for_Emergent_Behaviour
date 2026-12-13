// Interaction rate (README_TOWN_DASHBOARD §3.1): how much residents act towards each other. More
// interaction, the line goes up; less, it goes down. Descriptive counts from /metrics/interactions.
import { useMemo } from "react";
import type { InteractionSeries } from "../../../generated";
import { LineChart } from "../../../components/viz/LineChart";
import { EmptyState } from "../../../components/ui";
import { fmt } from "../../../lib/format";
import type { Point } from "../../../lib/store";
import { useStore } from "../../../lib/store";

const KIND_LABEL: Record<string, string> = { message: "messages", trade: "trades", gift: "gifts", promise: "promises", theft: "thefts" };
const RATE = "per resident per day";
const SMOOTH = "2-day average";
const HALF = "this half-day";

export type Trend = { now: number; before: number | null; change: number | null; word: "up" | "down" | "steady" | "first" };

/** Smoothed rate (2-day average) of the last completed window against the one before it. */
export function trend(s: InteractionSeries | null): Trend | null {
  const pts = s?.points ?? [];
  const last = pts[pts.length - 1];
  if (!last) return null;
  const prev = pts[pts.length - 2];
  const now = last.rolling_per_resident_per_day ?? last.per_resident_per_day;
  if (!prev) return { now, before: null, change: null, word: "first" };
  const before = prev.rolling_per_resident_per_day ?? prev.per_resident_per_day;
  const d = now - before;
  const change = before > 0 ? (d / before) * 100 : null;
  const word = Math.abs(d) < 0.05 ? "steady" : d > 0 ? "up" : "down";
  return { now, before, change, word };
}

export const ARROW = { up: "▲", down: "▼", steady: "▶", first: "·" } as const;

export function Interactions() {
  const s = useStore((st) => st.interactions);
  const select = useStore((st) => st.select);
  const rate: Point[] = useMemo(() => (s?.points ?? []).map((p) => ({ tick: p.tick, values: { [SMOOTH]: p.rolling_per_resident_per_day ?? 0, [HALF]: p.per_resident_per_day } })), [s]);
  const kinds = useMemo(() => {
    const pts = s?.points ?? [];
    const used = Object.keys(KIND_LABEL).filter((k) => pts.some((p) => (p.by_kind[k] ?? 0) > 0));
    return {
      series: used.map((k) => KIND_LABEL[k]!),
      data: pts.map((p) => ({ tick: p.tick, values: Object.fromEntries(used.map((k) => [KIND_LABEL[k]!, p.by_kind[k] ?? 0])) })),
    };
  }, [s]);
  if (!s) return <EmptyState>Loading…</EmptyState>;
  const half = s.window_ticks;
  const last = s.points[s.points.length - 1];
  const t = trend(s);
  const max = Math.max(1, ...s.residents.map((r) => r.last_window));
  const quiet = s.residents.filter((r) => r.last_window === 0 && r.status === "active").length;

  return (
    <div style={{ padding: 12 }}>
      <div className="tiles">
        <div className="tile">
          <div className="tile-label">Interaction rate (2-day average)</div>
          <div className="tile-value">{t ? fmt(t.now, 1) : "—"} <span className="tile-unit">{RATE}</span></div>
          {t && (
            <div className="tile-note">
              {ARROW[t.word]} {t.word === "first" ? "first half-day" : t.word === "steady" ? "about the same as half a day ago" : `${t.word} ${t.change != null ? `${fmt(Math.abs(t.change))}% ` : ""}from ${fmt(t.before, 1)} half a day ago`}
            </div>
          )}
        </div>
        <div className="tile">
          <div className="tile-label">Interactions (last {half} ticks)</div>
          <div className="tile-value">{fmt(last?.interactions)}</div>
          <div className="tile-note">{fmt(last?.active_residents)} active residents</div>
        </div>
        <div className="tile">
          <div className="tile-label">With other towns</div>
          <div className="tile-value">{fmt(last?.cross_town)}</div>
          <div className="tile-note">{last?.interactions ? `${fmt(((last.cross_town ?? 0) / last.interactions) * 100)}% of interactions` : "none yet"}</div>
        </div>
        <div className="tile">
          <div className="tile-label">Residents with no interaction</div>
          <div className="tile-value">{fmt(quiet)}</div>
          <div className="tile-note">active, but nobody to or from them in the last {half} ticks</div>
        </div>
      </div>

      <div className="cols">
        <div>
          <div className="section-title">Interaction rate: interactions {RATE} (one point per {half} ticks)</div>
          {rate.length >= 2 ? <LineChart data={rate} series={[SMOOTH, HALF]} decimals={1} /> : <EmptyState>The line starts after the first two half-days.</EmptyState>}
        </div>
        <div>
          <div className="section-title">Interactions by kind (per {half} ticks)</div>
          {kinds.series.length && kinds.data.length >= 2 ? <LineChart data={kinds.data} series={kinds.series} /> : <EmptyState>No interactions yet.</EmptyState>}
        </div>
      </div>
      <div>
        <div>
          <div className="section-title">Residents: interactions in the last {half} ticks</div>
          <div className="scroll" style={{ maxHeight: 230 }}>
            <table className="small">
              <thead><tr><th>Resident</th><th style={{ width: "40%" }}>last {half} ticks</th><th className="num">total</th><th className="num">partners</th></tr></thead>
              <tbody>
                {s.residents.map((r) => (
                  <tr key={r.agent_id} className="clickable" onClick={() => select(r.agent_id)} title="Select this resident">
                    <td>{r.name}{r.status !== "active" ? <span className="muted"> · {r.status}</span> : null}</td>
                    <td><span className="row"><span className="bar grow"><span style={{ width: `${(r.last_window / max) * 100}%` }} /></span><span className="num" style={{ minWidth: 24 }}>{fmt(r.last_window)}</span></span></td>
                    <td className="num">{fmt(r.total)}</td>
                    <td className="num">{fmt(r.partners)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
      <p className="muted small">
        An interaction is one resident acting towards another: a message to someone (direct, nearby, group or another town; board posts are not counted), a trade, a gift, a promise, or a theft attempt. Both residents count it. The rate divides by the residents who are active, so a bigger town is not more interactive just because it is bigger.
      </p>
    </div>
  );
}
