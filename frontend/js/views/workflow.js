import { api } from "../api.js";
import { h, clear, badge, fmt, table, modal, field, fail, toast, confirmDialog, loading, spinner, md } from "../ui.js";
import { state, every } from "../app.js";
import { renderMapping } from "./mapping.js";
import { runWorkflow } from "./dashboard.js";

const STEPS = [
  ["details", "1 · Details"], ["sources", "2 · Data sources"], ["mapping", "3 · Field mapping"],
  ["rules", "4 · Rules & tolerances"], ["outbound", "5 · Outbound"], ["run", "6 · Review & run"], ["history", "Run history"],
];

export async function renderWorkflow(el, id, step = "details") {
  loading(el);
  const wf = await api.get(`/api/workflows/${id}`);
  el.innerHTML = "";
  el.append(h("div", { class: "row between", style: { marginBottom: "12px" } },
    h("div", {}, h("div", { class: "small muted" }, h("a", { href: "#/" }, "Dashboard"), " / workflow"),
      h("h1", {}, wf.name, " ", badge(wf.status)), h("div", { class: "muted" }, wf.period ? `Period ${wf.period}` : "No period set", wf.description ? ` · ${wf.description}` : "")),
    h("div", { class: "row" },
      h("a", { class: "btn", href: `#/workflows/${id}/lineage` }, "⇄ Lineage"),
      wf.last_run ? h("a", { class: "btn", href: `#/runs/${wf.last_run.id}` }, `Last run #${wf.last_run.run_no}`) : null,
      h("button", { class: "primary", onclick: () => runWorkflow(id), disabled: wf.status === "running" }, "▶ Run reconciliation"))));
  el.append(pipeline(wf, step));
  const tabs = h("div", { class: "tabs", style: { marginTop: "16px" } }, STEPS.map(([k, label]) =>
    h("button", { class: k === step ? "active" : "", onclick: () => (location.hash = `#/workflows/${id}/${k}`) }, label)));
  const body = h("div");
  el.append(tabs, body);
  const views = { details: stepDetails, sources: stepSources, mapping: (b, w) => renderMapping(b, w), rules: stepRules,
                  outbound: stepOutbound, run: stepRun, history: stepHistory };
  await (views[step] || stepDetails)(body, wf);
}

function pipeline(wf, step) {
  const srcOk = wf.sources.length >= 2 && wf.sources.every((s) => s.status === "ready");
  const review = wf.sources.some((s) => s.status === "review_required");
  const mapOk = !!wf.config?.mapping;
  const methods = wf.config?.outbound?.methods || [];
  const last = wf.last_run;
  const nodes = [
    ["details", "Workflow", wf.name, "ok"],
    ["sources", "Inbound", `${wf.sources.length} source(s): ${wf.sources.map((s) => s.method).join(", ") || "none"}`, wf.sources.length >= 2 ? (srcOk ? "ok" : (review ? "warn" : "bad")) : "bad"],
    ["sources", "AI validation", review ? "review required" : (srcOk ? "go-ahead given" : "pending"), review ? "warn" : (srcOk ? "ok" : "idle")],
    ["mapping", "Field mapping", mapOk ? `${wf.config.mapping.groups.length} mapped groups` : "not configured", mapOk ? "ok" : "idle"],
    ["rules", "Rules & tolerances", `±${wf.config?.tolerances?.amount_pct ?? 0.1}% / ${wf.config?.tolerances?.amount_abs ?? 0.01}`, "ok"],
    ["run", "Reconcile", last ? `#${last.run_no} ${last.status}${last.summary?.breaks !== undefined ? ` · ${fmt.n(last.summary.breaks)} breaks` : ""}` : "not run", last ? (last.status === "success" ? "ok" : last.status === "failed" ? "bad" : "warn") : "idle"],
    ["outbound", "Outbound", methods.map((m) => m.type.toUpperCase()).join(" · ") || "none", methods.length ? "ok" : "idle"],
  ];
  const out = h("div", { class: "pipeline card" });
  nodes.forEach(([k, t, s, cls], i) => {
    if (i) out.append(h("div", { class: "parrow" }, "→"));
    out.append(h("div", { class: `pnode ${cls} ${k === step ? "active" : ""}`, onclick: () => (location.hash = `#/workflows/${wf.id}/${k}`) },
      h("div", { class: "t" }, t), h("div", { class: "s" }, s)));
  });
  return out;
}

