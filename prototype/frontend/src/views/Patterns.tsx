// Pattern candidates (README_EMERGENCE_ENGINE §3): feed with filters and a detail with the evidence,
// the checks and the recorded (never applied) recommendation.
import { useMemo, useState } from "react";
import type { Summary } from "../api";
import type { Outputs } from "../App";
import { DETECTOR_ICON, DETECTOR_LABEL, Empty, Meter, num, Panel, pct, PxIcon, shortAgent } from "../ui";

export function Patterns({ out, summary, focus, onFocus }: { out: Outputs; summary: Summary; focus: string | null; onFocus(id: string | null): void }) {
  const [det, setDet] = useState("");
  const [scope, setScope] = useState("");
  const detectors = useMemo(() => [...new Set(out.pattern.map((p) => p.detector))].sort(), [out.pattern]);
  const shown = useMemo(() => out.pattern.filter((p) => (!det || p.detector === det) && (!scope || (p.scope.town_id ?? "society") === scope)).slice().reverse(), [out.pattern, det, scope]);
  const sel = out.pattern.find((p) => p.pattern_id === focus) ?? shown[0];
  const rec = sel ? out.recommendation.find((r) => r.pattern_id === sel.pattern_id) : undefined;
  const where = (t: string | null) => (t ? summary.towns[t]?.name ?? t : "Society");
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const p of out.pattern) c[p.detector] = (c[p.detector] ?? 0) + 1;
    return c;
  }, [out.pattern]);

  return (
    <div className="patterns">
      <Panel title={`Pattern candidates (${shown.length})`} className="pattern-feed" actions={
        <span className="row">
          <select className="px-select" value={det} onChange={(e) => setDet(e.target.value)} aria-label="Detector">
            <option value="">All detectors</option>
            {detectors.map((d) => <option key={d} value={d}>{DETECTOR_LABEL[d] ?? d} ({counts[d]})</option>)}
          </select>
          <select className="px-select" value={scope} onChange={(e) => setScope(e.target.value)} aria-label="Scope">
            <option value="">All scopes</option>
            {Object.keys(summary.towns).sort().map((t) => <option key={t} value={t}>{where(t)}</option>)}
            <option value="society">Society</option>
          </select>
        </span>}>
        <div className="px-list">
          {shown.length ? shown.map((p) => (
            <button key={p.id} className={`px-line ${sel?.pattern_id === p.pattern_id ? "selected" : ""}`} onClick={() => onFocus(p.pattern_id)}>
              <PxIcon icon={DETECTOR_ICON[p.detector] ?? "alert"} />
              <span className="grow"><b>{DETECTOR_LABEL[p.detector] ?? p.detector}</b> · {where(p.scope.town_id)}<div className="px-dim">ticks {p.window.from_tick}–{p.window.to_tick}</div></span>
              <span className="px-dim">{p.pattern_id}</span>
            </button>
          )) : <Empty>No pattern candidates match.</Empty>}
        </div>
      </Panel>
      <Panel title={sel ? `${DETECTOR_LABEL[sel.detector] ?? sel.detector} · ${sel.pattern_id}` : "Detail"} className="pattern-detail">
        {!sel ? <Empty>Select a pattern.</Empty> : (
          <div className="detail">
            <p className="px-text">{sel.explanation.replace(/agent-town-[a-z0-9]+-\d+/g, shortAgent)}</p>
            <div className="px-bars">
              <span>Strength</span><Meter value={sel.strength} label={pct(sel.strength)} />
              <span>Confidence</span><Meter value={sel.confidence} label={pct(sel.confidence)} />
            </div>
            <div className="px-kv">
              <span>Scope</span><b>{where(sel.scope.town_id)}</b>
              <span>Window</span><b>ticks {sel.window.from_tick}–{sel.window.to_tick}</b>
              <span>Status</span><b>{sel.status}</b>
              <span>Detector version</span><b>{sel.detector_version}</b>
            </div>
            <div className="px-sub">Metrics</div>
            <div className="px-kv">{Object.entries(sel.metrics).map(([k, v]) => [<span key={k}>{k.replace(/_/g, " ")}</span>, <b key={`${k}v`}>{num(v)}</b>])}</div>
            <div className="px-sub">Checks (README_EMERGENCE_ENGINE §4)</div>
            <div className="px-kv">{Object.entries(sel.checks).map(([k, v]) => [<span key={k}>{k.replace(/_/g, " ")}</span>, <b key={`${k}v`}>{v == null ? "not run" : v ? "yes" : "no"}</b>])}</div>
            <div className="px-sub">Agents involved ({sel.evidence.agents.length})</div>
            <div className="px-chips">{sel.evidence.agents.map((a) => <span key={a} className="px-chip">{shortAgent(a)}</span>)}</div>
            <div className="px-sub">Evidence events ({sel.evidence.event_ids.length})</div>
            <div className="mono px-dim small wrap-ids">{sel.evidence.event_ids.join(" ") || "—"}</div>
            {rec && (
              <>
                <div className="px-sub">Recommendation (recorded, not applied)</div>
                <div className="px-rec"><p className="px-text">{rec.suggestion}</p><div className="px-dim">{rec.reason}</div></div>
              </>
            )}
          </div>
        )}
      </Panel>
    </div>
  );
}
