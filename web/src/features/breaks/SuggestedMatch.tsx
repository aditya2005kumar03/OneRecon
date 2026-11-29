import { useQuery } from "@tanstack/react-query";
import { Link2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useAct } from "@/hooks/queries";
import { api, qs } from "@/lib/api";
import { formatPct, humanize } from "@/lib/format";
import type { Break, BreakDetail, BreakPage, Role } from "@/lib/types";

/** Splink match weights (log2 Bayes factors) in plain words. */
export function evidenceWords(weight?: number): string {
  if (weight === undefined || weight === null) return "matches the rule";
  if (weight >= 2) return "strong evidence for";
  if (weight >= 0) return "weak evidence for";
  return "evidence against";
}

const tone = (w?: number) => (w === undefined || w >= 2 ? "text-teal" : w >= 0 ? "text-fg" : "text-crimson");

/** A record-level suggestion from the probabilistic pass: possibly the same transaction under a different key. */
export function SuggestedMatch({ b, role, onDone }: { b: BreakDetail; role: Role; onDone: () => void }) {
  const sm = b.suggested_match;
  const act = useAct();
  const candKey = sm ? (sm.side === "anchor" && sm.candidate_key.startsWith("#row") ? `${sm.source}${sm.candidate_key}` : sm.candidate_key) : "";
  const cand = useQuery({
    queryKey: ["candidate", b.run_id, candKey],
    queryFn: () => api.get<BreakPage>(`/api/runs/${b.run_id}/breaks${qs({ q: candKey, level: "transaction", limit: 20 })}`),
    enabled: !!sm,
    select: (p): Break | undefined => p.items.find((x) => x.key === candKey),
  });
  if (!sm) return null;
  const canAccept = role === "investigator" && (b.status === "OPEN" || b.status === "REJECTED");
  const mine = flatten(b.values);
  const theirs = flatten(cand.data?.values);
  const fields = [...new Set([...Object.keys(mine), ...Object.keys(theirs)])];
  const thisLabel = sm.side === "anchor" ? `This record (${b.key})` : `This record (${sm.source})`;
  const otherLabel = sm.side === "anchor" ? `${sm.source} ${sm.candidate_key}` : `Candidate ${sm.candidate_key}`;

  async function accept() {
    const ok = await act(() => api.post(`/api/breaks/${b.id}/accept-match`, { comment: "" }), "Submitted for approval");
    if (ok) onDone();
  }

  return (
    <Card>
      <CardHeader
        title={<span className="flex items-center gap-2"><Link2 className="size-4 text-gold" aria-hidden />Possibly the same transaction</span>}
        description={`Probabilistic matching found a record that may be this one under a different key. It was not matched automatically because it is not certain enough or another record competes for it.`}
      />
      <CardBody className="flex flex-col gap-4 text-sm">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <span className="text-[2rem] font-semibold leading-none num">{formatPct(sm.probability * 100, 0)}</span>
          <span className="text-muted">match probability, versus {sm.side === "anchor" ? `${sm.source} record ${sm.candidate_key}` : `anchor record ${sm.candidate_key}`}</span>
        </div>
        <ul className="flex flex-col gap-1" aria-label="Field evidence">
          {sm.fields.map((f) => (
            <li key={f.name} className="flex flex-wrap gap-x-2 text-[13px]">
              <span className="w-28 font-medium">{humanize(f.name)}</span>
              <span>{f.level}, <span className={tone(f.weight)}>{evidenceWords(f.weight)}</span></span>
            </li>
          ))}
        </ul>
        {fields.length > 0 && (
          <Table>
            <THead><TR><TH>Field</TH><TH>{thisLabel}</TH><TH>{otherLabel}</TH></TR></THead>
            <TBody>{fields.map((k) => (
              <TR key={k}>
                <TD className="text-[13px] text-muted">{k}</TD>
                <TD className="num text-[13px]">{mine[k] ?? "∅"}</TD>
                <TD className={`num text-[13px] ${mine[k] !== theirs[k] && theirs[k] !== undefined ? "font-medium" : ""}`}>{cand.isLoading ? "…" : theirs[k] ?? "∅"}</TD>
              </TR>
            ))}</TBody>
          </Table>
        )}
        {canAccept && (
          <div>
            <Button variant="primary" onClick={accept}><Link2 />Accept suggested match and submit</Button>
            <p className="mt-1.5 text-xs text-muted">An approver confirms it. Once approved, the link is used automatically from the next run.</p>
          </div>
        )}
      </CardBody>
    </Card>
  );
}

/** Values are per system, each a field → value record; this record's values are those of its only system. */
function flatten(values?: Record<string, unknown>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const v of Object.values(values ?? {})) {
    if (v && typeof v === "object") for (const [k, x] of Object.entries(v as Record<string, unknown>)) if (!(k in out)) out[k] = x === null || x === undefined ? "∅" : String(x);
  }
  return out;
}
