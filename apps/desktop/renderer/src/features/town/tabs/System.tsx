// Run health: tick timing, decisions, models, outbox, peers, other towns, service log
// (README_TOWN_DASHBOARD §3). Counts only.
import { Badge, StatusDot } from "../../../components/ui";
import { fmt } from "../../../lib/format";
import { useStore } from "../../../lib/store";

export function System() {
  const status = useStore((s) => s.status);
  const metrics = useStore((s) => s.metrics);
  const world = useStore((s) => s.world);
  const service = useStore((s) => s.service);
  if (!status) return null;
  const others = world?.other_towns ?? [];
  return (
    <div className="cols" style={{ padding: 12 }}>
      <div>
        <div className="section-title">Run</div>
        <div className="kv small">
          <span className="muted">state</span><span>{status.state}</span>
          <span className="muted">tick / round</span><span>{status.tick} / {status.round}</span>
          <span className="muted">since last tick</span><span>{status.seconds_since_tick != null ? `${status.seconds_since_tick.toFixed(1)} s` : "—"}</span>
          <span className="muted">agents</span><span>{status.agents_active} active of {status.agents_total}</span>
          <span className="muted">decisions in flight</span><span>{status.decisions_in_flight ?? 0}</span>
          <span className="muted">outbox (unacked)</span><span>{fmt(status.outbox ?? 0)}</span>
          <span className="muted">mode</span><span>{status.mode ?? "research"}</span>
        </div>
        <div className="section-title">Counts</div>
        {metrics && (
          <div className="kv small">
            <span className="muted">messages sent</span><span>{fmt(metrics.messages_sent)}</span>
            <span className="muted">trades committed</span><span>{fmt(metrics.trades_committed)}</span>
            <span className="muted">institutions active</span><span>{fmt(metrics.institutions_active)}</span>
            <span className="muted">rules in force</span><span>{fmt(metrics.rules_in_force)}</span>
            {Object.entries(metrics.cross_town ?? {}).map(([k, v]) => [<span key={k} className="muted">cross-town {k.replace(/_/g, " ")}</span>, <span key={`${k}v`}>{fmt(v)}</span>])}
          </div>
        )}
        <div className="section-title">Models</div>
        <table className="small">
          <thead><tr><th>Profile</th><th>State</th><th className="num">median latency</th><th className="num">invalid output</th></tr></thead>
          <tbody>{Object.entries(status.models ?? {}).map(([id, m]) => (
            <tr key={id}><td>{id}</td><td><StatusDot tone={m.ok ? "good" : "critical"} label={m.ok ? "ok" : "down"} /></td>
              <td className="num">{m.median_latency_ms != null ? `${fmt(m.median_latency_ms)} ms` : "—"}</td>
              <td className="num">{m.invalid_output_rate != null ? `${(m.invalid_output_rate * 100).toFixed(1)} %` : "—"}</td></tr>
          ))}</tbody>
        </table>
      </div>
      <div>
        <div className="section-title">Other towns</div>
        {others.length === 0 ? <span className="muted small">This town is not linked to other towns.</span> : (
          <table className="small">
            <thead><tr><th>Town</th><th>Link</th><th className="num">since tick</th><th>Known views</th></tr></thead>
            <tbody>{others.map((t) => (
              <tr key={String(t.town_id)}>
                <td>{String(t.name)} <span className="muted mono">{String(t.town_id)}</span></td>
                <td><StatusDot tone={t.state === "connected" ? "good" : "critical"} label={String(t.state)} /></td>
                <td className="num">{String(t.since_tick)}</td>
                <td>{Object.entries((t.views ?? {}) as Record<string, { as_of_tick?: number }>).map(([v, rv]) => <Badge key={v}>{v} @ t{rv.as_of_tick ?? "?"}</Badge>)}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
        <div className="section-title">Town service</div>
        <div className="row small"><StatusDot tone={service?.state === "error" ? "critical" : service?.state === "ready" || service?.state === "attached" ? "good" : "warning"} label={service?.state ?? "unknown"} />
          <span className="muted">port {service?.apiPort}</span></div>
        <pre className="mono pre" style={{ maxHeight: 180, overflow: "auto" }}>{(service?.logTail ?? []).slice(-30).join("\n")}</pre>
      </div>
    </div>
  );
}