// ------------------------------------------------------------ 1 details
function stepDetails(el, wf) {
  const name = h("input", { value: wf.name });
  const period = h("input", { value: wf.period || "", placeholder: "2026-08" });
  const desc = h("textarea", {}, wf.description || "");
  el.append(h("div", { class: "card", style: { maxWidth: "720px" } }, h("div", { class: "stack" },
    field("Workflow name *", name), field("Reconciliation period (optional)", period), field("Description", desc),
    h("div", { class: "row" }, h("button", { class: "primary", onclick: async () => {
      try { await api.patch(`/api/workflows/${wf.id}`, { name: name.value, period: period.value, description: desc.value }); toast("Saved", "ok"); location.hash = `#/workflows/${wf.id}/sources`; } catch (e) { fail(e); }
    } }, "Save & continue")),
    h("p", { class: "small muted" }, "Pipeline: inbound sources → AI validation (human go-ahead) → field mapping → rules → reconciliation → outbound delivery."))));
}

// ------------------------------------------------------------ 2 sources
async function stepSources(el, wf) {
  const list = h("div", { class: "stack" });
  el.append(h("div", { class: "row between", style: { marginBottom: "10px" } },
    h("div", { class: "muted" }, "Add at least two data sources. Files: CSV, TXT, XLS, XLSX, JSON, XML · REST APIs with pagination · SQL databases · message-queue topics."),
    h("button", { class: "primary", onclick: () => addSourceDialog(wf) }, "+ Add data source")), list);
  if (wf.sources.length < 2) list.append(h("div", { class: "callout warn" }, `A workflow needs at least 2 data sources (currently ${wf.sources.length}).`));
  for (const s of wf.sources) list.append(sourceCard(wf, s));
  if (wf.sources.some((s) => s.status === "ingesting")) every(3000, () => location.hash.endsWith("/sources") && window.dispatchEvent(new HashChangeEvent("hashchange")));
}

function sourceCard(wf, s) {
  const cfg = s.config || {};
  const desc = s.method === "file" ? (s.file_name || "no file uploaded") : s.method === "api" ? cfg.url : s.method === "database" ? `${cfg.url} · ${cfg.table || "query"}` : `topic ${cfg.topic}`;
  const file = h("input", { type: "file", accept: ".csv,.txt,.tsv,.dat,.xls,.xlsx,.xlsm,.json,.xml", style: { display: "none" } });
  const busy = h("span");
  const doIngest = async (fn) => { busy.replaceChildren(spinner(), " ingesting…"); try { await fn(); toast(`${s.name} ingested`, "ok"); } catch (e) { fail(e); } window.dispatchEvent(new HashChangeEvent("hashchange")); };
  file.addEventListener("change", () => file.files[0] && doIngest(() => api.upload(`/api/sources/${s.id}/upload`, file.files[0])));
  const v = s.validation_summary;
  const card = h("div", { class: "card" },
    h("div", { class: "row between" },
      h("div", {}, h("div", { class: "row" }, h("b", { style: { fontSize: "16px" } }, s.name), badge(s.method, "info"), badge(s.status)),
        h("div", { class: "small muted mono" }, desc)),
      h("div", { class: "row" }, busy,
        s.method === "file" ? h("button", { onclick: () => file.click() }, s.file_name ? "⤒ Re-upload" : "⤒ Upload file") : h("button", { onclick: () => doIngest(() => api.post(`/api/sources/${s.id}/ingest`)) }, s.records ? "↻ Re-ingest" : "⤓ Ingest now"),
        file,
        h("button", { class: "danger small", onclick: async () => { if (await confirmDialog("Remove source", `Remove ${s.name}?`, "Remove", true)) { await api.del(`/api/sources/${s.id}`).catch(fail); window.dispatchEvent(new HashChangeEvent("hashchange")); } } }, "Remove"))),
    s.error ? h("div", { class: "callout warn", style: { marginTop: "10px" } }, "Ingestion failed: ", s.error) : null,
    s.records ? h("div", { class: "grid g4", style: { marginTop: "12px" } },
      mini("Records loaded", fmt.n(s.records)), mini("Time taken", fmt.ms(s.duration_ms)), mini("Ingested", fmt.dt(s.ingested_at)),
      mini("Validation", v ? `${v.errors} errors · ${v.warnings} warnings` : "–")) : null,
    s.records ? h("div", { class: "small muted", style: { marginTop: "6px" } }, `Origin: ${s.origin || "–"} · Columns: ${s.columns.join(", ")} · Baseline for drift/anomaly checks: ${s.baseline || "–"} · Loads: ${s.load_count}`) : null,
    s.reviewed_by ? h("div", { class: "small", style: { marginTop: "4px" } }, `Go-ahead: ${s.reviewed_by} ${s.reviewed_at ? "· " + fmt.dt(s.reviewed_at) : ""}`) : null,
  );
  if (s.records) card.append(h("div", { class: "row", style: { marginTop: "10px" } },
    h("button", { class: s.status === "review_required" ? "primary" : "", onclick: () => reviewDialog(wf, s.id) }, s.status === "review_required" ? "⚠ Review AI validation (required)" : "View validation report"),
    h("button", { onclick: () => dataViewer(s.id, null, s.name) }, "Browse data"),
    h("button", { onclick: () => loadsDialog(s) }, "Load history")));
  return card;
}
const mini = (l, v) => h("div", {}, h("div", { class: "small muted" }, l), h("div", { style: { fontWeight: 600 } }, v));

