import { ChevronLeft, ChevronRight, Download, Search, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { ErrorNotice, PageHeader } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { PageLoading, Spinner } from "@/components/ui/spinner";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useAct, useAudit, useUsers, useWorkflows } from "@/hooks/queries";
import { api, qs } from "@/lib/api";
import { formatDate, formatNumber, humanize } from "@/lib/format";

const PAGE = 100;

export default function AuditPage() {
  const [f, setF] = useState({ action: "", username: "", workflow_id: "", q: "", offset: 0 });
  const [q, setQ] = useState("");
  const [verify, setVerify] = useState<{ valid: boolean; checked: number; broken_at?: number } | null>(null);
  const users = useUsers();
  const wfs = useWorkflows();
  const audit = useAudit(qs({ ...f, limit: PAGE }));
  const act = useAct();
  const set = (patch: Partial<typeof f>) => setF((x) => ({ ...x, ...patch, offset: patch.offset ?? 0 }));
  const d = audit.data;

  return (
    <>
      <PageHeader title="Audit trail"
        description="An append-only, hash-chained record of every run, change and justification, including whether a cause came from the AI, was entered manually, or overrode the AI."
        actions={<>
          {verify && (verify.valid ? <Badge tone="teal"><ShieldCheck className="size-3.5" />Chain intact · {formatNumber(verify.checked)} entries</Badge>
            : <Badge tone="crimson">Tampering detected at entry #{verify.broken_at}</Badge>)}
          <Button onClick={async () => setVerify((await act(() => api.get<{ valid: boolean; checked: number; broken_at?: number }>("/api/audit/verify"))) ?? null)}><ShieldCheck />Verify integrity</Button>
          <Button onClick={() => api.download(`/api/audit/export${qs({ workflow_id: f.workflow_id })}`)}><Download />Export CSV</Button>
        </>} />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Select aria-label="Action" value={f.action} onChange={(e) => set({ action: e.target.value })}>
          <option value="">All actions</option>{d?.actions.map((a) => <option key={a} value={a}>{humanize(a)}</option>)}
        </Select>
        <Select aria-label="User" value={f.username} onChange={(e) => set({ username: e.target.value })}>
          <option value="">All users</option>{users.data?.map((u) => <option key={u.id} value={u.username}>{u.username}</option>)}<option value="system">system</option>
        </Select>
        <Select aria-label="Workflow" value={f.workflow_id} onChange={(e) => set({ workflow_id: e.target.value })}>
          <option value="">All workflows</option>{wfs.data?.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
        </Select>
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); set({ q }); }}>
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search details" className="w-56" aria-label="Search details" />
          <Button type="submit"><Search />Search</Button>
        </form>
        {audit.isFetching && <Spinner />}
      </div>
      {audit.error ? <ErrorNotice error={audit.error} /> : !d ? <PageLoading label="Loading audit trail" /> : (
        <Card>
          <Table>
            <THead><TR><TH>#</TH><TH>Time</TH><TH>User</TH><TH>Action</TH><TH>Entity</TH><TH>Justification</TH><TH>Details</TH><TH>Hash</TH></TR></THead>
            <TBody>{d.items.map((a) => (
              <TR key={a.id}>
                <TD className="num text-muted">{a.id}</TD><TD className="whitespace-nowrap text-[13px]">{formatDate(a.ts)}</TD>
                <TD>{a.username}<div className="text-xs text-muted">{a.role}</div></TD>
                <TD className="font-medium">{humanize(a.action)}</TD><TD className="text-[13px]">{a.entity_type}:{a.entity_id}</TD>
                <TD>{a.justification_source ? <Badge tone={a.justification_source.includes("ai") ? "indigo" : "gold"}>{humanize(a.justification_source)}</Badge> : "–"}</TD>
                <TD className="max-w-[460px] break-words font-mono text-xs text-muted">{JSON.stringify(a.details).slice(0, 360)}</TD>
                <TD className="font-mono text-xs text-muted" title={a.hash}>{a.hash.slice(0, 10)}…</TD>
              </TR>
            ))}</TBody>
          </Table>
          <div className="flex items-center justify-between border-t border-line px-5 py-3 text-[13px] text-muted">
            <span className="num">{formatNumber(d.total)} entries</span>
            <div className="flex gap-2">
              <Button size="sm" disabled={f.offset === 0} onClick={() => set({ offset: Math.max(0, f.offset - PAGE) })}><ChevronLeft />Newer</Button>
              <Button size="sm" disabled={f.offset + PAGE >= d.total} onClick={() => set({ offset: f.offset + PAGE })}>Older<ChevronRight /></Button>
            </div>
          </div>
        </Card>
      )}
    </>
  );
}
