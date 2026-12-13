// Observer station (README_GLOBAL_DASHBOARD): the whole society as the observer reconstructs it from
// the event streams the towns push. Read-only. The observer never sends anything to a town, and
// recommendations are written down only ("passive observation: mitigation OFF").
import { useEffect, useRef, useState } from "react";
import { api, type Attribution, type MetricsOut, type Output, type Pattern, type PredictionOut, type Recommendation, type Run, type Scored, type Summary } from "./api";
import { Stat } from "./ui";
import { Patterns } from "./views/Patterns";
import { Predictions } from "./views/Predictions";
import { Society } from "./views/Society";
import { System } from "./views/System";
import { Towns } from "./views/Towns";

const TABS = ["Society", "Patterns", "Predictions", "Towns", "System"] as const;
type Tab = (typeof TABS)[number];

export type Outputs = {
  metrics: MetricsOut[]; pattern: Pattern[]; prediction: PredictionOut[]; prediction_scored: Scored[];
  attribution: Attribution[]; recommendation: Recommendation[];
};
const EMPTY: Outputs = { metrics: [], pattern: [], prediction: [], prediction_scored: [], attribution: [], recommendation: [] };
const KINDS = Object.keys(EMPTY) as (keyof Outputs)[];
const KEEP = 20000;

export function App() {
  const [runs, setRuns] = useState<Run[]>([]);
  const [sim, setSim] = useState<string | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [out, setOut] = useState<Outputs>(EMPTY);
  const [tab, setTab] = useState<Tab>("Society");
  const [error, setError] = useState<string | null>(null);
  const [focusPattern, setFocusPattern] = useState<string | null>(null);
  const after = useRef<Record<string, number>>({});

  useEffect(() => {
    const load = () => api.runs().then((r) => {
      setRuns(r);
      setSim((cur) => cur ?? r[0]?.simulation_id ?? null);
      setError(null);
    }).catch((e: Error) => setError(`Observer API not reachable: ${e.message}`));
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    if (!sim) return;
    after.current = {};
    setOut(EMPTY);
    setSummary(null);
    let live = true;
    const tick = async () => {
      try {
        const s = await api.summary(sim);
        const fresh = await Promise.all(KINDS.map((k) => api.outputs<Output>(sim, k, after.current[k] ?? 0)));
        if (!live) return;
        setSummary(s);
        setOut((o) => {
          const next = { ...o } as Record<string, Output[]>;
          KINDS.forEach((k, i) => {
            const list = fresh[i]!;
            if (!list.length) return;
            after.current[k] = list[list.length - 1]!.id;
            next[k] = [...(next[k] ?? []), ...list].slice(-KEEP);
          });
          return next as unknown as Outputs;
        });
        setError(null);
      } catch (e) {
        if (live) setError(`Observer API not reachable: ${(e as Error).message}`);
      }
    };
    void tick();
    const t = setInterval(tick, 2000);
    return () => { live = false; clearInterval(t); };
  }, [sim]);

  const towns = summary ? Object.keys(summary.towns) : [];
  const agents = summary ? Object.values(summary.towns).reduce((a, t) => a + t.agents, 0) : 0;
  const active = summary ? Object.values(summary.towns).reduce((a, t) => a + t.active, 0) : 0;
  const connected = summary?.links.filter((l) => l.connected).length ?? 0;

  return (
    <div className="obs-root">
      <header className="px-hud px-frame">
        <span className="px-town">Observer station</span>
        <select value={sim ?? ""} onChange={(e) => setSim(e.target.value)} aria-label="Run" className="px-select">
          {runs.length === 0 && <option value="">no runs yet</option>}
          {runs.map((r) => <option key={r.simulation_id} value={r.simulation_id}>{r.simulation_id} · {r.events} events</option>)}
        </select>
        <Stat icon="flag" label="Towns" value={`${connected}/${towns.length} linked`} />
        <Stat icon="heart" label="Agents" value={`${active}/${agents}`} />
        <Stat icon="talk" label="Events" value={summary?.events.toLocaleString() ?? "—"} />
        <Stat icon="alert" label="Patterns" value={out.pattern.length} />
        <Stat icon="down" label="Warnings" value={summary?.prediction.open_warnings ?? 0} />
        <span className="grow" />
        <span className="px-passive" title="The observer never sends anything to a town; recommendations are recorded, not applied.">
          Passive observation · mitigation OFF
        </span>
      </header>
      {error && <div className="px-banner" role="alert">{error}</div>}
      <nav className="px-tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className="px-btn" onClick={() => setTab(t)}>{t}</button>
        ))}
      </nav>
      <main className="obs-main">
        {!sim || !summary ? (
          <div className="px-empty">Waiting for a town to connect… (start a town with --observer ws://HOST:8301)</div>
        ) : (
          <>
            {tab === "Society" && <Society sim={sim} summary={summary} out={out} onPattern={(id) => { setFocusPattern(id); setTab("Patterns"); }} />}
            {tab === "Patterns" && <Patterns out={out} summary={summary} focus={focusPattern} onFocus={setFocusPattern} />}
            {tab === "Predictions" && <Predictions summary={summary} out={out} />}
            {tab === "Towns" && <Towns sim={sim} summary={summary} out={out} />}
            {tab === "System" && <System summary={summary} out={out} />}
          </>
        )}
      </main>
    </div>
  );
}
