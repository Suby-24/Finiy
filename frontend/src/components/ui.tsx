import type { ReactNode } from "react";

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </div>
      {actions && <div className="header-actions">{actions}</div>}
    </header>
  );
}

export function Card({ title, extra, children, className = "" }: { title?: string; extra?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {(title || extra) && (
        <div className="card-head">
          {title && <h2>{title}</h2>}
          {extra}
        </div>
      )}
      {children}
    </section>
  );
}

export type Tone = "neutral" | "good" | "bad" | "warn" | "info" | "up" | "down";

export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function Stat({ label, value, hint, tone, aside }: { label: string; value: string; hint?: ReactNode; tone?: Tone; aside?: ReactNode }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value-row">
        <div className={`stat-value${tone ? ` tone-${tone}` : ""}`}>{value}</div>
        {aside}
      </div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  );
}

export function Notice({ tone = "info", children }: { tone?: Tone; children: ReactNode }) {
  return <div className={`notice notice-${tone}`}>{children}</div>;
}

export function Loading() {
  return <div className="muted loading">불러오는 중…</div>;
}

export function ErrorBox({ error, onRetry }: { error: { message: string; code?: string }; onRetry?: () => void }) {
  return (
    <div className="notice notice-bad">
      {error.message}
      {onRetry && (
        <button className="link-btn" style={{ marginLeft: 8 }} onClick={onRetry}>
          다시 시도
        </button>
      )}
    </div>
  );
}

export function IssueList({ issues, tone = "bad" }: { issues: { row: number | null; field: string | null; message: string }[]; tone?: "bad" | "warn" }) {
  if (!issues.length) return null;
  return (
    <div className={`notice notice-${tone}`}>
      <ul className="issue-list">
        {issues.map((i, k) => (
          <li key={k}>
            {i.row !== null && <strong>{i.row}행 </strong>}
            {i.field && <code>{i.field}</code>} {i.message}
          </li>
        ))}
      </ul>
    </div>
  );
}
