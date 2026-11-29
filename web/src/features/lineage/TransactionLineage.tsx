import { ArrowRight, CircleCheck, CircleX } from "lucide-react";
import { Fragment } from "react";
import { cn } from "@/lib/cn";
import type { TransactionLineage as TL } from "@/lib/types";

/** One transaction across systems: where it was found, how values were translated, and which fields disagree. */
export function TransactionLineage({ data }: { data: TL }) {
  const broken = new Set(data.breaks.flatMap((b) => (b.deviating_source ?? "").split(", ")));
  const fields = [...new Set(data.systems.flatMap((s) => Object.keys(s.record ?? {})))];
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-stretch gap-2">
        {data.systems.map((s, i) => {
          const bad = !s.found || broken.has(s.source);
          return (
            <Fragment key={s.source}>
              {i > 0 && <ArrowRight className={cn("size-4 self-center", bad ? "text-crimson" : "text-teal")} aria-hidden />}
              <div className={cn("min-w-44 flex-1 rounded-md border px-3 py-2.5", bad ? "border-crimson/60" : "border-teal/50")}>
                <div className="flex items-center gap-1.5 font-medium">
                  {bad ? <CircleX className="size-4 text-crimson" aria-label="Disagrees or missing" /> : <CircleCheck className="size-4 text-teal" aria-label="Agrees" />}
                  {s.source} <span className="text-xs font-normal text-muted">{s.method}</span>
                </div>
                <div className="mt-1 text-xs text-muted num">{s.found ? `Row ${s.row}` : "Not found in this system"}</div>
                {s.translations?.map((t, k) => (
                  <div key={k} className={cn("mt-2 rounded px-2 py-1 text-xs", t.canonical !== null ? "bg-indigo-soft" : "bg-crimson-soft text-crimson")}>
                    <span className="num">{t.raw}</span> → <span className="num font-medium">{t.canonical ?? "not in mapping file"}</span>
                    <div className="text-muted">via mapping file ({t.field})</div>
                  </div>
                ))}
              </div>
            </Fragment>
          );
        })}
      </div>
      {fields.length > 0 && (
        <div className="overflow-x-auto rounded-md border border-line">
          <table className="w-full border-collapse text-[13px]">
            <thead><tr className="bg-subtle/60"><th className="px-3 py-2 text-left font-medium text-muted">Field</th>{data.systems.map((s) => <th key={s.source} className="px-3 py-2 text-left font-medium text-muted">{s.source}</th>)}</tr></thead>
            <tbody>{fields.map((f) => {
              const vals = data.systems.map((s) => s.record?.[f]);
              const differ = new Set(vals.filter((v) => v !== undefined && v !== null).map(String)).size > 1;
              return (
                <tr key={f} className="border-t border-line">
                  <td className="px-3 py-1.5">{f}{differ && <span className="sr-only"> (values differ)</span>}</td>
                  {vals.map((v, k) => <td key={k} className={cn("px-3 py-1.5 num", differ && "bg-gold-soft font-medium")}>{v ?? "–"}</td>)}
                </tr>
              );
            })}</tbody>
          </table>
        </div>
      )}
      <p className="text-[13px]">{data.breaks.length ? <>Breaks on this transaction: {data.breaks.map((b) => `${b.code} (${b.sub_category}, ${b.deviating_source})`).join("; ")}</> : <span className="text-muted">No breaks on this transaction.</span>}</p>
    </div>
  );
}
