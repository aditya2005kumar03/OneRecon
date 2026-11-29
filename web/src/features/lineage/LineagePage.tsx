import { useQuery } from "@tanstack/react-query";
import { Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Search } from "lucide-react";
import { memo, useMemo, useState } from "react";
import { useParams } from "react-router";
import { ErrorNotice, PageHeader } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { PageLoading } from "@/components/ui/spinner";
import { useWorkflow } from "@/hooks/queries";
import { api, errorMessage } from "@/lib/api";
import type { GraphNode, TransactionLineage as TL, WorkflowLineage } from "@/lib/types";
import { TransactionLineage } from "./TransactionLineage";

const COLUMN: Record<string, number> = { source: 0, field: 1, mapping_file: 2, group: 2, recon: 3, outbound: 4 };
const COLUMN_TITLE = ["Sources", "Fields", "Mapped groups", "Reconciliation", "Delivery"];
const TYPE_COLOR: Record<string, string> = {
  source: "var(--navy-hover)", field: "var(--chart-5)", group: "var(--teal)", mapping_file: "var(--gold-fill)", recon: "var(--indigo)", outbound: "var(--teal)",
};
const STATUS_COLOR: Record<string, string> = { common: "var(--teal)", potential: "var(--indigo)", uncommon: "var(--crimson)" };
const W = 210, GAP = 70, ROW = 54, TOP = 36;

const LineageNode = memo(({ data }: NodeProps<Node<GraphNode & Record<string, unknown>>>) => {
  const color = data.type === "group" && data.status ? STATUS_COLOR[data.status] ?? TYPE_COLOR.group : TYPE_COLOR[data.type] ?? "var(--muted)";
  return (
    <div className="w-[210px] rounded-md border border-line-strong bg-surface px-3 py-1.5" style={{ boxShadow: `inset 3px 0 0 ${color}` }} title={`${data.label}: ${data.detail ?? data.type}`}>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <div className="truncate text-[13px] font-medium">{data.label}</div>
      <div className="truncate text-[11px] text-muted">{data.detail ?? data.type}</div>
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
});
LineageNode.displayName = "LineageNode";
const ColumnTitle = memo(({ data }: NodeProps<Node<{ title: string }>>) => <div className="w-[210px] text-xs font-medium text-muted">{data.title}</div>);
ColumnTitle.displayName = "ColumnTitle";
const nodeTypes = { lineage: LineageNode, title: ColumnTitle };

function WorkflowGraph({ g }: { g: WorkflowLineage }) {
  const { nodes, edges, height, width } = useMemo(() => {
    const cols: GraphNode[][] = [[], [], [], [], []];
    const sourceName = Object.fromEntries(g.nodes.filter((n) => n.type === "source").map((n) => [n.id.replace(/^src:/, ""), n.label]));
    g.nodes.forEach((n) => {
      const m = n.type === "field" ? /^fld:([^:]+):/.exec(n.id) : null;
      cols[COLUMN[n.type] ?? 1].push(m ? { ...n, detail: `from ${sourceName[m[1]] ?? "source"}` } : n);
    });
    const tallest = Math.max(...cols.map((c) => c.length));
    const nodes: Node[] = COLUMN_TITLE.map((t, k) => ({ id: `title:${k}`, type: "title", position: { x: k * (W + GAP), y: 0 }, data: { title: t }, draggable: false, selectable: false }));
    cols.forEach((c, k) => c.forEach((n, i) => nodes.push({
      id: n.id, type: "lineage", data: n as unknown as Record<string, unknown>, draggable: false,
      position: { x: k * (W + GAP), y: TOP + ((tallest - c.length) * ROW) / 2 + i * ROW },
    })));
    const edges: Edge[] = g.edges.map((e, i) => {
      const color = (e.status && STATUS_COLOR[e.status]) || "var(--border-strong)";
      return { id: `e${i}`, source: e.from, target: e.to, style: { stroke: color, strokeWidth: 1.5, strokeDasharray: e.status && e.status !== "common" ? "5 4" : undefined },
        markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 } };
    });
    return { nodes, edges, height: TOP + tallest * ROW + 16, width: 5 * (W + GAP) - GAP + 8 };
  }, [g]);
  return (
    <div className="w-full overflow-x-auto scrollbar-thin">
      <div style={{ height, width }}>
      <ReactFlowProvider>
        <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} defaultViewport={{ x: 4, y: 0, zoom: 1 }}
          zoomOnScroll={false} panOnScroll={false} panOnDrag={false} zoomOnDoubleClick={false} preventScrolling={false}
          nodesConnectable={false} elementsSelectable={false} proOptions={{ hideAttribution: true }} />
      </ReactFlowProvider>
      </div>
    </div>
  );
}

export default function LineagePage() {
  const id = Number(useParams().id);
  const wf = useWorkflow(id);
  const graph = useQuery({ queryKey: ["wf-lineage", id], queryFn: () => api.get<WorkflowLineage>(`/api/workflows/${id}/lineage`) });
  const [key, setKey] = useState("");
  const [trace, setTrace] = useState<TL | null>(null);
  const [error, setError] = useState("");
  if (wf.error || graph.error) return <ErrorNotice error={wf.error ?? graph.error} />;
  if (!wf.data || !graph.data) return <PageLoading label="Loading lineage" />;
  const last = wf.data.run_history.find((r) => r.status === "success");

  async function go() {
    setError("");
    if (!last) { setError("Run the workflow first; tracing uses the latest successful run."); return; }
    if (!key.trim()) { setError("Enter a transaction key."); return; }
    try { setTrace(await api.get<TL>(`/api/runs/${last.id}/lineage/${encodeURIComponent(key.trim())}`)); }
    catch (e) { setTrace(null); setError(errorMessage(e)); }
  }

  return (
    <>
      <PageHeader crumbs={[{ label: "Dashboard", to: "/" }, { label: wf.data.name, to: `/workflows/${id}` }, { label: "Lineage" }]}
        title="Lineage" description="How the inputs connect: sources, their fields, the mapped groups and mapping files, the reconciliation and where the results go." />
      <Card className="mb-6"><CardBody className="pt-5"><WorkflowGraph g={graph.data} /></CardBody></Card>
      <Card>
        <CardHeader title="Trace a transaction across systems" description={last ? `Uses run #${last.run_no}.` : "Available after the first successful run."} />
        <CardBody>
          <form className="mb-4 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); void go(); }}>
            <Input value={key} onChange={(e) => setKey(e.target.value)} placeholder="C154539CE5BD5197" className="w-80" aria-label="Transaction key" />
            <Button type="submit" variant="primary"><Search />Trace</Button>
          </form>
          {error && <p role="alert" className="mb-3 text-sm text-crimson">{error}</p>}
          {trace && <TransactionLineage data={trace} />}
        </CardBody>
      </Card>
    </>
  );
}
