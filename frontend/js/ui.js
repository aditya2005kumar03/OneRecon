// Small DOM/UI toolkit (no framework).
export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "html") el.innerHTML = v;
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
export const $ = (sel, root = document) => root.querySelector(sel);
export const clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); return el; };

export function toast(msg, kind = "") {
  const t = h("div", { class: `toast ${kind}` }, msg);
  document.getElementById("toasts").append(t);
  setTimeout(() => t.remove(), kind === "err" ? 7000 : 3800);
}
export const fail = (e) => toast(e?.message || String(e), "err");

export function badge(text, cls) { return h("span", { class: `badge b-${cls ?? text}` }, String(text ?? "").replaceAll("_", " ")); }
export function prio(p, score) { return h("span", { class: `prio ${p}` }, p, score !== undefined ? h("span", { class: "muted small" }, ` ${Math.round(score)}`) : null); }

export const fmt = {
  n: (v, d = 0) => (v === null || v === undefined || v === "") ? "–" : Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d }),
  money: (v) => (v === null || v === undefined || v === "") ? "–" : Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
  dt: (v) => v ? new Date(v.endsWith?.("Z") || v.includes?.("+") ? v : v + "Z").toLocaleString() : "–",
  ms: (v) => v === null || v === undefined ? "–" : (v < 1000 ? `${v} ms` : `${(v / 1000).toFixed(1)} s`),
  pct: (v) => v === null || v === undefined ? "–" : `${Number(v).toFixed(2)}%`,
  label: (s) => String(s || "").replaceAll("_", " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase()),
};

export function modal({ title, body, actions = [], wide = false, onClose }) {
  const overlay = h("div", { class: "overlay" });
  const close = () => { overlay.remove(); onClose && onClose(); };
  const m = h("div", { class: `modal ${wide ? "wide" : ""}` },
    h("div", { class: "mh" }, h("h2", { style: { margin: 0 } }, title), h("button", { class: "ghost", onclick: close, "aria-label": "Close" }, "✕")),
    h("div", { class: "mb" }, body),
    actions.length ? h("div", { class: "mf" }, actions.map((a) => h("button", {
      class: a.primary ? "primary" : (a.danger ? "danger" : ""),
      onclick: async (ev) => { const btn = ev.currentTarget; btn.disabled = true; try { const r = await a.onClick?.(); if (r !== false) close(); } catch (e) { fail(e); } finally { btn.disabled = false; } },
    }, a.label))) : null);
  overlay.addEventListener("mousedown", (e) => { if (e.target === overlay) close(); });
  const onKey = (e) => { if (e.key === "Escape" && document.body.lastElementChild === overlay) { document.removeEventListener("keydown", onKey); close(); } };
  document.addEventListener("keydown", onKey);
  overlay.append(m);
  document.body.append(overlay);
  return { close, el: m };
}

export function confirmDialog(title, text, label = "Confirm", danger = false) {
  return new Promise((resolve) => {
    let done = false;
    modal({ title, body: h("p", {}, text), onClose: () => { if (!done) resolve(false); },
      actions: [{ label: "Cancel", onClick: () => { done = true; resolve(false); } },
                { label, primary: !danger, danger, onClick: () => { done = true; resolve(true); } }] });
  });
}

export function drawer(title, body) {
  const ov = h("div", { class: "overlay", style: { padding: 0 } });
  const d = h("div", { class: "drawer" }, h("div", { class: "dh" }, title, h("button", { class: "ghost", onclick: () => ov.remove() }, "✕")), h("div", { class: "db" }, body));
  ov.addEventListener("mousedown", (e) => { if (e.target === ov) ov.remove(); });
  const onKey = (e) => { if (e.key === "Escape" && document.body.lastElementChild === ov) { document.removeEventListener("keydown", onKey); ov.remove(); } };
  document.addEventListener("keydown", onKey);
  ov.append(d);
  document.body.append(ov);
  return { close: () => ov.remove(), body: d.querySelector(".db"), el: d };
}

const tip = () => document.getElementById("tooltip");
export function tooltip(el, contentFn) {
  el.addEventListener("mouseenter", () => { const t = tip(); clear(t); t.append(contentFn()); t.style.display = "block"; });
  el.addEventListener("mousemove", (e) => { const t = tip(); const x = Math.min(e.clientX + 14, window.innerWidth - t.offsetWidth - 10); t.style.left = x + "px"; t.style.top = (e.clientY + 14) + "px"; });
  el.addEventListener("mouseleave", () => { tip().style.display = "none"; });
}
export const hideTooltip = () => { tip().style.display = "none"; };

