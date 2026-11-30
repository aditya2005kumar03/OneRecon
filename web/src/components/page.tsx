import { AlertTriangle, ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { cn } from "@/lib/cn";

export function PageHeader({ crumbs, title, description, actions, meta }: {
  crumbs?: { label: string; to?: string }[]; title: ReactNode; description?: ReactNode; actions?: ReactNode; meta?: ReactNode;
}) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0 max-w-3xl">
        {crumbs && crumbs.length > 0 && (
          <nav aria-label="Breadcrumb" className="mb-1.5 flex flex-wrap items-center gap-x-1 gap-y-0.5 text-[13px] text-muted">
            {crumbs.map((c, i) => (
              <span key={i} className="flex min-w-0 max-w-full items-center gap-1 whitespace-nowrap">
                {i > 0 && <ChevronRight className="size-3.5 shrink-0" aria-hidden />}
                {c.to ? <Link to={c.to} className="truncate text-muted hover:text-fg">{c.label}</Link> : <span className="truncate">{c.label}</span>}
              </span>
            ))}
          </nav>
        )}
        <h1 className="flex flex-wrap items-center gap-2.5">{title}</h1>
        {description && <p className="mt-1.5 text-[14px] text-muted">{description}</p>}
        {meta && <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px] text-muted">{meta}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function Kpi({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "teal" | "crimson" }) {
  return (
    <div className="rounded-lg border border-line bg-surface px-5 py-4">
      <div className="text-[13px] text-muted">{label}</div>
      <div className={cn("mt-1 text-[1.75rem] font-semibold leading-tight num", tone === "teal" && "text-teal", tone === "crimson" && "text-crimson")}>{value}</div>
      {sub && <div className="mt-1 text-[13px] text-muted">{sub}</div>}
    </div>
  );
}

export function EmptyState({ title, body, action, compact }: { title: string; body?: ReactNode; action?: ReactNode; compact?: boolean }) {
  return (
    <div className={cn("flex flex-col items-start gap-2", compact ? "px-5 py-6" : "px-6 py-10")}>
      <div className="font-medium">{title}</div>
      {body && <div className="max-w-xl text-[13px] text-muted">{body}</div>}
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}

export function ErrorNotice({ error, className }: { error: unknown; className?: string }) {
  const msg = error instanceof Error ? error.message : String(error);
  return (
    <div role="alert" className={cn("flex items-start gap-2 rounded-md border border-crimson/40 bg-crimson-soft px-4 py-3 text-sm text-crimson", className)}>
      <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden /> <span>{msg}</span>
    </div>
  );
}

export function Notice({ tone = "indigo", children, className }: { tone?: "indigo" | "amber" | "teal" | "gold" | "crimson"; children: ReactNode; className?: string }) {
  const tones = {
    indigo: "border-indigo/30 bg-indigo-soft", amber: "border-amber/40 bg-amber-soft", teal: "border-teal/30 bg-teal-soft",
    gold: "border-gold/40 bg-gold-soft", crimson: "border-crimson/40 bg-crimson-soft",
  };
  return <div className={cn("rounded-md border px-4 py-3 text-sm text-fg", tones[tone], className)}>{children}</div>;
}

/** Two-column definition list for detail panels. */
export function KV({ items }: { items: [ReactNode, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(120px,max-content)_1fr] gap-x-6 gap-y-2 text-sm">
      {items.filter(([, v]) => v !== null && v !== undefined && v !== false).map(([k, v], i) => (
        <div key={i} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="m-0 min-w-0 break-words">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Disclaimer({ children }: { children: ReactNode }) {
  return <p className="mt-6 text-xs text-muted">{children}</p>;
}
