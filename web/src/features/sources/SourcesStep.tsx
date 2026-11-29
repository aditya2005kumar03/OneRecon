import { Database, FileText, Globe, History, Plus, RefreshCw, Rows3, ShieldAlert, ShieldCheck, Trash2, Waypoints } from "lucide-react";
import { useState } from "react";
import { FilePicker } from "@/components/FilePicker";
import { useConfirm } from "@/components/confirm";
import { EmptyState, Notice } from "@/components/page";
import { StatusBadge } from "@/components/status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { useAct } from "@/hooks/queries";
import { api } from "@/lib/api";
import { formatDate, formatDuration, formatNumber, plural } from "@/lib/format";
import type { Source, WorkflowDetail } from "@/lib/types";
import { AddSourceDialog } from "./AddSourceDialog";
import { DataViewerDialog } from "./DataViewerDialog";
import { LoadsDialog } from "./LoadsDialog";
import { ReviewDialog } from "./ReviewDialog";

const FILE_TYPES = ".csv,.txt,.tsv,.dat,.xls,.xlsx,.xlsm,.json,.xml";
const METHOD_ICON = { file: <FileText />, api: <Globe />, database: <Database />, mq: <Waypoints /> };
const METHOD_LABEL = { file: "File", api: "REST API", database: "Database", mq: "Message queue" };

export function SourcesStep({ wf }: { wf: WorkflowDetail }) {
  const [adding, setAdding] = useState(false);
  const [review, setReview] = useState<number | null>(null);
  const [viewer, setViewer] = useState<{ sid: number; issue?: string; title: string } | null>(null);
  const [loads, setLoads] = useState<Source | null>(null);
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-3xl text-[13px] text-muted">
          Add at least two sources. Files (CSV, TXT, XLS, XLSX, JSON, XML), paginated REST APIs, SQL databases and message-queue topics are supported.
          Every load is validated; a load with errors waits for your go-ahead.
        </p>
        <Button variant="primary" onClick={() => setAdding(true)}><Plus />Add data source</Button>
      </div>
      {wf.sources.length < 2 && (
        <Notice tone="amber" className="mb-4">A workflow needs at least two data sources. It has {wf.sources.length}.</Notice>
      )}
      {wf.sources.length === 0 ? (
        <Card><EmptyState title="Add your first data source" body="For the GL, MA and FA example: GL and FA are file uploads, MA is a REST API." action={<Button variant="primary" onClick={() => setAdding(true)}><Plus />Add data source</Button>} /></Card>
      ) : (
        <div className="flex flex-col gap-4">
          {wf.sources.map((s) => (
            <SourceCard key={s.id} s={s} onReview={() => setReview(s.id)} onBrowse={() => setViewer({ sid: s.id, title: s.name })} onLoads={() => setLoads(s)} />
          ))}
        </div>
      )}
      <AddSourceDialog wf={wf} open={adding} onOpenChange={setAdding} />
      {review !== null && <ReviewDialog sid={review} onClose={() => setReview(null)} onViewRows={(issue, title) => setViewer({ sid: review, issue, title })} />}
      {viewer && <DataViewerDialog {...viewer} onClose={() => setViewer(null)} />}
      {loads && <LoadsDialog source={loads} onClose={() => setLoads(null)} />}
    </>
  );
}

function SourceCard({ s, onReview, onBrowse, onLoads }: { s: Source; onReview: () => void; onBrowse: () => void; onLoads: () => void }) {
  const act = useAct();
  const confirm = useConfirm();
  const [busy, setBusy] = useState(false);
  const cfg = s.config as Record<string, string>;
  const where = s.method === "file" ? (s.file_name ?? "No file uploaded yet") : s.method === "api" ? cfg.url : s.method === "database" ? `${cfg.url} · ${cfg.table || "query"}` : `Topic ${cfg.topic}`;
  const v = s.validation_summary;
  const ingest = async (fn: () => Promise<unknown>) => { setBusy(true); await act(fn, `${s.name} loaded`); setBusy(false); };
  const needsReview = s.status === "review_required";
  return (
    <Card className={needsReview ? "border-amber/60" : undefined}>
      <div className="flex flex-wrap items-start justify-between gap-3 px-5 pt-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg">{s.name}</h2>
            <Badge tone="indigo" className="[&_svg]:size-3.5">{METHOD_ICON[s.method]}{METHOD_LABEL[s.method]}</Badge>
            <StatusBadge status={s.status} />
          </div>
          <div className="mt-1 break-all text-[13px] text-muted">{where}</div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {(busy || s.status === "ingesting") && <span className="flex items-center gap-1.5 text-[13px] text-muted"><Spinner />Loading…</span>}
          {s.method === "file"
            ? <FilePicker accept={FILE_TYPES} disabled={busy} onFile={(f) => ingest(() => api.upload(`/api/sources/${s.id}/upload`, f))}>{s.file_name ? "Upload new file" : "Upload file"}</FilePicker>
            : <Button disabled={busy} onClick={() => ingest(() => api.post(`/api/sources/${s.id}/ingest`))}><RefreshCw />{s.records ? "Load again" : "Load now"}</Button>}
          <Button variant="ghost" size="icon" aria-label={`Remove ${s.name}`} title="Remove source" className="text-muted hover:text-crimson"
            onClick={async () => { if (await confirm({ title: "Remove data source", body: <>Remove <b>{s.name}</b> from this workflow?</>, confirmLabel: "Remove", danger: true })) await act(() => api.del(`/api/sources/${s.id}`), `${s.name} removed`); }}>
            <Trash2 />
          </Button>
        </div>
      </div>
      {s.error && <Notice tone="crimson" className="mx-5 mt-3">Loading failed: {s.error}</Notice>}
      {s.records > 0 && (
        <div className="mt-4 grid grid-cols-2 gap-px border-y border-line bg-line sm:grid-cols-4">
          {[
            ["Records", formatNumber(s.records)], ["Load time", formatDuration(s.duration_ms)], ["Loaded", formatDate(s.ingested_at)],
            ["Validation", v ? `${plural(v.errors, "error")}, ${plural(v.warnings, "warning")}` : "–"],
          ].map(([k, val]) => (
            <div key={k} className="bg-surface px-5 py-3"><div className="text-xs text-muted">{k}</div><div className="num font-medium">{val}</div></div>
          ))}
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
        <div className="min-w-0 text-xs text-muted">
          {s.records > 0 && <>Columns: {s.columns.join(", ")}<br />Baseline for drift checks: {s.baseline ?? "–"} · Loads: {s.load_count}</>}
          {s.reviewed_by && <><br />Go-ahead: {s.reviewed_by}{s.reviewed_at ? `, ${formatDate(s.reviewed_at)}` : ""}</>}
        </div>
        {s.records > 0 && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant={needsReview ? "primary" : "secondary"} onClick={onReview}>{needsReview ? <><ShieldAlert />Review validation</> : <><ShieldCheck />Validation report</>}</Button>
            <Button size="sm" onClick={onBrowse}><Rows3 />Browse data</Button>
            <Button size="sm" onClick={onLoads}><History />Load history</Button>
          </div>
        )}
      </div>
    </Card>
  );
}
