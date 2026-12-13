// Town mode shell (README_TOWN_DASHBOARD §2, §5): initial load over the API, live updates over WS,
// light polling for status/world/metrics. Closing the window never stops the town (main process).
import { useEffect, useState } from "react";
import { Panel, Tabs, ErrorBanner, EmptyState } from "../components/ui";
import { TownMap } from "../components/viz/TownMap";
import { PixelView } from "../features/pixel/PixelView";
import { AgentList } from "../features/town/AgentList";
import { AgentPanel } from "../features/town/AgentPanel";
import { ConnectionBar } from "../features/town/ConnectionBar";
import { TownHeader } from "../features/town/TownHeader";
import { Economy } from "../features/town/tabs/Economy";
import { Institutions } from "../features/town/tabs/Institutions";
import { Interactions } from "../features/town/tabs/Interactions";
import { Messages } from "../features/town/tabs/Messages";
import { Relationships } from "../features/town/tabs/Relationships";
import { System } from "../features/town/tabs/System";
import { Timeline } from "../features/town/tabs/Timeline";
import { api } from "../lib/api";
import { openStream } from "../lib/stream";
import { useStore } from "../lib/store";

const TABS = ["Timeline", "Interactions", "Economy", "Relationships", "Institutions", "Messages", "System"] as const;
type Tab = (typeof TABS)[number];
const BACKFILL = ["communication.message_sent", "trade.committed"];

export function App() {
  const s = useStore();
  const [tab, setTab] = useState<Tab>("Timeline");
  const [view, setView] = useState<"pixel" | "dashboard">(() => (localStorage.getItem("mas.view") === "dashboard" ? "dashboard" : "pixel"));
  const pickView = (v: "pixel" | "dashboard") => { setView(v); localStorage.setItem("mas.view", v); };
  const [display, setDisplay] = useState(false);

  useEffect(() => {
    const off = window.mas.app.onServiceState(s.setService);
    void window.mas.app.info().then((i) => {
      s.setService(i.service);
      if (i.display) { setDisplay(true); setView("pixel"); } // town PC screen: open on the pixel town
    });
    return off;
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // initial load + backfill of recent events, then the live stream
  useEffect(() => {
    let stop = () => {};
    let cancelled = false;
    (async () => {
      // the service may still be starting when the window opens: retry until it answers
      for (;;) {
        try { await api.status(); break; } catch {
          s.setError("Waiting for the town service…");
          await new Promise((r) => setTimeout(r, 1000));
          if (cancelled) return;
        }
      }
      try {
        const [status, agents, world] = await Promise.all([api.status(), api.agents(), api.world()]);
        s.setStatus(status); s.setAgents(agents); s.setWorld(world);
        // interaction history for the relationship graph (messages + trades), then the latest events
        const head = await api.events(0, [], 1);
        let after = 0;
        for (let i = 0; i < 20 && !cancelled; i++) {
          const page = await api.events(after, BACKFILL, 5000);
          if (!page.events.length) break;
          s.addEvents(page.events as never);
          after = page.next_after_seq;
        }
        const recent = await api.events(Math.max(0, head.last_seq - 1500), [], 1500);
        useStore.setState({ lastSeq: Math.min(useStore.getState().lastSeq, Math.max(0, head.last_seq - 1500)) });
        s.addEvents(recent.events as never);
        s.setError(null);
      } catch (e) {
        s.setError(`Cannot reach the town service: ${(e as Error).message}`);
      }
      if (!cancelled) stop = openStream(s.onStream, s.setStream);
    })();
    return () => { cancelled = true; stop(); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // status every second, world + metrics every 2 s
  useEffect(() => {
    let n = 0;
    const t = window.setInterval(async () => {
      n++;
      try {
        s.setStatus(await api.status());
        if (n % 2 === 0) { s.setWorld(await api.world()); s.setMetrics(await api.metrics()); s.setInteractions(await api.interactions()); }
        if (useStore.getState().error?.startsWith("Cannot reach")) s.setError(null);
      } catch (e) {
        s.setError(`Cannot reach the town service: ${(e as Error).message}`);
      }
    }, 1000);
    return () => window.clearInterval(t);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const agents = Object.values(s.agents);
  const svc = s.service;
  return (
    <div className={`app${display ? " display" : ""}`} style={{ gridTemplateRows: "auto auto 1fr" }}>
      {s.status ? <TownHeader status={s.status} view={<ViewToggle value={view} onChange={pickView} />} /> : <header className="header"><h1>MAS town</h1><span className="muted">connecting to the town service…</span></header>}
      <div>
        {s.status && <ConnectionBar status={s.status} large={display} />}
        {svc?.state === "error" && (
          <ErrorBanner message={`Town service: ${svc.message ?? "failed"}${svc.restarts ? ` (restarted ${svc.restarts} times)` : ""}`} action={<button onClick={() => void window.mas.app.restartService()}>Restart service</button>} />
        )}
        {s.error && svc?.state !== "error" && <ErrorBanner tone="warning" message={s.error} />}
        {s.status?.state === "failed" && <ErrorBanner message="The run failed. See the System tab for the service log." />}
      </div>
      {view === "pixel" ? <PixelView onDetails={() => pickView("dashboard")} /> : (
      <main className="main">
        <Panel title="Town map">
          {s.world ? <TownMap world={s.world} agents={agents} selected={s.selected} onSelect={s.select} /> : <EmptyState>Loading map…</EmptyState>}
        </Panel>
        <div className="side">
          <Panel title={`Agents (${agents.length})`} flush>
            <AgentList agents={agents} selected={s.selected} onSelect={s.select} />
          </Panel>
          <Panel title="Selected agent" actions={s.selected && <button onClick={() => s.select(null)}>Clear</button>}>
            <AgentPanel id={s.selected} />
          </Panel>
        </div>
        <section className="panel bottom">
          <Tabs tabs={TABS} value={tab} onChange={setTab} />
          <div className="body flush">
            {tab === "Timeline" && <Timeline />}
            {tab === "Interactions" && <Interactions />}
            {tab === "Economy" && <Economy />}
            {tab === "Relationships" && <Relationships />}
            {tab === "Institutions" && <Institutions />}
            {tab === "Messages" && <Messages />}
            {tab === "System" && <System />}
          </div>
        </section>
      </main>
      )}
    </div>
  );
}

function ViewToggle({ value, onChange }: { value: "pixel" | "dashboard"; onChange(v: "pixel" | "dashboard"): void }) {
  return (
    <span className="view-toggle" role="group" aria-label="View">
      <button aria-pressed={value === "pixel"} onClick={() => onChange("pixel")}>Town</button>
      <button aria-pressed={value === "dashboard"} onClick={() => onChange("dashboard")}>Dashboard</button>
    </span>
  );
}
