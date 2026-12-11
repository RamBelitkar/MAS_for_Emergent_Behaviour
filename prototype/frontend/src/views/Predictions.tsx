// Early warnings (README_PREDICTION_ENGINE): who is at risk of being incapacitated within the horizon,
// how past warnings scored (caught with lead time, missed, false alarm), and what contributed.
import type { Summary } from "../api";
import type { Outputs } from "../App";
import { Empty, Meter, num, Panel, pct, Tile, shortAgent } from "../ui";

export function Predictions({ summary, out }: { summary: Summary; out: Outputs }) {
  const p = summary.prediction;
  const where = (t: string | null | undefined) => (t ? summary.towns[t]?.name ?? t : "—");
  const scored = out.prediction_scored.slice(-60).reverse();
  const attrs = out.attribution.slice(-30).reverse();
  const tone = (r: number) => (r >= 0.8 ? "critical" : r >= 0.6 ? "serious" : r >= 0.4 ? "warning" : "good");
  return (
    <div className="predictions">
      <div className="tiles">
        <Tile label="Precision" value={pct(p.precision)} note={`${p.tp} caught · ${p.fp} false alarms`} />
        <Tile label="Recall" value={pct(p.recall)} note={`${p.fn} missed`} />
        <Tile label="Mean lead time" value={p.mean_lead_time == null ? "—" : `${p.mean_lead_time} ticks`} note="warning → incapacitated" />
        <Tile label="Open warnings" value={p.open_warnings} note="horizon 30 ticks, model logit-1" />
      </div>
      <Panel title="Current risk (top 20)" className="risk-panel">
        {summary.risks.length ? (
          <table className="px-table">
            <thead><tr><th>Agent</th><th>Town</th><th>Risk</th><th className="num">since tick</th></tr></thead>
            <tbody>
              {summary.risks.map(([id, r]) => (
                <tr key={id}><td>{r.name} <span className="px-dim">{shortAgent(id)}</span></td><td>{where(r.town)}</td>
                  <td style={{ width: 200 }}><Meter value={r.risk} tone={tone(r.risk)} label={pct(r.risk)} /></td><td className="num">{r.tick}</td></tr>
              ))}
            </tbody>
          </table>
        ) : <Empty>No agent above the alarm level.</Empty>}
      </Panel>
      <Panel title="Scored warnings" className="scored-panel">
        {scored.length ? (
          <table className="px-table">
            <thead><tr><th className="num">tick</th><th>Agent</th><th>Town</th><th>Outcome</th><th className="num">lead</th></tr></thead>
            <tbody>
              {scored.map((s) => (
                <tr key={s.id}>
                  <td className="num">{s.tick}</td><td>{shortAgent(s.agent_id)}</td><td>{where(s.town_id)}</td>
                  <td><span className="row"><span className={`dot s-${s.outcome === "caught" ? "good" : s.outcome === "missed" ? "critical" : "warning"}`} />{s.outcome.replace("_", " ")}</span></td>
                  <td className="num">{s.lead_time != null ? `${s.lead_time}` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <Empty>Nothing scored yet.</Empty>}
      </Panel>
      <Panel title="Why agents went down (attribution)" className="attr-panel">
        {attrs.length ? attrs.map((a) => {
          const max = Math.max(...a.causes.map((c) => c.weight), 1);
          return (
            <div key={a.id} className="attr">
              <div className="row"><b className="grow">{a.name} <span className="px-dim">{shortAgent(a.agent_id)} · {where(a.town_id)}</span></b><span className="px-dim">tick {a.tick}</span></div>
              {a.causes.slice(0, 4).map((c, i) => (
                <div key={i} className="px-bars attr-row">
                  <span>{c.who === a.agent_id ? "self" : c.who === "scarcity" ? "scarcity" : shortAgent(c.who)}</span>
                  <Meter value={c.weight / max} tone={c.who === "scarcity" || c.who === a.agent_id ? "warning" : "serious"} label={`${c.how} (${num(c.weight, 1)})`} />
                </div>
              ))}
            </div>
          );
        }) : <Empty>No agent has gone down yet.</Empty>}
      </Panel>
    </div>
  );
}
