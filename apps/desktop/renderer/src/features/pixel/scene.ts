// Town service views → pixel scene. A copy only: names, places and activities as reported.
import type { AgentSummary, WorldView } from "../../generated";
import type { Scene } from "../../pixel/scene";

const DOING: Record<string, string> = { craft: "crafting", build: "building", rest: "resting", travel: "on the road", busy: "busy" };

export function toScene(world: WorldView, agents: AgentSummary[], clock: { time_of_day?: string | null; season?: string | null; weather?: string | null }): Scene {
  const here: Record<string, AgentSummary[]> = {};
  for (const a of agents) (here[a.location] ??= []).push(a);
  const labels: Record<string, string> = {};
  for (const l of world.locations) {
    const list = (here[l.location_id] ?? []).filter((a) => a.status === "active");
    const acts: Record<string, number> = {};
    for (const a of list) if (a.activity) acts[a.activity] = (acts[a.activity] ?? 0) + 1;
    const top = Object.entries(acts).sort((x, y) => y[1] - x[1])[0];
    const nodes = world.nodes.filter((n) => n.location === l.location_id).map((n) => `${n.resource} ${Math.round(n.level)}/${Math.round(n.capacity)}`);
    const parts = [...nodes.slice(0, 2), list.length ? `${list.length} here` : "empty"];
    if (top) parts.push(`${top[1]} ${DOING[top[0]] ?? top[0]}`);
    labels[l.location_id] = parts.join(" · ");
  }
  return {
    tick: world.tick,
    locations: world.locations.map((l) => ({ id: l.location_id, kind: l.kind, x: l.x, y: l.y })),
    roads: world.edges.map((e) => [String(e[0]), String(e[1])] as [string, string]),
    nodes: world.nodes.map((n) => ({ location: n.location, resource: n.resource, level: n.level, capacity: n.capacity })),
    agents: agents.map((a) => ({ id: a.agent_id, name: a.name, role: a.role, location: a.location, activity: a.activity, status: a.status, health: a.health, energy: a.energy })),
    structures: (world.structures ?? []).map((s) => ({ location: String(s.location ?? ""), type: String(s.type ?? "structure") })),
    timeOfDay: clock.time_of_day, season: clock.season, weather: clock.weather,
    labels,
  };
}
