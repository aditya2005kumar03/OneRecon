import { useQuery } from "@tanstack/react-query";
import { History, Sparkles } from "lucide-react";
import { ErrorNotice, KV, Notice } from "@/components/page";
import { PriorityBadge, StatusBadge } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Sheet } from "@/components/ui/dialog";
import { PageLoading } from "@/components/ui/spinner";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useUser } from "@/features/auth/AuthProvider";
import { TransactionLineage } from "@/features/lineage/TransactionLineage";
import { api, qs } from "@/lib/api";
import { formatDate, formatMoney, formatNumber, formatPct, humanize } from "@/lib/format";
import type { BreakDetail, TransactionLineage as TL } from "@/lib/types";
import { BreakActions } from "./BreakActions";
import { SuggestedMatch } from "./SuggestedMatch";

export function BreakSheet({ id, mask, onClose }: { id: number; mask?: string; onClose: () => void }) {
  const user = useUser();
  const { data: b, error } = useQuery({ queryKey: ["break", id, mask], queryFn: () => api.get<BreakDetail>(`/api/breaks/${id}${qs({ mask })}`) });
  return (
    <Sheet open onOpenChange={(o) => !o && onClose()} subtitle={b?.code ?? "Break"}
      title={b ? <>{humanize(b.category)} <span className="font-normal text-muted">· {b.sub_category}</span></> : "Loading…"}>
      {error ? <ErrorNotice error={error} /> : !b ? <PageLoading label="Loading break" /> : <BreakBody b={b} role={user.role} onDone={onClose} />}
    </Sheet>
  );
}

