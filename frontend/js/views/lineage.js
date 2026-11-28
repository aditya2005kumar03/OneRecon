// Visual lineage: workflow graph (inputs -> fields -> groups -> recon -> outbound) and transaction flow.
import { api } from "../api.js";
import { h, esc, fmt, table, loading, fail, badge } from "../ui.js";

const TYPE_COL = { source: 0, field: 1, mapping_file: 2, group: 2, recon: 3, outbound: 4 };
const TYPE_COLOR = { source: "#0b5d4b", field: "#44534e", group: "#2f6fdd", mapping_file: "#8e5bd0", recon: "#e0662f", outbound: "#1f9d55" };
const STATUS_COLOR = { common: "#1f9d55", potential: "#7cc79a", uncommon: "#d64545" };

export function workflowGraph(g) {
  const cols = [[], [], [], [], []];
  g.nodes.forEach((n) => cols[TYPE_COL[n.type] ?? 1].push(n));
  const colW = 230, rowH = 46, pad = 20, boxW = 190;
  const height = Math.max(...cols.map((c) => c.length)) * rowH + pad * 2;
  const pos = {};
  cols.forEach((c, ci) => c.forEach((n, ri) => {
    const offset = (height - c.length * rowH) / 2;
    pos[n.id] = { x: pad + ci * colW, y: offset + ri * rowH };
  }));
  const width = pad * 2 + 4 * colW + boxW;
  let s = `<svg viewBox="0 0 ${width} ${height}" width="100%" style="min-width:${width}px">`;
  for (const e of g.edges) {
    const a = pos[e.from], b = pos[e.to];
    if (!a || !b) continue;
    const x1 = a.x + boxW, y1 = a.y + 17, x2 = b.x, y2 = b.y + 17, mx = (x1 + x2) / 2;
    s += `<path d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}" fill="none" stroke="${STATUS_COLOR[e.status] || "#b9c7c2"}" stroke-width="1.6" ${e.status && e.status !== "common" ? 'stroke-dasharray="4 3"' : ""}/>`;
  }
  for (const n of g.nodes) {
    const p = pos[n.id];
    const col = n.type === "group" ? (STATUS_COLOR[n.status] || TYPE_COLOR.group) : TYPE_COLOR[n.type];
    s += `<g><rect x="${p.x}" y="${p.y}" width="${boxW}" height="34" rx="8" fill="#fff" stroke="${col}" stroke-width="1.6"/>
      <rect x="${p.x}" y="${p.y}" width="5" height="34" rx="2" fill="${col}"/>
      <text x="${p.x + 12}" y="${p.y + 15}" font-size="12" font-weight="700" fill="#14211d">${esc(n.label).slice(0, 26)}</text>
      <text x="${p.x + 12}" y="${p.y + 28}" font-size="10" fill="#74837e">${esc(n.detail || n.type).slice(0, 34)}</text><title>${esc(n.label)} - ${esc(n.detail || "")}</title></g>`;
  }
  s += "</svg>";
  return h("div", { style: { overflowX: "auto" }, html: s });
}

