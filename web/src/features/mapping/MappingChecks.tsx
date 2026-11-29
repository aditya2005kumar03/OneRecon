import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { SegmentTabs } from "@/components/ui/tabs";
import { humanize } from "@/lib/format";
import type { FieldPanel, MappingPreview, MappingWarning } from "@/lib/types";

export function MappingChecks({ warnings, preview, panels }: { warnings: MappingWarning[]; preview: MappingPreview | null; panels: FieldPanel[] }) {
  const [view, setView] = useState<"first" | "aligned">("first");
  const names = Object.fromEntries(panels.map((p) => [p.source_id, p.source]));
  const tone = { error: "crimson", warning: "amber", info: "indigo" } as const;
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card>
        <CardHeader title="Checks" description="Updated as you edit." />
        <CardBody className="flex flex-col gap-2">
          {warnings.length ? warnings.map((w, i) => (
            <div key={i} className="flex items-start gap-2 text-sm"><Badge tone={tone[w.level]}>{humanize(w.level)}</Badge><span>{w.message}</span></div>
          )) : <p className="text-sm text-teal">No problems: types are consistent, no field is mapped twice, and mapping files are attached where needed.</p>}
        </CardBody>
      </Card>
      <Card>
        <CardHeader title="Preview" description="How the mapped fields line up in the data." />
        <CardBody>
          {!preview || !preview.groups.length ? <p className="text-[13px] text-muted">The preview appears once the mapping has been checked.</p> : <>
            <SegmentTabs label="Preview view" value={view} onChange={setView} options={[["first", "First rows per source"], ["aligned", "Aligned by match key"]]} />
            <div className="mt-3 max-h-80 overflow-auto">
              {view === "first" ? (
                <div className="flex flex-col gap-4">
                  {panels.map((p) => (
                    <div key={p.source_id}>
                      <div className="mb-1 text-xs font-medium">{p.source}</div>
                      <table className="w-full text-xs"><thead><tr>{preview.groups.map((g) => <th key={g} className="px-2 py-1 text-left font-medium text-muted">{g}</th>)}</tr></thead>
                        <tbody>{(preview.first_rows[p.source_id] ?? []).map((r, i) => (
                          <tr key={i} className="border-t border-line">{preview.groups.map((g) => <td key={g} className="whitespace-nowrap px-2 py-1 num">{r[g] ?? "∅"}</td>)}</tr>
                        ))}</tbody></table>
                    </div>
                  ))}
                </div>
              ) : (
                <table className="w-full text-xs"><thead><tr><th className="px-2 py-1 text-left font-medium text-muted">Key</th>{preview.groups.slice(1).map((g) => <th key={g} className="px-2 py-1 text-left font-medium text-muted">{g}</th>)}</tr></thead>
                  <tbody>{preview.aligned.map((r) => (
                    <tr key={r.key} className="border-t border-line align-top">
                      <td className="whitespace-nowrap px-2 py-1 num">{r.key}</td>
                      {preview.groups.slice(1).map((g) => <td key={g} className="px-2 py-1">{Object.entries(r.values[g] ?? {}).map(([sid, v]) => <div key={sid} className="whitespace-nowrap num"><span className="text-muted">{names[sid]}:</span> {v ?? "∅"}</div>)}</td>)}
                    </tr>
                  ))}</tbody></table>
              )}
            </div>
          </>}
        </CardBody>
      </Card>
    </div>
  );
}