function addSourceDialog(wf) {
  const name = h("input", { placeholder: "e.g. GL, MA, FA, RR" });
  const method = h("select", {}, ["file", "api", "database", "mq"].map((m) => h("option", { value: m }, { file: "File upload", api: "REST API", database: "Database table / query", mq: "Message queue topic" }[m])));
  const extra = h("div", { class: "stack" });
  const inputs = {};
  const draw = () => {
    clear(extra);
    const m = method.value;
    if (m === "file") extra.append(h("p", { class: "small muted" }, "You will upload the file after creating the source (CSV/TXT/XLS/XLSX/JSON/XML)."));
    if (m === "api") {
      inputs.url = h("input", { placeholder: "http://127.0.0.1:5003/api/ma/transactions" });
      inputs.data_path = h("input", { placeholder: "data", value: "data" });
      inputs.page_size = h("input", { type: "number", value: "5000" });
      inputs.header = h("input", { placeholder: "Authorization: Bearer ${MA_API_TOKEN}  (optional)" });
      extra.append(field("Endpoint URL", inputs.url), h("div", { class: "grid g2" }, field("JSON path to records", inputs.data_path), field("Page size", inputs.page_size)),
        field("Header (secrets via ${ENV_VAR})", inputs.header), h("p", { class: "small muted" }, "Pagination is detected from page/per_page/total_pages fields."));
    }
    if (m === "database") {
      inputs.url = h("input", { placeholder: "sqlite:///./var/demo.db  or  oracle+oracledb://${DB_USER}:${DB_PASS}@host/svc" });
      inputs.table = h("input", { placeholder: "table name" });
      inputs.query = h("textarea", { placeholder: "or a read-only SELECT query" });
      extra.append(field("SQLAlchemy connection URL", inputs.url), field("Table", inputs.table), field("Query (optional)", inputs.query),
        h("p", { class: "small muted" }, "Credentials are referenced as ${ENV_VAR}, never stored in the workflow."));
    }
    if (m === "mq") {
      inputs.topic = h("input", { placeholder: "e.g. rr-feed" });
      extra.append(field("Topic", inputs.topic), h("p", { class: "small muted" }, "Publish JSON records with POST /api/mq/{topic}; ingestion drains unconsumed messages."));
    }
  };
  method.addEventListener("change", draw);
  draw();
  modal({ title: "Add data source", body: h("div", { class: "stack" }, field("Source name *", name), field("Method of ingestion", method), extra),
    actions: [{ label: "Cancel" }, { label: "Add source", primary: true, onClick: async () => {
      const m = method.value;
      const config = {};
      if (m === "api") {
        config.url = inputs.url.value.trim(); config.data_path = inputs.data_path.value.trim();
        config.pagination = { type: "auto", page_size: Number(inputs.page_size.value || 1000) };
        const hv = inputs.header.value.trim();
        if (hv.includes(":")) config.headers = { [hv.split(":")[0].trim()]: hv.slice(hv.indexOf(":") + 1).trim() };
      }
      if (m === "database") { config.url = inputs.url.value.trim(); config.table = inputs.table.value.trim(); config.query = inputs.query.value.trim(); }
      if (m === "mq") config.topic = inputs.topic.value.trim();
      await api.post(`/api/workflows/${wf.id}/sources`, { name: name.value.trim(), method: m, config });
      toast("Source added", "ok");
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    } }] });
}

