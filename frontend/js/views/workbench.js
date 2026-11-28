import { api } from "../api.js";
import { h } from "../ui.js";
import { state } from "../app.js";
import { breakList } from "./breaks.js";

export async function renderWorkbench(el) {
  const isApp = state.user.role === "approver";
  const wfs = await api.get("/api/workflows");
  const sel = h("select", {}, h("option", { value: "" }, "All workflows"), wfs.map((w) => h("option", { value: w.id }, w.name)));
  el.append(h("div", { class: "row between", style: { marginBottom: "12px" } },
    h("div", {}, h("h1", {}, isApp ? "Approval queue" : "Investigation queue"),
      h("div", { class: "muted" }, isApp ? "Authorise investigators' explanations - one by one, in bulk, or by uploading an approvals file."
        : "Explain breaks: keep the AI root cause or override it, then submit for approval. Bulk and file upload supported.")),
    h("label", { class: "row" }, "Workflow ", sel)));
  const holder = h("div", { class: "card" });
  el.append(holder);
  const draw = () => {
    holder.innerHTML = "";
    breakList(holder, { base: `/api/breaks${sel.value ? `?workflow_id=${sel.value}` : ""}`, showWorkflow: true,
      defaults: { status: isApp ? "SUBMITTED" : "OPEN,REJECTED", level: "transaction" } });
  };
  sel.addEventListener("change", draw);
  draw();
}
