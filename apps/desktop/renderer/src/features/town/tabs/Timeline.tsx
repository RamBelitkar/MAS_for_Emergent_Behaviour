// Live event feed with filters; click a row for its detail and causes (README_TOWN_DASHBOARD §3).
import { useEffect, useMemo, useRef, useState } from "react";
import type { EventEnvelope } from "../../../generated";
import { EmptyState } from "../../../components/ui";
import { preview } from "../../../lib/format";
import { useStore } from "../../../lib/store";

export function Timeline() {
  const events = useStore((s) => s.events);
  const [domain, setDomain] = useState("");
  const [who, setWho] = useState("");
  const [follow, setFollow] = useState(true);
  const [open, setOpen] = useState<EventEnvelope | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const domains = useMemo(() => [...new Set(events.map((e) => e.event_type.split(".")[0]!))].sort(), [events]);
  const shown = useMemo(() => {
    const w = who.toLowerCase();
    return events.filter((e) => (!domain || e.event_type.startsWith(`${domain}.`)) &&
      (!w || (e.actor.id ?? "").includes(w) || (e.subject?.id ?? "").includes(w) || JSON.stringify(e.payload ?? {}).toLowerCase().includes(w))).slice(-500);
  }, [events, domain, who]);
  useEffect(() => { if (follow && box.current) box.current.scrollTop = box.current.scrollHeight; }, [shown, follow]);

  return (
    <div style={{ display: "grid", gridTemplateColumns: open ? "1fr 360px" : "1fr", height: "100%", minHeight: 0 }}>
      <div style={{ display: "flex", flexDirection: "column", minHeight: 0 }}>
        <div className="row" style={{ padding: "6px 12px" }}>
          <select value={domain} onChange={(e) => setDomain(e.target.value)} aria-label="Event domain">
            <option value="">All domains</option>
            {domains.map((d) => <option key={d}>{d}</option>)}
          </select>
          <input placeholder="Agent, location or text" value={who} onChange={(e) => setWho(e.target.value)} />
          <label className="row small"><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> follow live</label>
          <span className="muted small">{shown.length} shown</span>
        </div>
        <div ref={box} className="scroll grow" onWheel={() => setFollow(false)}>
          {shown.length === 0 ? <EmptyState>No events yet.</EmptyState> : shown.map((e) => (
            <div key={e.event_id} className={`timeline-row small ${open?.event_id === e.event_id ? "selected" : ""}`} onClick={() => setOpen(e)}>
              <span className="mono muted">{e.simulation_tick}</span>
              <span className="mono">{e.event_type}</span>
              <span className="muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {e.actor.id ? `${e.actor.id} · ` : ""}{preview(e.payload ?? {}, 200)}
              </span>
            </div>
          ))}
        </div>
      </div>
      {open && (
        <div className="scroll" style={{ borderLeft: "1px solid var(--grid)", padding: 12 }}>
          <div className="row"><strong className="grow mono">{open.event_type}</strong><button onClick={() => setOpen(null)}>Close</button></div>
          <div className="kv small" style={{ marginTop: 8 }}>
            <span className="muted">tick</span><span>{open.simulation_tick} (round {open.round})</span>
            <span className="muted">sequence</span><span>{open.town_sequence}</span>
            <span className="muted">actor</span><span>{open.actor.kind}{open.actor.id ? ` ${open.actor.id}` : ""}</span>
            <span className="muted">visibility</span><span>{open.visibility}</span>
            <span className="muted">causes</span><span className="mono">{open.causes?.length ? open.causes.join(", ") : "—"}</span>
          </div>
          <div className="section-title">Payload</div>
          <pre className="mono pre" style={{ margin: 0 }}>{JSON.stringify(open.payload ?? {}, null, 2)}</pre>
        </div>
      )}
    </div>
  );
}