async function loadsDialog(s) {
  const loads = await api.get(`/api/sources/${s.id}/loads`);
  modal({ title: `${s.name} - load history`, wide: true, body: table([
    { label: "#", key: "load_no" }, { label: "Method", key: "method" }, { label: "Origin", key: "origin" },
    { label: "Records", cls: "right", render: (l) => fmt.n(l.records) }, { label: "Time", render: (l) => fmt.ms(l.duration_ms) },
    { label: "Status", render: (l) => badge(l.status) }, { label: "Validation", render: (l) => l.validation ? `${l.validation.errors}E / ${l.validation.warnings}W` : "–" },
    { label: "By", key: "user" }, { label: "Finished", render: (l) => fmt.dt(l.finished_at) }], loads) });
}

export async function reviewDialog(wf, sid) {
  const s = await api.get(`/api/sources/${sid}`);
  const v = s.validation || {};
  const exclude = new Set();
  const body = h("div", { class: "stack" });
  body.append(h("div", { class: "callout ai" }, h("b", {}, "AI-enabled data validation. "),
    `${v.summary?.errors ?? 0} error(s), ${v.summary?.warnings ?? 0} warning(s) across ${fmt.n(v.summary?.records)} records. `,
    "Processing is paused until you give a Go-Ahead or apply corrections. Baseline: ", v.baseline || "none"));
  if (!v.issues?.length) body.append(h("div", { class: "empty" }, "✓ No data-quality issues detected."));
  for (const i of v.issues || []) {
    const cb = h("input", { type: "checkbox", onchange: (e) => e.target.checked ? exclude.add(i.id) : exclude.delete(i.id) });
    body.append(h("div", { class: `issue ${i.severity}` },
      h("div", { class: "row between" }, h("div", {}, badge(i.severity), " ", badge(i.check, "info"), " ", h("b", {}, i.message)),
        h("div", { class: "row" }, i.rows?.length ? h("label", { class: "check small" }, cb, "Exclude these rows") : null,
          i.rows?.length ? h("button", { class: "small", onclick: () => dataViewer(sid, i.id, `${s.name} · ${i.id}`) }, "View / edit rows") : null)),
      i.ai_model ? h("div", { class: "small muted" }, `Model: ${i.ai_model} · trained on ${i.ai_trained_on} · threshold ${i.ai_threshold}`) : null,
      i.breakdown && Object.keys(i.breakdown).length ? h("div", { class: "small" }, Object.entries(i.breakdown).map(([k, n]) => `${n} × ${k}`).join(" · ")) : null,
      i.samples?.length ? h("div", { class: "small muted mono", style: { marginTop: "4px" } }, i.samples.slice(0, 4).map((x) => `row ${x.row}: ${x.value}${x.reason ? " - " + x.reason : ""}`).join("  |  ")) : null,
      i.suggestion ? h("div", { class: "small" }, "Suggestion: ", i.suggestion) : null));
  }
  if (v.rule_results?.length) body.append(h("details", {}, h("summary", {}, "Business-rule results"), table([
    { label: "Rule", key: "code" }, { label: "Field", render: (r) => `${r.field}${r.column && r.column !== r.field ? " → " + r.column : ""}` },
    { label: "Resolution", render: (r) => r.resolution || r.detail || "" }, { label: "Status", render: (r) => badge(r.status) },
    { label: "Failed", cls: "right", render: (r) => fmt.n(r.failed) }], v.rule_results)));
  if (v.drift?.has_previous) body.append(h("div", { class: "small muted" }, `Schema drift vs previous load: +${v.drift.added.length} added, -${v.drift.removed.length} removed, ${v.drift.renamed.length} renamed, ${v.drift.type_changed.length} type changes.`));
  const comment = h("textarea", { placeholder: "Reviewer comment (required to proceed despite errors)" });
  body.append(field("Comment", comment));
  (v.corrections || []).forEach((c) => body.append(h("div", { class: "small muted" }, `Correction by ${c.by}: ${c.changes.join("; ")}`)));
  const canReview = ["review_required", "ready"].includes(s.status);
  modal({ title: `Validation review - ${s.name}`, wide: true, body,
    actions: canReview ? [{ label: "Close" },
      { label: "Apply corrections (exclude selected)", onClick: async () => {
        if (!exclude.size) { toast("Tick 'Exclude these rows' on at least one issue, or edit rows in the data viewer", "err"); return false; }
        await api.post(`/api/sources/${sid}/review`, { decision: "correct", comment: comment.value, corrections: [...exclude].map((id) => ({ action: "exclude_rows", issue_id: id })) });
        toast("Corrections applied - data re-validated", "ok"); window.dispatchEvent(new HashChangeEvent("hashchange"));
      } },
      { label: "✓ Go-Ahead", primary: true, onClick: async () => {
        await api.post(`/api/sources/${sid}/review`, { decision: "go_ahead", comment: comment.value });
        toast(`${s.name} approved for processing`, "ok"); window.dispatchEvent(new HashChangeEvent("hashchange"));
      } }] : [{ label: "Close" }] });
}

