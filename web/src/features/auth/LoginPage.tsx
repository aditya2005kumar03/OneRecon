import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router";
import { Logo } from "@/components/layout/Logo";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { errorMessage } from "@/lib/api";
import { DemoSignIn } from "@/features/demo/Demo";
import { useAuth } from "./AuthProvider";

export function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/";
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to={from} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    if (!username.trim() || !password) { setError("Enter your username and password."); return; }
    setBusy(true);
    try {
      await login(username.trim(), password);
      navigate(from, { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-[minmax(360px,1fr)_minmax(420px,1.1fr)]">
      <aside className="relative hidden flex-col justify-between bg-navy p-10 text-navy-fg lg:flex">
        <Logo />
        <div className="max-w-md">
          <LedgerArt />
          <p className="mt-8 text-2xl font-medium leading-snug">Every transaction, reconciled across GL, MA and FA.</p>
          <p className="mt-3 text-navy-muted">Investigators explain each break. Approvers authorise the explanation. Every decision is recorded.</p>
        </div>
        <p className="text-xs text-navy-muted">AI assists. Final decisions rest with authorised personnel.</p>
      </aside>
      <main className="flex items-center justify-center bg-bg p-6">
        <form onSubmit={submit} className="w-full max-w-sm" noValidate>
          <div className="mb-8 lg:hidden"><Logo dark={false} /></div>
          <DemoSignIn login={async (u, p) => { await login(u, p); navigate(from, { replace: true }); }} />
          <h1>Sign in</h1>
          <p className="mt-1 text-sm text-muted">Use the account an approver created for you.</p>
          <div className="mt-6 flex flex-col gap-4">
            <Field label="Username">
              <Input autoComplete="username" autoFocus value={username} onChange={(e) => setUsername(e.target.value)} />
            </Field>
            <Field label="Password">
              <Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
            {error && <p role="alert" className="text-sm text-crimson">{error}</p>}
            <Button type="submit" variant="primary" disabled={busy} className="mt-1 w-full">{busy ? "Signing in…" : "Sign in"}</Button>
          </div>
        </form>
      </main>
    </div>
  );
}

/** Three systems as ledger rows converging on one matched line: the product in one picture. */
function LedgerArt() {
  const rows = [["GL", 0.92], ["MA", 0.86], ["FA", 0.9]] as const;
  return (
    <svg viewBox="0 0 360 150" className="w-full max-w-sm" role="img" aria-label="Three systems reconciled into one">
      {rows.map(([name, w], i) => (
        <g key={name} transform={`translate(0 ${12 + i * 34})`}>
          <text x="0" y="13" fill="var(--navy-muted)" fontSize="12" fontWeight="500">{name}</text>
          <rect x="32" y="3" width={200 * w} height="12" rx="3" fill="var(--teal)" opacity={0.9 - i * 0.12} />
          {i === 1 && <rect x={32 + 200 * w + 4} y="3" width="14" height="12" rx="3" fill="var(--gold-fill)" />}
          <path d={`M${238} ${9} C 270 ${9}, 270 75, 300 75`} fill="none" stroke="var(--navy-muted)" strokeWidth="1.2" opacity="0.6" />
        </g>
      ))}
      <rect x="300" y="66" width="56" height="18" rx="4" fill="var(--teal)" />
      <path d="M318 75 l5 5 l10 -10" stroke="var(--on-teal)" strokeWidth="2" fill="none" />
    </svg>
  );
}
