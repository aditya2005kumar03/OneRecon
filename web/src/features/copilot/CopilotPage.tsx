import { Send, Sparkles } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Disclaimer, EmptyState, PageHeader } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { useUser } from "@/features/auth/AuthProvider";
import { BreakSheet } from "@/features/breaks/BreakSheet";
import { useWorkflows } from "@/hooks/queries";
import { api, errorMessage } from "@/lib/api";
import type { CopilotAnswer } from "@/lib/types";

type Msg = { who: "me"; text: string } | { who: "bot"; answer: CopilotAnswer } | { who: "error"; text: string };
const STARTERS = ["Why does MA not match GL?", "How many critical breaks are open?", "What should we fix first?", "Forecast breaks for next period"];
let saved: Msg[] = []; // kept for the session while navigating between pages

/** Tiny safe renderer for the copilot's markdown subset: **bold**, bullet lists, line breaks. */
function Markdown({ text }: { text: string }) {
  const out: ReactNode[] = [];
  let list: string[] = [];
  const inline = (s: string) => s.split(/(\*\*[^*]+\*\*)/g).map((p, i) => (p.startsWith("**") && p.endsWith("**") ? <b key={i} className="font-semibold">{p.slice(2, -2)}</b> : p));
  const flush = () => { if (list.length) { out.push(<ul key={out.length} className="my-1 list-disc pl-5">{list.map((l, i) => <li key={i}>{inline(l)}</li>)}</ul>); list = []; } };
  text.split("\n").forEach((line) => {
    const m = /^\s*(?:[-*]|\d+\.)\s+(.*)$/.exec(line);
    if (m) { list.push(m[1]); return; }
    flush();
    out.push(line.trim() ? <p key={out.length}>{inline(line)}</p> : <div key={out.length} className="h-1.5" />);
  });
  flush();
  return <div className="flex flex-col gap-1">{out}</div>;
}

export default function CopilotPage() {
  const user = useUser();
  const wfs = useWorkflows();
  const runnable = (wfs.data ?? []).filter((w) => w.last_run);
  const [wf, setWf] = useState("");
  const [msgs, setMsgs] = useState<Msg[]>(saved);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [suggestions, setSuggestions] = useState<string[]>(saved.length ? [] : STARTERS);
  const [openBreak, setOpenBreak] = useState<number | null>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { saved = msgs; end.current?.scrollIntoView({ block: "nearest" }); }, [msgs]);
  if (user.role !== "investigator") return <EmptyState title="The AI copilot is for investigators" body="Approvers decide on submitted explanations in the approval queue." />;

  async function ask(q: string) {
    if (!q.trim() || busy) return;
    setMsgs((m) => [...m, { who: "me", text: q }]); setInput(""); setBusy(true);
    try {
      const target = wf || String(runnable[0]?.id ?? "");
      const r = await api.post<CopilotAnswer>("/api/copilot", { question: q, workflow_id: target ? Number(target) : null });
      setMsgs((m) => [...m, { who: "bot", answer: r }]); setSuggestions(r.suggestions ?? []);
    } catch (e) {
      setMsgs((m) => [...m, { who: "error", text: errorMessage(e) }]);
    } finally { setBusy(false); }
  }

  return (
    <>
      <PageHeader title="AI copilot" description="Ask about your reconciliation results in plain language. Answers come from the run's breaks, not from guesses."
        actions={<label className="flex items-center gap-2 text-[13px] text-muted">Workflow
          <Select value={wf} onChange={(e) => setWf(e.target.value)}>{runnable.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</Select></label>} />
      <Card className="flex min-h-[60vh] flex-col">
        <div className="flex-1 overflow-y-auto px-5 py-5" aria-live="polite">
          {!runnable.length && <EmptyState title="Run a workflow first" body="The copilot answers questions about a workflow's latest run." />}
          {runnable.length > 0 && !msgs.length && (
            <div className="flex items-start gap-3 text-sm text-muted"><Sparkles className="mt-0.5 size-4 text-indigo" aria-hidden />Pick a question below or type your own. For example: which system causes most breaks, or what to fix first.</div>
          )}
          <div className="flex flex-col gap-4">
            {msgs.map((m, i) => m.who === "me" ? (
              <div key={i} className="ml-auto max-w-[70%] rounded-lg bg-navy px-4 py-2.5 text-sm text-navy-fg">{m.text}</div>
            ) : m.who === "error" ? (
              <div key={i} role="alert" className="max-w-[80%] rounded-lg border border-crimson/40 bg-crimson-soft px-4 py-2.5 text-sm text-crimson">{m.text}</div>
            ) : (
              <div key={i} className="max-w-[85%] rounded-lg border border-line bg-subtle/50 px-4 py-3 text-sm">
                <Markdown text={m.answer.answer} />
                {!!m.answer.breaks?.length && (
                  <div className="mt-3 flex flex-wrap gap-1.5">{m.answer.breaks.map((b) => (
                    <Button key={b.id} size="sm" variant="secondary" onClick={() => setOpenBreak(b.id)} className="num">{b.code}</Button>
                  ))}</div>
                )}
                <div className="mt-2 text-xs text-muted">{m.answer.engine}{m.answer.disclaimer ? ` · ${m.answer.disclaimer}` : ""}</div>
              </div>
            ))}
            {busy && <div className="flex items-center gap-2 text-sm text-muted"><Spinner />Looking through the breaks…</div>}
            <div ref={end} />
          </div>
        </div>
        <div className="border-t border-line px-5 py-4">
          {suggestions.length > 0 && <div className="mb-3 flex flex-wrap gap-2">{suggestions.map((s) => <Button key={s} size="sm" variant="ghost" className="border border-line" onClick={() => ask(s)}>{s}</Button>)}</div>}
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void ask(input); }}>
            <Input value={input} onChange={(e) => setInput(e.target.value)} placeholder="Why doesn't MA's amount match GL's?" aria-label="Your question" disabled={!runnable.length} />
            <Button type="submit" variant="primary" disabled={busy || !input.trim()}><Send />Ask</Button>
          </form>
        </div>
      </Card>
      <Disclaimer>The copilot helps investigators; it doesn't make decisions. Check its answers before acting on them.</Disclaimer>
      {openBreak !== null && <BreakSheet id={openBreak} onClose={() => setOpenBreak(null)} />}
    </>
  );
}
