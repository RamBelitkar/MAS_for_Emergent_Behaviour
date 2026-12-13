// Client-side view cache (Zustand). Everything here is a copy of what the town service reported;
// the renderer never computes or changes simulation state (README_ELECTRON_APP §2).
import { create } from "zustand";
import type { AgentSummary, EventEnvelope, InteractionSeries, LocalMetrics, StreamMessage, TownStatus, WorldView } from "../generated";
import type { ServiceState } from "../../../preload/api";
import type { StreamState } from "./stream";

const MAX_EVENTS = 3000;
const MAX_POINTS = 600;

export type Point = { tick: number; values: Record<string, number> };
export type Edge = { a: string; b: string; messages: number; trades: number };

type Store = {
  service: ServiceState | null;
  stream: StreamState;
  status: TownStatus | null;
  agents: Record<string, AgentSummary>;
  world: WorldView | null;
  metrics: LocalMetrics | null;
  interactions: InteractionSeries | null;
  events: EventEnvelope[];
  lastSeq: number;
  holdings: Point[];
  prices: Point[];
  edges: Record<string, Edge>;
  selected: string | null;
  error: string | null;
  setService(s: ServiceState): void;
  setStream(s: StreamState): void;
  setStatus(s: TownStatus): void;
  setAgents(list: AgentSummary[]): void;
  setWorld(w: WorldView): void;
  setMetrics(m: LocalMetrics): void;
  setInteractions(i: InteractionSeries): void;
  addEvents(list: EventEnvelope[]): void;
  onStream(m: StreamMessage): void;
  select(id: string | null): void;
  setError(e: string | null): void;
};

// transfer ends are agent ids, or holder keys like "agent:<id>"
const agentOf = (h: string) => {
  const id = h.startsWith("agent:") ? h.slice(6) : h;
  return id.startsWith("agent-") ? id : null;
};
const edgeKey = (a: string, b: string) => (a < b ? `${a}|${b}` : `${b}|${a}`);

function bumpEdges(edges: Record<string, Edge>, env: EventEnvelope): Record<string, Edge> | null {
  const p = (env.payload ?? {}) as Record<string, unknown>;
  const pairs: [string, string, "messages" | "trades"][] = [];
  if (env.event_type === "communication.message_sent" && env.actor.id) {
    for (const r of (p.recipients as string[] | undefined) ?? [])
      if (r.startsWith("agent-") && r !== env.actor.id) pairs.push([env.actor.id, r, "messages"]);
  } else if (env.event_type === "trade.committed") {
    for (const t of (p.transfers as { from_id: string; to_id: string }[] | undefined) ?? []) {
      const a = agentOf(t.from_id), b = agentOf(t.to_id);
      if (a && b && a !== b) pairs.push([a, b, "trades"]);
    }
  }
  if (!pairs.length) return null;
  const next = { ...edges };
  for (const [a, b, kind] of pairs) {
    const k = edgeKey(a, b);
    const e = next[k] ?? { a: a < b ? a : b, b: a < b ? b : a, messages: 0, trades: 0 };
    next[k] = { ...e, [kind]: e[kind] + 1 };
  }
  return next;
}

const pushPoint = (series: Point[], p: Point) =>
  series.length && series[series.length - 1]!.tick === p.tick
    ? [...series.slice(0, -1), p]
    : [...series, p].slice(-MAX_POINTS);

export const useStore = create<Store>((set, get) => ({
  service: null,
  stream: "connecting",
  status: null,
  agents: {},
  world: null,
  metrics: null,
  interactions: null,
  events: [],
  lastSeq: 0,
  holdings: [],
  prices: [],
  edges: {},
  selected: null,
  error: null,
  setService: (service) => set({ service }),
  setStream: (stream) => set({ stream }),
  setStatus: (status) => set({ status }),
  setAgents: (list) => set({ agents: Object.fromEntries(list.map((a) => [a.agent_id, a])) }),
  setWorld: (world) => {
    const values: Record<string, number> = {};
    for (const [market, byRes] of Object.entries(world.last_prices ?? {}))
      for (const [res, price] of Object.entries(byRes)) values[Object.keys(world.last_prices ?? {}).length > 1 ? `${res} @ ${market}` : res] = price;
    set((s) => ({ world, prices: Object.keys(values).length ? pushPoint(s.prices, { tick: world.tick, values }) : s.prices }));
  },
  setMetrics: (metrics) => set((s) => ({ metrics, holdings: pushPoint(s.holdings, { tick: metrics.tick, values: metrics.holdings }) })),
  setInteractions: (interactions) => set({ interactions }),
  addEvents: (list) => {
    const fresh = list.filter((e) => e.town_sequence > get().lastSeq);
    if (!fresh.length) return;
    let edges = get().edges;
    for (const e of fresh) edges = bumpEdges(edges, e) ?? edges;
    set((s) => ({
      events: [...s.events, ...fresh].slice(-MAX_EVENTS),
      lastSeq: fresh[fresh.length - 1]!.town_sequence,
      edges,
    }));
  },
  onStream: (m) => {
    if (m.kind === "event") get().addEvents([m.data as unknown as EventEnvelope]);
    else if (m.kind === "delta" && Array.isArray(m.data.agents)) get().setAgents(m.data.agents as AgentSummary[]);
    else if (m.kind === "status" && get().status && typeof m.data.state === "string")
      set((s) => ({ status: s.status && { ...s.status, state: m.data.state as TownStatus["state"], tick: m.tick } }));
  },
  select: (selected) => set({ selected }),
  setError: (error) => set({ error }),
}));
