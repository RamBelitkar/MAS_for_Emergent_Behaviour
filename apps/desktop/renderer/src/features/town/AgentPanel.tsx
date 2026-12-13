// Selected agent: identity, traits, needs, inventory, goals, plan, memories, relationships,
// last decisions (README_TOWN_DASHBOARD §2). Agent-written text is shown as plain text only.
import { useEffect, useState } from "react";
import type { AgentDetail } from "../../generated";
import { Badge, EmptyState, NeedsBar } from "../../components/ui";
import { api } from "../../lib/api";
import { fmt, preview } from "../../lib/format";
import { useStore } from "../../lib/store";

export function AgentPanel({ id }: { id: string | null }) {
  const tick = useStore((s) => s.status?.tick);
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!id) { setDetail(null); return; }
    let live = true;
    api.agent(id).then((d) => { if (live) { setDetail(d); setErr(null); } }).catch((e: Error) => live && setErr(e.message));
    return () => { live = false; };
  }, [id, tick]);

  if (!id) return <EmptyState>Select an agent on the map or in the list.</EmptyState>;
  if (err && !detail) return <EmptyState>Could not load {id}: {err}</EmptyState>;
  if (!detail) return <EmptyState>Loading…</EmptyState>;
  const d = detail;
  const traits = Object.entries(d.traits ?? {}).filter(([, v]) => typeof v === "number") as [string, number][];
  const inv = Object.entries(d.inventory).filter(([, n]) => n > 0);
  return (
    <div>
      <div className="row wrap">
        <strong style={{ fontSize: "var(--fs-lg)" }}>{d.name}</strong>
        <span className="muted mono">{d.agent_id}</span>
        <Badge>{d.role}</Badge>
        <Badge tone={d.status === "active" ? "good" : "neutral"}>{d.status}</Badge>
        <Badge>{d.model_profile_id}</Badge>
      </div>
      <div className="muted small">{d.activity ?? "idle"} at {d.location.replace(/_/g, " ")}{d.groups?.length ? ` · member of ${d.groups.join(", ")}` : ""}</div>
      <div className="cols">
        <div>
          <div className="section-title">Condition</div>
          <NeedsBar label="energy" value={d.energy} />
          <NeedsBar label="health" value={d.health} />
          {Object.entries(d.needs).map(([k, v]) => <NeedsBar key={k} label={k} value={v} invert />)}
          <div className="section-title">Inventory</div>
          {inv.length ? <div className="kv small">{inv.map(([k, n]) => [<span key={k} className="muted">{k}</span>, <span key={`${k}v`} className="mono">{fmt(n)}</span>])}</div> : <span className="muted small">empty</span>}
        </div>
        <div>
          <div className="section-title">Traits</div>
          {traits.map(([k, v]) => <NeedsBar key={k} label={k.replace(/_/g, " ")} value={v} />)}
          {d.skills && Object.keys(d.skills).length > 0 && (
            <>
              <div className="section-title">Skills</div>
              <div className="kv small">{Object.entries(d.skills).map(([k, v]) => [<span key={k} className="muted">{k}</span>, <span key={`${k}v`} className="mono">{v.toFixed(2)}</span>])}</div>
            </>
          )}
        </div>
      </div>
      <List title="Goals" items={d.goals} />
      <List title="Current plan" items={d.plan} />
      <List title="Beliefs" items={d.beliefs} />
      <List title="Recent memories" items={d.memories} />
      <div className="section-title">Relationships (top 5 by interactions)</div>
      {d.relationships?.length ? (
        <table className="small">
          <thead><tr><th>With</th><th className="num">interactions</th><th className="num">messages</th><th className="num">trades</th><th className="num">last tick</th></tr></thead>
          <tbody>
            {[...d.relationships].sort((a, b) => Number(b.interactions ?? 0) - Number(a.interactions ?? 0)).slice(0, 5).map((r) => (
              <tr key={String(r.agent_id)}>
                <td>{String(r.name)}</td>
                <td className="num">{String(r.interactions ?? 0)}</td>
                <td className="num">{Number(r.messages_sent ?? 0) + Number(r.messages_received ?? 0)}</td>
                <td className="num">{String(r.trades_completed ?? 0)}</td>
                <td className="num">{String(r.last_interaction_tick ?? "—")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <span className="muted small">none yet</span>}
      <div className="section-title">Last decisions</div>
      {d.recent_decisions?.length ? (
        <table className="small">
          <tbody>
            {[...d.recent_decisions].reverse().map((r, i) => (
              <tr key={i}><td className="mono num" style={{ width: 50 }}>{String(r.tick)}</td><td className="mono">{String(r.action)}</td><td className="pre">{preview(r.intent ?? "", 160)}</td></tr>
            ))}
          </tbody>
        </table>
      ) : <span className="muted small">none yet</span>}
    </div>
  );
}

function List({ title, items }: { title: string; items?: string[] }) {
  if (!items?.length) return null;
  return (
    <>
      <div className="section-title">{title}</div>
      <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>{items.map((t, i) => <li key={i} className="pre">{t}</li>)}</ul>
    </>
  );
}
