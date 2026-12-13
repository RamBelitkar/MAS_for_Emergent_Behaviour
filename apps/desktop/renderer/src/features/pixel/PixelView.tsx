// Pixel town view (README_TOWN_DASHBOARD §8): the live town drawn as a pixel-art map with a game-style
// HUD. Everything shown is descriptive (counts, stocks, what agents did); no observer metrics or
// detector output appear on a town PC. Agent-written text is rendered as plain text only.
import { useEffect, useMemo, useRef, useState } from "react";
import type { AgentDetail, AgentSummary } from "../../generated";
import { api } from "../../lib/api";
import { fmt } from "../../lib/format";
import { useStore } from "../../lib/store";
import { bubblesFor, describe, type FeedEvent, type FeedLine } from "../../pixel/feed";
import { placeName, type Icon } from "../../pixel/scene";
import { PixelCanvas, type PixelHandle } from "./PixelCanvas";
import { Portrait, PxIcon } from "./PxIcon";
import { toScene } from "./scene";
import { ARROW, trend } from "../town/tabs/Interactions";

const RECENT = 100; // ticks counted in the overview
const DOWN = new Set(["incapacitated", "dead", "removed"]);
const RES_ICON: Record<string, Icon> = { food: "food", wood: "wood", stone: "stone", herbs: "herbs", coins: "coin" };
const DOING: Record<string, string> = { craft: "Crafting", build: "Building", rest: "Resting", travel: "Travelling", busy: "Working" };

