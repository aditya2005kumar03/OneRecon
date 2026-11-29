import { useState } from "react";
import { useNavigate } from "react-router";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, Textarea } from "@/components/ui/input";
import { useAct } from "@/hooks/queries";
import { api } from "@/lib/api";
import type { Workflow } from "@/lib/types";

export function NewWorkflowDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const [name, setName] = useState("");
  const [period, setPeriod] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState("");
  const act = useAct();
  const navigate = useNavigate();

  async function create() {
    if (!name.trim()) { setError("Give the workflow a name."); return; }
    if (period.trim() && !/^\d{4}-\d{2}$/.test(period.trim())) { setError("Write the period as YYYY-MM, for example 2026-08."); return; }
    const wf = await act(() => api.post<Workflow>("/api/workflows", { name: name.trim(), period: period.trim() || null, description }), "Workflow created");
    if (wf) { onOpenChange(false); setName(""); setPeriod(""); setDescription(""); navigate(`/workflows/${wf.id}/sources`); }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="New workflow"
      description="Next you'll add at least two data sources, review validation, map fields, then set rules and delivery."
      footer={<><Button onClick={() => onOpenChange(false)}>Cancel</Button><Button variant="primary" onClick={create}>Create workflow</Button></>}>
      <div className="flex flex-col gap-4">
        <Field label="Name" error={error && !name.trim() ? error : undefined}>
          <Input value={name} onChange={(e) => { setName(e.target.value); setError(""); }} placeholder="GL vs MA vs FA, August 2026" autoFocus />
        </Field>
        <Field label="Reconciliation period" hint="Optional. Records dated outside it are flagged as cut-off breaks."
          error={error && name.trim() ? error : undefined}>
          <Input value={period} onChange={(e) => { setPeriod(e.target.value); setError(""); }} placeholder="2026-08" />
        </Field>
        <Field label="Description" hint="Optional. Purpose and scope.">
          <Textarea value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
      </div>
    </Dialog>
  );
}