export function lineageGraph(L) {
  const sys = L.systems;
  const w = 220, gap = 60, height = 150;
  const width = sys.length * (w + gap);
  const broken = new Set(L.breaks.map((b) => b.deviating_source).join(", ").split(", "));
  let s = `<svg viewBox="0 0 ${width} ${height}" width="100%" style="min-width:${Math.min(width, 900)}px">`;
  sys.forEach((st, i) => {
    const x = i * (w + gap), y = 10;
    const bad = !st.found || broken.has(st.source);
    const col = bad ? "#d64545" : "#1f9d55";
    if (i) s += `<path d="M${x - gap},${y + 30} L${x - 6},${y + 30}" stroke="${bad ? "#d64545" : "#1f9d55"}" stroke-width="2" ${bad ? 'stroke-dasharray="5 4"' : ""}/><path d="M${x - 6},${y + 26} l6,4 l-6,4 z" fill="${col}"/>`;
    s += `<rect x="${x}" y="${y}" width="${w}" height="60" rx="10" fill="#fff" stroke="${col}" stroke-width="2"/>
      <text x="${x + 12}" y="${y + 22}" font-size="13" font-weight="700">${esc(st.source)} <tspan font-weight="400" fill="#74837e" font-size="11">${esc(st.method)}</tspan></text>
      <text x="${x + 12}" y="${y + 40}" font-size="11" fill="#44534e">${st.found ? `row ${st.row}` : "NOT FOUND"}${st.record?.Amount ? " · " + esc(st.record.Amount) : ""}</text>
      <text x="${x + 12}" y="${y + 53}" font-size="10" fill="#74837e">${esc(st.record?.TransactionDate || "")} ${esc(st.record?.Currency || "")}</text>`;
    (st.translations || []).forEach((t) => {
      const ok = t.canonical !== null && t.canonical !== undefined;
      s += `<path d="M${x + w / 2},${y + 60} L${x + w / 2},${y + 88}" stroke="${ok ? "#8e5bd0" : "#d64545"}" stroke-width="1.6"/>
        <rect x="${x + 10}" y="${y + 88}" width="${w - 20}" height="40" rx="8" fill="${ok ? "#f5f3ff" : "#fdeaea"}" stroke="${ok ? "#8e5bd0" : "#d64545"}"/>
        <text x="${x + 20}" y="${y + 105}" font-size="11" font-weight="600">${esc(t.raw)} → ${esc(t.canonical ?? "UNMAPPED")}</text>
        <text x="${x + 20}" y="${y + 120}" font-size="10" fill="#74837e">via mapping file (${esc(t.field)})</text>`;
    });
  });
  s += "</svg>";
  const fields = [...new Set(sys.flatMap((x) => Object.keys(x.record || {})))];
  return h("div", { class: "stack" }, h("div", { style: { overflowX: "auto" }, html: s }),
    h("div", { class: "tablewrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Field"), sys.map((x) => h("th", {}, x.source)))),
      h("tbody", {}, fields.map((f) => {
        const vals = sys.map((x) => x.record?.[f]);
        const differ = new Set(vals.filter((v) => v !== undefined).map(String)).size > 1;
        return h("tr", {}, h("td", { class: "small" }, f), vals.map((v) => h("td", { class: "mono small", style: differ ? { background: "#fff6d6" } : {} }, v ?? "–")));
      })))),
    L.breaks.length ? h("div", { class: "small" }, "Breaks on this transaction: ", L.breaks.map((b) => `${b.code} (${b.sub_category}, ${b.deviating_source})`).join(" · ")) : h("div", { class: "small muted" }, "No breaks on this transaction."));
}

export async function renderLineage(el, id) {
  loading(el);
  const [wf, g] = await Promise.all([api.get(`/api/workflows/${id}`), api.get(`/api/workflows/${id}/lineage`)]);
  el.innerHTML = "";
  el.append(h("div", { style: { marginBottom: "12px" } }, h("div", { class: "small muted" }, h("a", { href: `#/workflows/${id}` }, wf.name), " / lineage"),
    h("h1", {}, "Visual lineage"), h("div", { class: "muted" }, "How the inputs connect: sources → fields → mapped groups (and mapping files) → reconciliation → outbound.")),
    h("div", { class: "card", style: { marginBottom: "14px" } }, workflowGraph(g)));
  const key = h("input", { placeholder: "Transaction key, e.g. AE5034E6B5CE8A39", style: { width: "320px" } });
  const out = h("div");
  const last = wf.run_history.find((r) => r.status === "success");
  const go = async () => {
    if (!last) { out.textContent = "Run the workflow first."; return; }
    try { out.replaceChildren(lineageGraph(await api.get(`/api/runs/${last.id}/lineage/${encodeURIComponent(key.value.trim())}`))); } catch (e) { fail(e); }
  };
  key.addEventListener("keydown", (e) => e.key === "Enter" && go());
  el.append(h("div", { class: "card" }, h("h2", {}, "Transaction flow across systems"),
    h("div", { class: "row", style: { marginBottom: "10px" } }, key, h("button", { class: "primary", onclick: go }, "Trace"), last ? h("span", { class: "small muted" }, `using run #${last.run_no}`) : null), out));
}
