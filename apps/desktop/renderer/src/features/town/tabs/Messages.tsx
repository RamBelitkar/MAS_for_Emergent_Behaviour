// Conversations on all channels (research view). Private (direct) messages are marked as private.
import { useMemo, useState } from "react";
import { Badge, EmptyState } from "../../../components/ui";
import { useStore } from "../../../lib/store";

export function Messages() {
  const events = useStore((s) => s.events);
  const world = useStore((s) => s.world);
  const agents = useStore((s) => s.agents);
  const [channel, setChannel] = useState("");
  const msgs = useMemo(() => events.filter((e) => e.event_type === "communication.message_sent"), [events]);
  const channels = useMemo(() => [...new Set(msgs.map((m) => String(m.payload?.channel)))].sort(), [msgs]);
  const shown = msgs.filter((m) => !channel || m.payload?.channel === channel).slice(-200).reverse();
  const name = (id: string | null | undefined) => (id ? agents[id]?.name ?? id : "?");
  const board = world?.board ?? [];
  return (
    <div className="cols" style={{ padding: 12 }}>
      <div>
        <div className="row">
          <div className="section-title grow">Messages</div>
          <select value={channel} onChange={(e) => setChannel(e.target.value)} aria-label="Channel">
            <option value="">All channels</option>
            {channels.map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
        {shown.length === 0 ? <EmptyState>No messages yet.</EmptyState> : shown.map((m) => {
          const p = (m.payload ?? {}) as { channel?: string; recipients?: string[]; text?: string };
          return (
            <div key={m.event_id} style={{ padding: "4px 0", borderBottom: "1px solid var(--grid)" }}>
              <div className="row small">
                <span className="mono muted">t{m.simulation_tick}</span>
                <strong>{name(m.actor.id)}</strong>
                {p.recipients?.length ? <span className="muted">→ {p.recipients.map(name).join(", ")}</span> : null}
                <Badge>{p.channel}</Badge>
                {m.visibility === "private" && <Badge tone="neutral">private</Badge>}
              </div>
              <div className="pre">{p.text}</div>
            </div>
          );
        })}
      </div>
      <div>
        <div className="section-title">Town board</div>
        {board.length === 0 ? <span className="muted small">Empty.</span> : [...board].reverse().map((b) => (
          <div key={String(b.message_id)} style={{ padding: "4px 0", borderBottom: "1px solid var(--grid)" }}>
            <div className="small"><span className="mono muted">t{String(b.tick)}</span> <strong>{name(String(b.sender))}</strong></div>
            <div className="pre">{String(b.text)}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
