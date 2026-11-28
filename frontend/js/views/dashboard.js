import { api } from "../api.js";
import { h, badge, fmt, table, barChart, donut, PRIO_COLORS, modal, field, fail, toast, confirmDialog, loading } from "../ui.js";
import { every, render } from "../app.js";

export function newWorkflowDialog() {
  const name = h("input", { placeholder: "e.g. GL vs MA vs FA - August 2026", required: true });
  const period = h("input", { placeholder: "2026-08 (optional)" });
  const desc = h("textarea", { placeholder: "Purpose / scope (optional)" });
  modal({ title: "Register new workflow", body: h("div", { class: "stack" },
    field("Workflow name *", name), field("Reconciliation period", period), field("Description", desc),
    h("p", { class: "small muted" }, "Next you will add at least two data sources, review AI validation, map fields, set rules and outbound delivery.")),
    actions: [{ label: "Cancel" }, { label: "Create workflow", primary: true, onClick: async () => {
      if (!name.value.trim()) { toast("Workflow name is mandatory", "err"); return false; }
      const wf = await api.post("/api/workflows", { name: name.value.trim(), period: period.value.trim() || null, description: desc.value });
      location.hash = `#/workflows/${wf.id}/sources`;
    } }] });
  setTimeout(() => name.focus(), 50);
}

export async function runWorkflow(id) {
  try {
    const r = await api.post(`/api/workflows/${id}/runs`);
    toast(`Run #${r.run_no} started`, "ok");
    location.hash = `#/runs/${r.id}`;
  } catch (e) { fail(e); }
}

