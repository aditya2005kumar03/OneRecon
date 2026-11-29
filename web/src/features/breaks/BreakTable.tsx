import { useQuery } from "@tanstack/react-query";
import { createColumnHelper, flexRender, getCoreRowModel, useReactTable, type RowSelectionState } from "@tanstack/react-table";
import { Check, ChevronLeft, ChevronRight, PencilLine, Search, Undo2 } from "lucide-react";
import { useMemo, useState } from "react";
import { FilePicker } from "@/components/FilePicker";
import { EmptyState, ErrorNotice } from "@/components/page";
import { PriorityBadge, StatusBadge } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Checkbox, Input, Select, Textarea } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { SegmentTabs } from "@/components/ui/tabs";
import { useUser } from "@/features/auth/AuthProvider";
import { useAct, useIntegrations } from "@/hooks/queries";
import { api, qs } from "@/lib/api";
import { formatMoney, formatNumber, humanize } from "@/lib/format";
import type { Break, BreakPage } from "@/lib/types";
import { BreakSheet } from "./BreakSheet";

const CATEGORIES = ["MISSING_RECORD", "DUPLICATE_RECORD", "UNEXPECTED_RECORD", "AMOUNT_MISMATCH", "TIMING_DIFFERENCE", "ATTRIBUTE_MISMATCH",
  "MAPPING_BREAK", "KEY_MISMATCH", "DUPLICATE_KEY", "DATA_QUALITY", "ROLLUP_VARIANCE", "TOTAL_VARIANCE"];
const PAGE = 50;

export interface Filters { status: string; category: string; priority: string; source: string; level: string; q: string; sort: string; mask: string; offset: number }
const EMPTY: Filters = { status: "", category: "", priority: "", source: "", level: "transaction", q: "", sort: "risk", mask: "", offset: 0 };

type Bulk = { kind: "override" } | { kind: "approve" } | { kind: "reject" } | null;
const col = createColumnHelper<Break>();