export async function dataViewer(sid, issueId, title) {
  let offset = 0;
  const holder = h("div");
  const q = h("input", { placeholder: "Search values…" });
  const edits = [];
  const load = async () => {
    const d = await api.get(`/api/sources/${sid}/rows?offset=${offset}&limit=50${issueId ? `&issue_id=${issueId}` : ""}${q.value ? `&q=${encodeURIComponent(q.value)}` : ""}`);
    clear(holder).append(h("div", { class: "small muted", style: { marginBottom: "6px" } }, `${fmt.n(d.total)} row(s) · showing ${offset + 1}-${Math.min(offset + 50, d.total)} · double-click a cell to correct it`),
      h("div", { class: "tablewrap", style: { maxHeight: "460px" } }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", {}, "row"), d.columns.map((c) => h("th", {}, c)))),
        h("tbody", {}, d.rows.map((r) => h("tr", {}, h("td", { class: "muted" }, r._row), d.columns.map((c) => {
          const td = h("td", { class: "mono", title: "double-click to edit" }, r[c] ?? "∅");
          td.addEventListener("dblclick", () => {
            const inp = h("input", { value: r[c] ?? "", style: { width: "120px" } });
            td.replaceChildren(inp); inp.focus();
            inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { edits.push({ action: "set_value", row: r._row, column: c, value: inp.value }); td.replaceChildren(h("b", {}, inp.value)); td.style.background = "#fff6d6"; } });
          });
          return td;
        })))))),
      h("div", { class: "row", style: { marginTop: "8px" } },
        h("button", { class: "small", disabled: offset === 0, onclick: () => { offset = Math.max(0, offset - 50); load(); } }, "‹ Prev"),
        h("button", { class: "small", disabled: offset + 50 >= d.total, onclick: () => { offset += 50; load(); } }, "Next ›")));
  };
  q.addEventListener("keydown", (e) => { if (e.key === "Enter") { offset = 0; load(); } });
  modal({ title: `Data - ${title}`, wide: true, body: h("div", { class: "stack" }, q, holder),
    actions: [{ label: "Close" }, { label: "Save cell corrections", primary: true, onClick: async () => {
      if (!edits.length) { toast("No edits (double-click a cell, type, press Enter)", "err"); return false; }
      await api.post(`/api/sources/${sid}/review`, { decision: "correct", comment: "manual cell corrections", corrections: edits });
      toast(`${edits.length} correction(s) saved and re-validated`, "ok"); window.dispatchEvent(new HashChangeEvent("hashchange"));
    } }] });
  await load();
}

