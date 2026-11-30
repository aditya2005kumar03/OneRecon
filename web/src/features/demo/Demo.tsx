import { useQuery } from "@tanstack/react-query";
import { Download, FlaskConical } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { api, errorMessage } from "@/lib/api";

export interface PublicConfig { demo: boolean; demo_users: { username: string; password: string; role: "investigator" | "approver" }[] }

/** Public settings the UI needs before sign-in. Demo mode is off on a normal install. */
export function useConfig() {
  return useQuery({ queryKey: ["public-config"], queryFn: () => api.get<PublicConfig>("/api/config"), staleTime: Infinity, retry: 1 });
}

/** A slim strip on every page in the public demo. */
export function DemoBanner() {
  const { data } = useConfig();
  if (!data?.demo) return null;
  return (
    <div role="note" className="flex h-7 items-center justify-center gap-1.5 bg-gold-fill text-[12px] font-semibold text-[#14284b]">
      <FlaskConical className="size-3.5" aria-hidden />Demo
    </div>
  );
}

/** One-click sign-in as either demo role, shown above the normal form. */
export function DemoSignIn({ login }: { login: (u: string, p: string) => Promise<void> }) {
  const { data } = useConfig();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  if (!data?.demo) return null;
  const label = (r: string) => (r === "approver" ? "Try as approver" : "Try as investigator");
  async function go(u: string, p: string) {
    setBusy(u); setError("");
    try { await login(u, p); } catch (e) { setError(errorMessage(e)); } finally { setBusy(""); }
  }
  return (
    <section aria-label="Demo" className="mb-8 rounded-lg border border-line bg-surface p-4">
      <h2 className="text-base">Try the demo</h2>
      <p className="mt-1 text-[13px] text-muted">
        <span className="block">Investigators explain breaks.</span>
        <span className="block">Approvers authorise them.</span>
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        {data.demo_users.map((u) => (
          <Button key={u.username} variant={u.role === "investigator" ? "primary" : "secondary"} disabled={!!busy} onClick={() => go(u.username, u.password)}>
            {busy === u.username ? "Signing in…" : label(u.role)}
          </Button>
        ))}
      </div>
      {error && <p role="alert" className="mt-2 text-sm text-crimson">{error}</p>}
    </section>
  );
}

const SAMPLES = [["GL (XML)", "gl_report_202608.xml"], ["FA (CSV)", "fa_report_202608.csv"], ["Join map", "join_map_202608.txt"]] as const;

/** Generated files a visitor can download and upload again to build a workflow from scratch. */
export function SampleFiles() {
  const { data } = useConfig();
  if (!data?.demo) return null;
  return (
    <div className="rounded-md bg-subtle px-3 py-2 text-[13px]">
      <div className="text-muted">No files to hand? Download a sample and upload it here.</div>
      <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
        {SAMPLES.map(([label, f]) => (
          <a key={f} href={`/api/demo/samples/${f}`} download className="inline-flex items-center gap-1"><Download className="size-3.5" aria-hidden />{label}</a>
        ))}
      </div>
      <div className="mt-1 text-xs text-muted">For a REST API source, use <code>/api/demo/ma/transactions?period=202608</code> and JSON path <code>data</code>.</div>
    </div>
  );
}
