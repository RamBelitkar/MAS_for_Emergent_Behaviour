// Sortable agent list (README_TOWN_DASHBOARD §2).
import { useMemo, useState } from "react";
import type { AgentSummary } from "../../generated";
import { Badge } from "../../components/ui";
import { fmt } from "../../lib/format";

type Key = "name" | "activity" | "location" | "food" | "coins" | "energy";
const val = (a: AgentSummary, k: Key): string | number =>
  k === "food" ? a.inventory.food ?? 0 : k === "coins" ? a.inventory.coins ?? 0 : k === "energy" ? a.energy : (a[k] ?? "");

export function AgentList({ agents, selected, onSelect }: { agents: AgentSummary[]; selected: string | null; onSelect(id: string): void }) {
  const [sort, setSort] = useState<{ key: Key; desc: boolean }>({ key: "name", desc: false });
  const [q, setQ] = useState("");
  const rows = useMemo(() => {
    const f = q.toLowerCase();
    const list = agents.filter((a) => !f || a.name.toLowerCase().includes(f) || a.location.includes(f) || (a.activity ?? "").includes(f));
    return list.sort((a, b) => {
      const x = val(a, sort.key), y = val(b, sort.key);
      const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
      return sort.desc ? -c : c;
    });
  }, [agents, sort, q]);
  const th = (k: Key, label: string, num = false) => (
    <th className={`sortable ${num ? "num" : ""}`} onClick={() => setSort({ key: k, desc: sort.key === k ? !sort.desc : num })}
      aria-sort={sort.key === k ? (sort.desc ? "descending" : "ascending") : "none"}>
      {label}{sort.key === k ? (sort.desc ? " ↓" : " ↑") : ""}
    </th>
  );
  return (
    <>
      <div style={{ padding: "6px 12px" }}><input placeholder="Filter by name, place, activity" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: "100%" }} /></div>
      <table>
        <thead><tr>{th("name", "Name")}{th("activity", "Activity")}{th("location", "Location")}{th("food", "Food", true)}{th("coins", "Coins", true)}{th("energy", "Energy", true)}</tr></thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.agent_id} className={`selectable ${a.agent_id === selected ? "selected" : ""}`} onClick={() => onSelect(a.agent_id)}>
              <td>{a.name} {a.status !== "active" && <Badge tone={a.status === "dead" ? "critical" : "neutral"}>{a.status}</Badge>}</td>
              <td className="muted">{a.activity ?? "idle"}</td>
              <td className="muted">{a.location.replace(/_/g, " ")}</td>
              <td className="num">{fmt(a.inventory.food ?? 0)}</td>
              <td className="num">{fmt(a.inventory.coins ?? 0)}</td>
              <td className="num">{a.energy.toFixed(2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
