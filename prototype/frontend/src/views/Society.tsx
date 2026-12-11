// Society view (README_GLOBAL_DASHBOARD §2): town strip, metric small multiples per town and for the
// whole society, the interaction graph across towns, and the latest pattern candidates.
import { useEffect, useMemo, useState } from "react";
import { api, type Graph, type Summary } from "../api";
import type { Outputs } from "../App";
import { ForceGraph, Legend, LineChart, type Series } from "../charts";
import { DETECTOR_ICON, DETECTOR_LABEL, Dot, Empty, Panel, pct, PxIcon, shortAgent } from "../ui";
import { SOCIETY_SLOT, townSlot } from "./common";

const METRICS: [string, string, ((v: number) => string)?][] = [
  ["gini_wealth", "Wealth inequality (Gini)"],
  ["top1_share", "Richest agent's share of wealth", (v) => `${Math.round(v * 100)}%`],
  ["cooperation_rate", "Cooperative share of social actions", (v) => `${Math.round(v * 100)}%`],
  ["reciprocity", "Reciprocated ties", (v) => `${Math.round(v * 100)}%`],
  ["density", "Network density"],
  ["strategy_entropy", "Strategy diversity (entropy, bits)"],
  ["dol_index", "Division of labour"],
  ["agents_active", "Agents active", (v) => v.toFixed(0)],
];

export function Society({ sim, summary, out, onPattern }: { sim: string; summary: Summary; out: Outputs; onPattern(id: string): void }) {
  const towns = Object.keys(summary.towns).sort();
  const scopes = [...towns, ...(towns.length > 1 ? ["society"] : [])];
  const slot = (s: string) => (s === "society" ? SOCIETY_SLOT : townSlot(towns, s));
  const label = (s: string) => (s === "society" ? "Society" : summary.towns[s]?.name ?? s);
  const series = useMemo(() => {
    const by: Record<string, Record<string, [number, number][]>> = {};
    for (const m of out.metrics) for (const [k] of METRICS) {
      const v = m.metrics[k];
      if (typeof v === "number") ((by[k] ??= {})[m.scope] ??= []).push([m.tick, v]);
    }
    return by;
  }, [out.metrics]);
  const [graph, setGraph] = useState<Graph | null>(null);
  useEffect(() => {
    let live = true;
    const load = () => api.graph(sim, 200).then((g) => live && setGraph(g)).catch(() => undefined);
    void load();
    const t = setInterval(load, 6000);
    return () => { live = false; clearInterval(t); };
  }, [sim]);
  const gNodes = useMemo(() => (graph?.nodes ?? []).map((n) => ({ id: n.id, label: `${n.name} (${n.town})`, slot: townSlot(towns, n.town), down: n.status !== "active" })), [graph]); // eslint-disable-line react-hooks/exhaustive-deps
  const gEdges = useMemo(() => (graph?.edges ?? []).map((e) => {
    const coop = Number(e.trade ?? 0) + Number(e.gift ?? 0), bad = Number(e.theft ?? 0) + Number(e.theft_attempt ?? 0), talk = Number(e.message ?? 0);
    return { a: e.a, b: e.b, w: coop + bad + talk, kind: (bad > coop ? "conflict" : coop ? "coop" : "talk") as "coop" | "conflict" | "talk" };
  }), [graph]);
  const recent = out.pattern.slice(-8).reverse();

  return (
    <div className="society">
      <div className="town-strip">
        {towns.map((t) => {
          const s = summary.towns[t]!, link = summary.links.find((l) => l.town_id === t);
          return (
            <div key={t} className="px-panel px-frame town-card">
              <div className="row"><span className="dot" style={{ background: `var(--series-${slot(t)})` }} /><b className="grow">{s.name}</b><span className="px-dim">{t}</span></div>
              <div className="px-kv">
                <span>Tick</span><b>{s.tick}</b>
                <span>Agents active</span><b>{s.active}/{s.agents}</b>
                <span>Institutions</span><b>{s.institutions}</b>
                <span>Rules in force</span><b>{s.rules_in_force}</b>
              </div>
              <Dot tone={link?.connected ? "good" : "critical"} label={link?.connected ? "link up" : "link down"} />
            </div>
          );
        })}
      </div>
      <Panel title="Emergence metrics" className="metrics-panel" actions={<Legend items={scopes.map((s) => ({ label: label(s), slot: slot(s) }))} />}>
        <div className="multiples">
          {METRICS.map(([k, title, fmt]) => {
            const ser: Series[] = scopes.filter((s) => series[k]?.[s]).map((s) => ({ key: s, label: label(s), slot: slot(s), points: series[k]![s]!.slice(-120) }));
            return <LineChart key={k} title={title} series={ser} format={fmt} />;
          })}
        </div>
        <div className="px-dim small">Window {"50"} ticks, every 10 ticks; formulas in README_EMERGENCE_METRICS.</div>
      </Panel>
      <Panel title={`Interactions, last 200 ticks (${gNodes.length} agents)`} className="graph-panel">
        {gNodes.length ? <ForceGraph nodes={gNodes} edges={gEdges} /> : <Empty>No interactions yet.</Empty>}
        <div className="legend">
          {towns.map((t) => <span key={t} className="row"><span className="dot" style={{ background: `var(--series-${slot(t)})` }} />{summary.towns[t]?.name}</span>)}
          <span className="row"><span className="swatch line" />trade or gift</span>
          <span className="row"><span className="swatch dashed" />messages only</span>
          <span className="row"><span className="swatch conflict" />mostly theft</span>
        </div>
      </Panel>
      <Panel title="Latest pattern candidates" className="latest-panel">
        {recent.length ? recent.map((p) => (
          <button key={p.id} className="px-line" onClick={() => onPattern(p.pattern_id)}>
            <PxIcon icon={DETECTOR_ICON[p.detector] ?? "alert"} />
            <span className="grow">
              <b>{DETECTOR_LABEL[p.detector] ?? p.detector}</b> · {p.scope.town_id ? summary.towns[p.scope.town_id]?.name ?? p.scope.town_id : "Society"} · tick {p.tick}
              <div className="px-dim">{p.explanation.replace(/agent-town-[a-z0-9]+-\d+/g, shortAgent)}</div>
            </span>
            <span className="px-dim">conf {pct(p.confidence)}</span>
          </button>
        )) : <Empty>None yet. Detectors need a few windows of data.</Empty>}
      </Panel>
    </div>
  );
}
