// Shared building blocks (README_DESIGN_SYSTEM §5). Status is never colour alone: dot + label.
import { useEffect, useRef, type ReactNode } from "react";

export type Tone = "good" | "warning" | "serious" | "critical" | "neutral";

export function StatusDot({ tone, label }: { tone: Tone; label: string }) {
  return (
    <span className="row" style={{ gap: 6 }}>
      <span className={`dot s-${tone}`} aria-hidden />
      <span>{label}</span>
    </span>
  );
}

export function Badge({ children, tone }: { children: ReactNode; tone?: Tone }) {
  return (
    <span className="badge">
      {tone && <span className={`dot s-${tone}`} aria-hidden />}
      {children}
    </span>
  );
}

export function Panel({ title, actions, children, flush, className }: {
  title: ReactNode; actions?: ReactNode; children: ReactNode; flush?: boolean; className?: string;
}) {
  return (
    <section className={`panel ${className ?? ""}`}>
      <h2>
        <span className="grow">{title}</span>
        {actions}
      </h2>
      <div className={`body ${flush ? "flush" : ""}`}>{children}</div>
    </section>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: readonly T[]; value: NoInfer<T>; onChange(t: NoInfer<T>): void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button key={t} role="tab" aria-selected={t === value} onClick={() => onChange(t)}>
          {t}
        </button>
      ))}
    </div>
  );
}

export function NeedsBar({ label, value, invert }: { label: string; value: number; invert?: boolean }) {
  const v = Math.max(0, Math.min(1, value));
  return (
    <div className="row small" title={`${label}: ${v.toFixed(2)}`}>
      <span style={{ width: 120, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} className="muted">{label}</span>
      <div className="bar grow">
        <span style={{ width: `${v * 100}%`, background: (invert ? 1 - v : v) < 0.25 ? "var(--status-critical)" : undefined }} />
      </div>
      <span className="mono" style={{ width: 34, textAlign: "right" }}>{v.toFixed(2)}</span>
    </div>
  );
}

export function ErrorBanner({ message, action, tone = "critical" }: { message: string; action?: ReactNode; tone?: "critical" | "warning" }) {
  return (
    <div className={`banner ${tone}`} role="alert">
      <StatusDot tone={tone} label={tone === "critical" ? "Problem" : "Note"} />
      <span className="grow">{message}</span>
      {action}
    </div>
  );
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function ConfirmDialog({ title, body, confirm, onConfirm, onCancel }: {
  title: string; body: string; confirm: string; onConfirm(): void; onCancel(): void;
}) {
  const ref = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    ref.current?.focus();
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onCancel();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onCancel]);
  return (
    <div className="dialog-backdrop" onClick={onCancel}>
      <div className="dialog" role="dialog" aria-modal aria-label={title} onClick={(e) => e.stopPropagation()}>
        <strong>{title}</strong>
        <span className="muted">{body}</span>
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button onClick={onCancel}>Cancel</button>
          <button ref={ref} className="primary" onClick={onConfirm}>{confirm}</button>
        </div>
      </div>
    </div>
  );
}
