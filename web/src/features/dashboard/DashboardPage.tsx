import { AlertTriangle, Bell, Download, Play, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { BarList } from "@/components/charts/BarList";
import { PriorityBar } from "@/components/charts/PriorityBar";
import { useConfirm } from "@/components/confirm";
import { EmptyState, ErrorNotice, Kpi, PageHeader } from "@/components/page";
import { StatusBadge } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { PageLoading } from "@/components/ui/spinner";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useAct, useDashboard, useWorkflows } from "@/hooks/queries";
import { api } from "@/lib/api";
import { formatDate, formatDuration, formatNumber, formatPct, formatRelative } from "@/lib/format";
import type { Workflow } from "@/lib/types";
import { useRunWorkflow } from "../workflows/actions";
import { NewWorkflowDialog } from "./NewWorkflowDialog";

export default function DashboardPage() {
  const dash = useDashboard();
  const wfs = useWorkflows();
  const [creating, setCreating] = useState(false);
  const navigate = useNavigate();
  if (dash.error || wfs.error) return <ErrorNotice error={dash.error ?? wfs.error} />;
  if (!dash.data || !wfs.data) return <PageLoading label="Loading dashboard" />;
  const d = dash.data;
  const st = d.breaks_by_status;
  const open = (st.OPEN ?? 0) + (st.REJECTED ?? 0);
  const total = Object.values(st).reduce((a, b) => a + (b ?? 0), 0);

  return (
    <>
      <PageHeader
        title="Reconciliation dashboard"
        description="Create, run and monitor workflows. Figures refresh while a run is in progress."
        actions={<Button variant="primary" onClick={() => setCreating(true)}><Plus />New workflow</Button>}
      />
      <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Kpi label="Workflows" value={formatNumber(d.workflows)} sub={d.failed ? `${d.failed} with a failed run` : "All runs healthy"} />
        <Kpi label="Runs" value={formatNumber(d.runs)} sub={d.running ? `${d.running} in progress` : "None in progress"} />
        <Kpi label="Open breaks" value={formatNumber(open)} sub={`${formatNumber(st.SUBMITTED ?? 0)} awaiting approval`} />
        <Kpi label="Critical and open" value={formatNumber(d.open_by_priority.critical ?? 0)} tone={(d.open_by_priority.critical ?? 0) > 0 ? "crimson" : undefined}
          sub={`${formatNumber(st.APPROVED ?? 0)} approved of ${formatNumber(total)}`} />
      </div>

      <Card className="mb-6">
        <CardHeader title="Workflows" description="Each workflow reconciles one set of systems for one period." />
        {wfs.data.length ? <WorkflowTable workflows={wfs.data} /> : (
          <EmptyState title="Create your first workflow"
            body="A workflow brings two or more systems together, checks the data, maps the fields and finds every break."
            action={<Button variant="primary" onClick={() => setCreating(true)}><Plus />New workflow</Button>} />
        )}
      </Card>

      <div className="mb-6 grid gap-4 lg:grid-cols-3">
        <Card><CardHeader title="Open breaks by system" description="The system that disagrees with the others." /><CardBody><BarList data={d.open_by_source} /></CardBody></Card>
        <Card><CardHeader title="Open breaks by type" /><CardBody><BarList data={d.open_by_category} color="var(--chart-2)" /></CardBody></Card>
        <Card><CardHeader title="Open breaks by priority" description="Priority blends materiality, risk, history and deadline." /><CardBody><PriorityBar data={d.open_by_priority} /></CardBody></Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader title="Recent runs" />
          {d.recent_runs.length ? (
            <Table>
              <THead><TR><TH>Run</TH><TH>Status</TH><TH className="text-right">Matched / unmatched</TH><TH className="text-right">Breaks</TH><TH className="text-right">Duration</TH><TH>Finished</TH></TR></THead>
              <TBody>
                {d.recent_runs.map((r) => (
                  <TR key={r.id} className="cursor-pointer hover:bg-subtle/60" onClick={() => navigate(`/runs/${r.id}`)}>
                    <TD className="whitespace-nowrap"><Link to={`/runs/${r.id}`} onClick={(e) => e.stopPropagation()}>{r.workflow} <span className="num">#{r.run_no}</span></Link></TD>
                    <TD><StatusBadge status={r.status} />{r.status === "running" && <div className="mt-1 text-xs text-muted">{r.progress}</div>}</TD>
                    <TD className="text-right num">{r.summary.keys_total ? `${formatNumber(r.summary.matched)} / ${formatNumber(r.summary.unmatched)}` : "–"}</TD>
                    <TD className="text-right num">{formatNumber(r.summary.breaks)}</TD>
                    <TD className="whitespace-nowrap text-right num">{formatDuration(r.duration_ms)}</TD>
                    <TD className="whitespace-nowrap text-muted">{formatRelative(r.finished_at)}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          ) : <EmptyState compact title="No runs yet" body="Runs appear here once a workflow has been reconciled." />}
        </Card>
        <Card>
          <CardHeader title="Alerts" description="Critical breaks trigger an e-mail alert after each run." />
          <CardBody>
            {d.notifications.length ? (
              <ul className="flex flex-col gap-3">
                {d.notifications.map((n, i) => (
                  <li key={i} className="flex gap-3 border-b border-line pb-3 last:border-0 last:pb-0">
                    {n.level === "critical" ? <AlertTriangle className="mt-0.5 size-4 shrink-0 text-crimson" aria-label="Critical" /> : <Bell className="mt-0.5 size-4 shrink-0 text-indigo" aria-label="Notice" />}
                    <div className="min-w-0 text-sm">
                      <div className="font-medium">{n.title}</div>
                      <div className="mt-0.5 text-xs text-muted">{formatDate(n.ts)}</div>
                      <div className="mt-0.5 break-all text-xs text-muted" title={n.detail}>{n.detail}</div>
                      {n.run_id && <Link className="mt-1 inline-block text-[13px]" to={`/runs/${n.run_id}`}>Open run</Link>}
                    </div>
                  </li>
                ))}
              </ul>
            ) : <p className="text-[13px] text-muted">No alerts.</p>}
          </CardBody>
        </Card>
      </div>
      <NewWorkflowDialog open={creating} onOpenChange={setCreating} />
    </>
  );
}

function WorkflowTable({ workflows }: { workflows: Workflow[] }) {
  const run = useRunWorkflow();
  const act = useAct();
  const confirm = useConfirm();
  async function remove(w: Workflow) {
    const ok = await confirm({ title: "Delete workflow", danger: true, confirmLabel: "Delete workflow",
      body: <>Delete <b>{w.name}</b>? Its runs and breaks are removed from the dashboard. The audit trail keeps the history.</> });
    if (ok) await act(() => api.del(`/api/workflows/${w.id}`), "Workflow deleted");
  }
  return (
    <Table>
      <THead><TR><TH>Workflow</TH><TH>Sources</TH><TH>Last run</TH><TH className="text-right">Reconciled</TH><TH className="text-right">Breaks</TH><TH className="text-right"><span className="sr-only">Actions</span></TH></TR></THead>
      <TBody>
        {workflows.map((w) => {
          const lr = w.last_run;
          const busy = w.status === "running" || lr?.status === "running" || lr?.status === "queued";
          return (
            <TR key={w.id}>
              <TD className="min-w-[11rem]">
                <Link to={`/workflows/${w.id}`} className="font-medium">{w.name}</Link>
                <div className="text-xs text-muted">{w.period ?? "No period"} · <StatusBadge status={w.status} className="ml-0.5 align-middle" /></div>
              </TD>
              <TD>
                <div className="flex flex-wrap gap-1">
                  {w.sources.length ? w.sources.map((s) => (
                    <Badge key={s.id} tone={s.status === "ready" ? "teal" : s.status === "review_required" ? "amber" : s.status === "failed" ? "crimson" : "neutral"}
                      title={`${s.name}: ${s.method}, ${s.status.replaceAll("_", " ")}`}>{s.name}<span className="font-normal opacity-80">{s.method}</span></Badge>
                  )) : <span className="text-[13px] text-muted">None yet</span>}
                </div>
              </TD>
              <TD>
                {lr ? <><Link to={`/runs/${lr.id}`} className="num">#{lr.run_no}</Link> <StatusBadge status={lr.status} className="ml-1 align-middle" /><div className="text-xs text-muted">{formatRelative(lr.finished_at ?? lr.started_at)}</div></> : <span className="text-[13px] text-muted">Never run</span>}
              </TD>
              <TD className="text-right">
                {lr?.summary?.keys_total ? <><div className="num font-medium">{formatPct(lr.summary.pct_reconciled)}</div><div className="text-xs text-muted num">{formatNumber(lr.summary.matched)} / {formatNumber(lr.summary.unmatched)}</div></> : "–"}
              </TD>
              <TD className="text-right num">{formatNumber(lr?.summary?.breaks)}</TD>
              <TD>
                <div className="flex justify-end gap-1.5">
                  <Button size="sm" variant="primary" disabled={busy} onClick={() => run(w.id)} title="Run the reconciliation"><Play />Run</Button>
                  <Button size="sm" asChild><Link to={`/workflows/${w.id}`} className="no-underline hover:no-underline">Open</Link></Button>
                  {lr && (lr.status === "success" || lr.status === "failed") && (
                    <Button size="icon" variant="ghost" aria-label={`Download PDF report for ${w.name}`} title="Download PDF report" onClick={() => api.download(`/api/runs/${lr.id}/report/pdf`)}><Download /></Button>
                  )}
                  <Button size="icon" variant="ghost" aria-label={`Delete ${w.name}`} title="Delete workflow" onClick={() => remove(w)} className="text-muted hover:text-crimson"><Trash2 /></Button>
                </div>
              </TD>
            </TR>
          );
        })}
      </TBody>
    </Table>
  );
}
