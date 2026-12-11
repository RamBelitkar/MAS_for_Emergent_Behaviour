// Relationship graph from observed interactions (messages, completed trades) since the window opened
// plus the backfill read at startup (README_TOWN_DASHBOARD §3, README_VISUALIZATION §4).
import { useEffect, useMemo, useState } from "react";
import { ForceGraph } from "../../../components/viz/ForceGraph";
import { EmptyState, Tabs } from "../../../components/ui";
import { useStore } from "../../../lib/store";

const KINDS = ["messages", "trades"] as const;

export function Relationships() {
  const edges = useStore((s) => s.edges);
  const agents = useStore((s) => s.agents);
  const selected = useStore((s) => s.selected);
  const select = useStore((s) => s.select);
  const [kind, setKind] = useState<(typeof KINDS)[number]>("messages");
  // recompute the layout at most once per second
  const [snap, setSnap] = useState(edges);
  useEffect(() => { const t = window.setTimeout(() => setSnap(edges), 1000); return () => window.clearTimeout(t); }, [edges]);
  const { nodes, list } = useMemo(() => {
    const list = Object.values(snap).map((e) => ({ a: e.a, b: e.b, w: e[kind] })).filter((e) => e.w > 0);
    const ids = new Set(list.flatMap((e) => [e.a, e.b]));
    const nodes = [...ids].sort().map((id) => ({ id, label: agents[id]?.name ?? id }));
    return { nodes, list };
  }, [snap, kind, agents]);
  return (
    <div>
      <Tabs tabs={KINDS} value={kind} onChange={setKind} />
      {list.length === 0 ? <EmptyState>No {kind} between agents yet.</EmptyState> : (
        <ForceGraph nodes={nodes} edges={list} selected={selected} onSelect={select} unit={kind} />
      )}
      <div className="muted small" style={{ padding: "0 12px 8px" }}>
        {nodes.length} agents · {list.length} pairs. Line width = number of {kind}; click a node to select the agent.
      </div>
    </div>
  );
}
