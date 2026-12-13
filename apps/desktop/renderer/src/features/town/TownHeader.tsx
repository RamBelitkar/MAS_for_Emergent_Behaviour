// Header: town, run, clock, run state and controls, model health (README_TOWN_DASHBOARD §2, §4).
// Peer and observer links are shown by the connection strip below it (§2.1).
import { useState, type ReactNode } from "react";
import type { TownStatus } from "../../generated";
import { Badge, ConfirmDialog, StatusDot, type Tone } from "../../components/ui";
import { fmt } from "../../lib/format";
import { useStore } from "../../lib/store";

const STATE_TONE: Record<TownStatus["state"], Tone> = {
  created: "neutral", running: "good", paused: "warning", stopping: "warning", stopped: "neutral", failed: "critical",
};

export function TownHeader({ status, view }: { status: TownStatus; view?: ReactNode }) {
  const stream = useStore((s) => s.stream);
  const setError = useStore((s) => s.setError);
  const [confirmStop, setConfirmStop] = useState(false);
  const [busy, setBusy] = useState(false);

  const run = async (action: "start" | "pause" | "resume" | "stop") => {
    setBusy(true);
    try {
      await window.mas.control(action, "operator");
      setError(null);
    } catch (e) {
      setError(`Could not ${action} the town: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const clock = [status.day != null ? `Day ${status.day}` : null, status.time_of_day, status.season, status.weather].filter(Boolean).join(" · ");
  const models = Object.entries(status.models ?? {});
  const peers = Object.entries(status.peers ?? {});
  const s = status.state;

  return (
    <header className="header">
      <h1>{status.display_name ?? status.town_id} <span className="muted small">({status.town_id})</span></h1>
      <span className="muted">Run {status.simulation_id ?? "—"}</span>
      <span>Tick <b className="mono">{fmt(status.tick)}</b>{status.max_ticks ? <span className="muted"> / {fmt(status.max_ticks)}</span> : null}</span>
      {clock && <span>{clock}</span>}
      <StatusDot tone={STATE_TONE[s]} label={s[0]!.toUpperCase() + s.slice(1)} />
      <span className="row">
        {s === "created" && <button className="primary" disabled={busy} onClick={() => run("start")}>Start</button>}
        {s === "running" && <button disabled={busy} onClick={() => run("pause")}>Pause</button>}
        {s === "paused" && <button className="primary" disabled={busy} onClick={() => run("resume")}>Resume</button>}
        {(s === "running" || s === "paused") && <button disabled={busy} onClick={() => setConfirmStop(true)}>Stop</button>}
      </span>
      {view}
      <span className="grow" />
      {status.agent_kind && <Badge>agents: {status.agent_kind}</Badge>}
      {models.map(([id, m]) => (
        <Badge key={id} tone={m.ok ? "good" : "critical"}>
          {id} {m.ok ? "ok" : "down"}{m.median_latency_ms != null ? ` · ${(m.median_latency_ms / 1000).toFixed(1)} s` : ""}
        </Badge>
      ))}
      {peers.length > 0 && !status.connectivity && (
        <span className="row small">
          Peers:
          {peers.map(([t, st]) => (
            <StatusDot key={t} tone={st === "connected" ? "good" : st === "disconnected" ? "critical" : "neutral"} label={t.replace(/^town-/, "").toUpperCase()} />
          ))}
        </span>
      )}
      <StatusDot tone={stream === "open" ? "good" : "warning"} label={stream === "open" ? "Live" : "Reconnecting"} />
      {confirmStop && (
        <ConfirmDialog
          title="Stop the run?"
          body="Stopping ends this run for good (a stopped run can be resumed from its last checkpoint only with a new launch). Pause instead if you want to continue later."
          confirm="Stop run"
          onCancel={() => setConfirmStop(false)}
          onConfirm={() => { setConfirmStop(false); void run("stop"); }}
        />
      )}
    </header>
  );
}
