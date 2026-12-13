export const fmt = (n: number | null | undefined, digits = 0) =>
  n == null || Number.isNaN(n) ? "—" : n.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits });

export const shortId = (id: string) => id.replace(/^agent-town-[a-z0-9]+-/, "#").replace(/^agent-/, "");

export const sumValues = (o: Record<string, number> | undefined) => Object.values(o ?? {}).reduce((a, b) => a + b, 0);

export const holderAgent = (h: string) => (h.startsWith("agent:") ? h.slice(6) : null);

/** Stable categorical slot for an entity id: colour follows the entity, never its rank. */
export function slotFor(key: string, order: string[]): number {
  const i = order.indexOf(key);
  return i < 0 ? 0 : (i % 8) + 1;
}

export function preview(v: unknown, max = 140): string {
  const s = typeof v === "string" ? v : JSON.stringify(v);
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}
