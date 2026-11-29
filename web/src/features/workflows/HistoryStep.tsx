import { Download } from "lucide-react";
import { Link, useNavigate } from "react-router";
import { EmptyState } from "@/components/page";
import { StatusBadge } from "@/components/status";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { formatDate, formatDuration, formatNumber, formatPct } from "@/lib/format";
import type { WorkflowDetail } from "@/lib/types";

export function HistoryStep({ wf }: { wf: WorkflowDetail }) {
  const navigate = useNavigate();
  if (!wf.run_history.length) return <Card><EmptyState title="No runs yet" body="Each run is listed here with its results and reports." /></Card>;
  return (
    <Card>
      <Table>
        <THead><TR><TH>Run</TH><TH>Status</TH><TH>Triggered by</TH><TH className="text-right">Matched</TH><TH className="text-right">Unmatched</TH><TH className="text-right">Reconciled</TH><TH className="text-right">Breaks</TH><TH className="text-right">Duration</TH><TH>Started</TH><TH>Fingerprint</TH><TH><span className="sr-only">Report</span></TH></TR></THead>
        <TBody>{wf.run_history.map((r) => (
          <TR key={r.id} className="cursor-pointer hover:bg-subtle/60" onClick={() => navigate(`/runs/${r.id}`)}>
            <TD><Link to={`/runs/${r.id}`} onClick={(e) => e.stopPropagation()} className="num">#{r.run_no}</Link></TD>
            <TD><StatusBadge status={r.status} /></TD><TD>{r.triggered_by}</TD>
            <TD className="text-right num">{formatNumber(r.summary.matched)}</TD><TD className="text-right num">{formatNumber(r.summary.unmatched)}</TD>
            <TD className="text-right num">{formatPct(r.summary.pct_reconciled)}</TD><TD className="text-right num">{formatNumber(r.summary.breaks)}</TD>
            <TD className="text-right num">{formatDuration(r.duration_ms)}</TD><TD className="whitespace-nowrap">{formatDate(r.started_at)}</TD>
            <TD className="font-mono text-xs text-muted" title={r.fingerprint ?? undefined}>{r.fingerprint?.slice(0, 12) ?? "–"}</TD>
            <TD>{(r.status === "success" || r.status === "failed") && (
              <Button size="sm" variant="ghost" onClick={(e) => { e.stopPropagation(); api.download(`/api/runs/${r.id}/report/pdf`); }}><Download />PDF</Button>
            )}</TD>
          </TR>
        ))}</TBody>
      </Table>
    </Card>
  );
}
