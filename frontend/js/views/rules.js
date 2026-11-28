import { api } from "../api.js";
import { h, badge, table, modal, field, fail, toast, confirmDialog, loading } from "../ui.js";
import { render } from "../app.js";

const TYPES = ["REGEX", "DATE", "RANGE", "LOOKUP", "NOTNULL", "LENGTH", "UNIQUE", "EXPR", "DEFINE", "SUM", "INGEST"];
const HELP = { REGEX: "regular expression, e.g. ^ACC\\d{4}$", DATE: "strftime format, e.g. %Y-%m-%d", RANGE: "min,max e.g. 0,100000", LOOKUP: "allowed values, comma separated",
  NOTNULL: "(no parameter)", LENGTH: "min,max characters", UNIQUE: "(no parameter)", EXPR: "boolean expression over columns, e.g. Amount <= 50000 or Currency == 'USD'",
  DEFINE: "key spec, e.g. GL:gl_account_id;MA:ma_customer_key", SUM: "aggregation, e.g. KEYS=gl_account_id", INGEST: "informational" };

export async function renderRules(el) {
  loading(el);
  const rules = await api.get("/api/rules");
  el.innerHTML = "";
  const up = h("input", { type: "file", accept: ".txt,.csv", style: { display: "none" }, onchange: async () => {
    try { const r = await api.upload("/api/rules/upload?replace=true", up.files[0]); toast(`${r.created} created, ${r.updated} updated`, "ok"); render(); } catch (e) { fail(e); }
  } });
  el.append(h("div", { class: "row between", style: { marginBottom: "12px" } },
    h("div", {}, h("h1", {}, "Business rules"), h("div", { class: "muted" }, "Validated during ingestion; failures pause the load for review. New rule types and rules are accepted dynamically.")),
    h("div", { class: "row" }, h("button", { onclick: () => up.click() }, "⤒ Upload rules file"), up, h("button", { class: "primary", onclick: () => editRule() }, "+ New rule"))));
  el.append(h("div", { class: "card flush" }, table([
    { label: "Code", render: (r) => h("b", {}, r.code) }, { label: "Field", key: "field" }, { label: "Type", render: (r) => badge(r.rule_type, "info") },
    { label: "Parameter", render: (r) => h("span", { class: "mono small" }, r.param) }, { label: "Message", render: (r) => h("span", { class: "small" }, r.message) },
    { label: "Severity", render: (r) => badge(r.severity) }, { label: "Active", render: (r) => badge(r.active ? "active" : "inactive", r.active ? "success" : "low") },
    { label: "", render: (r) => h("div", { class: "row" }, h("button", { class: "small", onclick: () => editRule(r) }, "Edit"), h("button", { class: "small", onclick: () => testRule(r) }, "Test"),
      h("button", { class: "small danger", onclick: async () => { if (await confirmDialog("Delete rule", `Delete ${r.code}?`, "Delete", true)) { await api.del(`/api/rules/${r.code}`).catch(fail); render(); } } }, "Delete")) },
  ], rules)));
}

function form(r = {}) {
  const f = {
    code: h("input", { value: r.code || "", disabled: !!r.code }), field: h("input", { value: r.field || "" }),
    rule_type: h("select", {}, TYPES.map((t) => h("option", { selected: r.rule_type === t }, t))),
    param: h("input", { value: r.param || "" }), message: h("input", { value: r.message || "" }),
    severity: h("select", {}, ["error", "warning"].map((s) => h("option", { selected: r.severity === s }, s))),
    active: h("input", { type: "checkbox", checked: r.active !== false }), applies: h("input", { value: (r.applies_to || []).join(", "), placeholder: "optional explicit columns, e.g. gl_account_id" }),
  };
  const help = h("div", { class: "small muted" }, HELP[f.rule_type.value]);
  f.rule_type.addEventListener("change", () => (help.textContent = HELP[f.rule_type.value]));
  const body = h("div", { class: "stack" }, h("div", { class: "grid g2" }, field("Code", f.code), field("Field", f.field)), h("div", { class: "grid g2" }, field("Type", f.rule_type), field("Severity", f.severity)),
    field("Parameter", f.param), help, field("Message", f.message), field("Applies to columns", f.applies), h("label", { class: "check" }, f.active, "Active"));
  const value = () => ({ code: f.code.value.trim(), field: f.field.value.trim(), rule_type: f.rule_type.value, param: f.param.value, message: f.message.value, severity: f.severity.value,
    active: f.active.checked, applies_to: f.applies.value.split(",").map((s) => s.trim()).filter(Boolean) });
  return { body, value };
}

function editRule(r) {
  const fm = form(r);
  modal({ title: r ? `Edit ${r.code}` : "New business rule", body: fm.body, actions: [{ label: "Cancel" }, { label: "Save", primary: true, onClick: async () => {
    if (r) await api.put(`/api/rules/${r.code}`, fm.value()); else await api.post("/api/rules", fm.value());
    toast("Rule saved", "ok"); render();
  } }] });
}

async function testRule(r) {
  const wfs = await api.get("/api/workflows");
  const opts = wfs.flatMap((w) => w.sources.filter((s) => s.records).map((s) => [s.id, `${w.name} · ${s.name}`]));
  const sel = h("select", {}, opts.map(([id, l]) => h("option", { value: id }, l)));
  const out = h("div");
  modal({ title: `Test ${r.code}`, body: h("div", { class: "stack" }, field("Against source", sel), out), actions: [{ label: "Close" }, { label: "Run test", primary: true, onClick: async () => {
    const res = await api.post("/api/rules/test", { ...r, source_id: Number(sel.value) });
    out.replaceChildren(h("div", { class: "callout" }, `${res.status}: ${res.failed ?? 0} of ${res.checked ?? 0} failed · column ${res.column || "–"} (${res.resolution || res.detail || ""})`),
      h("div", { class: "small mono" }, (res.samples || []).map((s) => `row ${s.row}: ${typeof s.value === "object" ? JSON.stringify(s.value) : s.value}`).join(" | ")));
    return false;
  } }] });
}