export function PixelView({ onDetails }: { onDetails(): void }) {
  const status = useStore((s) => s.status);
  const world = useStore((s) => s.world);
  const agentsById = useStore((s) => s.agents);
  const events = useStore((s) => s.events);
  const selected = useStore((s) => s.selected);
  const select = useStore((s) => s.select);
  const town = useRef<PixelHandle>(null);
  const agents = useMemo(() => Object.values(agentsById), [agentsById]);
  const names = useMemo(() => Object.fromEntries(agents.map((a) => [a.agent_id, a.name])), [agents]);
  const name = (id: string) => names[id] ?? id.replace(/^agent-town-[a-z0-9]+-/, "#");
  const instNames = useMemo(() => Object.fromEntries((world?.institutions ?? []).map((i) => [i.institution_id, `“${i.name}”`])), [world]);

  const scene = useMemo(
    () => (world ? toScene(world, agents, { time_of_day: status?.time_of_day, season: status?.season, weather: status?.weather }) : null),
    [world, agents, status?.time_of_day, status?.season, status?.weather],
  );

  // bubbles for new events
  const seen = useRef(0);
  useEffect(() => {
    const t = town.current;
    const last = events[events.length - 1];
    if (!t || !last) return;
    if (seen.current === 0) { seen.current = last.town_sequence; return; } // no burst for the backfill
    for (const e of events) {
      if (e.town_sequence <= seen.current) continue;
      for (const [id, icon] of bubblesFor(e as unknown as FeedEvent)) t.say(id, icon);
    }
    seen.current = last.town_sequence;
  }, [events]);

  const feed = useMemo(() => {
    const out: FeedLine[] = [];
    for (let i = events.length - 1; i >= 0 && out.length < 60; i--) {
      const line = describe(events[i] as unknown as FeedEvent, name, (id) => instNames[id] ?? "an institution");
      if (line) out.push(line);
    }
    return out;
  }, [events, names, instNames]); // eslint-disable-line react-hooks/exhaustive-deps

  const tick = status?.tick ?? world?.tick ?? 0;
  const recent = useMemo(() => {
    const c: Record<string, number> = {};
    for (const e of events) if (e.simulation_tick > tick - RECENT) c[e.event_type] = (c[e.event_type] ?? 0) + 1;
    return c;
  }, [events, tick]);

  const total = (r: string) => agents.reduce((s, a) => s + (a.inventory[r] ?? 0), 0);
  const active = agents.filter((a) => a.status === "active").length;
  const down = agents.filter((a) => DOWN.has(a.status)).length;
  const clock = [status?.day != null ? `Day ${status.day}` : null, status?.time_of_day, status?.season, status?.weather].filter(Boolean) as string[];

  return (
    <div className="px-root">
      <div className="px-hud px-frame">
        <span className="px-town">{status?.display_name ?? status?.town_id ?? "Town"}</span>
        <Stat icon="heart" label="Population" value={`${active}/${agents.length}`} />
        <Stat icon="coin" label="Coins" value={fmt(total("coins"))} />
        <Stat icon="food" label="Food" value={fmt(total("food"))} />
        <Stat icon="flag" label="Institutions" value={fmt(world?.institutions?.length ?? 0)} />
        <Stat icon="vote" label="Rules" value={fmt(world?.rules?.length ?? 0)} />
        <span className="grow" />
        <span className="px-clock">{clock.map((c) => c[0]!.toUpperCase() + c.slice(1)).join(" · ")}</span>
        <span className="px-clock mono">Tick {fmt(tick)}</span>
      </div>

      <aside className="px-left">
        <section className="px-panel px-frame">
          <div className="px-title">Town overview</div>
          <div className="px-kv">
            <span>Agents active</span><b>{active}</b>
            <span>Agents down</span><b className={down ? "px-bad" : undefined}>{down}</b>
            <span>Trades</span><b>{recent["trade.committed"] ?? 0}</b>
            <span>Messages</span><b>{recent["communication.message_sent"] ?? 0}</b>
            <span>Goods made</span><b>{recent["economy.item_produced"] ?? 0}</b>
            <span>Thefts</span><b className={recent["economy.theft_succeeded"] ? "px-bad" : undefined}>{recent["economy.theft_succeeded"] ?? 0}</b>
            <span>Open orders</span><b>{world?.orders?.length ?? 0}</b>
            <span>Structures</span><b>{world?.structures?.length ?? 0}</b>
          </div>
          <div className="px-note">counts over the last {RECENT} ticks</div>
          <div className="px-sub">Resources</div>
          {(world?.nodes ?? []).map((n) => (
            <div key={n.node_id} className="px-res">
              <PxIcon icon={RES_ICON[n.resource] ?? "hammer"} />
              <span className="px-res-name">{n.resource} <span className="px-dim">· {placeName(n.location)}</span></span>
              <Meter value={n.capacity ? n.level / n.capacity : 0} kind="need" label={`${Math.round(n.level)}/${Math.round(n.capacity)}`} />
            </div>
          ))}
        </section>
        <InteractionPanel />
        <section className="px-panel px-frame px-feed">
          <div className="px-title">Agent activity</div>
          <div className="px-feed-list">
            {feed.length === 0 && <div className="px-dim">Nothing yet.</div>}
            {feed.map((l) => (
              <button key={l.id} className={`px-line ${l.tone ? `px-${l.tone}` : ""}`} onClick={() => l.who && select(l.who)} title={`tick ${l.tick}`}>
                <PxIcon icon={l.icon} />
                <span>{l.text}</span>
              </button>
            ))}
          </div>
        </section>
      </aside>

      <main className="px-center px-frame">
        <PixelCanvas ref={town} scene={scene} selected={selected} onSelect={select} names={names} />
      </main>

      <aside className="px-right">
        <AgentCard
          agent={selected ? agentsById[selected] ?? null : null}
          tick={tick}
          name={name}
          onFollow={() => selected && town.current?.focus(selected)}
          onDetails={onDetails}
          onClose={() => select(null)}
        />
        {!selected && <Roster agents={agents} onPick={(id) => { select(id); town.current?.focus(id); }} />}
      </aside>
    </div>
  );
}

