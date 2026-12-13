// Read-only client for the local observer API (prototype/observer/api.py).
export type Run = { simulation_id: string; events: number; max_tick: number };
export type Link = { town_id: string; events: number; tick: number; last_seq: number; last_received: number | null; connected: number | null; gaps: number | null; batches: number | null };
export type TownSummary = { name: string; tick: number; sample_tick: number; agents: number; active: number; institutions: number; rules_in_force: number };
export type Prediction = { tp: number; fp: number; fn: number; precision: number | null; recall: number | null; mean_lead_time: number | null; open_warnings: number };
export type Risk = { risk: number; town: string; name: string; tick: number };
export type Summary = {
  simulation_id: string; events: number; max_tick: number; prediction: Prediction;
  risks: [string, Risk][]; monitor_cost_ms: number | null; towns: Record<string, TownSummary>; links: Link[];
};
export type Output = { id: number; town_id: string | null; tick: number; [k: string]: unknown };
export type Pattern = Output & {
  pattern_id: string; detector: string; detector_version: number; scope: { level: string; town_id: string | null };
  window: { from_tick: number; to_tick: number }; status: string; strength: number; confidence: number;
  metrics: Record<string, unknown>; checks: Record<string, boolean | null>; evidence: { agents: string[]; event_ids: string[] }; explanation: string;
};
export type MetricsOut = Output & { scope: string; metrics: Record<string, number | string | null> };
export type PredictionOut = Output & { scope: { agent_id: string; town_id: string }; probability: number; horizon_ticks: number; detail: string; top_features: Record<string, number> };
export type Scored = Output & { agent_id: string; outcome: "caught" | "missed" | "false_alarm"; lead_time?: number; warned_tick?: number };
export type Attribution = Output & { agent_id: string; name: string; causes: { who: string; how: string; weight: number; event_ids: string[] }[]; primary: string };
export type Recommendation = Output & { pattern_id: string; detector: string; agents: string[]; suggestion: string; applied: boolean; reason: string };
export type TownView = {
  town_id: string; name: string; tick: number;
  locations: Record<string, { kind: string; x: number; y: number }> | null;
  roads: [string, string][]; nodes: Record<string, { resource: string; location: string; level: number; capacity: number }>;
  institutions: Record<string, { name: string; kind: string; status: string; members: string[] }>;
  agents: Record<string, { name: string; role: string; status: string; location: string; health: number; energy: number; items: Record<string, number>; model: string }>;
};
export type Graph = { nodes: { id: string; name: string; town: string; status: string }[]; edges: ({ a: string; b: string } & Record<string, number | string>)[] };

async function get<T>(path: string): Promise<T> {
  const r = await fetch(`/api${path}`);
  if (!r.ok) throw new Error(`${r.status} ${path}`);
  return (await r.json()) as T;
}

export const api = {
  runs: () => get<Run[]>("/runs"),
  summary: (sim: string) => get<Summary>(`/runs/${sim}/summary`),
  outputs: <T extends Output>(sim: string, kind: string, after = 0) => get<T[]>(`/runs/${sim}/outputs/${kind}?after_id=${after}&limit=5000`),
  town: (sim: string, town: string) => get<TownView>(`/runs/${sim}/towns/${town}`),
  graph: (sim: string, window = 200) => get<Graph>(`/runs/${sim}/graph?window=${window}`),
};