export async function renderDashboard(el) {
  loading(el);
  const [d, wfs] = await Promise.all([api.get("/api/dashboard"), api.get("/api/workflows")]);
  el.innerHTML = "";
  const open = (d.breaks_by_status.OPEN || 0) + (d.breaks_by_status.REJECTED || 0);
  const total = Object.values(d.breaks_by_status).reduce((a, b) => a + b, 0);
  el.append(
    h("div", { class: "row between", style: { marginBottom: "16px" } },
      h("div", {}, h("h1", {}, "Workflow management dashboard"), h("div", { class: "muted" }, "Create, run and monitor reconciliation workflows. Status refreshes automatically.")),
      h("button", { class: "primary", onclick: newWorkflowDialog }, "+ New workflow")),
    h("div", { class: "grid g4", style: { marginBottom: "14px" } },
      kpi("Workflows", d.workflows), kpi("Runs executed", d.runs, d.running ? `${d.running} running` : ""),
      kpi("Open breaks", open, `${d.breaks_by_status.SUBMITTED || 0} awaiting approval`),
      kpi("Critical open", d.open_by_priority.critical || 0, `${d.breaks_by_status.APPROVED || 0} approved of ${fmt.n(total)}`)),
  );
  const wfCard = h("div", { class: "card flush", style: { marginBottom: "14px" } },
    h("div", { class: "row between", style: { padding: "14px 16px 4px" } }, h("h2", { style: { margin: 0 } }, "Workflows")),
    table([
      { label: "Workflow", render: (w) => h("div", {}, h("a", { href: `#/workflows/${w.id}` }, h("b", {}, w.name)), h("div", { class: "small muted" }, w.period || "no period")) },
      { label: "Sources", render: (w) => h("div", { class: "row", style: { gap: "4px" } }, w.sources.map((s) => badge(`${s.name} · ${s.method}`, s.status))) },
      { label: "Status", render: (w) => badge(w.status) },
      { label: "Last run", render: (w) => w.last_run ? h("div", {}, h("a", { href: `#/runs/${w.last_run.id}` }, `#${w.last_run.run_no} `), badge(w.last_run.status), h("div", { class: "small muted" }, fmt.dt(w.last_run.finished_at || w.last_run.started_at))) : h("span", { class: "muted" }, "never") },
      { label: "Matched / unmatched", cls: "right", render: (w) => w.last_run?.summary?.keys_total ? h("div", {}, `${fmt.n(w.last_run.summary.matched)} / ${fmt.n(w.last_run.summary.unmatched)}`, h("div", { class: "small muted" }, fmt.pct(w.last_run.summary.pct_reconciled) + " reconciled")) : "–" },
      { label: "Breaks", cls: "right", render: (w) => fmt.n(w.last_run?.summary?.breaks) },
      { label: "", cls: "right nowrap", render: (w) => h("div", { class: "row", style: { gap: "6px", justifyContent: "flex-end" } },
        h("button", { class: "small", onclick: () => (location.hash = `#/workflows/${w.id}`) }, "View / edit"),
        h("button", { class: "small primary", onclick: () => runWorkflow(w.id), disabled: w.status === "running" }, "▶ Run"),
        w.last_run && ["success", "failed"].includes(w.last_run.status) ? h("button", { class: "small", title: "Download PDF report", onclick: () => api.download(`/api/runs/${w.last_run.id}/report/pdf`) }, "⤓ Report") : null,
        h("button", { class: "small danger", onclick: async () => {
          if (!(await confirmDialog("Delete workflow", `Delete '${w.name}'? Its history stays in the audit trail.`, "Delete", true))) return;
          try { await api.del(`/api/workflows/${w.id}`); toast("Workflow deleted", "ok"); render(); } catch (e) { fail(e); }
        } }, "Delete")) },
    ], wfs, { empty: "No workflows yet - create your first one." }));
  el.append(wfCard,
    h("div", { class: "grid g3", style: { marginBottom: "14px" } },
      h("div", { class: "card" }, h("h3", {}, "Open breaks by system"), barChart(d.open_by_source)),
      h("div", { class: "card" }, h("h3", {}, "Open breaks by type"), barChart(d.open_by_category)),
      h("div", { class: "card" }, h("h3", {}, "Open breaks by priority"), donut(d.open_by_priority, { colors: PRIO_COLORS }))),
    h("div", { class: "grid g2" },
      h("div", { class: "card flush" }, h("div", { style: { padding: "14px 16px 4px" } }, h("h2", {}, "Execution history")),
        table([
          { label: "Workflow", render: (r) => h("a", { href: `#/runs/${r.id}` }, `${r.workflow} #${r.run_no}`) },
          { label: "Status", render: (r) => h("div", {}, badge(r.status), r.status === "running" ? h("div", { class: "small muted" }, r.progress) : null) },
          { label: "Match / unmatch", cls: "right", render: (r) => r.summary.keys_total ? `${fmt.n(r.summary.matched)} / ${fmt.n(r.summary.unmatched)}` : "–" },
          { label: "Breaks", cls: "right", render: (r) => fmt.n(r.summary.breaks) },
          { label: "Duration", cls: "right", render: (r) => fmt.ms(r.duration_ms) },
          { label: "Finished", render: (r) => fmt.dt(r.finished_at) },
        ], d.recent_runs, { onRow: (r) => (location.hash = `#/runs/${r.id}`), empty: "No runs yet" })),
      h("div", { class: "card" }, h("h2", {}, "Alerts & notifications"),
        d.notifications.length ? h("div", { class: "stack" }, d.notifications.map((n) => h("div", { class: `issue ${n.level === "critical" ? "error" : "info"}` },
          h("div", { class: "row between" }, h("b", {}, n.title), badge(n.channel, "info")),
          h("div", { class: "small muted" }, fmt.dt(n.ts), " · ", n.detail),
          n.run_id ? h("a", { class: "small", href: `#/runs/${n.run_id}` }, "Open run →") : null)))
          : h("div", { class: "empty small" }, "No alerts. Critical breaks trigger e-mail alerts after each run."))));
  if (wfs.some((w) => w.status === "running")) every(4000, () => { if (location.hash === "#/" || location.hash === "") render(); });
}

function kpi(label, value, sub = "") {
  return h("div", { class: "card kpi" }, h("div", { class: "l" }, label), h("div", { class: "v" }, fmt.n(value)), sub ? h("div", { class: "small muted" }, sub) : null);
}
