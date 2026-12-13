// Resource levels per node, holdings totals over time, prices, order book and trades
// (README_TOWN_DASHBOARD §3). Descriptive counts only: no inequality or concentration measures.
import { useMemo } from "react";
import { LineChart } from "../../../components/viz/LineChart";
import { EmptyState } from "../../../components/ui";
import { fmt } from "../../../lib/format";
import { useStore } from "../../../lib/store";

export function Economy() {
  const world = useStore((s) => s.world);
  const holdings = useStore((s) => s.holdings);
  const prices = useStore((s) => s.prices);
  const hSeries = useMemo(() => {
    const last = holdings[holdings.length - 1]?.values ?? {};
    return Object.keys(last).sort((a, b) => (last[b] ?? 0) - (last[a] ?? 0)).slice(0, 6);
  }, [holdings]);
  const pSeries = useMemo(() => [...new Set(prices.flatMap((p) => Object.keys(p.values)))].sort().slice(0, 8), [prices]);
  if (!world) return <EmptyState>Loading…</EmptyState>;
  const trades = world.trades ?? [];
  const orders = world.orders ?? [];
  return (
    <div style={{ padding: 12 }}>
      <div className="cols">
        <div>
          <div className="section-title">Total holdings in town (largest 6)</div>
          <LineChart data={holdings} series={hSeries} />
        </div>
        <div>
          <div className="section-title">Last market price (coins per unit)</div>
          {pSeries.length ? <LineChart data={prices} series={pSeries} unit=" c" /> : <EmptyState>No market fills yet.</EmptyState>}
        </div>
      </div>
      <div className="cols">
        <div>
          <div className="section-title">Resource nodes</div>
          <table className="small">
            <thead><tr><th>Node</th><th>Resource</th><th>Location</th><th className="num">Level</th><th style={{ width: 120 }}>of capacity</th></tr></thead>
            <tbody>
              {world.nodes.map((n) => (
                <tr key={n.node_id}>
                  <td className="mono">{n.node_id}</td><td>{n.resource}</td><td className="muted">{n.location}</td>
                  <td className="num">{fmt(n.level)} / {fmt(n.capacity)}</td>
                  <td><div className="bar"><span style={{ width: `${Math.min(100, (n.level / Math.max(1, n.capacity)) * 100)}%` }} /></div></td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="section-title">Open orders ({orders.length})</div>
          {orders.length ? (
            <table className="small">
              <thead><tr><th>Side</th><th>Resource</th><th>Agent</th><th className="num">Qty</th><th className="num">Price</th></tr></thead>
              <tbody>{orders.slice(-20).map((o) => (
                <tr key={String(o.order_id)}><td>{String(o.side)}</td><td>{String(o.resource)}</td><td className="mono">{String(o.agent_id)}</td><td className="num">{String(o.remaining ?? o.qty)}</td><td className="num">{String(o.price)}</td></tr>
              ))}</tbody>
            </table>
          ) : <span className="muted small">none</span>}
        </div>
        <div>
          <div className="section-title">Trades ({trades.length})</div>
          {trades.length ? (
            <table className="small">
              <thead><tr><th>Tx</th><th>From → to</th><th>Offer</th><th>Request</th><th>Status</th></tr></thead>
              <tbody>{[...trades].reverse().slice(0, 30).map((t) => (
                <tr key={String(t.tx_id)}>
                  <td className="mono">{String(t.tx_id).slice(-6)}{t.cross_town ? " ⇄" : ""}</td>
                  <td className="mono">{String(t.from_agent)} → {String(t.to_agent)}</td>
                  <td>{items(t.offer)}</td><td>{items(t.request)}</td><td>{String(t.status)}</td>
                </tr>
              ))}</tbody>
            </table>
          ) : <span className="muted small">none yet</span>}
          <div className="muted small">⇄ marks a cross-town trade.</div>
        </div>
      </div>
    </div>
  );
}

const items = (o: unknown) => Object.entries((o ?? {}) as Record<string, number>).map(([k, n]) => `${n} ${k}`).join(", ") || "—";
