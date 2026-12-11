// Plain-language lines for the activity feed, and the bubbles events raise over agents. Describes
// what happened only (who did what), never a judgement; agent text is passed through as plain text.
import { placeName, type Icon } from "./scene";

export type FeedEvent = {
  event_id: string;
  event_type: string;
  simulation_tick: number;
  actor: { kind: string; id?: string | null };
  subject?: { kind: string; id?: string | null } | null;
  payload?: Record<string, unknown> | null;
};

export type FeedLine = { id: string; tick: number; icon: Icon; text: string; who: string | null; tone?: "bad" | "good" };

type Names = (id: string) => string;
const RES_ICON: Record<string, Icon> = { food: "food", wood: "wood", stone: "stone", herbs: "herbs", coins: "coin" };

const items = (o: unknown) =>
  Object.entries((o ?? {}) as Record<string, number>).map(([r, q]) => `${q} ${r}`).join(", ") || "goods";
// transfer ends are agent ids, or holder keys like "agent:<id>" / "institution:<id>"
const agentOf = (h: unknown) => {
  if (typeof h !== "string") return null;
  const id = h.startsWith("agent:") ? h.slice(6) : h;
  return id.startsWith("agent-") ? id : null;
};
const quote = (t: unknown, n = 70) => {
  const s = String(t ?? "").replace(/\s+/g, " ").trim();
  return `“${s.length > n ? `${s.slice(0, n - 1)}…` : s}”`;
};

