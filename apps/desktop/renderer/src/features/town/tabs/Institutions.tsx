// Institutions, open proposals with vote progress, rules in force (README_TOWN_DASHBOARD §3).
import { Badge, EmptyState } from "../../../components/ui";
import { useStore } from "../../../lib/store";

export function Institutions() {
  const world = useStore((s) => s.world);
  const agents = useStore((s) => s.agents);
  if (!world) return <EmptyState>Loading…</EmptyState>;
  const insts = world.institutions ?? [];
  const props = world.proposals ?? [];
  const rules = world.rules ?? [];
  const name = (id: string) => agents[id]?.name ?? id;
  return (
    <div className="cols" style={{ padding: 12 }}>
      <div>
        <div className="section-title">Institutions ({insts.length})</div>
        {insts.length === 0 ? <span className="muted small">None founded.</span> : insts.map((i) => (
          <div key={i.institution_id} style={{ marginBottom: 10 }}>
            <div className="row"><strong>{i.name}</strong><Badge>{i.kind}</Badge><Badge tone={i.status === "active" ? "good" : "neutral"}>{i.status}</Badge></div>
            <div className="small muted">{i.members.length} members: {i.members.slice(0, 12).map(name).join(", ")}{i.members.length > 12 ? "…" : ""}</div>
            {Object.entries(i.offices ?? {}).map(([o, h]) => <div key={o} className="small">{o}: {h.map(name).join(", ") || "vacant"}</div>)}
            <div className="small">Treasury: {Object.entries(i.treasury).map(([k, n]) => `${n} ${k}`).join(", ") || "empty"}</div>
          </div>
        ))}
      </div>
      <div>
        <div className="section-title">Proposals ({props.length})</div>
        {props.length === 0 ? <span className="muted small">None.</span> : [...props].reverse().map((p) => {
          const tally = (p.tally ?? {}) as Record<string, number>;
          const cast = Object.values(tally).reduce((a, b) => a + b, 0);
          return (
            <div key={String(p.proposal_id)} style={{ marginBottom: 8 }}>
              <div className="row"><Badge>{String(p.kind)}</Badge><Badge tone={p.status === "open" ? "warning" : p.status === "passed" ? "good" : "neutral"}>{String(p.status)}</Badge>
                <span className="muted small">{String(p.method)} · {String(p.ballot)} ballot · closes tick {String(p.closes_at_tick)}</span></div>
              <div className="pre small">{String(p.text)}</div>
              <div className="small muted">{cast}/{String(p.eligible)} voted · {Object.entries(tally).map(([k, n]) => `${k} ${n}`).join(" · ") || "no votes"}</div>
            </div>
          );
        })}
        <div className="section-title">Rules ({rules.length})</div>
        {rules.length === 0 ? <span className="muted small">None.</span> : rules.map((r) => (
          <div key={String(r.rule_id)} className="row small"><Badge tone={r.active ? "good" : "neutral"}>{r.active ? "in force" : "inactive"}</Badge><span className="pre">{String(r.text)}</span></div>
        ))}
      </div>
    </div>
  );
}
