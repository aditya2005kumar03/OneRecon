import { formatNumber, formatPct } from "@/lib/format";

/**
 * The state of a run in one line: the teal share is transactions reconciled in every system, the slate share
 * is transactions with at least one break. The percentage leads; counts sit underneath.
 */
export function ReconStrip({ total, matched, pct, presentInAll }: { total?: number; matched?: number; pct?: number; presentInAll?: number }) {
  if (!total) return null;
  const m = matched ?? 0;
  const share = Math.max(0, Math.min(100, (m / total) * 100));
  return (
    <section aria-label="Reconciliation result" className="mb-6 rounded-lg border border-line bg-surface px-6 py-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="text-[13px] text-muted">Transactions fully reconciled</div>
          <div className="mt-0.5 text-[2.5rem] font-semibold leading-none text-teal num">{formatPct(pct)}</div>
        </div>
        <div className="text-right text-[13px] text-muted num">
          <div><span className="font-medium text-fg">{formatNumber(m)}</span> of {formatNumber(total)} transaction keys agree everywhere</div>
          <div><span className="font-medium text-fg">{formatNumber(total - m)}</span> have at least one break · {formatNumber(presentInAll)} present in every system</div>
        </div>
      </div>
      <div className="mt-4 flex h-3.5 w-full gap-[2px] overflow-hidden rounded" role="img" aria-label={`${formatPct(pct)} reconciled; ${formatNumber(total - m)} transactions with breaks`}>
        <div className="h-full rounded-l bg-teal" style={{ width: `${share}%` }} />
        {share < 100 && <div className="h-full flex-1 rounded-r" style={{ background: "var(--chart-5)" }} />}
      </div>
      <div className="mt-2 flex gap-5 text-xs text-muted">
        <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-teal" aria-hidden />Reconciled</span>
        <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm" style={{ background: "var(--chart-5)" }} aria-hidden />With breaks</span>
      </div>
    </section>
  );
}
