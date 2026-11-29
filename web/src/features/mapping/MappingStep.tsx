import { ArrowLeftRight, Eraser, RotateCcw, Save, Search, Sparkles, Undo2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { FilePicker } from "@/components/FilePicker";
import { useConfirm } from "@/components/confirm";
import { EmptyState, ErrorNotice } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { PageLoading, Spinner } from "@/components/ui/spinner";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useAct, useFields } from "@/hooks/queries";
import { api, errorMessage } from "@/lib/api";
import { formatDate, formatNumber, formatPct } from "@/lib/format";
import type { FieldPanel, Mapping, MappingFile, MappingFileBinding, MappingGroup, MappingPreview, MappingWarning, WorkflowDetail } from "@/lib/types";
import { GroupTable } from "./GroupTable";
import { LINK_COLOR, LINK_LABEL, MappingCanvas } from "./MappingCanvas";
import { MappingChecks } from "./MappingChecks";
import { buildMeta, clearAll, link, moveGroup, pairByPosition, setGroup, slotsFor, swapSlots, unlink, type FieldRef } from "./model";

export default function MappingStep({ wf }: { wf: WorkflowDetail }) {
  const fields = useFields(wf.id);
  if (fields.error) return <ErrorNotice error={fields.error} />;
  if (!fields.data) return <PageLoading label="Loading fields" />;
  const panels = fields.data.panels.filter((p) => p.fields.length);
  if (panels.length < 2) {
    return <Card><EmptyState title="Load at least two data sources first" body="Field mapping compares the columns of your sources, so it needs data from two or more of them."
      action={<Button asChild variant="primary"><Link to={`/workflows/${wf.id}/sources`} className="no-underline hover:no-underline">Go to data sources</Link></Button>} /></Card>;
  }
  return <Editor wf={wf} panels={panels} saved={fields.data.mapping} />;
}