// ------------------------------------------------------------ 4 rules & tolerances
async function stepRules(el, wf) {
  const [rules, fxRef] = await Promise.all([api.get("/api/rules"), api.get("/api/reference/fx")]);
  const c = wf.config || {};
  const t = c.tolerances || {};
  const inp = (k, v, step = "any") => h("input", { type: "number", step, min: 0, value: v, "data-k": k });
  const tol = { amount_abs: inp("amount_abs", t.amount_abs ?? 0.01), amount_pct: inp("amount_pct", t.amount_pct ?? 0.1), date_days: inp("date_days", t.date_days ?? 0, 1),
                aggregate_pct: inp("aggregate_pct", t.aggregate_pct ?? 0.1), aggregate_abs: inp("aggregate_abs", t.aggregate_abs ?? 1) };
  const cap = h("input", { type: "number", value: c.materiality_cap ?? 1000000 });
  const deadline = h("input", { type: "date", value: c.close_deadline || "" });
  const applyAll = h("input", { type: "checkbox", checked: c.rules?.apply_all !== false });
  const selected = new Set(c.rules?.codes || []);
  const groups = c.mapping?.groups || [];
  const dims = new Set(c.extra_dimensions || []);
  const fxOn = h("input", { type: "checkbox", checked: !!c.fx?.enabled });
  const fxRates = h("textarea", { class: "mono", style: { minHeight: "120px" } }, JSON.stringify(c.fx?.rates || fxRef.rates, null, 1));
  const recips = h("input", { value: c.alerts?.recipients || "", placeholder: "controller@bank.com, recon-team@bank.com" });
  el.append(h("div", { class: "grid g2" },
    h("div", { class: "card stack" }, h("h2", {}, "Tolerances & thresholds"),
      h("div", { class: "grid g2" }, field("Amount tolerance (absolute)", tol.amount_abs), field("Amount tolerance (%)", tol.amount_pct),
        field("Date tolerance (days)", tol.date_days), field("Aggregate variance threshold (%)", tol.aggregate_pct),
        field("Aggregate tolerance (absolute)", tol.aggregate_abs), field("Materiality cap (for scoring)", cap)),
      field("Close deadline (raises priority as it approaches)", deadline),
      h("div", {}, h("div", { class: "small", style: { fontWeight: 600, marginBottom: "4px" } }, "Additional roll-up dimensions (dimensional reconciliation)"),
        groups.length ? h("div", { class: "row" }, groups.filter((g) => !["key", "reconcile", "dimension"].includes(g.role)).map((g) => h("label", { class: "check" },
          h("input", { type: "checkbox", checked: dims.has(g.id), onchange: (e) => e.target.checked ? dims.add(g.id) : dims.delete(g.id) }), g.name)))
          : h("div", { class: "small muted" }, "Map fields first.")),
      h("label", { class: "check" }, fxOn, "Normalise materiality to USD with reference FX rates"), fxRates,
      field("Critical-break e-mail alert recipients", recips)),
    h("div", { class: "card stack" }, h("div", { class: "row between" }, h("h2", { style: { margin: 0 } }, "Business rules applied at ingestion"), h("a", { href: "#/rules" }, "Manage rules →")),
      h("label", { class: "check" }, applyAll, "Apply all active rules"),
      h("div", { class: "tablewrap", style: { maxHeight: "420px" } }, table([
        { label: "", render: (r) => h("input", { type: "checkbox", checked: selected.has(r.code), onchange: (e) => e.target.checked ? selected.add(r.code) : selected.delete(r.code) }) },
        { label: "Code", key: "code" }, { label: "Field", key: "field" }, { label: "Type", key: "rule_type" },
        { label: "Rule", render: (r) => h("span", { class: "small" }, r.message || r.param) }, { label: "Active", render: (r) => badge(r.active ? "active" : "off", r.active ? "success" : "low") }], rules)))));
  el.append(h("div", { class: "row", style: { marginTop: "12px" } }, h("button", { class: "primary", onclick: async () => {
    try {
      const fx = { enabled: fxOn.checked, base: "USD", rates: JSON.parse(fxRates.value || "{}") };
      await api.patch(`/api/workflows/${wf.id}`, {
        tolerances: Object.fromEntries(Object.entries(tol).map(([k, i]) => [k, Number(i.value)])),
        materiality_cap: Number(cap.value), close_deadline: deadline.value || "", extra_dimensions: [...dims],
        rules: { apply_all: applyAll.checked, codes: [...selected] }, fx, alerts: { recipients: recips.value },
      });
      toast("Rules & tolerances saved", "ok"); location.hash = `#/workflows/${wf.id}/outbound`;
    } catch (e) { fail(e); }
  } }, "Save & continue")));
}

