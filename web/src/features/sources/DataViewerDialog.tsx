import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { PageLoading } from "@/components/ui/spinner";
import { useAct } from "@/hooks/queries";
import { api, qs } from "@/lib/api";
import { formatNumber } from "@/lib/format";
import type { Rows } from "@/lib/types";

interface Edit { action: "set_value"; row: number; column: string; value: string }
const PAGE = 50;

/** Paginated raw rows; double-click a cell to correct it. Corrections are saved together and re-validated. */
export function DataViewerDialog({ sid, issue, title, onClose }: { sid: number; issue?: string; title: string; onClose: () => void }) {
  const [offset, setOffset] = useState(0);
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [edits, setEdits] = useState<Edit[]>([]);
  const [editing, setEditing] = useState<{ row: number; column: string; value: string } | null>(null);
  const act = useAct();
  const { data } = useQuery({
    queryKey: ["rows", sid, issue, offset, search],
    queryFn: () => api.get<Rows>(`/api/sources/${sid}/rows${qs({ offset, limit: PAGE, issue_id: issue, q: search })}`),
    placeholderData: (p) => p,
  });
  const edited = (row: number, col: string) => edits.find((e) => e.row === row && e.column === col);

  async function save() {
    const ok = await act(() => api.post(`/api/sources/${sid}/review`, { decision: "correct", comment: "manual cell corrections", corrections: edits }),
      `${edits.length} correction(s) saved and re-validated`);
    if (ok) onClose();
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="xl" title={`Data: ${title}`}
      description="Double-click a cell to correct it, press Enter to keep the change, then save."
      footer={<><Button onClick={onClose}>Close</Button><Button variant="primary" disabled={!edits.length} onClick={save}>Save {edits.length || ""} correction{edits.length === 1 ? "" : "s"}</Button></>}>
      <form className="mb-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); setOffset(0); setSearch(q); }}>
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search values" className="max-w-sm" aria-label="Search values" />
        <Button type="submit"><Search />Search</Button>
      </form>
      {!data ? <PageLoading /> : <>
        <div className="max-h-[55vh] overflow-auto rounded-md border border-line">
          <table className="w-full border-collapse text-[13px]">
            <thead className="sticky top-0 bg-subtle">
              <tr><th className="px-3 py-2 text-left font-medium text-muted">Row</th>{data.columns.map((c) => <th key={c} className="whitespace-nowrap px-3 py-2 text-left font-medium text-muted">{c}</th>)}</tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={r._row} className="border-t border-line">
                  <td className="px-3 py-1.5 text-muted num">{r._row}</td>
                  {data.columns.map((c) => {
                    const e = edited(r._row, c);
                    const isEditing = editing?.row === r._row && editing.column === c;
                    return (
                      <td key={c} onDoubleClick={() => setEditing({ row: r._row, column: c, value: e?.value ?? r[c] ?? "" })}
                        className={`whitespace-nowrap px-3 py-1.5 num ${e ? "bg-gold-soft font-medium" : ""}`} title="Double-click to correct">
                        {isEditing ? (
                          <input autoFocus className="w-32 rounded border border-line-strong bg-surface px-1" value={editing.value}
                            aria-label={`New value for ${c}, row ${r._row}`}
                            onChange={(ev) => setEditing({ ...editing, value: ev.target.value })}
                            onKeyDown={(ev) => {
                              if (ev.key === "Enter") { setEdits([...edits.filter((x) => !(x.row === r._row && x.column === c)), { action: "set_value", row: r._row, column: c, value: editing.value }]); setEditing(null); }
                              if (ev.key === "Escape") { ev.stopPropagation(); setEditing(null); }
                            }} onBlur={() => setEditing(null)} />
                        ) : (e?.value ?? r[c] ?? <span className="text-muted">∅</span>)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="mt-3 flex items-center justify-between text-[13px] text-muted">
          <span className="num">{formatNumber(data.total)} rows · showing {data.total ? offset + 1 : 0}–{Math.min(offset + PAGE, data.total)}</span>
          <div className="flex gap-2">
            <Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}><ChevronLeft />Previous</Button>
            <Button size="sm" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next<ChevronRight /></Button>
          </div>
        </div>
      </>}
    </Dialog>
  );
}
