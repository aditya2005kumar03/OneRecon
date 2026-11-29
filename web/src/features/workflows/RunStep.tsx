import { useQuery } from "@tanstack/react-query";
import { Check, Play, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useUser } from "@/features/auth/AuthProvider";
import { api } from "@/lib/api";
import { formatNumber, humanize } from "@/lib/format";
import type { Forecast, WorkflowDetail } from "@/lib/types";
import { useRunWorkflow } from "./actions";

export function RunStep({ wf }: { wf: WorkflowDetail }) {
  const user = useUser();
  const run = useRunWorkflow();
  const checks: [boolean, string, boolean][] = [
    [wf.sources.length >= 2, `At least two data sources (${wf.sources.length})`, true],
    [wf.sources.length > 0 && wf.sources.every((s) => s.status === "ready"), "Every source loaded and given the go-ahead", true],
    [!!wf.config?.mapping, "Field mapping saved", true],
    [(wf.config?.outbound?.methods ?? []).length > 0, "Delivery configured", false],
  ];
  const ready = checks.filter(([, , req]) => req).every(([ok]) => ok);
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card>
        <CardHeader title="Before you run" />
        <CardBody>
          <ul className="flex flex-col gap-2.5">
            {checks.map(([ok, label, req]) => (
              <li key={label} className="flex items-center gap-2 text-sm">
                {ok ? <Check className="size-4 text-teal" aria-label="Done" /> : <X className={`size-4 ${req ? "text-crimson" : "text-muted"}`} aria-label="Not done" />}
                {label}{!req && <span className="text-xs text-muted">(optional)</span>}
              </li>
            ))}
          </ul>
          <Button variant="primary" className="mt-5" disabled={!ready} onClick={() => run(wf.id)}><Play />Run reconciliation</Button>
          <p className="mt-3 text-[13px] text-muted">A run reconciles transactions, monetary totals and roll-ups, explains each break, scores its priority, then delivers the results.</p>
        </CardBody>
      </Card>
      {user.role === "investigator" ? <ForecastCard wfId={wf.id} /> : (
        <Card><CardHeader title="Predicted breaks" /><CardBody><p className="text-[13px] text-muted">Forecasts are available to investigators.</p></CardBody></Card>
      )}
    </div>
  );
}

function ForecastCard({ wfId }: { wfId: number }) {
  const { data: fc, error } = useQuery({ queryKey: ["forecast", wfId], queryFn: () => api.get<Forecast>(`/api/workflows/${wfId}/forecast`) });
  const tone = (l: string) => (l === "critical" ? "crimson" : l === "warning" ? "amber" : "indigo");
  return (
    <Card>
      <CardHeader title="Predicted breaks" description={fc ? `From ${fc.runs_used} earlier run(s) of workflows on the same systems. ${fc.method}.` : undefined} />
      <CardBody className="flex flex-col gap-3">
        {error && <p className="text-[13px] text-muted">{(error as Error).message}</p>}
        {!fc && !error && <p className="flex items-center gap-2 text-[13px] text-muted"><Spinner />Forecasting from history…</p>}
        {fc?.alerts.map((a, i) => <div key={i} className="flex items-start gap-2 text-sm"><Badge tone={tone(a.level)}>{humanize(a.level)}</Badge>{a.text}</div>)}
        {fc?.signals.map((s, i) => <div key={i} className="flex items-start gap-2 text-sm"><Badge tone="indigo">Signal</Badge>{s.text}</div>)}
        {fc && fc.expected.length > 0 && (
          <Table>
            <THead><TR><TH>System</TH><TH>Break type</TH><TH>History</TH><TH className="text-right">Forecast</TH><TH>Trend</TH></TR></THead>
            <TBody>{fc.expected.slice(0, 8).map((e, i) => (
              <TR key={i}><TD>{e.source}</TD><TD>{humanize(e.category)}</TD><TD className="num text-muted">{e.history.join(" → ")}</TD>
                <TD className="text-right num font-medium">{formatNumber(e.forecast)}</TD><TD>{e.trend}</TD></TR>
            ))}</TBody>
          </Table>
        )}
        {fc && !fc.runs_used && !fc.signals.length && <p className="text-[13px] text-muted">No history yet. Forecasts appear after the first runs.</p>}
      </CardBody>
    </Card>
  );
}
