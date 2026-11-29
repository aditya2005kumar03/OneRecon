import { FlaskConical, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { FilePicker } from "@/components/FilePicker";
import { useConfirm } from "@/components/confirm";
import { ErrorNotice, Notice, PageHeader } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { CheckField, Field } from "@/components/ui/field";
import { Checkbox, Input, Select } from "@/components/ui/input";
import { PageLoading } from "@/components/ui/spinner";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useAct, useRules, useWorkflows } from "@/hooks/queries";
import { api } from "@/lib/api";
import { formatNumber } from "@/lib/format";
import type { Rule } from "@/lib/types";

const TYPES: Record<string, string> = {
  REGEX: "Regular expression, e.g. ^ACC\\d{4}$", DATE: "Date format, e.g. %Y-%m-%d", RANGE: "Minimum,maximum, e.g. 0,100000",
  LOOKUP: "Allowed values, comma-separated", NOTNULL: "No parameter", LENGTH: "Minimum,maximum characters", UNIQUE: "No parameter",
  EXPR: "A true/false expression over columns, e.g. Amount <= 50000 or Currency == 'USD'", DEFINE: "Key spec, e.g. GL:gl_account_id;MA:ma_customer_key",
  SUM: "Aggregation, e.g. KEYS=gl_account_id", INGEST: "Informational",
};

