import { Check, CircleAlert, CircleDashed, CircleX } from "lucide-react";
import { Link } from "react-router";
import { cn } from "@/lib/cn";
import { formatNumber } from "@/lib/format";
import type { WorkflowDetail } from "@/lib/types";

type State = "ok" | "warn" | "bad" | "idle";
const ICON: Record<State, React.ReactNode> = {
  ok: <Check className="size-3.5 text-teal" aria-label="Done" />,
  warn: <CircleAlert className="size-3.5 text-amber" aria-label="Needs attention" />,
  bad: <CircleX className="size-3.5 text-crimson" aria-label="Blocked" />,
  idle: <CircleDashed className="size-3.5 text-muted" aria-label="Not started" />,
};

/** The workflow's pipeline as a row of connected stages; each links to its step. */
export function PipelineStrip({ wf, step }: { wf: WorkflowDetail; step: string }) {
  const n = wf.sources.length;
  const allReady = n >= 2 && wf.sources.every((s) => s.status === "ready");
  const review = wf.sources.some((s) => s.status === "review_required");
  const groups = wf.config?.mapping?.groups?.length ?? 0;
  const methods = wf.config?.outbound?.methods ?? [];
  const t = wf.config?.tolerances ?? {};
  const lr = wf.last_run;
  const stages: { step: string; title: string; detail: string; state: State }[] = [
    { step: "sources", title: "Inbound", detail: n ? wf.sources.map((s) => s.name).join(", ") : "No sources", state: n >= 2 ? (allReady ? "ok" : review ? "warn" : "bad") : "bad" },
    { step: "sources", title: "Validation", detail: review ? "Review needed" : allReady ? "Go-ahead given" : "Pending", state: review ? "warn" : allReady ? "ok" : "idle" },
    { step: "mapping", title: "Field mapping", detail: groups ? `${groups} mapped groups` : "Not mapped", state: groups ? "ok" : "idle" },
    { step: "rules", title: "Rules", detail: `±${t.amount_pct ?? 0.1}% or ${t.amount_abs ?? 0.01}`, state: "ok" },
    { step: "run", title: "Reconcile", detail: lr ? `#${lr.run_no} · ${formatNumber(lr.summary?.breaks)} breaks` : "Not run", state: lr ? (lr.status === "success" ? "ok" : lr.status === "failed" ? "bad" : "warn") : "idle" },
    { step: "outbound", title: "Delivery", detail: methods.map((m) => m.type.toUpperCase()).join(", ") || "None", state: methods.length ? "ok" : "idle" },
  ];
  return (
    <ol className="mb-6 grid grid-cols-2 overflow-hidden rounded-lg border border-line bg-surface sm:grid-cols-3 lg:grid-cols-6">
      {stages.map((s, i) => (
        <li key={i} className="border-b border-r border-line last:border-r-0 lg:border-b-0">
          <Link to={`/workflows/${wf.id}/${s.step}`}
            className={cn("block h-full px-4 py-3 no-underline hover:bg-subtle hover:no-underline", s.step === step && "bg-subtle shadow-[inset_0_-2px_0_var(--teal)]")}>
            <div className="flex items-center gap-1.5 text-[13px] font-medium text-fg">{ICON[s.state]}{s.title}</div>
            <div className="mt-0.5 truncate text-xs text-muted" title={s.detail}>{s.detail}</div>
          </Link>
        </li>
      ))}
    </ol>
  );
}
