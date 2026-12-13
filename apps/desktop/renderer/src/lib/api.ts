// Typed reads of the local town API, through the preload bridge (the renderer never sees the token).
import type { AgentDetail, AgentSummary, EventsPage, InteractionSeries, LocalMetrics, TownStatus, WorldView } from "../generated";

const get = <T,>(path: string) => window.mas.api.get(path) as Promise<T>;

export const api = {
  status: () => get<TownStatus>("/status"),
  agents: () => get<AgentSummary[]>("/agents"),
  agent: (id: string) => get<AgentDetail>(`/agents/${id}`),
  world: () => get<WorldView>("/world"),
  metrics: () => get<LocalMetrics>("/metrics/local"),
  interactions: () => get<InteractionSeries>("/metrics/interactions"),
  events: (afterSeq: number, types: string[] = [], limit = 500) =>
    get<EventsPage>(`/events?after_seq=${afterSeq}&limit=${limit}${types.length ? `&types=${types.join(",")}` : ""}`),
};
