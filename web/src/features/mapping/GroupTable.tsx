import { closestCenter, DndContext, KeyboardSensor, PointerSensor, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical, Link2Off, Paperclip } from "lucide-react";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { Tooltip } from "@/components/ui/tooltip";
import { formatPct } from "@/lib/format";
import type { FieldPanel, MappingFile, MappingGroup } from "@/lib/types";
import { LINK_COLOR } from "./MappingCanvas";
import { groupClass } from "./model";

const ROLES = [["key", "Match key"], ["dimension", "Roll-up dimension"], ["reconcile", "Amount to reconcile"], ["compare", "Compare"], ["info", "Info only"]] as const;

interface Props {
  groups: MappingGroup[]; panels: FieldPanel[]; files: MappingFile[]; needsFile: Set<string>;
  onEdit: (id: string, patch: Partial<MappingGroup>) => void; onUnlink: (id: string) => void;
  onMove: (from: number, to: number) => void; onAttach: (g: MappingGroup, fileId: number) => Promise<void>;
}

export function GroupTable({ groups, panels, files, needsFile, onEdit, onUnlink, onMove, onAttach }: Props) {
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }), useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }));
  const [attaching, setAttaching] = useState<MappingGroup | null>(null);
  const onDragEnd = (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    onMove(groups.findIndex((g) => g.id === e.active.id), groups.findIndex((g) => g.id === e.over!.id));
  };
  const names = Object.fromEntries(panels.map((p) => [p.source_id, p.source]));
  if (!groups.length) return <p className="px-5 pb-5 text-[13px] text-muted">No mapped groups. Every field is uncommon. Use AI auto-map, or link fields on the canvas.</p>;
  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-sm">
          <thead><tr className="border-y border-line bg-subtle/60 text-left text-xs text-muted">
            <th className="w-8 py-2 pl-5"><span className="sr-only">Reorder</span></th><th className="px-3 py-2 font-medium">Group</th>
            <th className="px-3 py-2 font-medium">Fields</th><th className="px-3 py-2 font-medium">Status</th><th className="px-3 py-2 font-medium">Role</th>
            <th className="px-3 py-2 font-medium">Evidence</th><th className="px-3 py-2 font-medium">Mapping file</th><th className="py-2 pr-5"><span className="sr-only">Unlink</span></th>
          </tr></thead>
          <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
            <SortableContext items={groups.map((g) => g.id)} strategy={verticalListSortingStrategy}>
              <tbody>
                {groups.map((g) => (
                  <GroupRow key={g.id} g={g} names={names} panels={panels} needsFile={needsFile.has(g.id)}
                    onEdit={onEdit} onUnlink={onUnlink} onAttachClick={() => setAttaching(g)} />
                ))}
              </tbody>
            </SortableContext>
          </DndContext>
        </table>
      </div>
      {attaching && <AttachDialog group={attaching} files={files} onClose={() => setAttaching(null)} onAttach={async (id) => { await onAttach(attaching, id); setAttaching(null); }} />}
    </>
  );
}

