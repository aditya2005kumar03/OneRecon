import { Sparkles } from "lucide-react";
import { useState } from "react";
import { Notice } from "@/components/page";
import { StatusBadge } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { CheckField, Field } from "@/components/ui/field";
import { Checkbox, Textarea } from "@/components/ui/input";
import { PageLoading } from "@/components/ui/spinner";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useAct, useSource } from "@/hooks/queries";
import { api } from "@/lib/api";
import { formatNumber, humanize, plural } from "@/lib/format";

const SEV_TONE = { error: "crimson", warning: "amber", info: "indigo" } as const;

/** AI validation review: processing waits here until someone gives a go-ahead or applies corrections. */
export function ReviewDialog({ sid, onClose, onViewRows }: { sid: number; onClose: () => void; onViewRows: (issueId: string, title: string) => void }) {
  const { data: s } = useSource(sid);
  const [exclude, setExclude] = useState<Set<string>>(new Set());
  const [comment, setComment] = useState("");
  const [error, setError] = useState("");
  const act = useAct();
  if (!s) return <Dialog open onOpenChange={(o) => !o && onClose()} title="Validation review"><PageLoading /></Dialog>;
  const v = s.validation ?? {};
  const sum = v.summary;
  const canReview = s.status === "review_required" || s.status === "ready";

  async function correct() {
    if (!exclude.size) { setError("Tick “Exclude these rows” on at least one issue, or correct cells in the data viewer."); return; }
    const ok = await act(() => api.post(`/api/sources/${sid}/review`, {
      decision: "correct", comment, corrections: [...exclude].map((id) => ({ action: "exclude_rows", issue_id: id })),
    }), "Corrections applied and the data re-validated");
    if (ok) onClose();
  }
  async function goAhead() {
    if ((sum?.errors ?? 0) > 0 && comment.trim().length < 3) { setError("Add a comment explaining why it's safe to continue despite the errors."); return; }
    const ok = await act(() => api.post(`/api/sources/${sid}/review`, { decision: "go_ahead", comment }), `${s!.name} approved for processing`);
    if (ok) onClose();
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="xl" title={`Validation review: ${s.name}`}
      footer={canReview ? <>
        <Button onClick={onClose}>Close</Button>
        <Button onClick={correct}>Apply corrections</Button>
        <Button variant="primary" onClick={goAhead}>Give go-ahead</Button>
      </> : <Button onClick={onClose}>Close</Button>}>
      <div className="flex flex-col gap-4">
        <Notice tone="indigo">
          <div className="flex items-start gap-2"><Sparkles className="mt-0.5 size-4 shrink-0 text-indigo" aria-hidden />
            <div><b className="font-medium">{plural(sum?.errors, "error")} and {plural(sum?.warnings, "warning")}</b> across {formatNumber(sum?.records)} records.
              Processing waits for your go-ahead or corrections. Anomaly baseline: {v.baseline ?? "none (first load)"}.</div></div>
        </Notice>
        {!v.issues?.length && <p className="text-sm text-teal">No data-quality issues found.</p>}
        {v.issues?.map((i) => (
          <div key={i.id} className="rounded-md border border-line px-4 py-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={SEV_TONE[i.severity]}>{humanize(i.severity)}</Badge><Badge>{humanize(i.check)}</Badge>
                <span className="text-sm font-medium">{i.message}</span>
              </div>
              {!!i.rows?.length && (
                <div className="flex items-center gap-3">
                  <CheckField label="Exclude these rows">
                    <Checkbox checked={exclude.has(i.id)} onChange={(e) => { const n = new Set(exclude); if (e.target.checked) n.add(i.id); else n.delete(i.id); setExclude(n); setError(""); }} />
                  </CheckField>
                  <Button size="sm" onClick={() => onViewRows(i.id, `${s.name}: ${i.check}`)}>View or edit rows</Button>
                </div>
              )}
            </div>
            {i.ai_model && <p className="mt-1.5 text-xs text-muted">Model: {i.ai_model} · trained on {i.ai_trained_on} · threshold {i.ai_threshold}</p>}
            {i.breakdown && Object.keys(i.breakdown).length > 0 && <p className="mt-1 text-xs">{Object.entries(i.breakdown).map(([k, n]) => `${n} × ${k}`).join(" · ")}</p>}
            {!!i.samples?.length && <p className="mt-1 break-all text-xs text-muted">{i.samples.slice(0, 4).map((x) => `row ${x.row}: ${x.value}${x.reason ? ` (${x.reason})` : ""}`).join(" | ")}</p>}
            {i.suggestion && <p className="mt-1 text-xs">Suggestion: {i.suggestion}</p>}
          </div>
        ))}
        {!!v.rule_results?.length && (
          <details className="rounded-md border border-line">
            <summary className="cursor-pointer px-4 py-2.5 text-sm font-medium">Business-rule results ({v.rule_results.filter((r) => r.failed).length} failing)</summary>
            <Table>
              <THead><TR><TH>Rule</TH><TH>Field</TH><TH>Resolved by</TH><TH>Status</TH><TH className="text-right">Failed</TH></TR></THead>
              <TBody>{v.rule_results.map((r, k) => (
                <TR key={k}><TD className="font-medium">{r.code}</TD><TD>{r.field}{r.column && r.column !== r.field ? ` → ${r.column}` : ""}</TD>
                  <TD className="text-[13px] text-muted">{r.resolution || r.detail}</TD><TD><StatusBadge status={r.status} /></TD><TD className="text-right num">{formatNumber(r.failed)}</TD></TR>
              ))}</TBody>
            </Table>
          </details>
        )}
        {v.drift?.has_previous && (
          <p className="text-xs text-muted">Schema drift against the previous load: {v.drift.added.length} added, {v.drift.removed.length} removed, {v.drift.renamed.length} renamed, {v.drift.type_changed.length} type changes.</p>
        )}
        {v.corrections?.map((c, k) => <p key={k} className="text-xs text-muted">Correction by {c.by}: {c.changes.join("; ")}</p>)}
        {canReview && (
          <Field label="Reviewer comment" hint="Required to continue when there are errors." error={error}>
            <Textarea value={comment} onChange={(e) => { setComment(e.target.value); setError(""); }} placeholder="Checked with the MA team: the 3 out-of-period rows are expected late postings." />
          </Field>
        )}
      </div>
    </Dialog>
  );
}
