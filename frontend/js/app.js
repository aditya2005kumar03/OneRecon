import { api, auth } from "./api.js";
import { h, clear, toast, fail } from "./ui.js";
import { renderDashboard } from "./views/dashboard.js";
import { renderWorkflow } from "./views/workflow.js";
import { renderRun } from "./views/run.js";
import { renderWorkbench } from "./views/workbench.js";
import { renderCopilot } from "./views/copilot.js";
import { renderRules } from "./views/rules.js";
import { renderAudit } from "./views/audit.js";
import { renderUsers } from "./views/users.js";
import { renderLineage } from "./views/lineage.js";

const root = document.getElementById("app");
export const state = { user: auth.user, timers: [] };

export function every(ms, fn) { const t = setInterval(fn, ms); state.timers.push(t); return t; }
function clearTimers() { state.timers.forEach(clearInterval); state.timers = []; }

const NAV = [
  { href: "#/", label: "Dashboard", icon: "▦" },
  { href: "#/breaks", label: "Break workbench", icon: "⚑" },
  { href: "#/copilot", label: "AI Copilot", icon: "✦", role: "investigator" },
  { sep: "Configuration" },
  { href: "#/rules", label: "Business rules", icon: "≣" },
  { href: "#/audit", label: "Audit trail", icon: "⎘" },
  { href: "#/users", label: "Users & roles", icon: "☺" },
];

function routes() {
  return [
    [/^#\/?$/, () => renderDashboard],
    [/^#\/workflows\/(\d+)\/lineage$/, () => renderLineage],
    [/^#\/workflows\/(\d+)(?:\/(\w+))?$/, () => renderWorkflow],
    [/^#\/runs\/(\d+)$/, () => renderRun],
    [/^#\/breaks$/, () => renderWorkbench],
    [/^#\/copilot$/, () => renderCopilot],
    [/^#\/rules$/, () => renderRules],
    [/^#\/audit$/, () => renderAudit],
    [/^#\/users$/, () => renderUsers],
  ];
}

function renderLogin() {
  clear(root);
  const u = h("input", { autocomplete: "username", placeholder: "username", required: true });
  const p = h("input", { type: "password", autocomplete: "current-password", placeholder: "password", required: true });
  const err = h("div", { class: "small", style: { color: "var(--crit)", minHeight: "18px" } });
  const form = h("form", { class: "stack", onsubmit: async (e) => {
    e.preventDefault();
    err.textContent = "";
    try {
      const r = await api.post("/api/auth/login", { username: u.value.trim(), password: p.value });
      auth.set(r.token, r.user);
      state.user = r.user;
      location.hash = "#/";
      render();
    } catch (ex) { err.textContent = ex.message; }
  } },
    h("label", { class: "f" }, h("span", {}, "Username"), u),
    h("label", { class: "f" }, h("span", {}, "Password"), p), err,
    h("button", { class: "primary", type: "submit", style: { width: "100%", justifyContent: "center" } }, "Sign in"));
  root.append(h("div", { class: "login" }, h("div", { class: "card" },
    h("div", { class: "brand" }, h("div", { class: "logo", style: { color: "#fff" } }, "✚"), "OneRecon"),
    h("p", { class: "muted", style: { marginTop: 0 } }, "One trusted reconciliation ecosystem across financial systems."),
    form,
    h("p", { class: "disclaimer" }, "Roles: Investigator (maker) and Approver (checker). Accounts are created by an approver or configured in the database."))));
  u.focus();
}

async function logout() {
  try { await api.post("/api/auth/logout"); } catch {}
  auth.clear();
  state.user = null;
  location.hash = "#/";
  render();
}
window.addEventListener("onerecon:logout", () => { state.user = null; toast("Session ended - please sign in again", "err"); render(); });

function shell(content) {
  const u = state.user;
  const nav = h("nav", { class: "nav" }, NAV.filter((n) => !n.role || n.role === u.role).map((n) => n.sep
    ? h("div", { class: "sep" }, n.sep)
    : h("a", { href: n.href, class: (location.hash || "#/") === n.href || (n.href !== "#/" && location.hash.startsWith(n.href)) ? "active" : "" },
        h("span", { style: { width: "18px", textAlign: "center" } }, n.icon), n.label)));
  return h("div", { class: "shell" },
    h("aside", { class: "side" }, h("div", { class: "brand" }, h("div", { class: "logo" }, "✚"), "OneRecon"), nav,
      h("div", { class: "small", style: { position: "absolute", bottom: "16px", left: "20px", right: "16px", color: "#7fa093" } },
        "AI assists - final decisions rest with authorised personnel.")),
    h("div", { class: "main" },
      h("div", { class: "top" }, h("div", { class: "muted small" }, "Workflow orchestration & reconciliation"),
        h("div", { class: "userchip" },
          h("div", { class: "right" }, h("div", { style: { fontWeight: 600 } }, u.full_name || u.username),
            h("div", { class: "small muted" }, u.role === "approver" ? "Approver (checker)" : "Investigator (maker)")),
          h("div", { class: "avatar" }, (u.username || "?")[0].toUpperCase()),
          h("button", { class: "small", onclick: logout }, "Sign out"))),
      content));
}

export async function render() {
  clearTimers();
  document.querySelectorAll(".overlay").forEach((o) => o.remove());
  const tt = document.getElementById("tooltip"); if (tt) tt.style.display = "none";
  if (!state.user || !auth.token) return renderLogin();
  const hash = location.hash || "#/";
  const content = h("div", { class: "content" });
  clear(root).append(shell(content));
  for (const [re, get] of routes()) {
    const m = hash.match(re);
    if (m) {
      try { await get()(content, ...m.slice(1)); } catch (e) { fail(e); content.append(h("div", { class: "card empty" }, e.message)); }
      return;
    }
  }
  content.append(h("div", { class: "card empty" }, "Page not found"));
}

window.addEventListener("hashchange", render);
render();