function Stat({ icon, label, value }: { icon: Icon; label: string; value: string }) {
  return (
    <span className="px-stat" title={label}>
      <PxIcon icon={icon} />
      <span className="px-stat-label">{label}</span>
      <b>{value}</b>
    </span>
  );
}

function Meter({ value, kind, label }: { value: number; kind: "health" | "energy" | "need"; label?: string }) {
  const v = Math.max(0, Math.min(1, value));
  return (
    <span className="px-meter" role="meter" aria-valuemin={0} aria-valuemax={1} aria-valuenow={Number(v.toFixed(2))}>
      <span className="px-track"><span className={`px-fill px-fill-${kind}`} style={{ width: `${v * 100}%` }} /></span>
      {label != null && <span className="px-meter-label">{label}</span>}
    </span>
  );
}

function AgentCard({ agent, tick, name, onFollow, onDetails, onClose }: {
  agent: AgentSummary | null; tick: number; name(id: string): string; onFollow(): void; onDetails(): void; onClose(): void;
}) {
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const id = agent?.agent_id ?? null;
  const slow = Math.floor(tick / 5);
  useEffect(() => {
    if (!id) { setDetail(null); return; }
    let live = true;
    api.agent(id).then((d) => live && setDetail(d)).catch(() => undefined);
    return () => { live = false; };
  }, [id, slow]);

  if (!agent) {
    return (
      <section className="px-panel px-frame">
        <div className="px-title">Agent</div>
        <div className="px-dim">Click an agent on the map, or pick one below.</div>
      </section>
    );
  }
  const d = detail?.agent_id === agent.agent_id ? detail : null;
  const isDown = DOWN.has(agent.status);
  const inv = Object.entries(agent.inventory).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
  const needs = Object.entries(agent.needs).sort((a, b) => b[1] - a[1]).slice(0, 4);
  const rels = [...(d?.relationships ?? [])].sort((a, b) => Number(b.interactions ?? 0) - Number(a.interactions ?? 0)).slice(0, 4);
  const skills = Object.entries(d?.skills ?? {}).sort((a, b) => b[1] - a[1]).slice(0, 4);
  const role = agent.role.split(".").pop() ?? agent.role;
  return (
    <section className="px-panel px-frame px-card">
      <div className="px-title row">
        <span className="grow">{agent.name}</span>
        <button className="px-btn px-btn-sm" onClick={onClose} aria-label="Close agent card">×</button>
      </div>
      <div className="px-card-head">
        <Portrait id={agent.agent_id} role={agent.role} down={isDown} />
        <div className="px-kv">
          <span>Role</span><b>{role}</b>
          <span>Status</span><b className={isDown ? "px-bad" : undefined}>{agent.status}</b>
          <span>At</span><b>{placeName(agent.location)}</b>
          <span>Doing</span><b>{agent.activity ? DOING[agent.activity] ?? agent.activity : "Idle"}</b>
          <span>Coins</span><b>{fmt(agent.inventory.coins ?? 0)}</b>
        </div>
      </div>
      <div className="px-bars">
        <span>Health</span><Meter value={agent.health} kind="health" label={agent.health.toFixed(2)} />
        <span>Energy</span><Meter value={agent.energy} kind="energy" label={agent.energy.toFixed(2)} />
        {needs.map(([k, v]) => [<span key={k}>{k}</span>, <Meter key={`${k}m`} value={v} kind="need" label={v.toFixed(2)} />])}
      </div>
      {d?.goals?.length ? (<><div className="px-sub">Current goal</div><div className="px-text">{d.goals[0]}</div></>) : null}
      <div className="px-sub">Inventory</div>
      <div className="px-chips">
        {inv.length ? inv.map(([r, n]) => (
          <span key={r} className="px-chip"><PxIcon icon={RES_ICON[r] ?? "hammer"} />{r} <b>{fmt(n)}</b></span>
        )) : <span className="px-dim">empty</span>}
      </div>
      <div className="px-sub">Relationships</div>
      <div className="px-rels">
        {rels.length ? rels.map((r) => (
          <span key={String(r.agent_id)} className="px-rel" title={`${String(r.interactions ?? 0)} interactions`}>
            <Portrait id={String(r.agent_id)} role={String(r.role ?? "")} size={28} />
            <span>{String(r.name ?? name(String(r.agent_id)))}</span>
            <b>{String(r.interactions ?? 0)}</b>
          </span>
        )) : <span className="px-dim">none yet</span>}
      </div>
      {skills.length > 0 && (
        <>
          <div className="px-sub">Skills</div>
          <div className="px-chips">{skills.map(([k, v]) => <span key={k} className="px-chip">{k} <b>{v.toFixed(1)}</b></span>)}</div>
        </>
      )}
      <div className="row" style={{ marginTop: 10 }}>
        <button className="px-btn" onClick={onFollow}>Find on map</button>
        <button className="px-btn" onClick={onDetails}>Full details</button>
      </div>
    </section>
  );
}