// ------------------------------------------------------------ 5 outbound
function stepOutbound(el, wf) {
  const methods = wf.config?.outbound?.methods || [];
  const get = (t) => methods.find((m) => m.type === t);
  const on = (t) => h("input", { type: "checkbox", checked: !!get(t) });
  const api_ = { on: on("api"), target: h("input", { value: get("api")?.target || "", placeholder: "https://example.com/webhook (optional)" }) };
  const file = { on: on("file"), target: h("input", { value: get("file")?.target || "", placeholder: `workflow_${wf.id}` }),
                 pdf: h("input", { type: "checkbox", checked: (get("file")?.formats || ["pdf", "xlsx", "csv"]).includes("pdf") }),
                 xlsx: h("input", { type: "checkbox", checked: (get("file")?.formats || ["pdf", "xlsx", "csv"]).includes("xlsx") }),
                 csv: h("input", { type: "checkbox", checked: (get("file")?.formats || ["pdf", "xlsx", "csv"]).includes("csv") }) };
  const email = { on: on("email"), target: h("input", { value: get("email")?.target || "", placeholder: "team@bank.com, auditor@bank.com" }) };
  const db = { on: on("database"), target: h("input", { value: get("database")?.target || "", placeholder: "sqlite:///./var/outbound.db (default) or ${OUT_DB_URL}" }),
               prefix: h("input", { value: get("database")?.table_prefix || "onerecon_" }) };
  const block = (title, cb, desc, ...fields) => h("div", { class: "card stack" }, h("label", { class: "check", style: { fontWeight: 700 } }, cb, title), h("div", { class: "small muted" }, desc), ...fields);
  el.append(h("div", { class: "grid g2" },
    block("API endpoint", api_.on, "Results are served at GET /api/outbound/runs/{id} (X-API-Key or bearer token); optionally POSTed to a webhook.", field("Webhook URL", api_.target)),
    block("File / PDF export", file.on, "Reports are written to var/outbound/<folder> after every run.", field("Folder", file.target),
      h("div", { class: "row" }, h("label", { class: "check" }, file.pdf, "PDF"), h("label", { class: "check" }, file.xlsx, "Excel"), h("label", { class: "check" }, file.csv, "CSV"))),
    block("E-mail the report", email.on, "Sent via SMTP when configured, otherwise saved as .eml in var/outbox.", field("Recipients", email.target)),
    block("Write outcomes to a database", db.on, "Summary and breaks are appended to <prefix>runs / <prefix>breaks.", field("SQLAlchemy URL", db.target), field("Table prefix", db.prefix))));
  el.append(h("div", { class: "row", style: { marginTop: "12px" } }, h("button", { class: "primary", onclick: async () => {
    const out = [];
    if (api_.on.checked) out.push({ type: "api", target: api_.target.value.trim() });
    if (file.on.checked) out.push({ type: "file", target: file.target.value.trim(), formats: ["pdf", "xlsx", "csv"].filter((f) => file[f].checked) });
    if (email.on.checked) out.push({ type: "email", target: email.target.value.trim() });
    if (db.on.checked) out.push({ type: "database", target: db.target.value.trim(), table_prefix: db.prefix.value.trim() });
    try { await api.patch(`/api/workflows/${wf.id}`, { outbound: { methods: out, on_failure: true } }); toast("Outbound delivery saved", "ok"); location.hash = `#/workflows/${wf.id}/run`; } catch (e) { fail(e); }
  } }, "Save & continue")));
}

