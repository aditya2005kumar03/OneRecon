// Shared break list + break detail drawer (maker-checker actions, RCA, lineage).
import { api } from "../api.js";
import { h, clear, badge, fmt, table, modal, field, fail, toast, drawer, prio, spinner } from "../ui.js";
import { state } from "../app.js";
import { lineageGraph } from "./lineage.js";

const CATS = ["MISSING_RECORD", "DUPLICATE_RECORD", "UNEXPECTED_RECORD", "AMOUNT_MISMATCH", "TIMING_DIFFERENCE", "ATTRIBUTE_MISMATCH", "MAPPING_BREAK", "KEY_MISMATCH", "DUPLICATE_KEY", "DATA_QUALITY", "ROLLUP_VARIANCE", "TOTAL_VARIANCE"];
let RES_CATS = null;
async function resCats() { if (!RES_CATS) RES_CATS = (await api.get("/api/integrations")).resolution_categories; return RES_CATS; }

export function breakList(container, { base, defaults = {}, showWorkflow = false, sources = [], onChange } = {}) {
  const f = { status: "", category: "", priority: "", source: "", level: "transaction", q: "", sort: "risk", offset: 0, mask: "", ...defaults };
  const selected = new Set();
  const isInv = state.user.role === "investigator", isApp = state.user.role === "approver";
  const list = h("div");
  const sel = (key, opts) => { const s = h("select", { onchange: () => { f[key] = s.value; f.offset = 0; load(); } }, opts.map(([v, l]) => h("option", { value: v, selected: f[key] === v }, l))); return s; };
  const q = h("input", { placeholder: "Search key, account, code, cause…", value: f.q, onkeydown: (e) => { if (e.key === "Enter") { f.q = q.value; f.offset = 0; load(); } } });
  const levelTabs = h("div", { class: "tabs" }, [["transaction", "Transaction breaks"], ["dimension", "Roll-up (dimensional)"], ["aggregate", "Totals (monetary)"], ["", "All levels"]].map(([v, l]) =>
    h("button", { class: f.level === v ? "active" : "", onclick: (e) => { f.level = v; f.offset = 0; levelTabs.querySelectorAll("button").forEach((b) => b.classList.remove("active")); e.target.classList.add("active"); load(); } }, l)));
  const bulkBar = h("div", { class: "row" });
  const justFile = h("input", { type: "file", accept: ".csv,.xlsx,.xls", style: { display: "none" }, onchange: () => uploadFile(justFile, "/api/breaks/justifications/upload") });
  const decFile = h("input", { type: "file", accept: ".csv,.xlsx,.xls", style: { display: "none" }, onchange: () => uploadFile(decFile, "/api/breaks/decisions/upload") });
  async function uploadFile(inp, url) {
    if (!inp.files[0]) return;
    try { const r = await api.upload(url, inp.files[0]); toast(`${r.applied} of ${r.rows} row(s) applied${r.errors.length ? `, ${r.errors.length} error(s): ${r.errors.slice(0, 3).map((e) => `line ${e.line} ${e.error}`).join("; ")}` : ""}`, r.errors.length ? "err" : "ok"); load(); onChange?.(); } catch (e) { fail(e); }
    inp.value = "";
  }
  const drawBulk = () => {
    clear(bulkBar).append(h("span", { class: "small muted" }, `${selected.size} selected`));
    if (isInv) bulkBar.append(
      h("button", { class: "small", disabled: !selected.size, onclick: () => bulkSubmit(true) }, "✓ Accept AI cause"),
      h("button", { class: "small", disabled: !selected.size, onclick: () => bulkSubmit(false) }, "✎ Submit cause…"),
      h("button", { class: "small", title: "CSV/XLSX columns: code, cause, category", onclick: () => justFile.click() }, "⤒ Upload justifications"), justFile);
    if (isApp) bulkBar.append(
      h("button", { class: "small primary", disabled: !selected.size, onclick: () => bulkDecide("approve") }, "✓ Approve selected"),
      h("button", { class: "small danger", disabled: !selected.size, onclick: () => bulkDecide("reject") }, "✕ Reject selected"),
      h("button", { class: "small", title: "CSV/XLSX columns: code, decision (approve/reject), comment", onclick: () => decFile.click() }, "⤒ Upload approvals file"), decFile);
  };
  async function bulkSubmit(accept) {
    const cats = await resCats();
    if (accept) {
      const r = await api.post("/api/breaks/bulk-submit", { ids: [...selected], action: "accept_ai" }).catch(fail);
      if (r) { toast(`${r.submitted} submitted${r.skipped.length ? `, ${r.skipped.length} skipped` : ""}`, "ok"); selected.clear(); load(); onChange?.(); }
      return;
    }
    const cause = h("textarea", { placeholder: "Cause of the break(s)" });
    const cat = h("select", {}, cats.map((c) => h("option", {}, c)));
    modal({ title: `Submit cause for ${selected.size} break(s)`, body: h("div", { class: "stack" }, field("Cause (overrides AI)", cause), field("Resolution category", cat)),
      actions: [{ label: "Cancel" }, { label: "Submit", primary: true, onClick: async () => {
        const r = await api.post("/api/breaks/bulk-submit", { ids: [...selected], action: "override", cause: cause.value, category: cat.value });
        toast(`${r.submitted} submitted${r.skipped.length ? `, ${r.skipped.length} skipped` : ""}`, "ok"); selected.clear(); load(); onChange?.();
      } }] });
  }
  async function bulkDecide(decision) {
    const c = h("textarea", { placeholder: decision === "reject" ? "Reason (required)" : "Comment (optional)" });
    modal({ title: `${decision === "approve" ? "Approve" : "Reject"} ${selected.size} break(s)`, body: field("Comment", c),
      actions: [{ label: "Cancel" }, { label: decision === "approve" ? "Approve" : "Reject", primary: decision === "approve", danger: decision === "reject", onClick: async () => {
        const r = await api.post("/api/breaks/bulk-decision", { ids: [...selected], decision, comment: c.value });
        toast(`${r.decided} ${decision}d${r.skipped.length ? `, ${r.skipped.length} skipped (${r.skipped[0].reason})` : ""}`, r.skipped.length ? "err" : "ok"); selected.clear(); load(); onChange?.();
      } }] });
  }
  container.append(
    levelTabs,
    h("div", { class: "row", style: { marginBottom: "10px" } }, q,
      sel("status", [["", "Any status"], ["OPEN", "Open"], ["SUBMITTED", "Submitted"], ["APPROVED", "Approved"], ["REJECTED", "Rejected"], ["LINKED", "Linked (explained roll-ups)"], ["OPEN,REJECTED,SUBMITTED", "Actionable"]]),
      sel("priority", [["", "Any priority"], ["critical", "Critical"], ["high", "High"], ["medium", "Medium"], ["low", "Low"], ["critical,high", "Critical + high"]]),
      sel("category", [["", "Any type"], ...CATS.map((c) => [c, fmt.label(c)])]),
      sources.length ? sel("source", [["", "Any system"], ...sources.map((s) => [s, s])]) : null,
      sel("sort", [["risk", "Sort: risk score"], ["difference", "Sort: materiality"], ["code", "Sort: code"], ["category", "Sort: type"]]),
      sel("mask", [["", "Masking: default"], ["1", "Mask sensitive"], ["0", "Show unmasked (audited)"]])),
    bulkBar, list);
  drawBulk();

  async function load() {
    clear(list).append(h("div", { class: "empty" }, spinner(), " Loading breaks…"));
    const p = new URLSearchParams();
    Object.entries(f).forEach(([k, v]) => { if (v !== "" && v !== null && v !== undefined) p.set(k, v); });
    p.set("limit", 50);
    let d;
    try { d = await api.get(`${base}${base.includes("?") ? "&" : "?"}${p}`); } catch (e) { clear(list).append(h("div", { class: "empty" }, e.message)); return; }
    selected.clear(); drawBulk();
    const all = h("input", { type: "checkbox", onchange: () => { d.items.forEach((b) => all.checked ? selected.add(b.id) : selected.delete(b.id)); list.querySelectorAll("input[data-bid]").forEach((c) => (c.checked = all.checked)); drawBulk(); } });
    const cols = [
      { label: all, render: (b) => h("input", { type: "checkbox", "data-bid": b.id, onchange: (e) => { e.target.checked ? selected.add(b.id) : selected.delete(b.id); drawBulk(); } }) },
      { label: "Code", render: (b) => h("span", { class: "mono small" }, b.code) },
      showWorkflow ? { label: "Workflow", render: (b) => h("span", { class: "small" }, `#${b.workflow_id}`) } : null,
      { label: "Type", render: (b) => h("div", {}, h("b", {}, fmt.label(b.category)), h("div", { class: "small muted" }, b.sub_category)) },
      { label: "Key / account", render: (b) => h("div", {}, h("span", { class: "mono small" }, b.key), b.account ? h("div", { class: "small muted" }, b.account) : null) },
      { label: "System", render: (b) => b.deviating_source },
      { label: "Difference", cls: "right", render: (b) => b.difference !== null ? fmt.money(b.difference) : (b.materiality ? h("span", { class: "muted" }, fmt.money(b.materiality)) : "–") },
      { label: "Priority", render: (b) => prio(b.priority, b.risk_score) },
      { label: "AI root cause", render: (b) => h("div", { class: "small", style: { maxWidth: "420px" } }, b.ai_root_cause.length > 170 ? b.ai_root_cause.slice(0, 170) + "…" : b.ai_root_cause, b.learned ? h("span", { class: "badge b-info", style: { marginLeft: "4px" } }, "learned") : null) },
      { label: "Status", render: (b) => h("div", {}, badge(b.status), b.ticket_ref ? h("div", { class: "small muted" }, b.ticket_ref) : null) },
    ].filter(Boolean);
    clear(list).append(h("div", { class: "card flush" }, h("div", { class: "tablewrap" }, table(cols, d.items, { onRow: (b) => openBreak(b.id, () => { load(); onChange?.(); }), empty: "No breaks match these filters 🎉" })),
      h("div", { class: "row between", style: { padding: "10px 14px" } }, h("span", { class: "small muted" }, `${fmt.n(d.total)} break(s) · ${f.offset + 1}-${Math.min(f.offset + 50, d.total)}`),
        h("div", { class: "row" }, h("button", { class: "small", disabled: f.offset === 0, onclick: () => { f.offset = Math.max(0, f.offset - 50); load(); } }, "‹ Prev"),
          h("button", { class: "small", disabled: f.offset + 50 >= d.total, onclick: () => { f.offset += 50; load(); } }, "Next ›")))));
  }
  load();
  return { reload: load };
}

