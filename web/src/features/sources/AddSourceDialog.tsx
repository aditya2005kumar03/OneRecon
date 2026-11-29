import { SampleFiles } from "@/features/demo/Demo";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, Select, Textarea } from "@/components/ui/input";
import { useAct } from "@/hooks/queries";
import { api } from "@/lib/api";
import type { SourceMethod, WorkflowDetail } from "@/lib/types";

export function AddSourceDialog({ wf, open, onOpenChange }: { wf: WorkflowDetail; open: boolean; onOpenChange: (o: boolean) => void }) {
  const [name, setName] = useState("");
  const [method, setMethod] = useState<SourceMethod>("file");
  const [f, setF] = useState({ url: "", data_path: "data", page_size: "5000", header: "", table: "", query: "", topic: "" });
  const [error, setError] = useState("");
  const act = useAct();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function add() {
    if (!name.trim()) { setError("Name the source, for example GL."); return; }
    const config: Record<string, unknown> = {};
    if (method === "api") {
      if (!f.url.trim()) { setError("Enter the endpoint URL."); return; }
      Object.assign(config, { url: f.url.trim(), data_path: f.data_path.trim(), pagination: { type: "auto", page_size: Number(f.page_size || 1000) } });
      const hv = f.header.trim();
      if (hv.includes(":")) config.headers = { [hv.split(":")[0].trim()]: hv.slice(hv.indexOf(":") + 1).trim() };
    }
    if (method === "database") Object.assign(config, { url: f.url.trim(), table: f.table.trim(), query: f.query.trim() });
    if (method === "mq") config.topic = f.topic.trim();
    const ok = await act(() => api.post(`/api/workflows/${wf.id}/sources`, { name: name.trim(), method, config }), `${name.trim()} added`);
    if (ok) { onOpenChange(false); setName(""); setError(""); }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Add data source"
      footer={<><Button onClick={() => onOpenChange(false)}>Cancel</Button><Button variant="primary" onClick={add}>Add source</Button></>}>
      <div className="flex flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Name" error={error && !name.trim() ? error : undefined}><Input value={name} onChange={(e) => { setName(e.target.value); setError(""); }} placeholder="GL" autoFocus /></Field>
          <Field label="How it's loaded">
            <Select value={method} onChange={(e) => setMethod(e.target.value as SourceMethod)} className="w-full">
              <option value="file">File upload</option><option value="api">REST API</option>
              <option value="database">Database table or query</option><option value="mq">Message queue topic</option>
            </Select>
          </Field>
        </div>
        {method === "file" && <p className="text-[13px] text-muted">You'll upload the file after adding the source.</p>}
        <SampleFiles />
        {method === "api" && <>
          <Field label="Endpoint URL" error={error && name.trim() ? error : undefined}><Input value={f.url} onChange={set("url")} placeholder="http://127.0.0.1:5003/api/ma/transactions" /></Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="JSON path to records"><Input value={f.data_path} onChange={set("data_path")} /></Field>
            <Field label="Page size"><Input type="number" value={f.page_size} onChange={set("page_size")} /></Field>
          </div>
          <Field label="Header" hint="Optional. Reference secrets as ${ENV_VAR}; they are never stored."><Input value={f.header} onChange={set("header")} placeholder="Authorization: Bearer ${MA_API_TOKEN}" /></Field>
          <p className="text-xs text-muted">Pagination is detected from page, per_page and total_pages fields.</p>
        </>}
        {method === "database" && <>
          <Field label="Connection URL" hint="SQLAlchemy URL. Reference credentials as ${ENV_VAR}."><Input value={f.url} onChange={set("url")} placeholder="sqlite:///./var/demo.db" /></Field>
          <Field label="Table"><Input value={f.table} onChange={set("table")} /></Field>
          <Field label="Query" hint="Optional. Read-only SELECT statements only."><Textarea value={f.query} onChange={set("query")} /></Field>
        </>}
        {method === "mq" && <>
          <Field label="Topic" hint="Publish JSON records with POST /api/mq/{topic}; loading drains unread messages."><Input value={f.topic} onChange={set("topic")} placeholder="rr-feed" /></Field>
        </>}
      </div>
    </Dialog>
  );
}
