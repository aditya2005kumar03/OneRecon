import { useState } from "react";
import { useNavigate } from "react-router";
import { Button } from "@/components/ui/button";
import { Card, CardBody } from "@/components/ui/card";
import { Field } from "@/components/ui/field";
import { Input, Textarea } from "@/components/ui/input";
import { useAct } from "@/hooks/queries";
import { api } from "@/lib/api";
import type { WorkflowDetail } from "@/lib/types";

export function DetailsStep({ wf }: { wf: WorkflowDetail }) {
  const [name, setName] = useState(wf.name);
  const [period, setPeriod] = useState(wf.period ?? "");
  const [description, setDescription] = useState(wf.description ?? "");
  const [error, setError] = useState("");
  const act = useAct();
  const navigate = useNavigate();
  async function save() {
    if (!name.trim()) { setError("Give the workflow a name."); return; }
    const ok = await act(() => api.patch(`/api/workflows/${wf.id}`, { name: name.trim(), period: period.trim(), description }), "Details saved");
    if (ok) navigate(`/workflows/${wf.id}/sources`);
  }
  return (
    <Card className="max-w-2xl">
      <CardBody className="flex flex-col gap-4 pt-5">
        <Field label="Name" error={error}><Input value={name} onChange={(e) => { setName(e.target.value); setError(""); }} /></Field>
        <Field label="Reconciliation period" hint="YYYY-MM. Optional."><Input value={period} onChange={(e) => setPeriod(e.target.value)} placeholder="2026-08" /></Field>
        <Field label="Description"><Textarea value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
        <div><Button variant="primary" onClick={save}>Save and continue</Button></div>
      </CardBody>
    </Card>
  );
}
