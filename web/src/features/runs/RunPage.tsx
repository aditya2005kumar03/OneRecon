import { Download, Sparkles } from "lucide-react";
import { useParams } from "react-router";
import { BarList } from "@/components/charts/BarList";
import { PriorityBar } from "@/components/charts/PriorityBar";
import { Disclaimer, ErrorNotice, Kpi, Notice, PageHeader } from "@/components/page";
import { StatusBadge } from "@/components/status";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { PageLoading, Spinner } from "@/components/ui/spinner";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { BreakTable } from "@/features/breaks/BreakTable";
import { useRun } from "@/hooks/queries";
import { api } from "@/lib/api";
import { formatDate, formatDuration, formatMoney, formatNumber, humanize, isNonZeroMoney } from "@/lib/format";
import { MatchingPanel } from "./MatchingPanel";
import { ReconStrip } from "./ReconStrip";

export default function RunPage() {
  const id = Number(useParams().id);
  const { data: r, error } = useRun(id);
  if (error) return <ErrorNotice error={error} />;
  if (!r) return <PageLoading label="Loading run" />;
  const st = r.stats ?? {};
  const tx = st.transactional ?? {};
  const ls = r.live_statuses ?? {};
  const running = r.status === "queued" || r.status === "running";
  const anchor = st.anchor ?? "";
  const exact = st.totals_exact ?? {};
  const field = Object.keys(exact)[0] ?? Object.keys(st.totals ?? {})[0];
  const sources = Object.keys(st.sources ?? {});

  return (
    <>
      <PageHeader
        crumbs={[{ label: "Dashboard", to: "/" }, { label: r.workflow.name, to: `/workflows/${r.workflow.id}` }, { label: `Run #${r.run_no}` }]}
        title={<>Run #{r.run_no} <StatusBadge status={r.status} /></>}
        meta={<>
          <span>Period {r.period ?? "–"}</span><span>Run by {r.triggered_by}</span><span>{formatDate(r.started_at)}</span><span className="num">Took {formatDuration(r.duration_ms)}</span>
          {r.fingerprint && <span className="font-mono text-xs" title="SHA-256 over the input data, settings, mapping and every break. Running the same inputs again reproduces it exactly.">Fingerprint {r.fingerprint.slice(0, 16)}…</span>}
        </>}
        actions={(["pdf", "xlsx", "csv"] as const).map((k) => (
          <Button key={k} disabled={running} onClick={() => api.download(`/api/runs/${id}/report/${k}?regenerate=true`)}><Download />{k.toUpperCase()}</Button>
        ))}
      />
      {running ? (
        <Card><CardBody className="flex items-center gap-3 pt-5 text-sm"><Spinner />{humanize(r.progress) || "Starting"}… The page updates as the run progresses.</CardBody></Card>
      ) : <>
        {r.status === "failed" && <Notice tone="crimson" className="mb-6"><b className="font-medium">The reconciliation failed.</b> {r.error} A failure report is still available to download.</Notice>}
        <ReconStrip total={tx.keys_total} matched={tx.keys_fully_reconciled} pct={tx.pct_reconciled} presentInAll={tx.keys_in_all_sources} />
        <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Kpi label="Breaks" value={formatNumber(st.breaks?.total)} sub={`${formatNumber(ls.OPEN ?? 0)} open · ${formatNumber(ls.SUBMITTED ?? 0)} awaiting approval`} />
          <Kpi label="Approved" value={formatNumber(ls.APPROVED ?? 0)} sub={`${formatNumber(ls.REJECTED ?? 0)} sent back`} />
          <Kpi label="Critical and open" value={formatNumber(st.priorities?.critical ?? 0)} tone={(st.priorities?.critical ?? 0) > 0 ? "crimson" : undefined} sub={`${formatNumber(st.priorities?.high ?? 0)} high`} />
          <Kpi label="Explained roll-ups" value={formatNumber(ls.LINKED ?? 0)} sub="Linked to their transaction breaks" />
        </div>

        {!!st.ai_summary?.length && (
          <Card className="mb-6">
            <CardHeader title={<span className="flex items-center gap-2"><Sparkles className="size-4 text-indigo" aria-hidden />Summary</span>} />
            <CardBody>
              <ul className="flex list-disc flex-col gap-1.5 pl-5 text-sm">{st.ai_summary.map((l, i) => <li key={i}>{l}</li>)}</ul>
              {st.learning && <p className="mt-3 text-xs text-muted">Learning: {formatNumber(st.learning.history_breaks)} historical breaks from {st.learning.history_runs} earlier run(s); {st.learning.approved_examples} approved justifications used; {st.learning.carried_forward} carried forward from earlier loads.</p>}
              {st.prediction_backtest && <p className="mt-1 text-xs text-muted">Prediction back-test: watch-list precision {st.prediction_backtest.watchlist_precision ?? "–"} ({st.prediction_backtest.watchlist_hits} of {st.prediction_backtest.watchlist_flagged}), volume error (MAPE) {st.prediction_backtest.volume_mape ?? "–"}.</p>}
            </CardBody>
          </Card>
        )}

        <div className="mb-6 grid gap-4 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_minmax(0,1fr)]">
          <Card>
            <CardHeader title="Monetary totals" description={`Exact totals of ${field ?? "the amount"} per system, compared with ${anchor}.`} />
            <Table>
              <THead><TR><TH>System</TH><TH className="text-right">Total</TH><TH className="text-right">Difference vs {anchor}</TH></TR></THead>
              <TBody>{field && Object.entries(exact[field] ?? {}).map(([s, v]) => {
                const diff = s === anchor ? "0" : subtractDecimal(v, exact[field][anchor]);
                return (
                  <TR key={s}><TD><div className="font-medium">{s}</div><div className="text-xs text-muted num">{formatNumber(st.sources?.[s]?.records)} records</div></TD>
                    <TD className="text-right num">{formatMoney(v)}</TD>
                    <TD className={`text-right num ${isNonZeroMoney(diff) ? "text-crimson" : "text-muted"}`}>{formatMoney(diff)}</TD></TR>
                );
              })}</TBody>
            </Table>
          </Card>
          <Card><CardHeader title="Breaks by type" /><CardBody><BarList data={st.breaks?.by_category ?? {}} color="var(--chart-2)" /></CardBody></Card>
          <Card>
            <CardHeader title="Open breaks by priority" />
            <CardBody><PriorityBar data={st.priorities ?? {}} /><h3 className="mb-2 mt-6 text-sm">By disagreeing system</h3><BarList data={st.breaks?.by_source ?? {}} /></CardBody>
          </Card>
        </div>

        <MatchingPanel runId={id} stats={st.matching} />

        {r.deliveries.length > 0 && (
          <Card className="mb-6">
            <CardHeader title="Delivery" />
            <Table>
              <THead><TR><TH>Method</TH><TH>Status</TH><TH>Target</TH><TH>Detail</TH></TR></THead>
              <TBody>{r.deliveries.map((d, i) => (
                <TR key={i}><TD>{d.method.toUpperCase()}</TD><TD><StatusBadge status={d.status} /></TD><TD className="break-all text-[13px]">{d.target}</TD><TD className="break-all text-[13px] text-muted">{d.detail}</TD></TR>
              ))}</TBody>
            </Table>
          </Card>
        )}

        <Card>
          <CardHeader title="Breaks" description="Open a break for its root cause, lineage and decision." />
          <CardBody><BreakTable base={`/api/runs/${id}/breaks`} sources={sources} /></CardBody>
        </Card>
        <Disclaimer>Root causes and priorities are AI recommendations. Final decisions rest with authorised personnel (maker-checker).</Disclaimer>
      </>}
    </>
  );
}

/** a − b on decimal strings, exact (via scaled BigInt), returned as a decimal string. */
function subtractDecimal(a?: string, b?: string): string | null {
  if (a === undefined || b === undefined) return null;
  const scale = (s: string) => { const [i, f = ""] = s.split("."); return BigInt(i + f.padEnd(6, "0").slice(0, 6)); };
  const d = scale(a) - scale(b);
  const neg = d < 0n, abs = (neg ? -d : d).toString().padStart(7, "0");
  return `${neg ? "-" : ""}${abs.slice(0, -6)}.${abs.slice(-6)}`;
}
