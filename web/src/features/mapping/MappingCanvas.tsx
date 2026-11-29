import {
  ConnectionMode, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, useNodesState,
  type Connection, type Edge, type Node, type NodeChange, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { ArrowLeftRight, KeyRound, Layers, Sigma } from "lucide-react";
import { memo, useCallback, useEffect, useMemo, useState } from "react";
import { Tooltip } from "@/components/ui/tooltip";
import { cn } from "@/lib/cn";
import { formatNumber } from "@/lib/format";
import type { FieldPanel, FieldProfile, Mapping, MappingGroup } from "@/lib/types";
import { groupClass, slotsFor, type FieldMeta, type FieldRef } from "./model";

export const LINK_COLOR: Record<string, string> = {
  common: "var(--teal)", potential: "var(--indigo)", uncommon: "var(--crimson)", reconcile: "var(--gold-fill)",
};
export const LINK_LABEL: Record<string, string> = {
  common: "Common: same name or 95%+ of values match",
  potential: "Potential: 75–95% match or similar meaning",
  uncommon: "Uncommon: needs review or a mapping file",
  reconcile: "Amount to reconcile",
};

const COL_W = 252, GAP = 150, TOP = 60, ROW_H = 40;

type FieldData = {
  sid: string; source: string; field: string | null; slot: number; profile?: FieldProfile; group?: MappingGroup;
  needsFile: boolean; picked: boolean; dim: boolean; hit: boolean;
};
type HeaderData = { source: string; records: number; fields: number };

const ROLE_ICON: Record<string, React.ReactNode> = {
  key: <KeyRound className="size-3.5" aria-label="Match key" />, reconcile: <Sigma className="size-3.5" aria-label="Amount to reconcile" />,
  dimension: <Layers className="size-3.5" aria-label="Roll-up dimension" />,
};

const FieldNode = memo(({ data }: NodeProps<Node<FieldData>>) => {
  if (!data.field) {
    return <div className="flex h-8 w-[252px] items-center rounded-md border border-dashed border-line px-3 text-xs text-muted">No field in {data.source}</div>;
  }
  const g = data.group;
  const cls = g ? groupClass(g) : "uncommon";
  const p = data.profile;
  const tip = (
    <div className="flex flex-col gap-1">
      <div className="font-medium">{data.source}.{data.field}</div>
      <div className="text-muted">Type {p?.dtype ?? "?"} · {p?.null_pct ?? 0}% empty · {formatNumber(p?.distinct)} distinct</div>
      {p?.min !== undefined && p?.min !== null && <div className="text-muted">Range {String(p.min)} to {String(p.max)}</div>}
      {!!p?.top5?.length && (
        <table className="mt-1"><tbody>{p.top5.map((t) => (
          <tr key={t.value}><td className="pr-4">{t.value}</td><td className="text-right num text-muted">{formatNumber(t.count)}</td></tr>
        ))}</tbody></table>
      )}
      <div className="mt-1 text-muted">{g ? `${g.status} · ${g.role}${g.evidence?.[0] ? ` · ${g.evidence[0]}` : ""}` : "Not mapped (uncommon)"}</div>
    </div>
  );
  return (
    <Tooltip content={tip} side={data.slot % 2 ? "bottom" : "top"}>
      <div
        className={cn(
          "flex h-8 w-[252px] cursor-grab items-center gap-2 rounded-md border bg-surface px-2.5 text-[13px] active:cursor-grabbing",
          data.picked ? "border-indigo ring-2 ring-indigo/40" : "border-line-strong",
          data.dim && "opacity-35", data.hit && "ring-2 ring-gold-fill",
        )}
        style={{ boxShadow: `inset 3px 0 0 ${LINK_COLOR[cls]}` }}
      >
        <Handle type="target" position={Position.Left} id="l" />
        <span className="flex w-4 justify-center text-muted">{data.needsFile && !g?.mapping_file ? <ArrowLeftRight className="size-3.5 text-crimson" aria-label="Needs a mapping file" /> : g ? ROLE_ICON[g.role] : null}</span>
        <span className="min-w-0 flex-1 truncate font-medium">{data.field}</span>
        <span className="text-xs text-muted">{p?.dtype}</span>
        <Handle type="source" position={Position.Right} id="r" />
      </div>
    </Tooltip>
  );
});
FieldNode.displayName = "FieldNode";

const HeaderNode = memo(({ data }: NodeProps<Node<HeaderData>>) => (
  <div className="w-[252px]">
    <div className="text-[15px] font-semibold">{data.source}</div>
    <div className="text-xs text-muted num">{formatNumber(data.records)} records · {data.fields} fields</div>
  </div>
));
HeaderNode.displayName = "HeaderNode";

const nodeTypes = { field: FieldNode, header: HeaderNode };
const colX = (k: number) => k * (COL_W + GAP);

export interface CanvasProps {
  panels: FieldPanel[]; mapping: Mapping; meta: FieldMeta; needsFile: Set<string>; search: string;
  onLink: (a: FieldRef, b: FieldRef) => void; onSwap: (panel: FieldPanel, from: number, to: number) => void;
}

function Canvas({ panels, mapping, meta, needsFile, search, onLink, onSwap }: CanvasProps) {
  const [picked, setPicked] = useState<FieldRef | null>(null);
  const q = search.trim().toLowerCase();
  const slots = useMemo(() => panels.map((p) => slotsFor(mapping, p)), [panels, mapping]);
  const groupOf = useMemo(() => {
    const m = new Map<string, MappingGroup>();
    mapping.groups.forEach((g) => Object.entries(g.members).forEach(([sid, f]) => m.set(`${sid}|${f}`, g)));
    return m;
  }, [mapping]);

  const layout = useMemo<Node[]>(() => panels.flatMap((p, k) => [
    { id: `h:${p.source_id}`, type: "header", position: { x: colX(k), y: 0 }, data: { source: p.source, records: p.records, fields: p.fields.length }, draggable: false, selectable: false, connectable: false },
    ...slots[k].map((f, i): Node<FieldData> => {
      const g = f ? groupOf.get(`${p.source_id}|${f}`) : undefined;
      return {
        id: f ? `f:${p.source_id}:${f}` : `e:${p.source_id}:${i}`, type: "field", position: { x: colX(k), y: TOP + i * ROW_H },
        draggable: !!f, connectable: !!f,
        data: {
          sid: p.source_id, source: p.source, field: f, slot: i, profile: f ? meta[`${p.source_id}|${f}`] : undefined, group: g,
          needsFile: !!g && needsFile.has(g.id), picked: !!f && picked?.sid === p.source_id && picked.field === f,
          dim: !!q && !!f && !f.toLowerCase().includes(q), hit: !!q && !!f && f.toLowerCase().includes(q),
        },
      };
    }),
  ]), [panels, slots, groupOf, meta, needsFile, picked, q]);

  const [nodes, setNodes, onNodesChangeBase] = useNodesState<Node>(layout);
  useEffect(() => setNodes(layout), [layout, setNodes]);

  // Fields only move vertically inside their own source's column.
  const onNodesChange = useCallback((changes: NodeChange<Node>[]) => {
    onNodesChangeBase(changes.map((c) => {
      if (c.type !== "position" || !c.position) return c;
      const k = panels.findIndex((p) => c.id.startsWith(`f:${p.source_id}:`));
      return { ...c, position: { x: colX(Math.max(0, k)), y: Math.max(TOP, c.position.y) } };
    }));
  }, [onNodesChangeBase, panels]);

  const edges = useMemo<Edge[]>(() => mapping.groups.flatMap((g) => {
    const chain = panels.filter((p) => g.members[p.source_id]);
    const color = LINK_COLOR[groupClass(g)];
    return chain.slice(0, -1).map((p, k) => ({
      id: `${g.id}:${k}`, source: `f:${p.source_id}:${g.members[p.source_id]}`, sourceHandle: "r",
      target: `f:${chain[k + 1].source_id}:${g.members[chain[k + 1].source_id]}`, targetHandle: "l",
      style: { stroke: color, strokeWidth: 2, strokeDasharray: g.status === "common" || g.role === "reconcile" ? undefined : "5 4" },
      markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
      ariaLabel: `${g.name}: ${p.source}.${g.members[p.source_id]} to ${chain[k + 1].source}.${g.members[chain[k + 1].source_id]}`,
    }));
  }), [mapping, panels]);

  const ref = (id: string): FieldRef | null => {
    const m = /^f:([^:]+):(.*)$/.exec(id);
    return m ? { sid: m[1], field: m[2] } : null;
  };

  const onConnect = useCallback((c: Connection) => {
    const a = ref(c.source), b = ref(c.target);
    if (a && b && a.sid !== b.sid) onLink(a, b);
  }, [onLink]);

  const height = TOP + Math.max(...slots.map((s) => s.length)) * ROW_H + 24;
  const width = panels.length * (COL_W + GAP) - GAP + 24;
  return (
    <div className="w-full overflow-x-auto scrollbar-thin">
    <div style={{ height, width }}>
      <ReactFlow
        nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodesChange={onNodesChange} onConnect={onConnect}
        connectionMode={ConnectionMode.Loose} defaultViewport={{ x: 12, y: 0, zoom: 1 }} minZoom={1} maxZoom={1}
        zoomOnScroll={false} panOnScroll={false} panOnDrag={false} zoomOnDoubleClick={false} preventScrolling={false}
        nodesFocusable edgesFocusable={false} elementsSelectable={false} proOptions={{ hideAttribution: true }}
        onNodeClick={(_, n) => {
          const r = ref(n.id);
          if (!r) return;
          if (!picked) setPicked(r);
          else if (picked.sid === r.sid) setPicked(picked.field === r.field ? null : r);
          else { onLink(picked, r); setPicked(null); }
        }}
        onNodeDragStop={(_, n) => {
          const d = n.data as FieldData;
          const panel = panels.find((p) => p.source_id === d.sid);
          if (!panel || !d.field) return;
          const to = Math.max(0, Math.min(slots[panels.indexOf(panel)].length - 1, Math.round((n.position.y - TOP) / ROW_H)));
          if (to !== d.slot) onSwap(panel, d.slot, to); else setNodes(layout);
        }}
        connectionLineStyle={{ stroke: "var(--indigo)", strokeWidth: 2, strokeDasharray: "4 3" }}
      >
      </ReactFlow>
    </div>
    </div>
  );
}

export function MappingCanvas(props: CanvasProps) {
  return <ReactFlowProvider><Canvas {...props} /></ReactFlowProvider>;
}
