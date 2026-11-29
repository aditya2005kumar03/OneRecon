import { KeyRound, Plus, Repeat, UserCheck, UserX } from "lucide-react";
import { useState } from "react";
import { ErrorNotice, PageHeader } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardBody, CardHeader } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { PageLoading } from "@/components/ui/spinner";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { useUser } from "@/features/auth/AuthProvider";
import { useAct, useIntegrations, useUsers } from "@/hooks/queries";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { User } from "@/lib/types";

export default function UsersPage() {
  const me = useUser();
  const users = useUsers();
  const integ = useIntegrations();
  const act = useAct();
  const [creating, setCreating] = useState(false);
  const [resetting, setResetting] = useState<User | null>(null);
  const isApprover = me.role === "approver";
  if (users.error) return <ErrorNotice error={users.error} />;
  if (!users.data) return <PageLoading label="Loading users" />;
  const i = integ.data;
  const flags: [string, boolean | undefined, string, string][] = [
    ["E-mail (SMTP)", i?.smtp, "Configured", "Saved as files in var/outbox"], ["Jira", i?.jira, "Configured", "Off"],
    ["ServiceNow", i?.servicenow, "Configured", "Off"], ["LLM wording", i?.llm, "On", "Off: deterministic AI only"],
    ["Mask sensitive fields", i?.mask_sensitive, "On", "Off"], ["Outbound API key", i?.outbound_api_key, "Set", "Not set: bearer tokens only"],
  ];
  return (
    <>
      <PageHeader title="Users and roles"
        description="Investigators (makers) submit break causes; approvers (checkers) authorise them. Nobody can approve their own submission."
        actions={isApprover ? <Button variant="primary" onClick={() => setCreating(true)}><Plus />New user</Button> : <span className="text-[13px] text-muted">Only approvers can manage users.</span>} />
      <Card className="mb-6">
        <Table>
          <THead><TR><TH>Username</TH><TH>Name</TH><TH>E-mail</TH><TH>Role</TH><TH>State</TH><TH>Created</TH>{isApprover && <TH><span className="sr-only">Actions</span></TH>}</TR></THead>
          <TBody>{users.data.map((u) => (
            <TR key={u.id}>
              <TD className="font-medium">{u.username}{u.id === me.id && <span className="ml-1.5 text-xs font-normal text-muted">(you)</span>}</TD>
              <TD>{u.full_name || "–"}</TD><TD>{u.email || "–"}</TD>
              <TD><Badge tone={u.role === "approver" ? "navy" : "indigo"}>{u.role === "approver" ? "Approver" : "Investigator"}</Badge></TD>
              <TD>{u.is_active ? <Badge tone="teal">Active</Badge> : <Badge>Inactive</Badge>}</TD>
              <TD className="text-[13px] text-muted">{formatDate(u.created_at)} by {u.created_by}</TD>
              {isApprover && <TD><div className="flex justify-end gap-1.5">
                <Button size="sm" disabled={u.id === me.id} onClick={() => act(() => api.patch(`/api/users/${u.id}`, { is_active: !u.is_active }), u.is_active ? `${u.username} deactivated` : `${u.username} activated`)}>{u.is_active ? <><UserX />Deactivate</> : <><UserCheck />Activate</>}</Button>
                <Button size="sm" onClick={() => setResetting(u)}><KeyRound />Reset password</Button>
                <Button size="sm" disabled={u.id === me.id} onClick={() => act(() => api.patch(`/api/users/${u.id}`, { role: u.role === "approver" ? "investigator" : "approver" }), `${u.username} is now ${u.role === "approver" ? "an investigator" : "an approver"}`)}><Repeat />Switch role</Button>
              </div></TD>}
            </TR>
          ))}</TBody>
        </Table>
      </Card>
      <Card>
        <CardHeader title="Integrations" description="Configured with environment variables in .env. No credentials are stored in the database or the code." />
        <CardBody>
          <dl className="grid gap-x-8 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
            {flags.map(([k, on, yes, no]) => (
              <div key={k} className="flex items-center justify-between gap-3 border-b border-line pb-2 text-sm">
                <dt>{k}</dt><dd className="m-0">{on ? <Badge tone="teal">{yes}</Badge> : <Badge>{no}</Badge>}</dd>
              </div>
            ))}
          </dl>
        </CardBody>
      </Card>
      {creating && <CreateUser onClose={() => setCreating(false)} />}
      {resetting && <ResetPassword user={resetting} onClose={() => setResetting(null)} />}
    </>
  );
}

function CreateUser({ onClose }: { onClose: () => void }) {
  const [f, setF] = useState({ username: "", full_name: "", email: "", password: "", role: "investigator" });
  const [error, setError] = useState("");
  const act = useAct();
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => { setF({ ...f, [k]: e.target.value }); setError(""); };
  async function create() {
    if (!/^[A-Za-z0-9_.-]{3,64}$/.test(f.username)) { setError("Usernames are 3–64 letters, digits, dots, dashes or underscores."); return; }
    if (f.password.length < 8) { setError("The password needs at least 8 characters."); return; }
    const ok = await act(() => api.post("/api/users", { ...f, username: f.username.trim() }), `${f.username} created`);
    if (ok) onClose();
  }
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="New user" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={create}>Create user</Button></>}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Username"><Input value={f.username} onChange={set("username")} autoComplete="off" /></Field>
        <Field label="Role"><Select value={f.role} onChange={set("role")} className="w-full"><option value="investigator">Investigator (maker)</option><option value="approver">Approver (checker)</option></Select></Field>
        <Field label="Full name"><Input value={f.full_name} onChange={set("full_name")} /></Field>
        <Field label="E-mail"><Input type="email" value={f.email} onChange={set("email")} /></Field>
        <Field label="Initial password" hint="At least 8 characters." className="sm:col-span-2"><Input type="password" value={f.password} onChange={set("password")} autoComplete="new-password" /></Field>
        {error && <p role="alert" className="text-sm text-crimson sm:col-span-2">{error}</p>}
      </div>
    </Dialog>
  );
}

function ResetPassword({ user, onClose }: { user: User; onClose: () => void }) {
  const [p, setP] = useState("");
  const [error, setError] = useState("");
  const act = useAct();
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Reset password for ${user.username}`} size="sm"
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="primary" onClick={async () => {
        if (p.length < 8) { setError("The password needs at least 8 characters."); return; }
        if (await act(() => api.patch(`/api/users/${user.id}`, { password: p }), "Password reset")) onClose();
      }}>Reset password</Button></>}>
      <Field label="New password" hint="At least 8 characters." error={error}><Input type="password" value={p} onChange={(e) => { setP(e.target.value); setError(""); }} autoComplete="new-password" /></Field>
    </Dialog>
  );
}