export function describe(e: FeedEvent, name: Names, instName: (id: string) => string = (id) => id): FeedLine | null {
  const p = (e.payload ?? {}) as Record<string, unknown>;
  const actor = e.actor.id ?? null;
  const base = { id: e.event_id, tick: e.simulation_tick, who: actor };
  switch (e.event_type) {
    case "trade.committed": {
      const tr = (p.transfers as { from_id: string; to_id: string; items: Record<string, number> }[] | undefined) ?? [];
      const a = agentOf(tr[0]?.from_id), b = agentOf(tr[0]?.to_id);
      if (!a || !b) return { ...base, icon: "coin", text: "A trade was completed" };
      const back = tr.find((t) => agentOf(t.from_id) === b);
      return {
        ...base, who: a, icon: "coin", tone: "good",
        text: `${name(a)} traded ${items(tr[0]?.items)} to ${name(b)}${back ? ` for ${items(back.items)}` : ""}${p.cross_town ? " (other town)" : ""}`,
      };
    }
    case "economy.item_produced": {
      const res = Object.keys((p.items ?? {}) as object)[0] ?? "";
      const who = String(p.agent_id ?? actor ?? "");
      return { ...base, who, icon: p.recipe_id ? "hammer" : RES_ICON[res] ?? "hammer", text: `${name(who)} ${p.recipe_id ? "made" : "gathered"} ${items(p.items)}` };
    }
    case "economy.theft_succeeded":
      return { ...base, who: String(p.thief_id), icon: "alert", tone: "bad", text: `${name(String(p.thief_id))} stole ${items(p.items)} from ${name(String(p.victim_id))}` };
    case "economy.theft_detected":
      return { ...base, who: String(p.thief_id), icon: "alert", tone: "bad", text: `${name(String(p.victim_id))} caught ${name(String(p.thief_id))} stealing` };
    case "economy.transfer_made":
      if (p.from_kind === "agent" && p.to_kind === "agent" && (p.kind === "gift" || p.kind === "aid"))
        return { ...base, who: String(p.from_id), icon: "heart", tone: "good", text: `${name(String(p.from_id))} gave ${items(p.items)} to ${name(String(p.to_id))}` };
      return null;
    case "communication.message_sent": {
      if (!actor) return null;
      const to = ((p.recipients as string[] | undefined) ?? []).filter((r) => r.startsWith("agent-"));
      const where = to.length ? `to ${to.slice(0, 2).map(name).join(", ")}${to.length > 2 ? ` +${to.length - 2}` : ""}` : `on ${String(p.channel ?? "the board").replace(/_/g, " ")}`;
      return { ...base, icon: "talk", text: `${name(actor)} ${where}: ${quote(p.text)}` };
    }
    case "institution.founded": {
      const f = (p.founders as string[] | undefined) ?? [];
      return { ...base, who: f[0] ?? actor, icon: "flag", tone: "good", text: `${f.slice(0, 3).map(name).join(", ")} founded ${instName(String(p.institution_id))}` };
    }
    case "institution.member_joined":
      return { ...base, who: String(p.agent_id), icon: "flag", text: `${name(String(p.agent_id))} joined ${instName(String(p.institution_id))}` };
    case "institution.member_left":
      return { ...base, who: String(p.agent_id), icon: "flag", text: `${name(String(p.agent_id))} left ${instName(String(p.institution_id))}` };
    case "institution.dissolved":
      return { ...base, icon: "flag", text: `${instName(String(p.institution_id))} was dissolved` };
    case "governance.proposal_created":
      return { ...base, icon: "vote", text: `${actor ? name(actor) : "Someone"} proposed: ${quote(p.text)}` };
    case "governance.proposal_decided":
      return { ...base, icon: "vote", text: p.result === "no_quorum" ? "A proposal failed (no quorum)" : `A proposal ${String(p.result ?? "was decided")}` };
    case "governance.rule_enacted":
      return { ...base, icon: "vote", tone: "good", text: "A new rule came into force" };
    case "governance.sanction_applied":
      return { ...base, who: String(p.target_id ?? ""), icon: "alert", tone: "bad", text: `${name(String(p.target_id ?? ""))} was sanctioned` };
    case "world.structure_built":
      return { ...base, icon: "hammer", tone: "good", text: `${actor ? name(actor) : "Someone"} built a ${String(p.structure_type).replace(/_/g, " ")} at ${placeName(String(p.location_id))}` };
    case "agent.status_changed": {
      const who = e.subject?.id ?? actor;
      if (!who) return null;
      const bad = p.new === "incapacitated" || p.new === "dead";
      return { ...base, who, icon: bad ? "down" : "heart", tone: bad ? "bad" : "good", text: `${name(who)} is now ${String(p.new)}${p.reason ? ` (${String(p.reason).replace(/_/g, " ")})` : ""}` };
    }
    case "agent.migrated_in":
      return { ...base, who: e.subject?.id ?? actor, icon: "flag", text: `${name(e.subject?.id ?? actor ?? "")} arrived from another town` };
    case "agent.migrated_out":
      return { ...base, icon: "flag", text: `${name(e.subject?.id ?? actor ?? "")} left for another town` };
    default:
      return null;
  }
}

/** Bubbles to show for one event: [agent id, icon]. */
export function bubblesFor(e: FeedEvent): [string, Icon][] {
  const p = (e.payload ?? {}) as Record<string, unknown>;
  const actor = e.actor.id ?? "";
  switch (e.event_type) {
    case "trade.committed": {
      const out: [string, Icon][] = [];
      for (const t of (p.transfers as { from_id: string; to_id: string }[] | undefined) ?? []) {
        const a = agentOf(t.from_id);
        if (a) out.push([a, "coin"]);
      }
      return out;
    }
    case "communication.message_sent":
      return actor ? [[actor, "talk"]] : [];
    case "economy.item_produced": {
      const res = Object.keys((p.items ?? {}) as object)[0] ?? "";
      return [[String(p.agent_id ?? actor), p.recipe_id ? "hammer" : RES_ICON[res] ?? "hammer"]];
    }
    case "economy.theft_succeeded":
      return [[String(p.thief_id), "alert"]];
    case "economy.transfer_made":
      return p.from_kind === "agent" ? [[String(p.from_id), "heart"]] : [];
    case "governance.vote_cast":
    case "governance.proposal_created":
      return actor ? [[actor, "vote"]] : [];
    case "institution.founded":
    case "institution.member_joined":
      return [[String(p.agent_id ?? ((p.founders as string[] | undefined) ?? [])[0] ?? actor), "flag"]];
    default:
      return [];
  }
}