export default function RulesPage() {
  const rules = useRules();
  const act = useAct();
  const confirm = useConfirm();
  const [editing, setEditing] = useState<Rule | "new" | null>(null);
  const [testing, setTesting] = useState<Rule | null>(null);
  if (rules.error) return <ErrorNotice error={rules.error} />;
  if (!rules.data) return <PageLoading label="Loading rules" />;
  return (
    <>
      <PageHeader title="Business rules"
        description="Checked whenever data is loaded. A failing rule pauses the load for review. New rules and rule types take effect immediately."
        actions={<>
          <FilePicker accept=".txt,.csv" onFile={(f) => act(() => api.upload<{ created: number; updated: number }>("/api/rules/upload?replace=true", f), (r) => `${r.created} rules created, ${r.updated} updated`)}>Upload rules file</FilePicker>
          <Button variant="primary" onClick={() => setEditing("new")}><Plus />New rule</Button>
        </>} />
      <Card>
        <Table>
          <THead><TR><TH>Code</TH><TH>Field</TH><TH>Type</TH><TH>Parameter</TH><TH>Message</TH><TH>Severity</TH><TH>State</TH><TH><span className="sr-only">Actions</span></TH></TR></THead>
          <TBody>{rules.data.map((r) => (
            <TR key={r.code}>
              <TD className="font-medium">{r.code}</TD><TD>{r.field}</TD><TD><Badge tone="indigo">{r.rule_type}</Badge></TD>
              <TD className="max-w-56 break-all font-mono text-xs">{r.param}</TD><TD className="text-[13px]">{r.message}</TD>
              <TD><Badge tone={r.severity === "error" ? "crimson" : "amber"}>{r.severity === "error" ? "Error" : "Warning"}</Badge></TD>
              <TD>{r.active ? <Badge tone="teal">Active</Badge> : <Badge>Off</Badge>}</TD>
              <TD><div className="flex justify-end gap-1">
                <Button size="icon" variant="ghost" aria-label={`Edit ${r.code}`} title="Edit" onClick={() => setEditing(r)}><Pencil /></Button>
                <Button size="icon" variant="ghost" aria-label={`Test ${r.code}`} title="Test against loaded data" onClick={() => setTesting(r)}><FlaskConical /></Button>
                <Button size="icon" variant="ghost" aria-label={`Delete ${r.code}`} title="Delete" className="text-muted hover:text-crimson"
                  onClick={async () => { if (await confirm({ title: "Delete rule", body: <>Delete rule <b>{r.code}</b>?</>, confirmLabel: "Delete rule", danger: true })) await act(() => api.del(`/api/rules/${r.code}`), `${r.code} deleted`); }}><Trash2 /></Button>
              </div></TD>
            </TR>
          ))}</TBody>
        </Table>
      </Card>
      {editing && <RuleDialog rule={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      {testing && <TestDialog rule={testing} onClose={() => setTesting(null)} />}
    </>
  );
}

function RuleDialog({ rule, onClose }: { rule: Rule | null; onClose: () => void }) {
  const [r, setR] = useState<Rule>(rule ?? { code: "", field: "", rule_type: "REGEX", param: "", message: "", severity: "error", active: true, applies_to: [] });
  const [applies, setApplies] = useState((rule?.applies_to ?? []).join(", "));
  const [error, setError] = useState("");
  const act = useAct();
  async function save() {
    if (!/^[A-Za-z0-9_-]+$/.test(r.code)) { setError("Use letters, digits, - or _ for the code, for example R09."); return; }
    if (!r.field.trim()) { setError("Name the field the rule checks."); return; }
    const body = { ...r, applies_to: applies.split(",").map((s) => s.trim()).filter(Boolean) };
    const ok = await act(() => (rule ? api.put(`/api/rules/${rule.code}`, body) : api.post("/api/rules", body)), "Rule saved");
    if (ok) onClose();
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={rule ? `Edit ${rule.code}` : "New business rule"}
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={save}>Save rule</Button></>}>
      <div className="flex flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Code"><Input value={r.code} disabled={!!rule} onChange={(e) => { setR({ ...r, code: e.target.value }); setError(""); }} placeholder="R09" /></Field>
          <Field label="Field"><Input value={r.field} onChange={(e) => { setR({ ...r, field: e.target.value }); setError(""); }} placeholder="Amount" /></Field>
          <Field label="Type"><Select value={r.rule_type} onChange={(e) => setR({ ...r, rule_type: e.target.value })} className="w-full">{Object.keys(TYPES).map((t) => <option key={t}>{t}</option>)}</Select></Field>
          <Field label="Severity"><Select value={r.severity} onChange={(e) => setR({ ...r, severity: e.target.value as Rule["severity"] })} className="w-full"><option value="error">Error</option><option value="warning">Warning</option></Select></Field>
        </div>
        <Field label="Parameter" hint={TYPES[r.rule_type] ?? "Depends on the rule type."}><Input value={r.param} onChange={(e) => setR({ ...r, param: e.target.value })} className="font-mono" /></Field>
        <Field label="Message" hint="Shown to the reviewer when the rule fails."><Input value={r.message} onChange={(e) => setR({ ...r, message: e.target.value })} /></Field>
        <Field label="Applies to columns" hint="Optional. Leave empty to match the field name in every source."><Input value={applies} onChange={(e) => setApplies(e.target.value)} placeholder="gl_account_id" /></Field>
        <CheckField label="Active"><Checkbox checked={r.active} onChange={(e) => setR({ ...r, active: e.target.checked })} /></CheckField>
        {error && <p role="alert" className="text-sm text-crimson">{error}</p>}
      </div>
    </Dialog>
  );
}

function TestDialog({ rule, onClose }: { rule: Rule; onClose: () => void }) {
  const wfs = useWorkflows();
  const opts = (wfs.data ?? []).flatMap((w) => w.sources.filter((s) => s.records).map((s) => [s.id, `${w.name} · ${s.name}`] as const));
  const [sid, setSid] = useState<number | null>(null);
  const [res, setRes] = useState<{ status: string; failed?: number; checked?: number; column?: string; resolution?: string; detail?: string; samples?: { row: number; value: unknown }[] } | null>(null);
  const act = useAct();
  const chosen = sid ?? opts[0]?.[0] ?? null;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Test ${rule.code}`} description="Runs the rule against data that's already loaded. Nothing is changed."
      footer={<><Button onClick={onClose}>Close</Button><Button variant="primary" disabled={chosen === null} onClick={async () => setRes((await act(() => api.post<typeof res>("/api/rules/test", { ...rule, source_id: chosen }))) ?? null)}>Run test</Button></>}>
      <div className="flex flex-col gap-4">
        <Field label="Against source"><Select value={chosen ?? ""} onChange={(e) => setSid(Number(e.target.value))} className="w-full">{opts.map(([id, l]) => <option key={id} value={id}>{l}</option>)}</Select></Field>
        {res && (
          <Notice tone={res.failed ? "amber" : "teal"}>
            <p><b className="font-medium">{res.failed ? `${formatNumber(res.failed)} of ${formatNumber(res.checked)} rows fail.` : `All ${formatNumber(res.checked)} rows pass.`}</b> Column {res.column ?? "–"} ({res.resolution || res.detail || res.status}).</p>
            {!!res.samples?.length && <p className="mt-1 break-all text-xs text-muted num">{res.samples.map((s) => `row ${s.row}: ${typeof s.value === "object" ? JSON.stringify(s.value) : String(s.value)}`).join(" | ")}</p>}
          </Notice>
        )}
      </div>
    </Dialog>
  );
}
