import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { CheckField, Field } from "@/components/ui/field";
import { Checkbox, Input, Textarea } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useAct, useRules } from "@/hooks/queries";
import { api } from "@/lib/api";
import type { WorkflowDetail } from "@/lib/types";
import { MatchingSettings, matchingError, matchingForm, matchingPayload } from "./MatchingSettings";

type TolKey = "amount_abs" | "amount_pct" | "date_days" | "aggregate_pct" | "aggregate_abs";
const TOLS: [TolKey, string, string, number][] = [
  ["amount_abs", "Amount tolerance (absolute)", "Differences up to this amount are not breaks.", 0.01],
  ["amount_pct", "Amount tolerance (%)", "Relative tolerance; the larger of the two applies.", 0.1],
  ["date_days", "Date tolerance (days)", "Dates this close count as matching.", 0],
  ["aggregate_pct", "Total variance threshold (%)", "For monetary totals and roll-ups.", 0.1],
  ["aggregate_abs", "Total variance tolerance (absolute)", "For monetary totals and roll-ups.", 1],
];

export function RulesStep({ wf }: { wf: WorkflowDetail }) {
  const rules = useRules();
  const fxRef = useQuery({ queryKey: ["fx"], queryFn: () => api.get<{ rates: Record<string, number> }>("/api/reference/fx") });
  const c = wf.config ?? {};
  const [tol, setTol] = useState<Record<TolKey, string>>(() =>
    Object.fromEntries(TOLS.map(([k, , , d]) => [k, String(c.tolerances?.[k] ?? d)])) as Record<TolKey, string>);
  const [cap, setCap] = useState(String(c.materiality_cap ?? 1000000));
  const [deadline, setDeadline] = useState(c.close_deadline ?? "");
  const [applyAll, setApplyAll] = useState(c.rules?.apply_all !== false);
  const [codes, setCodes] = useState<Set<string>>(new Set(c.rules?.codes ?? []));
  const [dims, setDims] = useState<Set<string>>(new Set(c.extra_dimensions ?? []));
  const [fxOn, setFxOn] = useState(!!c.fx?.enabled);
  const [fxText, setFxText] = useState<string | null>(c.fx?.rates ? JSON.stringify(c.fx.rates, null, 1) : null);
  const [recipients, setRecipients] = useState(c.alerts?.recipients ?? "");
  const [matching, setMatching] = useState(() => matchingForm(c.matching));
  const [error, setError] = useState("");
  const act = useAct();
  const navigate = useNavigate();
  const groups = (c.mapping?.groups ?? []).filter((g) => !["key", "reconcile", "dimension"].includes(g.role));
  const fxValue = fxText ?? (fxRef.data ? JSON.stringify(fxRef.data.rates, null, 1) : "{}");

  async function save() {
    let rates: Record<string, number>;
    try { rates = JSON.parse(fxValue || "{}"); } catch { setError("The FX rates aren't valid JSON. Use the form {\"EUR\": 1.08}."); return; }
    for (const [k, label] of TOLS) if (Number.isNaN(Number(tol[k])) || Number(tol[k]) < 0) { setError(`${label} must be a number of 0 or more.`); return; }
    const mErr = matchingError(matching);
    if (mErr) { setError(mErr); return; }
    const ok = await act(() => api.patch(`/api/workflows/${wf.id}`, {
      tolerances: Object.fromEntries(TOLS.map(([k]) => [k, Number(tol[k])])),
      materiality_cap: Number(cap), close_deadline: deadline || "", extra_dimensions: [...dims],
      rules: { apply_all: applyAll, codes: [...codes] }, fx: { enabled: fxOn, base: "USD", rates }, alerts: { recipients },
      matching: matchingPayload(matching),
    }), "Rules and tolerances saved");
    if (ok) navigate(`/workflows/${wf.id}/outbound`);
  }

  return (
    <>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader title="Tolerances and thresholds" />
          <CardBody className="flex flex-col gap-4">
            <div className="grid gap-4 sm:grid-cols-2">
              {TOLS.map(([k, label, hint]) => (
                <Field key={k} label={label} hint={hint}><Input type="number" min={0} step="any" value={tol[k]} onChange={(e) => setTol({ ...tol, [k]: e.target.value })} /></Field>
              ))}
              <Field label="Materiality cap" hint="Breaks at or above this amount score maximum materiality."><Input type="number" min={0} value={cap} onChange={(e) => setCap(e.target.value)} /></Field>
            </div>
            <Field label="Close deadline" hint="Priority rises as the deadline approaches."><Input type="date" value={deadline} onChange={(e) => setDeadline(e.target.value)} className="max-w-xs" /></Field>
            <div>
              <div className="mb-2 text-[13px] font-medium">Extra roll-up dimensions</div>
              {groups.length ? (
                <div className="flex flex-wrap gap-x-5 gap-y-2">
                  {groups.map((g) => (
                    <CheckField key={g.id} label={g.name}>
                      <Checkbox checked={dims.has(g.id)} onChange={(e) => { const n = new Set(dims); if (e.target.checked) n.add(g.id); else n.delete(g.id); setDims(n); }} />
                    </CheckField>
                  ))}
                </div>
              ) : <p className="text-[13px] text-muted">Map the fields first; mapped attributes can then be used as roll-up dimensions.</p>}
            </div>
            <CheckField label="Convert materiality to USD" hint="Uses the reference FX rates below for scoring only. Amounts are still compared in their booked currency.">
              <Checkbox checked={fxOn} onChange={(e) => setFxOn(e.target.checked)} />
            </CheckField>
            {fxOn && <Field label="FX rates to USD (JSON)"><Textarea className="min-h-28 font-mono text-xs" value={fxValue} onChange={(e) => setFxText(e.target.value)} /></Field>}
            <Field label="Critical-break alert recipients" hint="Comma-separated e-mail addresses."><Input value={recipients} onChange={(e) => setRecipients(e.target.value)} placeholder="controller@bank.com, recon-team@bank.com" /></Field>
          </CardBody>
        </Card>
        <Card>
          <CardHeader title="Business rules checked at loading" actions={<Link to="/rules" className="text-[13px]">Manage rules</Link>} />
          <CardBody className="pb-3">
            <CheckField label="Apply every active rule"><Checkbox checked={applyAll} onChange={(e) => setApplyAll(e.target.checked)} /></CheckField>
          </CardBody>
          <div className="max-h-[520px] overflow-y-auto">
            <Table>
              <THead><TR><TH><span className="sr-only">Selected</span></TH><TH>Code</TH><TH>Field</TH><TH>Type</TH><TH>Rule</TH><TH>State</TH></TR></THead>
              <TBody>{(rules.data ?? []).map((r) => (
                <TR key={r.code} className={applyAll ? "opacity-70" : undefined}>
                  <TD><Checkbox disabled={applyAll} aria-label={`Apply ${r.code}`} checked={applyAll ? r.active : codes.has(r.code)}
                    onChange={(e) => { const n = new Set(codes); if (e.target.checked) n.add(r.code); else n.delete(r.code); setCodes(n); }} /></TD>
                  <TD className="font-medium">{r.code}</TD><TD>{r.field}</TD><TD><Badge>{r.rule_type}</Badge></TD>
                  <TD className="text-[13px]">{r.message || r.param}</TD>
                  <TD>{r.active ? <Badge tone="teal">Active</Badge> : <Badge>Off</Badge>}</TD>
                </TR>
              ))}</TBody>
            </Table>
          </div>
        </Card>
      </div>
      <div className="mt-4 grid gap-4 xl:grid-cols-2"><MatchingSettings value={matching} onChange={(v) => { setMatching(v); setError(""); }} /></div>
      {error && <p role="alert" className="mt-4 text-sm text-crimson">{error}</p>}
      <div className="mt-4"><Button variant="primary" onClick={save}>Save and continue</Button></div>
    </>
  );
}
