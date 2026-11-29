import { Download, Table2, BarChart3 } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { Tooltip } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { formatNumber, formatPct, plural } from "@/lib/format";
import type { MatchingStats, MatchSourceStats } from "@/lib/types";

/** Fixed order and colour per pass: colour follows the pass, never its rank (dataviz validator-checked tokens). */
const KINDS = [
  { kind: "learned", label: "Learned from approvals", color: "var(--match-learned)", help: "Links an approver accepted on an earlier run." },
  { kind: "rule", label: "Strict rule", color: "var(--match-rule)", help: "Same account, exact amount and currency, dates within the window, and only one candidate on each side." },
  { kind: "probabilistic", label: "Probabilistic", color: "var(--match-prob)", help: "Scored field by field by a model trained on the records that matched on their key." },
  { kind: "suggested", label: "Suggested", color: "var(--match-suggested)", help: "Plausible but not certain. Waiting for an investigator to accept, then an approver." },
  { kind: "unmatched", label: "Still unmatched", color: "var(--chart-5)", help: "No partner found. These stay breaks, including duplicate postings." },
] as const;
type Kind = (typeof KINDS)[number]["kind"];

function counts(s: MatchSourceStats): Record<Kind, number> {
  return {
    learned: s.learned, rule: s.rule, probabilistic: s.probabilistic, suggested: s.suggested,
    unmatched: Math.max(0, s.unmatched_source - s.suggested) + s.excluded_twins,
  };
}

/** Where the records that did not match on their key ended up, per non-anchor system. */
export function MatchingPanel({ runId, stats }: { runId: number; stats?: MatchingStats }) {
  const [asTable, setAsTable] = useState(false);
  const sources = Object.entries(stats?.sources ?? {});
  const active = sources.some(([, s]) => s.learned + s.rule + s.probabilistic + s.suggested > 0);
  if (!stats || !active) return null;

  return (
    <Card className="mb-6">
      <CardHeader
        title="Matching beyond the key"
        description={`Records whose key did not match ${stats.anchor} went through further passes. Matched records are compared like any other; nothing here is a break on its own.`}
        actions={<>
          <Button size="sm" variant="ghost" onClick={() => setAsTable(!asTable)}>{asTable ? <><BarChart3 />Show as chart</> : <><Table2 />Show as table</>}</Button>
          <Button size="sm" onClick={() => api.download(`/api/runs/${runId}/report/matches`)}><Download />Download matches (CSV)</Button>
        </>}
      />
      <CardBody className="flex flex-col gap-5">
        {asTable ? <MatchTable sources={sources} /> : <>
          <ul aria-label="Legend" className="flex flex-wrap gap-x-5 gap-y-1.5 text-xs text-muted">
            {KINDS.map((k) => (
              <li key={k.kind} className="flex items-center gap-1.5">
                <span className="size-2.5 rounded-sm" style={{ background: k.color }} aria-hidden />{k.label}
              </li>
            ))}
          </ul>
          {sources.map(([name, s]) => <SourceBar key={name} name={name} s={s} anchor={stats.anchor} />)}
        </>}
      </CardBody>
    </Card>
  );
}

function SourceBar({ name, s, anchor }: { name: string; s: MatchSourceStats; anchor: string }) {
  const c = counts(s);
  const pool = KINDS.reduce((n, k) => n + c[k.kind], 0);
  const recovered = c.learned + c.rule + c.probabilistic;
  return (
    <section>
      <div className="mb-1.5 flex flex-wrap items-baseline justify-between gap-2 text-[13px]">
        <span><span className="font-medium">{name}</span> <span className="text-muted num">· {formatNumber(s.exact)} of {formatNumber(s.records)} matched on key</span></span>
        <span className="text-muted num">
          <span className="font-medium text-fg">{formatNumber(recovered)}</span> of {formatNumber(pool)} leftovers recovered
          {c.suggested > 0 && <> · {formatNumber(c.suggested)} to review</>}
        </span>
      </div>
      {pool > 0 && (
        <div role="img" aria-label={`${name}: ${KINDS.map((k) => `${k.label} ${c[k.kind]}`).join(", ")}`} className="flex h-4 w-full gap-[2px]">
          {KINDS.filter((k) => c[k.kind] > 0).map((k, i, arr) => (
            <Tooltip key={k.kind} content={<><div className="font-medium">{k.label}: <span className="num">{formatNumber(c[k.kind])}</span> ({formatPct((100 * c[k.kind]) / pool, 1)})</div><div className="mt-0.5 text-muted">{k.help}</div></>}>
              <div data-testid="segment" data-kind={k.kind} aria-label={`${k.label}: ${c[k.kind]}`} tabIndex={0}
                className={`h-full min-w-[3px] outline-none focus-visible:ring-2 focus-visible:ring-indigo ${i === 0 ? "rounded-l" : ""} ${i === arr.length - 1 ? "rounded-r" : ""}`}
                style={{ flexGrow: c[k.kind], flexBasis: 0, background: k.color }} />
            </Tooltip>
          ))}
        </div>
      )}
      <p className="mt-1.5 text-xs text-muted num">
        {s.empty_keys > 0 && <>{plural(s.empty_keys, "record")} had no key. </>}
        {s.excluded_twins > 0 && <>{plural(s.excluded_twins, "duplicate posting")} kept as breaks. </>}
        {s.ambiguous > 0 && <>{plural(s.ambiguous, "contested pair")} left to a person. </>}
        {plural(s.unmatched_anchor, `${anchor} record`)} still without a partner in {name}.
        {s.probabilistic_training?.skipped && <> Probabilistic pass skipped: {s.probabilistic_training.skipped}.</>}
      </p>
    </section>
  );
}

function MatchTable({ sources }: { sources: [string, MatchSourceStats][] }) {
  return (
    <Table>
      <THead><TR><TH>System</TH><TH className="text-right">On key</TH>{KINDS.map((k) => <TH key={k.kind} className="text-right">{k.label}</TH>)}</TR></THead>
      <TBody>{sources.map(([name, s]) => {
        const c = counts(s);
        return (
          <TR key={name} aria-label={name}>
            <TD className="font-medium">{name}</TD><TD className="text-right num">{formatNumber(s.exact)}</TD>
            {KINDS.map((k) => <TD key={k.kind} className="text-right num">{formatNumber(c[k.kind])}</TD>)}
          </TR>
        );
      })}</TBody>
    </Table>
  );
}
