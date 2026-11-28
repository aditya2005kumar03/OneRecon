import { api } from "../api.js";
import { h, md, fail, spinner } from "../ui.js";
import { state } from "../app.js";
import { openBreak } from "./breaks.js";

const history = [];

export async function renderCopilot(el) {
  if (state.user.role !== "investigator") { el.append(h("div", { class: "card empty" }, "The AI Copilot is available to investigators.")); return; }
  const wfs = (await api.get("/api/workflows")).filter((w) => w.last_run);
  const sel = h("select", {}, wfs.map((w) => h("option", { value: w.id }, w.name)));
  const chat = h("div", { class: "chat" });
  const input = h("input", { placeholder: "Ask e.g. “Why does MA's amount not match GL's?”", style: { flex: 1 } });
  const chips = h("div", { class: "row" });
  const add = (who, content) => {
    const m = h("div", { class: `msg ${who}` });
    if (who === "bot") m.innerHTML = md(content.answer || content); else m.textContent = content;
    if (who === "bot" && content.breaks?.length) m.append(h("div", { class: "row", style: { marginTop: "6px" } }, content.breaks.map((b) => h("button", { class: "chip", onclick: () => openBreak(b.id) }, b.code))));
    if (who === "bot" && content.engine) m.append(h("div", { class: "small muted", style: { marginTop: "6px" } }, `${content.engine} · ${content.disclaimer || ""}`));
    chat.append(m); chat.scrollTop = chat.scrollHeight;
  };
  const ask = async (q) => {
    if (!q.trim()) return;
    add("me", q); history.push(["me", q]); input.value = "";
    const wait = h("div", { class: "msg bot" }, spinner(), " thinking…"); chat.append(wait);
    try {
      const r = await api.post("/api/copilot", { question: q, workflow_id: sel.value ? Number(sel.value) : null });
      wait.remove(); add("bot", r); history.push(["bot", r]);
      chips.replaceChildren(...(r.suggestions || []).map((s) => h("button", { class: "chip", onclick: () => ask(s) }, s)));
    } catch (e) { wait.remove(); fail(e); }
  };
  input.addEventListener("keydown", (e) => e.key === "Enter" && ask(input.value));
  el.append(h("div", { class: "row between", style: { marginBottom: "12px" } },
    h("div", {}, h("h1", {}, "✦ AI Copilot"), h("div", { class: "muted" }, "Natural-language questions over your reconciliation results. Answers are grounded in the run's breaks.")),
    h("label", { class: "row" }, "Workflow ", sel)));
  el.append(h("div", { class: "card stack" }, chat, chips, h("div", { class: "row" }, input, h("button", { class: "primary", onclick: () => ask(input.value) }, "Ask")),
    h("p", { class: "disclaimer" }, "The copilot assists investigators; it does not make decisions. Verify before acting.")));
  if (!wfs.length) chat.append(h("div", { class: "empty" }, "Run a workflow first."));
  history.forEach(([w, c]) => add(w, c));
  if (!history.length && wfs.length) ["Why does MA not match GL?", "How many critical breaks are open?", "What should we fix first?", "Forecast breaks for next period"].forEach((s) => chips.append(h("button", { class: "chip", onclick: () => ask(s) }, s)));
}
