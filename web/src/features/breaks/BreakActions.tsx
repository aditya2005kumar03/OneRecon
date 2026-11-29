import { Check, ExternalLink, PencilLine, Send, Undo2 } from "lucide-react";
import { useState } from "react";
import { Notice } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Field } from "@/components/ui/field";
import { Input, Select, Textarea } from "@/components/ui/input";
import { useAct } from "@/hooks/queries";
import { api } from "@/lib/api";
import { formatDate, humanize } from "@/lib/format";
import type { BreakDetail, Role } from "@/lib/types";

/** Maker-checker controls. Investigators submit causes for OPEN/REJECTED breaks; approvers decide SUBMITTED ones. */
export function BreakActions({ b, role, onDone }: { b: BreakDetail; role: Role; onDone: () => void }) {
  const act = useAct();
  const cats = b.resolution_categories ?? [];
  const suggested = b.learned_suggestion?.category || b.suggested_category || cats[0] || "";
  const [category, setCategory] = useState(cats.includes(suggested) ? suggested : cats[0] ?? "");
  const [cause, setCause] = useState("");
  const [comment, setComment] = useState("");
  const [error, setError] = useState("");
  const canSubmit = role === "investigator" && (b.status === "OPEN" || b.status === "REJECTED");
  const canDecide = role === "approver" && b.status === "SUBMITTED";

  async function submit(action: "accept_ai" | "override") {
    if (action === "override" && cause.trim().length < 5) { setError("Write the cause in at least 5 characters to override the AI."); return; }
    const ok = await act(() => api.post(`/api/breaks/${b.id}/submit`, { action, cause, category, comment }), "Cause submitted for approval");
    if (ok) onDone();
  }
  async function decide(decision: "approve" | "reject") {
    if (decision === "reject" && !comment.trim()) { setError("Add a comment to reject, so the investigator knows what to fix."); return; }
    const ok = await act(() => api.post(`/api/breaks/${b.id}/decision`, { decision, comment }), decision === "approve" ? "Break approved" : "Break sent back to the investigator");
    if (ok) onDone();
  }
  async function ticket() {
    const t = await act(() => api.post<{ ref: string; system: string }>(`/api/breaks/${b.id}/ticket`, { system: "" }), (t) => `Ticket ${t.ref} created in ${t.system}`);
    if (t) onDone();
  }

  return (
    <Card>
      <CardHeader title="Decision" description="Investigators (makers) explain the break; approvers (checkers) authorise the explanation." />
      <CardBody className="flex flex-col gap-4">
        {b.resolution_cause && (
          <Notice tone="indigo">
            <div className="text-xs text-muted">Submitted cause · {humanize(b.cause_source ?? "")} · by {b.submitted_by}{b.submitted_at ? `, ${formatDate(b.submitted_at)}` : ""}</div>
            <div className="mt-1">{b.resolution_cause}</div>
            <div className="mt-1 text-xs text-muted">Category: {b.resolution_category}</div>
            {b.proposed_link && b.status === "SUBMITTED" && (
              <div className="mt-2 text-[13px]"><div className="num font-medium">Links {b.proposed_link.source_key} in {b.proposed_link.source} to {b.proposed_link.anchor_key}</div><div className="text-xs text-muted">Approving remembers the link for later runs and closes the other record's break.</div></div>
            )}
          </Notice>
        )}
        {b.decided_by && (
          <p className="text-sm">{b.status === "APPROVED" ? "Approved" : "Sent back"} by {b.decided_by}, {formatDate(b.decided_at)}{b.approver_comment ? `: “${b.approver_comment}”` : ""}</p>
        )}

        {canSubmit && <>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Resolution category">
              <Select value={category} onChange={(e) => setCategory(e.target.value)} className="w-full">{cats.map((c) => <option key={c} value={c}>{c}</option>)}</Select>
            </Field>
            <Field label="Comment" hint="Optional. Kept with the submission."><Input value={comment} onChange={(e) => setComment(e.target.value)} /></Field>
          </div>
          <Field label="Your own cause" hint="Only needed if you disagree with the AI root cause.">
            <Textarea value={cause} onChange={(e) => { setCause(e.target.value); setError(""); }} placeholder="Explain what caused the break" />
          </Field>
          {error && <p role="alert" className="text-sm text-crimson">{error}</p>}
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" onClick={() => submit("accept_ai")}><Send />Keep AI cause and submit</Button>
            <Button onClick={() => submit("override")}><PencilLine />Override and submit</Button>
          </div>
        </>}

        {canDecide && <>
          <Field label="Comment" hint="Required to reject.">
            <Textarea value={comment} onChange={(e) => { setComment(e.target.value); setError(""); }} />
          </Field>
          {error && <p role="alert" className="text-sm text-crimson">{error}</p>}
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" onClick={() => decide("approve")}><Check />Approve</Button>
            <Button variant="danger" onClick={() => decide("reject")}><Undo2 />Reject</Button>
          </div>
        </>}

        {!canSubmit && !canDecide && b.status !== "APPROVED" && (
          <p className="text-[13px] text-muted">
            {b.status === "LINKED" ? "This roll-up variance is fully explained by transaction breaks. Resolve those breaks instead."
              : role === "investigator" ? "Waiting for an approver."
              : "An investigator must submit the cause before it can be approved."}
          </p>
        )}
        {b.status !== "APPROVED" && b.status !== "LINKED" && (
          <div><Button size="sm" variant="ghost" onClick={ticket}><ExternalLink />Create a Jira or ServiceNow ticket</Button></div>
        )}
      </CardBody>
    </Card>
  );
}