export async function openBreak(id, onDone) {
  const dr = drawer(h("div", { class: "row" }, spinner(), " Loading…"), h("div"));
  let b;
  try { b = await api.get(`/api/breaks/${id}`); } catch (e) { dr.close(); fail(e); return; }
  const isInv = state.user.role === "investigator", isApp = state.user.role === "approver";
  dr.el.querySelector(".dh").firstChild.replaceWith(h("div", {}, h("div", { class: "small muted mono" }, b.code), h("h2", { style: { margin: 0 } }, fmt.label(b.category), " · ", b.sub_category)));
  const body = dr.body;
  const sb = b.score_breakdown || {};
  const vals = b.values || {};
  const valueRows = Object.entries(vals).map(([sys, v]) => typeof v === "object" && v !== null
    ? h("tr", {}, h("td", {}, h("b", {}, sys)), h("td", {}, h("div", { class: "small mono" }, Object.entries(v).map(([k, x]) => `${k}=${x ?? "∅"}`).join(" · "))))
    : h("tr", {}, h("td", {}, h("b", {}, sys)), h("td", { class: "mono" }, v ?? "∅")));
  const learned = b.learned_suggestion || {};
  body.append(
    h("div", { class: "row", style: { marginBottom: "10px" } }, badge(b.status), prio(b.priority, b.risk_score), badge(b.level, "info"), b.ticket_ref ? badge(`ticket ${b.ticket_ref}`, "info") : null,
      b.carried_from ? badge("carried forward from previous load", "info") : null),
    h("div", { class: "kv" },
      h("div", {}, "Key"), h("div", { class: "mono" }, b.key), h("div", {}, "Account"), h("div", { class: "mono" }, b.account || "–"),
      h("div", {}, "Field"), h("div", {}, b.field || "–"), h("div", {}, "Deviating system"), h("div", {}, b.deviating_source || "–"),
      h("div", {}, "Systems compared"), h("div", {}, (b.sources || []).join(", ")),
      h("div", {}, "Difference"), h("div", { title: b.difference !== null ? `exact: ${b.difference}` : "" }, b.difference !== null ? `${fmt.money(b.difference)}${b.difference_pct !== null ? ` (${fmt.n(b.difference_pct, 2)}%)` : ""}` : "–"),
      h("div", {}, "Exposure (materiality)"), h("div", {}, fmt.money(b.materiality)),
      b.fingerprint ? h("div", {}, "Break ID") : null, b.fingerprint ? h("div", { class: "mono small", title: "Stable across runs and reloads: the same transaction, field, system and break type always gets this ID." }, b.fingerprint.slice(0, 16) + "…") : null,
      b.rules_violated?.length ? h("div", {}, "Rules violated") : null, b.rules_violated?.length ? h("div", {}, b.rules_violated.join(", ")) : null),
    h("h3", { style: { marginTop: "16px" } }, "Values by system"), h("table", {}, h("tbody", {}, valueRows)),
    h("h3", { style: { marginTop: "16px" } }, "AI root-cause analysis"),
    h("div", { class: "callout ai stack" }, h("div", {}, b.ai_root_cause), h("div", {}, h("b", {}, "Recommended action: "), b.ai_recommendation),
      h("div", { class: "small muted" }, `Confidence ${fmt.n(b.ai_confidence * 100)}% · suggested category: ${b.suggested_category || "–"} · explainable signature analysis (no black box)`)),
    learned.category || learned.previous_justification ? h("div", { class: "callout", style: { marginTop: "8px" } },
      learned.text ? h("div", {}, h("b", {}, "Learned from past justifications: "), learned.text, ` (confidence ${fmt.n((learned.confidence || 0) * 100)}%)`) : null,
      (learned.examples || []).map((e) => h("div", { class: "small muted" }, `• ${e.code}: ${e.cause}`)),
      learned.previous_justification ? h("div", { style: { marginTop: "6px" } }, h("b", {}, "Previous load: "), `${learned.previous_justification.break_code} was ${learned.previous_justification.status} as '${learned.previous_justification.category}' - ${learned.previous_justification.cause || ""}`, learned.previous_justification.unchanged === true ? h("span", { class: "small muted" }, " (same values as before)") : learned.previous_justification.unchanged === false ? h("span", { class: "small" }, " (values have changed since, so re-check)") : null) : null) : null,
    h("h3", { style: { marginTop: "16px" } }, "Why this priority"),
    h("div", { class: "stack" }, ["materiality", "risk", "history", "deadline"].filter((k) => sb[k]).map((k) => h("div", {},
      h("div", { class: "row between small" }, h("span", {}, `${fmt.label(k)} (weight ${sb[k].weight * 100}%)`), h("span", {}, `${fmt.n(sb[k].score)} / 100`)),
      h("div", { class: "scorebar" }, h("i", { style: { width: `${Math.min(100, sb[k].score)}%` } })), h("div", { class: "small muted" }, sb[k].note))),
      sb.fairness ? h("div", { class: "small muted" }, "Fairness: ", sb.fairness) : null));
  // actions
  const actions = h("div", { class: "card stack", style: { marginTop: "16px" } }, h("h2", { style: { margin: 0 } }, "Maker-checker"));
  if (b.resolution_cause) actions.append(h("div", { class: "callout" }, h("b", {}, "Submitted cause"), ` (${b.cause_source?.replace("_", " ")}, by ${b.submitted_by}): `, b.resolution_cause, h("div", { class: "small muted" }, `Category: ${b.resolution_category}`)));
  if (b.decided_by) actions.append(h("div", { class: "small" }, `${b.status === "APPROVED" ? "Approved" : "Rejected"} by ${b.decided_by} · ${fmt.dt(b.decided_at)}${b.approver_comment ? ` - ${b.approver_comment}` : ""}`));
  const cats = await resCats();
  if (isInv && ["OPEN", "REJECTED"].includes(b.status)) {
    const cause = h("textarea", { placeholder: "Your explanation of the break (to override the AI)" });
    const cat = h("select", {}, cats.map((c) => h("option", { selected: c === (learned.category || b.suggested_category) }, c)));
    const comment = h("input", { placeholder: "Comment (optional)" });
    actions.append(h("div", { class: "grid g2" }, field("Resolution category", cat), field("Comment", comment)), field("Override cause", cause),
      h("div", { class: "row" },
        h("button", { class: "primary", onclick: () => submit({ action: "accept_ai", category: cat.value, comment: comment.value }) }, "✓ Keep AI root cause & submit"),
        h("button", { onclick: () => submit({ action: "override", cause: cause.value, category: cat.value, comment: comment.value }) }, "✎ Override AI & submit")));
  } else if (isApp && b.status === "SUBMITTED") {
    const comment = h("textarea", { placeholder: "Approver comment (required to reject)" });
    actions.append(field("Comment", comment), h("div", { class: "row" },
      h("button", { class: "primary", onclick: () => decide("approve", comment.value) }, "✓ Authorise (approve)"),
      h("button", { class: "danger", onclick: () => decide("reject", comment.value) }, "✕ Reject - send back")));
  } else if (b.status === "LINKED") {
    actions.append(h("div", { class: "small muted" }, "This roll-up variance is fully explained by transaction-level breaks; resolve those breaks."));
  } else {
    actions.append(h("div", { class: "small muted" }, isInv ? "Waiting for an approver." : isApp ? "An investigator must submit the cause before it can be authorised." : ""));
  }
  if (b.status !== "APPROVED") actions.append(h("div", { class: "row" }, h("button", { class: "small", onclick: async () => {
    try { const t = await api.post(`/api/breaks/${b.id}/ticket`, { system: "" }); toast(`Ticket ${t.ref} created (${t.system})`, "ok"); dr.close(); openBreak(id, onDone); } catch (e) { fail(e); }
  } }, "↗ Create Jira / ServiceNow ticket")));
  body.append(actions);

  async function submit(payload) {
    try { await api.post(`/api/breaks/${b.id}/submit`, payload); toast("Cause submitted for approval", "ok"); dr.close(); onDone?.(); } catch (e) { fail(e); }
  }
  async function decide(decision, comment) {
    try { await api.post(`/api/breaks/${b.id}/decision`, { decision, comment }); toast(`Break ${decision}d`, "ok"); dr.close(); onDone?.(); } catch (e) { fail(e); }
  }

  // lineage + history + audit
  const lin = h("div", { class: "card", style: { marginTop: "16px" } }, h("h2", {}, "Transaction lineage"), h("div", { class: "small muted" }, spinner(), " tracing…"));
  body.append(lin);
  if (b.level === "transaction") {
    api.get(`/api/breaks/${b.id}/lineage`).then((L) => { lin.lastChild.replaceWith(lineageGraph(L)); }).catch((e) => lin.lastChild.replaceWith(h("div", { class: "small muted" }, e.message)));
  } else {
    const ex = (b.ai_evidence || {}).explained;
    lin.lastChild.replaceWith(ex ? h("div", {}, h("div", { class: "small" }, `Variance ${fmt.money((b.ai_evidence || {}).variance)} · explained ${fmt.money(ex.total)} by ${ex.count} transaction break(s) · residual ${fmt.money((b.ai_evidence || {}).residual)}`),
      table([{ label: "Key", render: (i) => h("span", { class: "mono small" }, i.key) }, { label: "Type", key: "sub_category" }, { label: "Impact", cls: "right", render: (i) => fmt.money(i.impact) }], ex.items || []))
      : h("div", { class: "small muted" }, "No drill-down available."));
  }
  if (b.history_same_key?.length || b.history_same_account?.length) body.append(h("div", { class: "card", style: { marginTop: "16px" } }, h("h2", {}, "History"),
    table([{ label: "Code", render: (x) => h("span", { class: "mono small" }, x.code) }, { label: "Type", render: (x) => x.sub_category }, { label: "System", key: "deviating_source" },
      { label: "Status", render: (x) => badge(x.status) }, { label: "Justification", render: (x) => h("span", { class: "small" }, x.resolution_cause || "–") }],
      [...(b.history_same_key || []), ...(b.history_same_account || [])].slice(0, 12))));
  body.append(h("div", { class: "card", style: { marginTop: "16px" } }, h("h2", {}, "Audit trail for this break"),
    table([{ label: "When", render: (a) => fmt.dt(a.ts) }, { label: "User", render: (a) => `${a.user} (${a.role})` }, { label: "Action", key: "action" },
      { label: "Source", render: (a) => a.justification_source || "–" }, { label: "Details", render: (a) => h("span", { class: "small" }, a.details?.cause || a.details?.comment || a.details?.ref || "") }], b.audit, { empty: "No actions yet" }),
    h("p", { class: "disclaimer" }, "AI assists investigators but does not replace judgment - final decisions rest with authorised personnel.")));
}
