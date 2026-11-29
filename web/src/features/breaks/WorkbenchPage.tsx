import { useState } from "react";
import { PageHeader } from "@/components/page";
import { Card, CardBody } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { useUser } from "@/features/auth/AuthProvider";
import { useWorkflows } from "@/hooks/queries";
import { BreakTable } from "./BreakTable";

export default function WorkbenchPage() {
  const user = useUser();
  const isApprover = user.role === "approver";
  const wfs = useWorkflows();
  const [wf, setWf] = useState("");
  return (
    <>
      <PageHeader
        title={isApprover ? "Approval queue" : "Investigation queue"}
        description={isApprover
          ? "Authorise investigators' explanations one by one, in bulk, or by uploading a decisions file."
          : "Explain each break: keep the AI root cause or write your own, then submit it for approval."}
        actions={
          <label className="flex items-center gap-2 text-[13px] text-muted">Workflow
            <Select value={wf} onChange={(e) => setWf(e.target.value)}>
              <option value="">All workflows</option>{wfs.data?.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </Select>
          </label>
        }
      />
      <Card><CardBody className="pt-3">
        <BreakTable key={`${wf}-${user.role}`} base="/api/breaks" workflowId={wf ? Number(wf) : undefined} showWorkflow
          defaults={{ status: isApprover ? "SUBMITTED" : "OPEN,REJECTED", level: "transaction" }} />
      </CardBody></Card>
    </>
  );
}