function GroupRow({ g, names, panels, needsFile, onEdit, onUnlink, onAttachClick }: {
  g: MappingGroup; names: Record<string, string>; panels: FieldPanel[]; needsFile: boolean;
  onEdit: Props["onEdit"]; onUnlink: Props["onUnlink"]; onAttachClick: () => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: g.id });
  const [name, setName] = useState(g.name);
  return (
    <tr ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition }} className={`border-b border-line align-top ${isDragging ? "relative z-10 bg-subtle" : "bg-surface"}`}>
      <td className="py-2.5 pl-5">
        <button type="button" {...attributes} {...listeners} aria-label={`Reorder ${g.name}`} className="cursor-grab rounded p-0.5 text-muted hover:bg-subtle active:cursor-grabbing"><GripVertical className="size-4" /></button>
      </td>
      <td className="px-3 py-2">
        <div className="flex items-center gap-2">
          <span className="h-5 w-1 rounded" style={{ background: LINK_COLOR[groupClass(g)] }} aria-hidden />
          <Input value={name} onChange={(e) => setName(e.target.value)} onBlur={() => name.trim() && name !== g.name && onEdit(g.id, { name: name.trim() })} className="h-8 w-44" aria-label="Group name" />
        </div>
      </td>
      <td className="px-3 py-2.5 text-[13px]">
        {panels.filter((p) => g.members[p.source_id]).map((p) => <div key={p.source_id}><span className="text-muted">{p.source}:</span> {g.members[p.source_id]}</div>)}
      </td>
      <td className="px-3 py-2">
        <Select value={g.status} onChange={(e) => onEdit(g.id, { status: e.target.value as MappingGroup["status"] })} className="h-8" aria-label="Status">
          <option value="common">Common</option><option value="potential">Potential</option><option value="uncommon">Uncommon</option>
        </Select>
      </td>
      <td className="px-3 py-2">
        <Select value={g.role} onChange={(e) => onEdit(g.id, { role: e.target.value as MappingGroup["role"] })} className="h-8" aria-label="Role">
          {ROLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </Select>
      </td>
      <td className="whitespace-nowrap px-3 py-2.5 text-xs text-muted">
        <Tooltip content={g.evidence?.length ? <ul className="flex flex-col gap-1">{g.evidence.map((e, i) => <li key={i}>{e}</li>)}</ul> : null}>
          <span tabIndex={0} className="cursor-help underline decoration-dotted underline-offset-2">{g.origin ?? "ai"} · {formatPct((g.confidence ?? 0) * 100, 0)}</span>
        </Tooltip>
      </td>
      <td className="px-3 py-2">
        {g.mapping_file ? (
          <div className="flex flex-col items-start gap-1">
            <Badge tone="teal"><Paperclip className="size-3" />{g.mapping_file.name}</Badge>
            <span className="text-xs text-muted">{Object.entries(g.mapping_file.columns ?? {}).map(([sid, c]) => `${names[sid]}→${c}`).join(", ")}</span>
            <div className="flex gap-1"><Button size="sm" variant="ghost" onClick={onAttachClick}>Change</Button><Button size="sm" variant="ghost" onClick={() => onEdit(g.id, { mapping_file: null })}>Detach</Button></div>
          </div>
        ) : (
          <div className="flex flex-col items-start gap-1">
            {(needsFile || g.requires_mapping_file) && <Badge tone="crimson">Mapping file required</Badge>}
            <Button size="sm" onClick={onAttachClick}><Paperclip />Attach</Button>
          </div>
        )}
      </td>
      <td className="py-2 pr-5 text-right">
        <Button size="icon" variant="ghost" aria-label={`Unlink ${g.name}`} title="Unlink" className="text-muted hover:text-crimson" onClick={() => onUnlink(g.id)}><Link2Off /></Button>
      </td>
    </tr>
  );
}

function AttachDialog({ group, files, onClose, onAttach }: { group: MappingGroup; files: MappingFile[]; onClose: () => void; onAttach: (id: number) => Promise<void> }) {
  const [id, setId] = useState(files[0]?.id ?? 0);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Attach a mapping file to ${group.name}`}
      description="OneRecon finds which column holds each system's values, plus effective dates and attributes (such as entity) for roll-ups."
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!files.length} onClick={() => onAttach(id)}>Attach</Button></>}>
      {files.length ? (
        <Field label="Mapping file">
          <Select value={id} onChange={(e) => setId(Number(e.target.value))} className="w-full">
            {files.map((f) => <option key={f.id} value={f.id}>{f.name} ({f.columns.join(", ")})</option>)}
          </Select>
        </Field>
      ) : <p className="text-sm">Upload a mapping file first, in the Mapping files section.</p>}
    </Dialog>
  );
}
