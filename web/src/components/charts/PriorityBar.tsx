import { PRIORITY_COLOR, PRIORITY_ORDER } from "@/components/status";
import { formatNumber, humanize } from "@/lib/format";
import type { Priority } from "@/lib/types";

/** Priority mix as one segmented bar plus a labelled list, so identity never rests on colour alone. */
export function PriorityBar({ data }: { data: Partial<Record<Priority, number>> }) {
  const total = PRIORITY_ORDER.reduce((s, p) => s + (data[p] ?? 0), 0);
  if (!total) return <p className="py-6 text-[13px] text-muted">No open breaks.</p>;
  return (
    <div>
      <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded" role="img"
        aria-label={PRIORITY_ORDER.map((p) => `${p}: ${data[p] ?? 0}`).join(", ")}>
        {PRIORITY_ORDER.filter((p) => data[p]).map((p) => (
          <div key={p} title={`${humanize(p)}: ${formatNumber(data[p])}`} style={{ width: `${((data[p] ?? 0) / total) * 100}%`, background: PRIORITY_COLOR[p] }} />
        ))}
      </div>
      <ul className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2.5">
        {PRIORITY_ORDER.map((p) => (
          <li key={p} className="flex items-center justify-between gap-2 text-sm">
            <span className="flex items-center gap-2"><span className="size-2.5 rounded-sm" style={{ background: PRIORITY_COLOR[p] }} aria-hidden />{humanize(p)}</span>
            <span className="num font-medium">{formatNumber(data[p] ?? 0)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