// ------------------------------------------------------------ 6 review & run
async function stepRun(el, wf) {
  const checks = [
    [wf.sources.length >= 2, `At least two data sources (${wf.sources.length})`],
    [wf.sources.every((s) => s.status === "ready"), "All sources ingested and validated (Go-Ahead given)"],
    [!!wf.config?.mapping, "Field mapping saved"],
    [(wf.config?.outbound?.methods || []).length > 0, "Outbound delivery configured"],
  ];
  el.append(h("div", { class: "grid g2" },
    h("div", { class: "card stack" }, h("h2", {}, "Pre-run checklist"),
      checks.map(([ok, t]) => h("div", { class: "row" }, h("span", { style: { color: ok ? "var(--common)" : "var(--crit)", fontWeight: 700 } }, ok ? "✓" : "✕"), t)),
      h("button", { class: "primary", onclick: () => runWorkflow(wf.id), disabled: !checks.slice(0, 3).every(([ok]) => ok) }, "▶ Run reconciliation"),
      h("p", { class: "small muted" }, "The run executes transactional, monetary (totals) and dimensional (roll-up) reconciliation, AI root-cause analysis and prioritisation, then delivers outcomes.")),
    h("div", { class: "card stack", id: "forecast" }, h("h2", {}, "Proactive alerts & predicted breaks"),
      state.user.role === "investigator" ? h("div", {}, spinner(), " forecasting from history…") : h("div", { class: "small muted" }, "Predictive reconciliation is available to investigators."))));
  if (state.user.role === "investigator") {
    const box = el.querySelector("#forecast");
    try {
      const fc = await api.get(`/api/workflows/${wf.id}/forecast`);
      box.lastChild.remove();
      box.append(h("div", { class: "small muted" }, `Based on ${fc.runs_used} prior run(s) of workflows reconciling the same systems. ${fc.method}.`));
      (fc.alerts || []).forEach((a) => box.append(h("div", { class: `issue ${a.level === "critical" ? "error" : a.level === "warning" ? "warning" : "info"}` }, a.text)));
      (fc.signals || []).forEach((s) => box.append(h("div", { class: "issue info small" }, "Pre-run signal: ", s.text)));
      if (fc.expected?.length) box.append(table([{ label: "System", key: "source" }, { label: "Break type", render: (e) => fmt.label(e.category) },
        { label: "History", render: (e) => e.history.join(" → ") }, { label: "Forecast", cls: "right", render: (e) => h("b", {}, fmt.n(e.forecast)) }, { label: "Trend", key: "trend" }], fc.expected.slice(0, 8)));
      if (!fc.runs_used && !fc.signals?.length) box.append(h("div", { class: "empty small" }, "No history yet - forecasts appear after the first runs."));
    } catch (e) { box.lastChild.replaceWith(h("div", { class: "small muted" }, e.message)); }
  }
}

function stepHistory(el, wf) {
  el.append(h("div", { class: "card flush" }, table([
    { label: "Run", render: (r) => h("a", { href: `#/runs/${r.id}` }, `#${r.run_no}`) }, { label: "Status", render: (r) => badge(r.status) },
    { label: "Period", key: "period" }, { label: "Triggered by", key: "triggered_by" },
    { label: "Matched", cls: "right", render: (r) => fmt.n(r.summary.matched) }, { label: "Unmatched", cls: "right", render: (r) => fmt.n(r.summary.unmatched) },
    { label: "% reconciled", cls: "right", render: (r) => fmt.pct(r.summary.pct_reconciled) }, { label: "Breaks", cls: "right", render: (r) => fmt.n(r.summary.breaks) },
    { label: "Duration", cls: "right", render: (r) => fmt.ms(r.duration_ms) }, { label: "Started", render: (r) => fmt.dt(r.started_at) },
    { label: "Report", render: (r) => ["success", "failed"].includes(r.status) ? h("button", { class: "small", onclick: () => api.download(`/api/runs/${r.id}/report/pdf`) }, "PDF") : "–" },
  ], wf.run_history, { onRow: (r) => (location.hash = `#/runs/${r.id}`), empty: "No runs yet" })));
}

export { md };
