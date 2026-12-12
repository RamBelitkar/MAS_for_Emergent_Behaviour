// Connection strip under the header (README_TOWN_DASHBOARD §2.1). Says in plain words whether this
// town is talking to the other towns and the observer, and that it keeps running either way:
// messages and observer events are kept and sent automatically when the network is back.
import type { TownStatus } from "../../generated";
import { StatusDot, type Tone } from "../../components/ui";
import { fmt } from "../../lib/format";

type Conn = NonNullable<TownStatus["connectivity"]>;

const short = (t: string) => t.replace(/^town-/, "Town ").replace(/^Town (\w)$/, (_m, c: string) => `Town ${c.toUpperCase()}`);
const list = (xs: string[]) => (xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
const plural = (n: number, one: string, many = `${one}s`) => `${fmt(n)} ${n === 1 ? one : many}`;

export function describe(status: TownStatus): { tone: Tone; title: string; detail: string } | null {
  const c: Conn | null | undefined = status.connectivity;
  if (!c || c.mode === "standalone") return null;
  const peers = Object.entries(c.peers ?? {});
  const down = peers.filter(([, p]) => p.state !== "connected").map(([t]) => short(t));
  const pending = peers.reduce((n, [, p]) => n + (p.pending ?? 0), 0);
  const behind = c.observer?.behind ?? 0;
  const saved = [pending ? plural(pending, "message") : null, behind ? plural(behind, "observer event") : null].filter(Boolean);
  const savedText = saved.length ? `${list(saved as string[])} saved and sent automatically when the network is back` : "nothing waiting to be sent";

  if (c.waiting === "start_gate") {
    return { tone: "warning", title: `Waiting for ${list(down) || "the other towns"} to start`, detail: "The run begins when every town is connected, or when the start window ends." };
  }
  if (c.mode === "offline") {
    return { tone: "warning", title: `Offline since tick ${fmt(c.offline_since_tick ?? status.tick)}: this town keeps running on its own`, detail: savedText };
  }
  if (c.mode === "partial") {
    const obsDown = c.observer && c.observer.state !== "connected" ? ["the observer"] : [];
    const missing = list([...down, ...obsDown]);
    return { tone: "warning", title: `${missing} not reachable: this town keeps running`, detail: savedText };
  }
  if (c.waiting === "round_barrier") {
    const lag = peers.filter(([, p]) => p.state === "connected" && (p.remote_tick ?? 0) < status.tick).map(([t]) => short(t));
    return { tone: "neutral", title: `Waiting for ${list(lag) || "the other towns"} to finish round ${fmt(status.round)}`, detail: "Towns keep their rounds in step while they are connected." };
  }
  if (c.catching_up) {
    return { tone: "neutral", title: "Catching up with the other towns", detail: "Running at full speed until this town is level with the others." };
  }
  const catchUp = pending || behind ? ` · sending ${list(saved as string[])}` : "";
  const names = peers.map(([t]) => short(t));
  return { tone: "good", title: `Online${names.length ? `: connected to ${list(names)}` : ""}${c.observer ? " and the observer" : ""}`, detail: `All links up${catchUp}` };
}

export function ConnectionBar({ status, large }: { status: TownStatus; large?: boolean }) {
  const d = describe(status);
  const c = status.connectivity;
  if (!d || !c) return null;
  return (
    <div className={`conn conn-${d.tone}${large ? " conn-large" : ""}`} role="status" aria-live="polite">
      <StatusDot tone={d.tone} label={d.title} />
      <span className="muted">{d.detail}</span>
      <span className="grow" />
      {Object.entries(c.peers ?? {}).map(([t, p]) => (
        <span key={t} className="conn-chip" title={p.last_seen_s != null ? `last heard ${p.last_seen_s} s ago` : "not heard from yet"}>
          <span className={`dot s-${p.state === "connected" ? "good" : p.state === "disconnected" ? "critical" : "neutral"}`} aria-hidden />
          {short(t)}
          <span className="muted">{p.state === "connected" ? (p.remote_tick != null ? ` · tick ${fmt(p.remote_tick)}` : "") : p.state === "disconnected" ? " · offline" : " · not seen yet"}</span>
          {p.pending ? <span className="muted"> · {fmt(p.pending)} queued</span> : null}
        </span>
      ))}
      {c.observer && (
        <span className="conn-chip">
          <span className={`dot s-${c.observer.state === "connected" ? "good" : "critical"}`} aria-hidden />
          Observer
          <span className="muted">{c.observer.state === "connected" ? "" : " · offline"}{c.observer.behind ? ` · ${fmt(c.observer.behind)} to send` : ""}</span>
        </span>
      )}
    </div>
  );
}