function Roster({ agents, onPick }: { agents: AgentSummary[]; onPick(id: string): void }) {
  const list = [...agents].sort((a, b) => a.name.localeCompare(b.name));
  return (
    <section className="px-panel px-frame px-roster">
      <div className="px-title">Residents ({agents.length})</div>
      <div className="px-feed-list">
        {list.map((a) => (
          <button key={a.agent_id} className={`px-line ${DOWN.has(a.status) ? "px-bad" : ""}`} onClick={() => onPick(a.agent_id)}>
            <Portrait id={a.agent_id} role={a.role} down={DOWN.has(a.status)} size={22} />
            <span className="grow">{a.name}</span>
            <span className="px-dim">{placeName(a.location)}</span>
          </button>
        ))}
      </div>
    </section>
  );
}


/** Interaction rate in the HUD: the line rises when residents act towards each other more. */
function InteractionPanel() {
  const s = useStore((st) => st.interactions);
  const pts = (s?.points ?? []).slice(-48);
  const t = trend(s);
  const W = 240, H = 56;
  const v = (p: (typeof pts)[number]) => p.rolling_per_resident_per_day ?? p.per_resident_per_day;
  const max = Math.max(0.5, ...pts.map(v));
  const xy = pts.map((p, i) => [pts.length > 1 ? (i / (pts.length - 1)) * W : 0, H - 2 - (v(p) / max) * (H - 6)] as const);
  const line = xy.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");
  return (
    <section className="px-panel px-frame">
      <div className="px-title">Interaction rate</div>
      <div className="px-rate">
        <b>{t ? fmt(t.now, 1) : "—"}</b>
        <span className="px-dim">per resident / day</span>
        <span className="grow" />
        {t && t.word !== "first" && <span className={t.word === "down" ? "px-bad" : undefined}>{ARROW[t.word]} {t.word}</span>}
      </div>
      {pts.length >= 2 ? (
        <svg className="px-spark" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img"
          aria-label={`Interaction rate over the last ${pts.length} half-days, now ${fmt(t?.now, 1)} per resident per day`}>
          <line className="px-spark-base" x1={0} x2={W} y1={H - 1} y2={H - 1} />
          <path className="px-spark-area" d={`${line}L${W},${H}L0,${H}Z`} />
          <path className="px-spark-line" d={line} />
          {pts.map((p, i) => (
            <rect key={p.tick} x={xy[i]![0] - W / pts.length / 2} y={0} width={W / pts.length} height={H} fill="transparent">
              <title>{`tick ${p.tick}: ${fmt(v(p), 1)} per resident per day, 2-day average (${p.interactions} interactions this half-day)`}</title>
            </rect>
          ))}
        </svg>
      ) : <div className="px-dim">The line starts after the first two half-days.</div>}
      <div className="px-note">2-day average of messages, trades, gifts and promises between residents · one point per {s?.window_ticks ?? 12} ticks</div>
    </section>
  );
}
