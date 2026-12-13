// Observer health (README_OBSERVER_SYSTEM §8): per-town links, gaps, lag, and the monitor's cost.
import type { Summary } from "../api";
import type { Outputs } from "../App";
import { Dot, Panel, Tile } from "../ui";

export function System({ summary, out }: { summary: Summary; out: Outputs }) {
  const maxTick = Math.max(0, ...summary.links.map((l) => l.tick));
  return (
    <div className="system">
      <div className="tiles">
        <Tile label="Events stored" value={summary.events.toLocaleString()} />
        <Tile label="Monitor cost" value={summary.monitor_cost_ms == null ? "—" : `${summary.monitor_cost_ms} ms`} note="per ingested batch" />
        <Tile label="Outputs" value={(out.metrics.length + out.pattern.length + out.prediction.length).toLocaleString()} note="metrics, patterns, predictions" />
        <Tile label="Traffic to towns" value="acks only" note="challenge · welcome · ack · resend" />
      </div>
      <Panel title="Town links (towns dial in; the observer never connects out)">
        <table className="px-table">
          <thead><tr><th>Town</th><th>Link</th><th className="num">events</th><th className="num">last seq</th><th className="num">tick</th><th className="num">behind</th><th className="num">gaps</th><th className="num">batches</th><th>last received</th></tr></thead>
          <tbody>
            {summary.links.map((l) => (
              <tr key={l.town_id}>
                <td>{summary.towns[l.town_id]?.name ?? l.town_id} <span className="px-dim">{l.town_id}</span></td>
                <td><Dot tone={l.connected ? "good" : "critical"} label={l.connected ? "connected" : "disconnected"} /></td>
                <td className="num">{l.events.toLocaleString()}</td><td className="num">{l.last_seq}</td><td className="num">{l.tick}</td>
                <td className="num">{maxTick - l.tick}</td><td className="num">{l.gaps ?? 0}</td><td className="num">{l.batches ?? 0}</td>
                <td className="px-dim">{l.last_received ? new Date(l.last_received * 1000).toLocaleTimeString() : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
    </div>
  );
}