export function table(columns, rows, { onRow, empty = "Nothing here yet", rowClass } = {}) {
  if (!rows.length) return h("div", { class: "empty" }, empty);
  return h("table", {},
    h("thead", {}, h("tr", {}, columns.map((c) => h("th", { class: c.cls || "" }, c.label)))),
    h("tbody", {}, rows.map((r) => h("tr", { class: (onRow ? "clickable " : "") + (rowClass ? rowClass(r) : ""), onclick: onRow ? (e) => { if (!e.target.closest("button,input,a,select")) onRow(r); } : null },
      columns.map((c) => h("td", { class: c.cls || "" }, c.render ? c.render(r) : (r[c.key] ?? "–")))))));
}

// --- charts (SVG, no dependencies) ---
const PALETTE = ["#0e7a62", "#2f6fdd", "#e0662f", "#c99a06", "#8e5bd0", "#d64545", "#4aa3a1", "#7a8b84", "#b05f8a", "#5c7f2a"];
export function barChart(data, { height = 180, color, horizontal = true, valueFmt = (v) => fmt.n(v) } = {}) {
  const entries = Object.entries(data).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]);
  if (!entries.length) return h("div", { class: "empty small" }, "No data");
  const max = Math.max(...entries.map(([, v]) => v));
  if (horizontal) {
    const rowH = 24, w = 460, lw = 170;
    const svg = `<svg viewBox="0 0 ${w} ${entries.length * rowH + 4}" width="100%" role="img">` + entries.map(([k, v], i) => {
      const bw = Math.max(2, (w - lw - 70) * v / max);
      return `<g transform="translate(0,${i * rowH})"><text x="${lw - 8}" y="16" text-anchor="end" font-size="12" fill="#44534e">${esc(k.includes("_") ? fmt.label(k) : k).slice(0, 26)}</text>
      <rect x="${lw}" y="5" width="${bw}" height="14" rx="3" fill="${color || PALETTE[i % PALETTE.length]}"></rect>
      <text x="${lw + bw + 6}" y="16" font-size="12" fill="#14211d">${valueFmt(v)}</text></g>`;
    }).join("") + "</svg>";
    return h("div", { html: svg });
  }
  return h("div");
}
export function donut(data, { size = 150, colors = {} } = {}) {
  const entries = Object.entries(data).filter(([, v]) => v > 0);
  const total = entries.reduce((s, [, v]) => s + v, 0);
  if (!total) return h("div", { class: "empty small" }, "No data");
  let a = -Math.PI / 2;
  const r = size / 2 - 8, cx = size / 2, cy = size / 2;
  const segs = entries.map(([k, v], i) => {
    const ang = (v / total) * Math.PI * 2;
    const x1 = cx + r * Math.cos(a), y1 = cy + r * Math.sin(a);
    a += ang;
    const x2 = cx + r * Math.cos(a), y2 = cy + r * Math.sin(a);
    const large = ang > Math.PI ? 1 : 0;
    const col = colors[k] || PALETTE[i % PALETTE.length];
    if (entries.length === 1) return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${col}" stroke-width="18"/>`;
    return `<path d="M${x1},${y1} A${r},${r} 0 ${large} 1 ${x2},${y2}" fill="none" stroke="${col}" stroke-width="18"/>`;
  }).join("");
  const legend = h("div", { class: "stack small" }, entries.map(([k, v], i) => h("div", { class: "row", style: { gap: "6px" } },
    h("i", { class: "dot", style: { background: colors[k] || PALETTE[i % PALETTE.length] } }), `${fmt.label(k)} `, h("b", {}, fmt.n(v)))));
  return h("div", { class: "row" }, h("div", { html: `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">${segs}<text x="${cx}" y="${cy + 6}" text-anchor="middle" font-size="18" font-weight="700" fill="#14211d">${fmt.n(total)}</text></svg>` }), legend);
}
export const PRIO_COLORS = { critical: "#b42318", high: "#e0662f", medium: "#c99a06", low: "#9aa9a3" };
export function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

export function md(text) {
  // tiny, safe markdown: **bold**, lists, line breaks
  const lines = esc(text).split("\n");
  let out = "", inList = false;
  for (const l of lines) {
    const li = l.match(/^\s*(?:[-*]|\d+\.)\s+(.*)$/);
    if (li) { if (!inList) { out += "<ul>"; inList = true; } out += `<li>${li[1]}</li>`; continue; }
    if (inList) { out += "</ul>"; inList = false; }
    out += l ? `<div>${l}</div>` : "<div style='height:6px'></div>";
  }
  if (inList) out += "</ul>";
  return out.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
}

export function field(label, input) { return h("label", { class: "f" }, h("span", {}, label), input); }
export function spinner() { return h("span", { class: "spinner" }); }
export function loading(el) { clear(el).append(h("div", { class: "empty" }, spinner(), " Loading…")); }