export function BreakTable({ base, workflowId, defaults, sources = [], showWorkflow = false }: {
  base: string; workflowId?: number; defaults?: Partial<Filters>; sources?: string[]; showWorkflow?: boolean;
}) {
  const user = useUser();
  const isInv = user.role === "investigator";
  const [f, setF] = useState<Filters>({ ...EMPTY, ...defaults });
  const [q, setQ] = useState(f.q);
  const [selection, setSelection] = useState<RowSelectionState>({});
  const [openId, setOpenId] = useState<number | null>(null);
  const [bulk, setBulk] = useState<Bulk>(null);
  const act = useAct();
  const set = (patch: Partial<Filters>) => { setF((x) => ({ ...x, ...patch, offset: patch.offset ?? 0 })); setSelection({}); };
  const query = qs({ ...f, workflow_id: workflowId, limit: PAGE });
  const { data, error, isFetching } = useQuery({
    queryKey: ["breaks", base, query], queryFn: () => api.get<BreakPage>(`${base}${query}`), placeholderData: (p) => p,
  });

  const columns = useMemo(() => [
    col.display({
      id: "select",
      header: ({ table }) => <Checkbox aria-label="Select all on this page" checked={table.getIsAllRowsSelected()} onChange={table.getToggleAllRowsSelectedHandler()} />,
      cell: ({ row }) => <Checkbox aria-label={`Select ${row.original.code}`} checked={row.getIsSelected()} onChange={row.getToggleSelectedHandler()} onClick={(e) => e.stopPropagation()} />,
    }),
    col.accessor("code", { header: "Code", cell: (c) => <span className="whitespace-nowrap num text-[13px]">{c.getValue()}</span> }),
    ...(showWorkflow ? [col.accessor("workflow_id", { header: "Workflow", cell: (c) => <span className="num text-[13px] text-muted">#{c.getValue()}</span> })] : []),
    col.accessor("category", { header: "Type", cell: (c) => <><div className="font-medium">{humanize(c.getValue())}</div><div className="text-xs text-muted">{c.row.original.sub_category}</div></> }),
    col.accessor("key", { header: "Key / account", cell: (c) => <><div className="num text-[13px]">{c.getValue()}</div>{c.row.original.account && <div className="text-xs text-muted">{c.row.original.account}</div>}</> }),
    col.accessor("deviating_source", { header: "System", cell: (c) => c.getValue() ?? "–" }),
    col.accessor("difference", {
      header: () => <span className="block text-right">Difference</span>,
      cell: (c) => <div className="whitespace-nowrap text-right num">{c.getValue() !== null ? formatMoney(c.getValue()) : c.row.original.materiality ? <span className="text-muted" title="Exposure">{formatMoney(c.row.original.materiality)}</span> : "–"}</div>,
    }),
    col.accessor("priority", { header: "Priority", cell: (c) => <PriorityBadge priority={c.getValue()} score={c.row.original.risk_score} /> }),
    col.accessor("ai_root_cause", {
      header: "AI root cause",
      cell: (c) => <div className="max-w-[420px] text-[13px]">{c.getValue().length > 160 ? `${c.getValue().slice(0, 160)}…` : c.getValue()}{c.row.original.learned && <Badge tone="gold" className="ml-1.5">Learned</Badge>}</div>,
    }),
    col.accessor("status", { header: "Status", cell: (c) => <><StatusBadge status={c.getValue()} />{c.row.original.ticket_ref && <div className="mt-1 text-xs text-muted">{c.row.original.ticket_ref}</div>}</> }),
  ], [showWorkflow]);

  const table = useReactTable({
    data: data?.items ?? [], columns, getCoreRowModel: getCoreRowModel(), getRowId: (r) => String(r.id),
    state: { rowSelection: selection }, onRowSelectionChange: setSelection, enableRowSelection: true,
  });
  const ids = Object.keys(selection).filter((k) => selection[k]).map(Number);
  const result = (r: { submitted?: number; decided?: number; skipped: { reason?: string }[] }, verb: string) =>
    `${formatNumber(r.submitted ?? r.decided ?? 0)} ${verb}${r.skipped.length ? `, ${r.skipped.length} skipped${r.skipped[0]?.reason ? ` (${r.skipped[0].reason})` : ""}` : ""}`;
  const upload = (url: string) => (file: File) => act(() => api.upload<{ applied: number; rows: number; errors: { line: number; error: string }[] }>(url, file),
    (r) => `${r.applied} of ${r.rows} rows applied${r.errors.length ? `; ${r.errors.length} problem(s), first: line ${r.errors[0].line}, ${r.errors[0].error}` : ""}`);

  return (
    <div>
      <SegmentTabs label="Break level" value={f.level} onChange={(level) => set({ level })}
        options={[["transaction", "Transactions"], ["dimension", "Roll-ups"], ["aggregate", "Totals"], ["", "All levels"]]} />
      <div className="flex flex-wrap items-center gap-2 py-3">
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); set({ q }); }}>
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted" aria-hidden />
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Key, account, code or cause" className="w-64 pl-8" aria-label="Search breaks" />
          </div>
        </form>
        <Select aria-label="Status" value={f.status} onChange={(e) => set({ status: e.target.value })}>
          <option value="">Any status</option><option value="OPEN,REJECTED,SUBMITTED">Needs action</option><option value="OPEN">Open</option>
          <option value="SUBMITTED">Awaiting approval</option><option value="APPROVED">Approved</option><option value="REJECTED">Sent back</option><option value="LINKED">Explained roll-ups</option>
        </Select>
        <Select aria-label="Priority" value={f.priority} onChange={(e) => set({ priority: e.target.value })}>
          <option value="">Any priority</option><option value="critical,high">Critical and high</option><option value="critical">Critical</option>
          <option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option>
        </Select>
        <Select aria-label="Type" value={f.category} onChange={(e) => set({ category: e.target.value })}>
          <option value="">Any type</option>{CATEGORIES.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}
        </Select>
        {sources.length > 0 && (
          <Select aria-label="System" value={f.source} onChange={(e) => set({ source: e.target.value })}>
            <option value="">Any system</option>{sources.map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
        )}
        <Select aria-label="Sort" value={f.sort} onChange={(e) => set({ sort: e.target.value })}>
          <option value="risk">Sort by risk</option><option value="difference">Sort by exposure</option><option value="code">Sort by code</option><option value="category">Sort by type</option>
        </Select>
        <Select aria-label="Masking" value={f.mask} onChange={(e) => set({ mask: e.target.value })} title="Unmasking sensitive fields is recorded in the audit trail">
          <option value="">Masking: default</option><option value="1">Mask sensitive fields</option><option value="0">Show unmasked (audited)</option>
        </Select>
        {isFetching && <Spinner />}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-line py-2.5">
        <span className="mr-1 text-[13px] text-muted num">{ids.length} selected</span>
        {isInv ? <>
          <Button size="sm" disabled={!ids.length} onClick={async () => { const r = await act(() => api.post<{ submitted: number; skipped: { reason?: string }[] }>("/api/breaks/bulk-submit", { ids, action: "accept_ai" }), (r) => result(r, "submitted")); if (r) setSelection({}); }}><Check />Keep AI cause</Button>
          <Button size="sm" disabled={!ids.length} onClick={() => setBulk({ kind: "override" })}><PencilLine />Submit a cause…</Button>
          <FilePicker size="sm" variant="ghost" accept=".csv,.xlsx,.xls" onFile={upload("/api/breaks/justifications/upload")} title="CSV or Excel with columns code, cause, category">Upload justifications</FilePicker>
        </> : <>
          <Button size="sm" variant="primary" disabled={!ids.length} onClick={() => setBulk({ kind: "approve" })}><Check />Approve selected</Button>
          <Button size="sm" variant="danger" disabled={!ids.length} onClick={() => setBulk({ kind: "reject" })}><Undo2 />Reject selected</Button>
          <FilePicker size="sm" variant="ghost" accept=".csv,.xlsx,.xls" onFile={upload("/api/breaks/decisions/upload")} title="CSV or Excel with columns code, decision (approve or reject), comment">Upload decisions</FilePicker>
        </>}
      </div>

      {error ? <ErrorNotice error={error} /> : !data ? <div className="flex items-center gap-2 py-8 text-sm text-muted"><Spinner />Loading breaks…</div> : !data.items.length ? (
        <EmptyState compact title="No breaks match these filters" body="Try another status or level, or clear the search." />
      ) : (
        <div className="-mx-5 overflow-x-auto border-t border-line">
          <table className="w-full border-collapse text-sm">
            <thead>{table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>{hg.headers.map((h) => <th key={h.id} className="whitespace-nowrap border-b border-line bg-subtle/60 px-3 py-2 text-left text-xs font-medium text-muted first:pl-5 last:pr-5">{flexRender(h.column.columnDef.header, h.getContext())}</th>)}</tr>
            ))}</thead>
            <tbody>{table.getRowModel().rows.map((row) => (
              <tr key={row.id} onClick={() => setOpenId(row.original.id)} onKeyDown={(e) => { if (e.key === "Enter") setOpenId(row.original.id); }} tabIndex={0}
                className={`cursor-pointer border-b border-line align-top last:border-0 hover:bg-subtle/60 focus-visible:bg-subtle ${row.getIsSelected() ? "bg-indigo-soft/50" : ""}`}>
                {row.getVisibleCells().map((c) => <td key={c.id} className="px-3 py-2.5 first:pl-5 last:pr-5">{flexRender(c.column.columnDef.cell, c.getContext())}</td>)}
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {data && data.total > 0 && (
        <div className="flex items-center justify-between border-t border-line pt-3 text-[13px] text-muted">
          <span className="num">{formatNumber(data.total)} breaks · {f.offset + 1}–{Math.min(f.offset + PAGE, data.total)}</span>
          <div className="flex gap-2">
            <Button size="sm" disabled={f.offset === 0} onClick={() => set({ offset: Math.max(0, f.offset - PAGE) })}><ChevronLeft />Previous</Button>
            <Button size="sm" disabled={f.offset + PAGE >= data.total} onClick={() => set({ offset: f.offset + PAGE })}>Next<ChevronRight /></Button>
          </div>
        </div>
      )}
      {openId !== null && <BreakSheet id={openId} mask={f.mask} onClose={() => setOpenId(null)} />}
      {bulk && <BulkDialog bulk={bulk} ids={ids} onClose={() => setBulk(null)} onDone={() => { setBulk(null); setSelection({}); }} result={result} />}
    </div>
  );
}

function BulkDialog({ bulk, ids, onClose, onDone, result }: {
  bulk: NonNullable<Bulk>; ids: number[]; onClose: () => void; onDone: () => void;
  result: (r: { submitted?: number; decided?: number; skipped: { reason?: string }[] }, verb: string) => string;
}) {
  const integ = useIntegrations();
  const cats = integ.data?.resolution_categories ?? [];
  const [cause, setCause] = useState("");
  const [category, setCategory] = useState("");
  const [comment, setComment] = useState("");
  const [error, setError] = useState("");
  const act = useAct();
  const n = ids.length;
  async function go() {
    if (bulk.kind === "override") {
      if (cause.trim().length < 5) { setError("Write the cause in at least 5 characters."); return; }
      const r = await act(() => api.post<{ submitted: number; skipped: { reason?: string }[] }>("/api/breaks/bulk-submit", { ids, action: "override", cause, category: category || cats[0] }), (r) => result(r, "submitted"));
      if (r) onDone();
    } else {
      if (bulk.kind === "reject" && !comment.trim()) { setError("Add a comment to reject."); return; }
      const r = await act(() => api.post<{ decided: number; skipped: { reason?: string }[] }>("/api/breaks/bulk-decision", { ids, decision: bulk.kind, comment }), (r) => result(r, bulk.kind === "approve" ? "approved" : "sent back"));
      if (r) onDone();
    }
  }
  const title = bulk.kind === "override" ? `Submit a cause for ${n} break${n === 1 ? "" : "s"}` : `${bulk.kind === "approve" ? "Approve" : "Reject"} ${n} break${n === 1 ? "" : "s"}`;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={title}
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant={bulk.kind === "reject" ? "danger" : "primary"} onClick={go}>{bulk.kind === "override" ? "Submit" : bulk.kind === "approve" ? "Approve" : "Reject"}</Button></>}>
      <div className="flex flex-col gap-4">
        {bulk.kind === "override" ? <>
          <Field label="Cause" hint="Replaces the AI root cause on every selected break." error={error}><Textarea value={cause} onChange={(e) => { setCause(e.target.value); setError(""); }} /></Field>
          <Field label="Resolution category"><Select value={category || cats[0] || ""} onChange={(e) => setCategory(e.target.value)} className="w-full">{cats.map((c) => <option key={c}>{c}</option>)}</Select></Field>
        </> : (
          <Field label="Comment" hint={bulk.kind === "reject" ? "Required." : "Optional."} error={error}><Textarea value={comment} onChange={(e) => { setComment(e.target.value); setError(""); }} /></Field>
        )}
      </div>
    </Dialog>
  );
}
