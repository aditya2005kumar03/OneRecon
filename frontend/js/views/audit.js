import { api } from "../api.js";
import { h, clear, fmt, table, fail, toast, badge, spinner } from "../ui.js";

export async function renderAudit(el) {
  const f = { action: "", username: "", workflow_id: "", q: "", offset: 0 };
  const list = h("div");
  const users = await api.get("/api/users");
  const wfs = await api.get("/api/workflows");
  const actionSel = h("select", { onchange: () => { f.action = actionSel.value; f.offset = 0; load(); } }, h("option", { value: "" }, "All actions"));
  const userSel = h("select", { onchange: () => { f.username = userSel.value; f.offset = 0; load(); } }, h("option", { value: "" }, "All users"), users.map((u) => h("option", { value: u.username }, u.username)), h("option", { value: "system" }, "system"));
  const wfSel = h("select", { onchange: () => { f.workflow_id = wfSel.value; f.offset = 0; load(); } }, h("option", { value: "" }, "All workflows"), wfs.map((w) => h("option", { value: w.id }, w.name)));
  const q = h("input", { placeholder: "Search details…", onkeydown: (e) => { if (e.key === "Enter") { f.q = q.value; load(); } } });
  const verifyOut = h("span", { class: "small" });
  el.append(h("div", { class: "row between", style: { marginBottom: "12px" } },
    h("div", {}, h("h1", {}, "Audit trail"), h("div", { class: "muted" }, "Append-only, hash-chained record of every reconciliation, change and justification (AI-provided, manually entered or overridden).")),
    h("div", { class: "row" }, verifyOut,
      h("button", { onclick: async () => { try { const v = await api.get("/api/audit/verify"); verifyOut.replaceChildren(v.valid ? badge(`chain valid · ${v.checked} entries`, "success") : badge(`tampering detected at #${v.broken_at}`, "error")); } catch (e) { fail(e); } } }, "Verify integrity"),
      h("button", { onclick: () => api.download(`/api/audit/export${f.workflow_id ? `?workflow_id=${f.workflow_id}` : ""}`) }, "⤓ Export CSV"))),
    h("div", { class: "row", style: { marginBottom: "10px" } }, actionSel, userSel, wfSel, q), list);
  async function load() {
    clear(list).append(h("div", { class: "empty" }, spinner()));
    const p = new URLSearchParams(Object.entries(f).filter(([, v]) => v !== ""));
    p.set("limit", 100);
    const d = await api.get(`/api/audit?${p}`);
    if (actionSel.options.length === 1) d.actions.forEach((a) => actionSel.append(h("option", { value: a }, a)));
    clear(list).append(h("div", { class: "card flush" }, h("div", { class: "tablewrap" }, table([
      { label: "#", key: "id" }, { label: "Time (local)", render: (a) => h("span", { class: "nowrap small" }, fmt.dt(a.ts)) },
      { label: "User", render: (a) => h("div", {}, a.username, h("div", { class: "small muted" }, a.role)) },
      { label: "Action", render: (a) => h("b", {}, a.action) }, { label: "Entity", render: (a) => h("span", { class: "small" }, `${a.entity_type}:${a.entity_id}`) },
      { label: "Justification", render: (a) => a.justification_source ? badge(a.justification_source, a.justification_source === "ai" ? "info" : "OPEN") : "–" },
      { label: "Details", render: (a) => h("div", { class: "small mono", style: { maxWidth: "520px", whiteSpace: "pre-wrap", wordBreak: "break-word" } }, JSON.stringify(a.details).slice(0, 400)) },
      { label: "Hash", render: (a) => h("span", { class: "mono small muted" }, a.hash) }], d.items)),
      h("div", { class: "row between", style: { padding: "10px 14px" } }, h("span", { class: "small muted" }, `${fmt.n(d.total)} entries`),
        h("div", { class: "row" }, h("button", { class: "small", disabled: f.offset === 0, onclick: () => { f.offset = Math.max(0, f.offset - 100); load(); } }, "‹ Newer"),
          h("button", { class: "small", disabled: f.offset + 100 >= d.total, onclick: () => { f.offset += 100; load(); } }, "Older ›")))));
  }
  load();
}
