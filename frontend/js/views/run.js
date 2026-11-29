import { api } from "../api.js";
import { h, badge, fmt, table, barChart, donut, PRIO_COLORS, loading, spinner } from "../ui.js";
import { every, render } from "../app.js";
import { breakList } from "./breaks.js";

export async function renderRun(el, id) {
  loading(el);
  const r = await api.get(`/api/runs/${id}`);
  el.innerHTML = "";
  const st = r.stats || {};
  const tx = st.transactional || {};
  const running = ["queued", "running"].includes(r.status);
  el.append(h("div", { class: "row between", style: { marginBottom: "14px" } },
    h("div", {}, h("div", { class: "small muted" }, h("a", { href: "#/" }, "Dashboard"), " / ", h("a", { href: `#/workflows/${r.workflow.id}` }, r.workflow.name), " / run"),
      h("h1", {}, `Run #${r.run_no} `, badge(r.status), running ? h("span", { class: "small muted" }, " ", spinner(), " ", r.progress) : null),
      h("div", { class: "muted" }, `Period ${r.period || "–"} · triggered by ${r.triggered_by} · started ${fmt.dt(r.started_at)} · duration ${fmt.ms(r.duration_ms)}`),
      r.fingerprint ? h("div", { class: "small muted mono", title: "SHA-256 over input datasets, settings, mapping and every break. Re-running the same inputs reproduces it exactly." }, `fingerprint ${r.fingerprint.slice(0, 16)}…`) : null),
    h("div", { class: "row" }, ["pdf", "xlsx", "csv"].map((k) => h("button", { disabled: running, onclick: () => api.download(`/api/runs/${id}/report/${k}?regenerate=true`) }, `⤓ ${k.toUpperCase()}`)))));
  if (running) { every(2500, () => { if (location.hash === `#/runs/${id}`) render(); }); return; }
  if (r.status === "failed") el.append(h("div", { class: "callout warn", style: { marginBottom: "14px" } }, h("b", {}, "Reconciliation failed: "), r.error, h("div", { class: "small" }, "A failure report is still available for download.")));

  const ls = r.live_statuses || {};
  el.append(h("div", { class: "grid g4", style: { marginBottom: "14px" } },
    kpi("Transactions (keys)", fmt.n(tx.keys_total), `${fmt.n(tx.keys_in_all_sources)} present in every system`),
    kpi("Fully reconciled", fmt.pct(tx.pct_reconciled), `${fmt.n(tx.keys_fully_reconciled)} matched · ${fmt.n(tx.keys_with_breaks)} unmatched`),
    kpi("Breaks", fmt.n(st.breaks?.total), `${fmt.n(ls.OPEN || 0)} open · ${fmt.n(ls.SUBMITTED || 0)} submitted · ${fmt.n(ls.APPROVED || 0)} approved`),
    kpi("Critical / high open", `${fmt.n(st.priorities?.critical || 0)} / ${fmt.n(st.priorities?.high || 0)}`, `${fmt.n(ls.LINKED || 0)} roll-ups auto-linked to their causes`)));

  if (st.ai_summary?.length) el.append(h("div", { class: "card", style: { marginBottom: "14px" } }, h("h2", {}, "✦ AI summary"),
    h("ul", { style: { margin: 0, paddingLeft: "18px" } }, st.ai_summary.map((l) => h("li", {}, l))),
    st.learning ? h("div", { class: "small muted", style: { marginTop: "6px" } }, `Learning: ${fmt.n(st.learning.history_breaks)} historical breaks from ${st.learning.history_runs} prior run(s), ${st.learning.approved_examples} approved justifications used, ${st.learning.carried_forward} carried forward from earlier loads.`) : null,
    st.prediction_backtest ? h("div", { class: "small muted" }, `Prediction back-test: watch-list precision ${st.prediction_backtest.watchlist_precision ?? "–"} (${st.prediction_backtest.watchlist_hits}/${st.prediction_backtest.watchlist_flagged}), volume MAPE ${st.prediction_backtest.volume_mape ?? "–"}.`) : null));

  const totals = st.totals || {};
  const anchor = st.anchor;
  const totRows = [];
  Object.entries(totals).forEach(([fld, t]) => Object.entries(t).forEach(([s, v]) => totRows.push({ fld, s, v, rec: st.sources?.[s]?.records, d: v - (t[anchor] || 0) })));
  el.append(h("div", { class: "grid g3", style: { marginBottom: "14px" } },
    h("div", { class: "card" }, h("h3", {}, "Monetary reconciliation (totals)"), table([
      { label: "System", render: (x) => h("b", {}, x.s) }, { label: "Records", cls: "right", render: (x) => fmt.n(x.rec) },
      { label: `Total ${Object.keys(totals)[0] || ""}`, cls: "right", render: (x) => fmt.money(x.v) },
      { label: `vs ${anchor}`, cls: "right", render: (x) => h("span", { style: { color: Math.abs(x.d) > 0.01 ? "var(--crit)" : "var(--common)" } }, fmt.money(x.d)) }], totRows)),
    h("div", { class: "card" }, h("h3", {}, "Breaks by type"), barChart(st.breaks?.by_category || {})),
    h("div", { class: "card" }, h("h3", {}, "Open breaks by priority"), donut(st.priorities || {}, { colors: PRIO_COLORS }),
      h("h3", { style: { marginTop: "12px" } }, "By system"), barChart(st.breaks?.by_source || {}))));

  if (r.deliveries?.length) el.append(h("div", { class: "card", style: { marginBottom: "14px" } }, h("h3", {}, "Outbound delivery"), table([
    { label: "Method", render: (d) => d.method.toUpperCase() }, { label: "Status", render: (d) => badge(d.status) },
    { label: "Target", render: (d) => h("span", { class: "small mono" }, d.target) }, { label: "Detail", render: (d) => h("span", { class: "small" }, d.detail) }], r.deliveries)));

  const sources = Object.keys(st.sources || {});
  const card = h("div", { class: "card" }, h("h2", {}, "Break management"));
  el.append(card);
  breakList(card, { base: `/api/runs/${id}/breaks`, sources });
  el.append(h("p", { class: "disclaimer" }, "Root-cause analyses and priorities are AI recommendations. Final decisions rest with authorised personnel (maker-checker)."));
}

const kpi = (l, v, s) => h("div", { class: "card kpi" }, h("div", { class: "l" }, l), h("div", { class: "v" }, v), h("div", { class: "small muted" }, s));
