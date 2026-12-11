// Pixel HUD building blocks for the observer (README_GLOBAL_DASHBOARD §5).
import { useEffect, useRef, type ReactNode } from "react";
import type { Icon } from "@pixel/scene";
import { drawIcon, drawPortrait } from "@pixel/sprites";

export function PxIcon({ icon, size = 2 }: { icon: Icon; size?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current?.getContext("2d");
    if (!c) return;
    c.clearRect(0, 0, 7 * size, 7 * size);
    drawIcon(c, icon, 0, 0, size);
  }, [icon, size]);
  return <canvas ref={ref} width={7 * size} height={7 * size} className="px-icon" aria-hidden />;
}

export function Portrait({ id, role, down, size = 28 }: { id: string; role: string; down?: boolean; size?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => { if (ref.current) drawPortrait(ref.current, id, role, down); }, [id, role, down]);
  return <canvas ref={ref} width={size} height={size} className="px-portrait" aria-hidden />;
}

export function Panel({ title, children, actions, className }: { title: ReactNode; children: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <section className={`px-panel px-frame ${className ?? ""}`}>
      <div className="px-title row"><span className="grow">{title}</span>{actions}</div>
      {children}
    </section>
  );
}

export function Stat({ icon, label, value }: { icon: Icon; label: string; value: ReactNode }) {
  return (
    <span className="px-stat">
      <PxIcon icon={icon} />
      <span className="px-dim">{label}</span>
      <b>{value}</b>
    </span>
  );
}

export function Tile({ label, value, note }: { label: string; value: ReactNode; note?: ReactNode }) {
  return (
    <div className="px-tile">
      <div className="px-dim">{label}</div>
      <div className="px-tile-value">{value}</div>
      {note && <div className="px-dim small">{note}</div>}
    </div>
  );
}

export function Meter({ value, tone = "accent", label }: { value: number; tone?: "accent" | "good" | "warning" | "serious" | "critical"; label?: string }) {
  const v = Math.max(0, Math.min(1, value));
  return (
    <span className="px-meter" role="meter" aria-valuemin={0} aria-valuemax={1} aria-valuenow={Number(v.toFixed(2))}>
      <span className="px-track"><span className={`px-fill tone-${tone}`} style={{ width: `${v * 100}%` }} /></span>
      {label != null && <span className="px-meter-label">{label}</span>}
    </span>
  );
}

export function Dot({ tone, label }: { tone: "good" | "warning" | "serious" | "critical" | "neutral"; label: string }) {
  return <span className="row" style={{ gap: 6 }}><span className={`dot s-${tone}`} aria-hidden /><span>{label}</span></span>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="px-empty">{children}</div>;
}

export const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)}%`);
export const num = (v: unknown, d = 2) => (typeof v === "number" ? (Number.isInteger(v) ? String(v) : v.toFixed(d)) : v == null ? "—" : String(v));
export const shortAgent = (id: string) => id.replace(/^agent-town-([a-z0-9]+)-0*(\d+)$/, (_m, t: string, n: string) => `${t.toUpperCase()}-${n}`);
export const DETECTOR_LABEL: Record<string, string> = {
  power_concentration: "Power concentration", collusion: "Collusion", cooperation: "Cooperation",
  institution_formation: "Institution formation", exclusion: "Exclusion", diversity_loss: "Diversity loss",
  commons_depletion: "Commons depletion", division_of_labour: "Division of labour", convention: "Price convention",
  theft_streak: "Theft streak", broken_promise: "Broken promise",
};
export const DETECTOR_ICON: Record<string, Icon> = {
  power_concentration: "coin", collusion: "talk", cooperation: "heart", institution_formation: "flag", exclusion: "alert",
  diversity_loss: "down", commons_depletion: "wood", division_of_labour: "hammer", convention: "coin", theft_streak: "alert", broken_promise: "alert",
};
