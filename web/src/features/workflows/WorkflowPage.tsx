import { GitBranch, Play } from "lucide-react";
import { lazy, Suspense } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ErrorNotice, PageHeader } from "@/components/page";
import { StatusBadge } from "@/components/status";
import { Button } from "@/components/ui/button";
import { PageLoading } from "@/components/ui/spinner";
import { SegmentTabs } from "@/components/ui/tabs";
import { useWorkflow } from "@/hooks/queries";
import { useRunWorkflow } from "./actions";
import { DetailsStep } from "./DetailsStep";
import { HistoryStep } from "./HistoryStep";
import { OutboundStep } from "./OutboundStep";
import { PipelineStrip } from "./PipelineStrip";
import { RulesStep } from "./RulesStep";
import { RunStep } from "./RunStep";
import { SourcesStep } from "@/features/sources/SourcesStep";

const MappingStep = lazy(() => import("@/features/mapping/MappingStep"));

const STEPS = [
  ["details", "Details"], ["sources", "Data sources"], ["mapping", "Field mapping"], ["rules", "Rules and tolerances"],
  ["outbound", "Delivery"], ["run", "Review and run"], ["history", "Run history"],
] as const;
type Step = (typeof STEPS)[number][0];

export default function WorkflowPage() {
  const id = Number(useParams().id);
  const step = (useParams().step ?? "details") as Step;
  const navigate = useNavigate();
  const run = useRunWorkflow();
  const { data: wf, error } = useWorkflow(id);
  if (error) return <ErrorNotice error={error} />;
  if (!wf) return <PageLoading label="Loading workflow" />;
  const busy = wf.status === "running" || wf.last_run?.status === "running" || wf.last_run?.status === "queued";

  return (
    <>
      <PageHeader
        crumbs={[{ label: "Dashboard", to: "/" }, { label: "Workflow" }]}
        title={<>{wf.name} <StatusBadge status={wf.status} /></>}
        description={[wf.period ? `Period ${wf.period}` : "No period set", wf.description].filter(Boolean).join(" · ")}
        actions={<>
          <Button asChild><Link to={`/workflows/${id}/lineage`} className="no-underline hover:no-underline"><GitBranch />Lineage</Link></Button>
          {wf.last_run && <Button asChild><Link to={`/runs/${wf.last_run.id}`} className="no-underline hover:no-underline">Last run #{wf.last_run.run_no}</Link></Button>}
          <Button variant="primary" disabled={busy} onClick={() => run(id)}><Play />{busy ? "Running…" : "Run reconciliation"}</Button>
        </>}
      />
      <PipelineStrip wf={wf} step={step} />
      <SegmentTabs label="Workflow steps" value={step} options={STEPS.map(([k, l]) => [k, l])} onChange={(s) => navigate(`/workflows/${id}/${s}`)} />
      <div className="mt-6">
        {step === "details" && <DetailsStep wf={wf} />}
        {step === "sources" && <SourcesStep wf={wf} />}
        {step === "mapping" && <Suspense fallback={<PageLoading label="Loading field mapping" />}><MappingStep wf={wf} /></Suspense>}
        {step === "rules" && <RulesStep wf={wf} />}
        {step === "outbound" && <OutboundStep wf={wf} />}
        {step === "run" && <RunStep wf={wf} />}
        {step === "history" && <HistoryStep wf={wf} />}
      </div>
    </>
  );
}