function BreakBody({ b, role, onDone }: { b: BreakDetail; role: "investigator" | "approver"; onDone: () => void }) {
  const learned = b.learned_suggestion ?? {};
  const prev = learned.previous_justification;
  const sb = b.score_breakdown ?? {};
  const history = [...(b.history_same_key ?? []), ...(b.history_same_account ?? [])].slice(0, 12);
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={b.status} /><PriorityBadge priority={b.priority} score={b.risk_score} /><Badge tone="indigo">{humanize(b.level)}</Badge>
        {b.ticket_ref && <Badge>{b.ticket_url ? <a href={b.ticket_url} target="_blank" rel="noreferrer">Ticket {b.ticket_ref}</a> : `Ticket ${b.ticket_ref}`}</Badge>}
        {b.carried_from && <Badge tone="gold">Carried forward from the previous load</Badge>}
      </div>

      <Card><CardBody className="pt-5">
        <KV items={[
          ["Key", <span className="num">{b.key}</span>], ["Account", b.account ? <span className="num">{b.account}</span> : "–"], ["Field", b.field || "–"],
          ["Disagreeing system", b.deviating_source ?? "–"], ["Systems compared", b.sources.join(", ")],
          ["Difference", b.difference !== null ? <span className="num" title={`Exact: ${b.difference}`}>{formatMoney(b.difference)}{b.difference_pct !== null && <span className="text-muted"> ({formatNumber(b.difference_pct, 2)}%)</span>}</span> : "–"],
          ["Exposure", <span className="num">{formatMoney(b.materiality)}</span>],
          ["Break ID", <span className="font-mono text-xs" title="The same transaction, field, system and break type always gets this ID, across runs and reloads.">{b.fingerprint.slice(0, 16)}…</span>],
          b.rules_violated?.length ? ["Rules broken", b.rules_violated.join(", ")] : [null, null],
        ]} />
      </CardBody></Card>

      <Card>
        <CardHeader title="Values by system" />
        <Table><TBody>{Object.entries(b.values ?? {}).map(([sys, v]) => (
          <TR key={sys}><TD className="w-28 font-medium">{sys}</TD><TD className="num">
            {v !== null && typeof v === "object" ? Object.entries(v as Record<string, unknown>).map(([k, x]) => `${k}=${x ?? "∅"}`).join(" · ") : String(v ?? "∅")}
          </TD></TR>
        ))}</TBody></Table>
      </Card>

      <Card>
        <CardHeader title={<span className="flex items-center gap-2"><Sparkles className="size-4 text-indigo" aria-hidden />AI root cause</span>}
          description={`Confidence ${formatPct(b.ai_confidence * 100, 0)} · suggested category: ${b.suggested_category ?? "–"} · explainable signature analysis`} />
        <CardBody className="flex flex-col gap-3 text-sm">
          <p>{b.ai_root_cause}</p>
          <p><span className="font-medium">Recommended action: </span>{b.ai_recommendation}</p>
          {(learned.text || prev) && (
            <Notice tone="gold">
              {learned.text && <p><span className="font-medium">Learned from approved justifications: </span>{learned.text} <span className="text-muted">({formatPct((learned.confidence ?? 0) * 100, 0)} confidence)</span></p>}
              {learned.examples?.map((e) => <p key={e.code} className="mt-1 text-xs text-muted">{e.code}: {e.cause}</p>)}
              {prev && (
                <p className={learned.text ? "mt-2" : ""}><span className="font-medium">Previous load: </span>{prev.break_code} was {humanize(prev.status).toLowerCase()} as “{prev.category}”{prev.cause ? `: ${prev.cause}` : ""}.
                  {prev.unchanged === true && <span className="text-muted"> Same values as before.</span>}
                  {prev.unchanged === false && <span className="font-medium"> The values have changed since, so check again.</span>}</p>
              )}
            </Notice>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Why this priority" description={sb.fairness ? `Fairness: ${sb.fairness}` : undefined} />
        <CardBody className="flex flex-col gap-3">
          {(["materiality", "risk", "history", "deadline"] as const).filter((k) => sb[k]).map((k) => {
            const p = sb[k]!;
            return (
              <div key={k}>
                <div className="flex justify-between text-[13px]"><span>{humanize(k)} <span className="text-muted">· weight {formatPct(p.weight * 100, 0)}</span></span><span className="num">{formatNumber(p.score)} / 100</span></div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-subtle" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(p.score)} aria-label={`${k} score`}>
                  <div className="h-full rounded-full bg-navy dark:bg-indigo" style={{ width: `${Math.min(100, p.score)}%` }} />
                </div>
                <div className="mt-1 text-xs text-muted">{p.note}</div>
              </div>
            );
          })}
        </CardBody>
      </Card>

      {b.suggested_match && <SuggestedMatch b={b} role={role} onDone={onDone} />}

      <BreakActions b={b} role={role} onDone={onDone} />

      <Card>
        <CardHeader title="Lineage" description={b.level === "transaction" ? "Where this transaction sits in each system, and how its values were translated." : "The transaction breaks that explain this variance."} />
        <CardBody>{b.level === "transaction" ? <LineageFor id={b.id} /> : <Explained b={b} />}</CardBody>
      </Card>

      {history.length > 0 && (
        <Card>
          <CardHeader title={<span className="flex items-center gap-2"><History className="size-4 text-muted" aria-hidden />History on this key and account</span>} />
          <Table>
            <THead><TR><TH>Code</TH><TH>Type</TH><TH>System</TH><TH>Status</TH><TH>Justification</TH></TR></THead>
            <TBody>{history.map((h) => (
              <TR key={h.id}><TD className="num text-[13px]">{h.code}</TD><TD>{h.sub_category}</TD><TD>{h.deviating_source}</TD><TD><StatusBadge status={h.status} /></TD><TD className="text-[13px]">{h.resolution_cause ?? "–"}</TD></TR>
            ))}</TBody>
          </Table>
        </Card>
      )}

      <Card>
        <CardHeader title="Audit trail for this break" />
        {b.audit.length ? (
          <Table>
            <THead><TR><TH>When</TH><TH>Who</TH><TH>Action</TH><TH>Source</TH><TH>Details</TH></TR></THead>
            <TBody>{b.audit.map((a, i) => (
              <TR key={i}><TD className="whitespace-nowrap text-[13px]">{formatDate(a.ts)}</TD><TD>{a.user} <span className="text-xs text-muted">({a.role})</span></TD>
                <TD>{humanize(a.action)}</TD><TD>{a.justification_source ? humanize(a.justification_source) : "–"}</TD>
                <TD className="text-[13px]">{String(a.details?.cause ?? a.details?.comment ?? a.details?.ref ?? "")}</TD></TR>
            ))}</TBody>
          </Table>
        ) : <CardBody><p className="text-[13px] text-muted">No actions yet.</p></CardBody>}
      </Card>
      <p className="text-xs text-muted">AI assists investigators but doesn't replace judgment. Final decisions rest with authorised personnel.</p>
    </div>
  );
}

function LineageFor({ id }: { id: number }) {
  const { data, error } = useQuery({ queryKey: ["break-lineage", id], queryFn: () => api.get<TL>(`/api/breaks/${id}/lineage`) });
  if (error) return <p className="text-[13px] text-muted">{(error as Error).message}</p>;
  if (!data) return <PageLoading label="Tracing" />;
  return <TransactionLineage data={data} />;
}

function Explained({ b }: { b: BreakDetail }) {
  const ev = b.ai_evidence ?? {};
  const ex = ev.explained;
  if (!ex) return <p className="text-[13px] text-muted">No drill-down is available for this break.</p>;
  return (
    <>
      <p className="mb-3 text-sm num">Variance {formatMoney(ev.variance)} · explained {formatMoney(ex.total)} by {formatNumber(ex.count)} transaction break(s) · residual {formatMoney(ev.residual)}</p>
      <Table>
        <THead><TR><TH>Key</TH><TH>Type</TH><TH className="text-right">Impact</TH></TR></THead>
        <TBody>{ex.items.map((i, k) => <TR key={k}><TD className="num text-[13px]">{i.key}</TD><TD>{i.sub_category}</TD><TD className="text-right num">{formatMoney(i.impact)}</TD></TR>)}</TBody>
      </Table>
    </>
  );
}
