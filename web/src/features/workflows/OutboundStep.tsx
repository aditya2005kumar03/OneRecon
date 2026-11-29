import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { CheckField, Field } from "@/components/ui/field";
import { Checkbox, Input } from "@/components/ui/input";
import { useAct } from "@/hooks/queries";
import { api } from "@/lib/api";
import type { OutboundMethod, WorkflowDetail } from "@/lib/types";

const FORMATS = [["pdf", "PDF"], ["xlsx", "Excel"], ["csv", "CSV"]] as const;

export function OutboundStep({ wf }: { wf: WorkflowDetail }) {
  const methods = wf.config?.outbound?.methods ?? [];
  const get = (t: OutboundMethod["type"]) => methods.find((m) => m.type === t);
  const [on, setOn] = useState({ api: !!get("api"), file: !!get("file"), email: !!get("email"), database: !!get("database") });
  const [webhook, setWebhook] = useState(get("api")?.target ?? "");
  const [folder, setFolder] = useState(get("file")?.target ?? "");
  const [formats, setFormats] = useState<Set<string>>(new Set(get("file")?.formats ?? ["pdf", "xlsx", "csv"]));
  const [email, setEmail] = useState(get("email")?.target ?? "");
  const [dbUrl, setDbUrl] = useState(get("database")?.target ?? "");
  const [prefix, setPrefix] = useState(get("database")?.table_prefix ?? "onerecon_");
  const [error, setError] = useState("");
  const act = useAct();
  const navigate = useNavigate();

  async function save() {
    if (on.email && !email.trim()) { setError("Add at least one e-mail recipient, or turn e-mail off."); return; }
    if (on.file && !formats.size) { setError("Choose at least one file format, or turn file export off."); return; }
    const out: OutboundMethod[] = [];
    if (on.api) out.push({ type: "api", target: webhook.trim() });
    if (on.file) out.push({ type: "file", target: folder.trim(), formats: [...formats] });
    if (on.email) out.push({ type: "email", target: email.trim() });
    if (on.database) out.push({ type: "database", target: dbUrl.trim(), table_prefix: prefix.trim() });
    const ok = await act(() => api.patch(`/api/workflows/${wf.id}`, { outbound: { methods: out, on_failure: true } }), "Delivery settings saved");
    if (ok) navigate(`/workflows/${wf.id}/run`);
  }

  const block = (key: keyof typeof on, title: string, desc: string, fields: ReactNode) => (
    <Card className="p-5">
      <CheckField label={title} hint={desc}><Checkbox checked={on[key]} onChange={(e) => { setOn({ ...on, [key]: e.target.checked }); setError(""); }} /></CheckField>
      {on[key] && <div className="mt-4 flex flex-col gap-4 pl-6">{fields}</div>}
    </Card>
  );

  return (
    <>
      <p className="mb-4 max-w-3xl text-[13px] text-muted">Results are delivered after every run, including failed runs, which still produce a failure report.</p>
      <div className="grid gap-4 lg:grid-cols-2">
        {block("api", "API endpoint", "Results are available at GET /api/outbound/runs/{id} with an API key or bearer token. Optionally POSTed to a webhook.",
          <Field label="Webhook URL" hint="Optional."><Input value={webhook} onChange={(e) => setWebhook(e.target.value)} placeholder="https://example.com/webhook" /></Field>)}
        {block("file", "File export", "Reports are written to var/outbound/<folder> after every run.", <>
          <Field label="Folder"><Input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder={`workflow_${wf.id}`} /></Field>
          <div className="flex gap-5">{FORMATS.map(([k, l]) => (
            <CheckField key={k} label={l}><Checkbox checked={formats.has(k)} onChange={(e) => { const n = new Set(formats); if (e.target.checked) n.add(k); else n.delete(k); setFormats(n); }} /></CheckField>
          ))}</div>
        </>)}
        {block("email", "E-mail the report", "Sent by SMTP when configured; otherwise saved as an .eml file in var/outbox.",
          <Field label="Recipients"><Input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="team@bank.com, auditor@bank.com" /></Field>)}
        {block("database", "Write results to a database", "The run summary and breaks are appended to <prefix>runs and <prefix>breaks.", <>
          <Field label="Connection URL" hint="Leave empty for the local default (var/outbound.db)."><Input value={dbUrl} onChange={(e) => setDbUrl(e.target.value)} placeholder="${OUT_DB_URL}" /></Field>
          <Field label="Table prefix"><Input value={prefix} onChange={(e) => setPrefix(e.target.value)} /></Field>
        </>)}
      </div>
      {error && <p role="alert" className="mt-4 text-sm text-crimson">{error}</p>}
      <div className="mt-4"><Button variant="primary" onClick={save}>Save and continue</Button></div>
    </>
  );
}
