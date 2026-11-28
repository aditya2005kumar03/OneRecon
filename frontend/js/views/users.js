import { api } from "../api.js";
import { h, badge, fmt, table, modal, field, fail, toast, loading } from "../ui.js";
import { state, render } from "../app.js";

export async function renderUsers(el) {
  loading(el);
  const [users, integ] = await Promise.all([api.get("/api/users"), api.get("/api/integrations")]);
  const isApp = state.user.role === "approver";
  el.innerHTML = "";
  el.append(h("div", { class: "row between", style: { marginBottom: "12px" } },
    h("div", {}, h("h1", {}, "Users & roles"), h("div", { class: "muted" }, "Investigators (makers) submit break causes; approvers (checkers) authorise them. Users can also be created via scripts/create_user.py.")),
    isApp ? h("button", { class: "primary", onclick: createUser }, "+ New user") : h("span", { class: "small muted" }, "Only approvers can manage users.")));
  el.append(h("div", { class: "card flush", style: { marginBottom: "14px" } }, table([
    { label: "Username", render: (u) => h("b", {}, u.username) }, { label: "Name", key: "full_name" }, { label: "E-mail", key: "email" },
    { label: "Role", render: (u) => badge(u.role, u.role === "approver" ? "SUBMITTED" : "OPEN") }, { label: "Status", render: (u) => badge(u.is_active ? "active" : "inactive", u.is_active ? "success" : "low") },
    { label: "Created", render: (u) => `${fmt.dt(u.created_at)} by ${u.created_by}` },
    { label: "", render: (u) => isApp ? h("div", { class: "row" },
      h("button", { class: "small", onclick: async () => { try { await api.patch(`/api/users/${u.id}`, { is_active: !u.is_active }); render(); } catch (e) { fail(e); } } }, u.is_active ? "Deactivate" : "Activate"),
      h("button", { class: "small", onclick: () => resetPwd(u) }, "Reset password"),
      h("button", { class: "small", onclick: async () => { try { await api.patch(`/api/users/${u.id}`, { role: u.role === "approver" ? "investigator" : "approver" }); render(); } catch (e) { fail(e); } } }, "Switch role")) : null },
  ], users)));
  el.append(h("div", { class: "card" }, h("h2", {}, "Integrations"), h("div", { class: "row" },
    badge(`SMTP e-mail: ${integ.smtp ? "configured" : "outbox files"}`, integ.smtp ? "success" : "low"),
    badge(`Jira: ${integ.jira ? "configured" : "off"}`, integ.jira ? "success" : "low"), badge(`ServiceNow: ${integ.servicenow ? "configured" : "off"}`, integ.servicenow ? "success" : "low"),
    badge(`LLM polishing: ${integ.llm ? "on" : "off (deterministic AI)"}`, integ.llm ? "success" : "low"), badge(`Masking sensitive fields: ${integ.mask_sensitive ? "on" : "off"}`, integ.mask_sensitive ? "success" : "low"),
    badge(`Outbound API key: ${integ.outbound_api_key ? "set" : "not set (bearer only)"}`, integ.outbound_api_key ? "success" : "low")),
    h("p", { class: "small muted" }, "Configure via environment variables (.env) - no credentials are stored in the database or code.")));
}

function createUser() {
  const f = { username: h("input"), full_name: h("input"), email: h("input", { type: "email" }), password: h("input", { type: "password" }),
              role: h("select", {}, h("option", { value: "investigator" }, "Investigator (maker)"), h("option", { value: "approver" }, "Approver (checker)")) };
  modal({ title: "Create user", body: h("div", { class: "stack" }, h("div", { class: "grid g2" }, field("Username", f.username), field("Role", f.role)),
    h("div", { class: "grid g2" }, field("Full name", f.full_name), field("E-mail", f.email)), field("Initial password (min 8)", f.password)),
    actions: [{ label: "Cancel" }, { label: "Create", primary: true, onClick: async () => {
      await api.post("/api/users", Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.value.trim()])));
      toast("User created", "ok"); render();
    } }] });
}

function resetPwd(u) {
  const p = h("input", { type: "password" });
  modal({ title: `Reset password - ${u.username}`, body: field("New password (min 8)", p), actions: [{ label: "Cancel" }, { label: "Reset", primary: true, onClick: async () => {
    await api.patch(`/api/users/${u.id}`, { password: p.value }); toast("Password reset", "ok");
  } }] });
}