function Editor({ wf, panels, saved }: { wf: WorkflowDetail; panels: FieldPanel[]; saved: Mapping | null }) {
  const meta = useMemo(() => buildMeta(panels), [panels]);
  const [mapping, setMapping] = useState<Mapping | null>(saved ? structuredClone(saved) : null);
  const [history, setHistory] = useState<Mapping[]>([]);
  const [dirty, setDirty] = useState(false);
  const [warnings, setWarnings] = useState<MappingWarning[]>([]);
  const [preview, setPreview] = useState<MappingPreview | null>(null);
  const [files, setFiles] = useState<MappingFile[]>(wf.mapping_files);
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState(false);
  const confirm = useConfirm();
  const act = useAct();
  const started = useRef(false);

  const change = useCallback((fn: (m: Mapping) => Mapping) => {
    setMapping((m) => {
      if (!m) return m;
      const next = fn(m);
      if (next !== m) { setHistory((h) => [...h.slice(-59), m]); setDirty(true); }
      return next;
    });
  }, []);

  const bind = useCallback(async (g: MappingGroup, fileId: number): Promise<MappingFileBinding> => {
    const r = await api.post<{ mapping_file: MappingFileBinding }>(`/api/workflows/${wf.id}/mapping-files/bind`, { mapping_file_id: fileId, group: g });
    return r.mapping_file;
  }, [wf.id]);

  const withFile = (g: MappingGroup, mf: MappingFileBinding): Partial<MappingGroup> => ({
    mapping_file: mf, status: "common",
    evidence: [...(g.evidence ?? []), `values translated via mapping file ${mf.name} (coverage ${Object.values(mf.coverage ?? {}).map((c) => formatPct(c * 100)).join(" / ")})`],
  });

  const runAI = useCallback(async () => {
    setBusy(true);
    try {
      const r = await api.post<{ mapping: Mapping; warnings: MappingWarning[] }>(`/api/workflows/${wf.id}/mapping/auto`);
      let m = r.mapping;
      for (const g of m.groups) {  // re-apply mapping files earlier workflows used, when the same file is uploaded here
        const f = g.mapping_file_hint ? files.find((x) => x.name === g.mapping_file_hint) : undefined;
        if (f) { try { m = setGroup(m, g.id, withFile(g, await bind(g, f.id))); } catch { /* left for the user to attach */ } }
      }
      setMapping((old) => { if (old) setHistory((h) => [...h, old]); return m; });
      setWarnings(r.warnings);
      setDirty(true);
      toast.success("AI mapping suggested. Review it, adjust, then save.");
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }, [wf.id, files, bind]);

  useEffect(() => { if (!mapping && !started.current) { started.current = true; void runAI(); } }, [mapping, runAI]);

  // Re-check the mapping 350 ms after each edit.
  useEffect(() => {
    if (!mapping) return;
    const t = setTimeout(async () => {
      try {
        const r = await api.post<{ warnings: MappingWarning[]; preview: MappingPreview }>(`/api/workflows/${wf.id}/mapping/validate`, { mapping });
        setWarnings(r.warnings); setPreview(r.preview);
      } catch { /* the save call reports problems */ }
    }, 350);
    return () => clearTimeout(t);
  }, [mapping, wf.id]);

  const needsFile = useMemo(() => new Set(warnings.filter((w) => w.level === "error" && /mapping file/i.test(w.message) && w.group).map((w) => w.group!)), [warnings]);

  if (!mapping) return <Card><div className="flex items-center gap-2 px-5 py-8 text-sm text-muted"><Spinner />Running AI field mapping: comparing names, meaning and the data itself…</div></Card>;

  async function save() {
    const r = await act(() => api.put<{ mapping: Mapping; warnings: MappingWarning[] }>(`/api/workflows/${wf.id}/mapping`, { mapping }));
    if (!r) return;
    setMapping(r.mapping); setWarnings(r.warnings); setDirty(false);
    const errs = r.warnings.filter((w) => w.level === "error").length;
    if (errs) toast.error(`Saved with ${errs} problem${errs === 1 ? "" : "s"} to fix before running.`);
    else toast.success("Mapping saved. Your confirmations teach the AI for next time.");
  }

  async function attach(g: MappingGroup, fileId: number) {
    try { const mf = await bind(g, fileId); change((m) => setGroup(m, g.id, withFile(g, mf))); toast.success(`${mf.name} attached to ${g.name}`); }
    catch (e) { toast.error(errorMessage(e)); }
  }

  const unmapped = panels.map((p) => [p.source, slotsFor(mapping, p).slice(mapping.groups.length).filter(Boolean)] as const).filter(([, l]) => l.length);

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-3">
          <div className="flex flex-wrap gap-2">
            <Button disabled={busy} onClick={async () => {
              if (!dirty || await confirm({ title: "Replace your changes?", body: "Run the AI mapping again and replace the current mapping? You can undo afterwards.", confirmLabel: "Run AI mapping" })) await runAI();
            }}>{busy ? <Spinner /> : <Sparkles />}AI auto-map</Button>
            <Button onClick={() => change((m) => pairByPosition(m, panels, meta))} title="Link unmapped fields that sit at the same position in each source"><ArrowLeftRight />Pair by position</Button>
            <Button disabled={!history.length} onClick={() => { setMapping(history[history.length - 1]); setHistory((h) => h.slice(0, -1)); setDirty(true); }}><Undo2 />Undo</Button>
            <Button onClick={async () => { if (await confirm({ title: "Clear every link?", body: "Every field becomes unmapped. You can undo this.", confirmLabel: "Clear all", danger: true })) change(clearAll); }}><Eraser />Clear all</Button>
            {saved && <Button variant="ghost" onClick={() => { change(() => structuredClone(saved)); }} title="Go back to the last saved mapping"><RotateCcw />Last saved</Button>}
          </div>
          <div className="flex items-center gap-3">
            {dirty && <span className="text-[13px] text-amber">Unsaved changes</span>}
            <Button variant="primary" onClick={save}><Save />Save mapping</Button>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
          <ul className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted" aria-label="Legend">
            {Object.entries(LINK_LABEL).map(([k, l]) => (
              <li key={k} className="flex items-center gap-1.5">
                <svg width="22" height="8" aria-hidden><line x1="0" y1="4" x2="22" y2="4" stroke={LINK_COLOR[k]} strokeWidth="2" strokeDasharray={k === "potential" || k === "uncommon" ? "5 4" : undefined} /></svg>{l}
              </li>
            ))}
          </ul>
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted" aria-hidden />
            <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Find a field" className="w-56 pl-8" aria-label="Find a field" />
          </div>
        </div>
        <p className="px-5 pb-4 text-[13px] text-muted">
          Drag from a field's edge to a field in another source to link them, or click one field then the other.
          Drag a field up or down to line it up with a row. Hover a field to see its type and most common values.
        </p>
        <div className="px-3 pb-3">
          <MappingCanvas panels={panels} mapping={mapping} meta={meta} needsFile={needsFile} search={search}
            onLink={(a: FieldRef, b: FieldRef) => change((m) => link(m, a, b, meta))}
            onSwap={(p, i, j) => change((m) => swapSlots(m, p, i, j))} />
        </div>
      </Card>

      <Card>
        <CardHeader title="Mapped groups" description="Each row is one canonical field. Drag rows to reorder; set the match status and role, and attach mapping files where values differ between systems." />
        <GroupTable groups={mapping.groups} panels={panels} files={files} needsFile={needsFile}
          onEdit={(id, patch) => change((m) => setGroup(m, id, patch))} onUnlink={(id) => change((m) => unlink(m, id))}
          onMove={(a, b) => change((m) => moveGroup(m, a, b))} onAttach={attach} />
      </Card>

      {unmapped.length > 0 && (
        <Card>
          <CardHeader title="Uncommon fields" description="Not mapped to anything yet. They're kept for manual review." />
          <CardBody className="flex flex-col gap-2">
            {unmapped.map(([s, l]) => <div key={s} className="flex flex-wrap items-center gap-1.5 text-sm"><span className="mr-1 font-medium">{s}</span>{l.map((f) => <Badge key={f} tone="crimson">{f}</Badge>)}</div>)}
            <p className="mt-1 text-xs text-muted">To match fields whose values differ between systems (for example counterparty codes 1–5 against client types), link them and attach a mapping file.</p>
          </CardBody>
        </Card>
      )}

      <Card>
        <CardHeader title="Mapping files" description="Translation tables between systems, such as join_map.txt linking gl_account_id, ma_customer_key and fa_key."
          actions={<FilePicker accept=".csv,.txt,.xlsx,.xls,.json" onFile={async (f) => {
            const r = await act(() => api.upload<MappingFile>(`/api/workflows/${wf.id}/mapping-files`, f), (r) => `${r.name} uploaded (${formatNumber(r.rows)} rows)`);
            if (r) setFiles((x) => [...x, r]);
          }}>Upload mapping file</FilePicker>} />
        {files.length ? (
          <Table>
            <THead><TR><TH>File</TH><TH>Columns</TH><TH className="text-right">Rows</TH><TH>Uploaded</TH></TR></THead>
            <TBody>{files.map((f) => (
              <TR key={f.id}><TD className="font-medium">{f.name}</TD><TD className="text-[13px]">{f.columns.join(", ")}</TD><TD className="text-right num">{formatNumber(f.rows)}</TD><TD className="text-[13px] text-muted">{f.uploaded_by}, {formatDate(f.uploaded_at)}</TD></TR>
            ))}</TBody>
          </Table>
        ) : <CardBody><p className="text-[13px] text-muted">None uploaded.</p></CardBody>}
      </Card>

      <MappingChecks warnings={warnings} preview={preview} panels={panels} />
    </div>
  );
}
