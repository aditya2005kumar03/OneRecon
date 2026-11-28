// Field comparison view + AI/manual mapping (drag & drop, arrows, reorder, mapping files).
import { api } from "../api.js";
import { h, clear, badge, fmt, table, modal, field, fail, toast, tooltip, hideTooltip, spinner, confirmDialog } from "../ui.js";

const ROLE_ICON = { key: "🔑", reconcile: "Σ", dimension: "⧉", compare: "", info: "ℹ" };
const COLORS = { common: "#1f9d55", potential: "#7cc79a", uncommon: "#d64545", reconcile: "#d9a400" };

export async function renderMapping(el, wf) {
  const data = await api.get(`/api/workflows/${wf.id}/fields`);
  const panels = data.panels.filter((p) => p.fields.length);
  if (panels.length < 2) {
    el.append(h("div", { class: "card empty" }, "Ingest at least two data sources to compare their fields. ", h("a", { href: `#/workflows/${wf.id}/sources` }, "Go to data sources →")));
    return;
  }
  const st = { mapping: data.mapping ? structuredClone(data.mapping) : null, history: [], mode: "drag", pick: null, warnings: [], preview: null, files: [], dirty: false };
  const meta = {};
  panels.forEach((p) => p.fields.forEach((f) => (meta[`${p.source_id}|${f.name}`] = f)));
  const root = h("div", { class: "stack" });
  el.append(root);
  const wfd = await api.get(`/api/workflows/${wf.id}`);
  st.files = wfd.mapping_files;


  async function runAI(push = true) {
    try {
      const r = await api.post(`/api/workflows/${wf.id}/mapping/auto`);
      if (push && st.mapping) st.history.push(structuredClone(st.mapping));
      st.mapping = r.mapping;
      st.warnings = r.warnings;
      st.dirty = true;
      // apply mapping-file hints from earlier workflows when the same file name was uploaded here
      for (const g of st.mapping.groups) {
        if (g.mapping_file_hint) {
          const f = st.files.find((x) => x.name === g.mapping_file_hint);
          if (f) await attach(g, f.id, false);
        }
      }
      toast("AI mapping suggested - review, adjust and save", "ok");
    } catch (e) { fail(e); }
  }

  function change(fn) {
    st.history.push(structuredClone(st.mapping));
    if (st.history.length > 60) st.history.shift();
    fn();
    st.dirty = true;
    draw();
  }

  const groups = () => st.mapping.groups;
  const groupIndexOf = (sid, f) => groups().findIndex((g) => g.members[sid] === f);
  const cls = (g) => (g.role === "reconcile" ? "reconcile" : g.status);

  function newGroup(members) {
    const ids = new Set(groups().map((g) => g.id));
    let n = groups().length + 1;
    while (ids.has(`g${n}`)) n++;
    const [sid, f] = Object.entries(members)[0];
    const dts = Object.entries(members).map(([s, c]) => meta[`${s}|${c}`]?.dtype);
    const role = dts.every((d) => d === "decimal") ? "reconcile" : dts.every((d) => d === "identifier") ? "key" : "compare";
    return { id: `g${n}`, name: f, status: "common", role, members, confidence: 1, evidence: ["linked manually"], origin: "manual", mapping_file: null };
  }

  function link(a, b) {
    if (a.sid === b.sid) return;
    change(() => {
      const ga = groupIndexOf(a.sid, a.field), gb = groupIndexOf(b.sid, b.field);
      if (ga >= 0 && ga === gb) return;
      if (gb >= 0) {
        if (ga >= 0) delete groups()[ga].members[a.sid];
        groups()[gb].members[a.sid] = a.field;
        groups()[gb].origin = "manual";
      } else if (ga >= 0) {
        groups()[ga].members[b.sid] = b.field;
        groups()[ga].origin = "manual";
      } else {
        groups().push(newGroup({ [a.sid]: a.field, [b.sid]: b.field }));
      }
      st.mapping.groups = groups().filter((g) => Object.keys(g.members).length);
    });
  }

  function slotsFor(sid) {
    const slots = groups().map((g) => g.members[sid] || null);
    const used = new Set(slots.filter(Boolean));
    const p = panels.find((x) => x.source_id === sid);
    return [...slots, ...p.fields.map((f) => f.name).filter((n) => !used.has(n))];
  }

  function move(sid, fieldName, delta) {
    const slots = slotsFor(sid);
    const i = slots.indexOf(fieldName), j = i + delta;
    if (i < 0 || j < 0 || j >= slots.length) return;
    change(() => {
      const G = groups().length;
      const other = slots[j];
      // field at i goes to slot j, occupant of j goes to slot i
      const put = (slot, f) => { if (slot < G) { if (f) groups()[slot].members[sid] = f; else delete groups()[slot].members[sid]; groups()[slot].origin = "manual"; } };
      put(j, fieldName);
      put(i, other);
      st.mapping.groups = groups().filter((g) => Object.keys(g.members).length);
    });
  }

  async function attach(g, fileId, redraw = true) {
    try {
      const r = await api.post(`/api/workflows/${wf.id}/mapping-files/bind`, { mapping_file_id: fileId, group: g });
      if (redraw) st.history.push(structuredClone(st.mapping));
      g.mapping_file = r.mapping_file;
      g.status = "common";
      g.evidence = [...(g.evidence || []), `values translated via mapping file ${r.mapping_file.name} (coverage ${Object.values(r.mapping_file.coverage).map((c) => fmt.pct(c * 100)).join(" / ")})`];
      st.dirty = true;
      if (redraw) { toast(`Mapping file attached to ${g.name}`, "ok"); draw(); }
    } catch (e) { fail(e); }
  }

  let validateTimer = null;
  function scheduleValidate() {
    clearTimeout(validateTimer);
    validateTimer = setTimeout(async () => {
      try {
        const r = await api.post(`/api/workflows/${wf.id}/mapping/validate`, { mapping: st.mapping });
        st.warnings = r.warnings; st.preview = r.preview;
        drawChecks();
      } catch (e) { fail(e); }
    }, 350);
  }

  const checksBox = h("div");
  function drawChecks() {
    clear(checksBox);
    const w = st.warnings || [];
    const needFile = new Set(w.filter((x) => x.level === "error" && /mapping file/.test(x.message)).map((x) => x.group));
    groups().forEach((g) => { g._needsFile = needFile.has(g.id); });
    const wl = h("div", { class: "stack" }, w.length ? w.map((x) => h("div", { class: `issue ${x.level === "error" ? "error" : x.level === "warning" ? "warning" : "info"}` }, badge(x.level), " ", x.message))
      : h("div", { class: "callout" }, "✓ No mapping warnings - types are consistent, no duplicate targets, mapping files present where required."));
    const pv = st.preview;
    const names = Object.fromEntries(panels.map((p) => [p.source_id, p.source]));
    let pvEl = h("div", { class: "empty small" }, "Preview appears after validation.");
    if (pv && pv.groups.length) {
      const tabsBar = h("div", { class: "tabs" });
      const holder = h("div");
      const showFirst = () => { clear(holder).append(h("div", { class: "grid", style: { gridTemplateColumns: `repeat(${panels.length}, minmax(0,1fr))` } },
        panels.map((p) => h("div", { class: "tablewrap" }, h("div", { class: "small", style: { fontWeight: 700 } }, p.source), table(pv.groups.map((gname) => ({ label: gname, render: (r) => h("span", { class: "mono small" }, r[gname] ?? "∅") })), pv.first_rows[p.source_id] || []))))); };
      const showAligned = () => { clear(holder).append(h("div", { class: "tablewrap" }, table([{ label: "Key", render: (r) => h("span", { class: "mono small" }, r.key) },
        ...pv.groups.filter((gname) => gname !== pv.groups[0]).map((gname) => ({ label: gname, render: (r) => h("div", {}, Object.entries(r.values[gname] || {}).map(([sid, v]) => h("div", { class: "small mono" }, `${names[sid]}: ${v ?? "∅"}`))) }))], pv.aligned))); };
      const b1 = h("button", { class: "active", onclick: () => { b1.classList.add("active"); b2.classList.remove("active"); showFirst(); } }, "First 5 rows per source");
      const b2 = h("button", { onclick: () => { b2.classList.add("active"); b1.classList.remove("active"); showAligned(); } }, "Aligned by match key");
      tabsBar.append(b1, b2);
      showFirst();
      pvEl = h("div", {}, tabsBar, holder);
    }
    checksBox.append(h("div", { class: "grid g2" }, h("div", { class: "card" }, h("h2", {}, "Validation"), wl), h("div", { class: "card" }, h("h2", {}, "Preview of mapped fields"), pvEl)));
    // refresh red link markers in group table
    document.querySelectorAll("[data-needfile]").forEach((n) => { n.style.display = needFile.has(n.dataset.needfile) && !groups().find((g) => g.id === n.dataset.needfile)?.mapping_file ? "inline-flex" : "none"; });
  }

  function draw() {
    hideTooltip();
    clear(root);
    const legend = h("div", { class: "legend" },
      h("span", {}, h("i", { style: { background: COLORS.common } }), "Common (exact name or ≥95% data match)"),
      h("span", {}, h("i", { style: { background: COLORS.potential } }), "Potential (75–95% / NLP)"),
      h("span", {}, h("i", { style: { background: COLORS.uncommon } }), "Uncommon (manual review / mapping file)"),
      h("span", {}, h("i", { style: { background: COLORS.reconcile } }), "Field to reconcile (amount)"),
      h("span", {}, "🔑 match key · ⧉ dimension · Σ reconcile"));
    const toolbar = h("div", { class: "card" }, h("div", { class: "row between" },
      h("div", { class: "row" },
        h("button", { onclick: async () => { await runAI(); draw(); } }, "✦ AI auto-map"),
        h("button", { class: st.mode === "drag" ? "on" : "", onclick: () => { st.mode = "drag"; draw(); } }, "✥ Drag & drop"),
        h("button", { class: st.mode === "arrow" ? "on" : "", onclick: () => { st.mode = "arrow"; st.pick = null; draw(); } }, "↗ Draw arrows"),
        h("button", { onclick: pairByPosition, title: "Link unmapped fields that sit at the same position in each panel" }, "⇆ Pair by position"),
        h("button", { disabled: !st.history.length, onclick: () => { st.mapping = st.history.pop(); st.dirty = true; draw(); } }, "↶ Undo"),
        h("button", { onclick: async () => { if (await confirmDialog("Reset mappings", "Discard your changes and re-run the AI mapping?", "Reset")) { await runAI(); draw(); } } }, "⟲ Reset to AI"),
        h("button", { class: "danger", onclick: () => change(() => { st.mapping.groups = []; }) }, "Clear all")),
      h("div", { class: "row" }, st.dirty ? h("span", { class: "small muted" }, "unsaved changes") : null,
        h("button", { class: "primary", onclick: save }, "💾 Save mapping"))),
      h("div", { style: { marginTop: "10px" } }, legend),
      h("div", { class: "small muted", style: { marginTop: "6px" } }, st.mode === "drag"
        ? "Drag a field onto a field in another panel to map them; drag within a panel or use ▲▼ to move fields up/down so rows line up. Hover a field for its type and top-5 values."
        : "Arrow mode: press on a field and release on a field in another panel (or click one then the other) to draw a mapping arrow."));
    root.append(toolbar);

    const wrap = h("div", { class: "mapwrap" });
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "arrows");
    const temp = document.createElementNS("http://www.w3.org/2000/svg", "path");
    temp.setAttribute("stroke", "#2f6fdd"); temp.setAttribute("fill", "none"); temp.setAttribute("stroke-width", "2"); temp.setAttribute("stroke-dasharray", "4 3");
    panels.forEach((p) => {
      const search = h("input", { placeholder: `Search ${p.source} fields…`, oninput: () => {
        const q = search.value.trim().toLowerCase();
        list.querySelectorAll(".frow[data-field]").forEach((r) => { const hit = q && r.dataset.field.toLowerCase().includes(q); r.classList.toggle("hit", !!hit); r.classList.toggle("dim", !!q && !hit); });
      } });
      const list = h("div", { class: "pl" });
      const slots = slotsFor(p.source_id);
      slots.forEach((fname, i) => {
        const gi = i < groups().length ? i : -1;
        const g = gi >= 0 ? groups()[gi] : null;
        if (!fname) { list.append(h("div", { class: "frow empty", "data-slot": i, "data-sid": p.source_id }, "— no field —")); return; }
        const f = meta[`${p.source_id}|${fname}`] || { dtype: "?" };
        const c = g ? cls(g) : "uncommon";
        const row = h("div", { class: `frow ${c}`, draggable: st.mode === "drag" ? "true" : "false", "data-sid": p.source_id, "data-field": fname, "data-slot": i },
          h("span", { class: "role", title: g?.role }, g ? (g.requires_mapping_file && !g.mapping_file ? "⇄" : ROLE_ICON[g.role]) : ""),
          h("span", { class: "fn" }, fname), h("span", { class: "ft" }, f.dtype),
          h("span", { class: "mv" }, h("button", { class: "ghost", title: "Move up", onclick: (e) => { e.stopPropagation(); move(p.source_id, fname, -1); } }, "▲"),
            h("button", { class: "ghost", title: "Move down", onclick: (e) => { e.stopPropagation(); move(p.source_id, fname, 1); } }, "▼")));
        tooltip(row, () => h("div", {}, h("div", { class: "tt-h" }, `${p.source}.${fname}`),
          h("div", {}, `Type: ${f.dtype} · nulls ${f.null_pct ?? 0}% · ${fmt.n(f.distinct)} distinct`),
          f.min !== undefined && f.min !== null ? h("div", {}, `Range: ${f.min} – ${f.max}`) : null,
          h("div", { style: { marginTop: "4px", fontWeight: 600 } }, "Top 5 values (by frequency)"),
          h("table", {}, (f.top5 || []).map((t) => h("tr", {}, h("td", {}, t.value), h("td", { style: { textAlign: "right" } }, fmt.n(t.count))))),
          g ? h("div", { style: { marginTop: "6px" } }, `${g.status} · ${g.role}${g.evidence?.length ? " — " + g.evidence[0] : ""}`) : h("div", { style: { marginTop: "6px" } }, "Uncommon - not mapped")));
        // drag & drop
        row.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/plain", JSON.stringify({ sid: p.source_id, field: fname })); hideTooltip(); });
        row.addEventListener("dragover", (e) => { e.preventDefault(); row.classList.add("dragover"); });
        row.addEventListener("dragleave", () => row.classList.remove("dragover"));
        row.addEventListener("drop", (e) => {
          e.preventDefault(); row.classList.remove("dragover");
          let src; try { src = JSON.parse(e.dataTransfer.getData("text/plain")); } catch { return; }
          if (src.sid === p.source_id) { const from = slotsFor(src.sid).indexOf(src.field); move(src.sid, src.field, i - from); }
          else link(src, { sid: p.source_id, field: fname });
        });
        // arrows / click-to-link
        row.addEventListener("pointerdown", (e) => {
          if (st.mode !== "arrow" || e.target.closest("button")) return;
          e.preventDefault();
          st.pick = { sid: p.source_id, field: fname, el: row };
          row.classList.add("sel");
          const wr = wrap.getBoundingClientRect(), rr = row.getBoundingClientRect();
          const x0 = rr.right - wr.left + wrap.scrollLeft, y0 = rr.top + rr.height / 2 - wr.top;
          const moveFn = (ev) => temp.setAttribute("d", `M${x0},${y0} L${ev.clientX - wr.left + wrap.scrollLeft},${ev.clientY - wr.top}`);
          const upFn = (ev) => {
            window.removeEventListener("pointermove", moveFn); window.removeEventListener("pointerup", upFn);
            temp.setAttribute("d", "");
            const target = document.elementFromPoint(ev.clientX, ev.clientY)?.closest(".frow[data-field]");
            if (target && target.dataset.sid !== p.source_id) { link({ sid: p.source_id, field: fname }, { sid: target.dataset.sid, field: target.dataset.field }); }
          };
          window.addEventListener("pointermove", moveFn); window.addEventListener("pointerup", upFn);
        });
        list.append(row);
      });
      wrap.append(h("div", { class: "panel", "data-sid": p.source_id },
        h("div", { class: "ph" }, h("div", { class: "row between" }, h("span", { class: "n" }, p.source), h("span", { class: "small muted" }, `${fmt.n(p.records)} rec · ${p.fields.length} fields`)), search), list));
    });
    svg.append(temp);
    wrap.append(svg);
    root.append(wrap);
    requestAnimationFrame(() => drawArrows(wrap, svg));

    // group table
    const names = Object.fromEntries(panels.map((p) => [p.source_id, p.source]));
    const gt = h("div", { class: "card flush" }, h("div", { class: "row between", style: { padding: "14px 16px 4px" } }, h("h2", { style: { margin: 0 } }, "Mapped field groups"),
      h("span", { class: "small muted" }, "Change status (e.g. move a potential match to common or uncommon), set the role and attach mapping files.")),
      table([
        { label: "#", render: (g) => groups().indexOf(g) + 1 },
        { label: "Group name", render: (g) => h("input", { value: g.name, onchange: (e) => change(() => { g.name = e.target.value || g.name; }) }) },
        { label: "Fields (source chain)", render: (g) => h("div", { class: "small" }, panels.map((p) => g.members[p.source_id] ? h("div", {}, h("b", {}, p.source), ": ", g.members[p.source_id]) : null)) },
        { label: "Status", render: (g) => h("select", { onchange: (e) => change(() => { g.status = e.target.value; g.origin = "manual"; }) },
          ["common", "potential", "uncommon"].map((s) => h("option", { value: s, selected: g.status === s }, s))) },
        { label: "Role", render: (g) => h("select", { onchange: (e) => change(() => { g.role = e.target.value; }) },
          [["key", "Match key"], ["dimension", "Dimension / roll-up key"], ["reconcile", "Field to reconcile"], ["compare", "Compare attribute"], ["info", "Info only"]].map(([v, l]) => h("option", { value: v, selected: g.role === v }, l))) },
        { label: "AI evidence", render: (g) => { const s = h("span", { class: "small muted" }, `${g.origin} · conf ${fmt.n((g.confidence ?? 0) * 100)}%`); tooltip(s, () => h("div", {}, (g.evidence || []).map((e) => h("div", {}, "• " + e)))); return s; } },
        { label: "Mapping file", render: (g) => h("div", {},
          g.mapping_file ? h("div", { class: "small" }, badge(g.mapping_file.name, "success"), h("div", { class: "muted" }, Object.entries(g.mapping_file.columns || {}).map(([sid, c]) => `${names[sid]}→${c}`).join(", ")))
            : h("span", { class: "badge b-uncommon", "data-needfile": g.id, style: { display: g.requires_mapping_file ? "inline-flex" : "none" } }, "mapping file required"),
          h("button", { class: "small", style: { marginTop: "4px" }, onclick: () => attachDialog(g) }, g.mapping_file ? "Change" : "Attach…"),
          g.mapping_file ? h("button", { class: "small ghost", onclick: () => change(() => { g.mapping_file = null; }) }, "detach") : null) },
        { label: "", render: (g) => h("button", { class: "small danger", onclick: () => change(() => { st.mapping.groups = groups().filter((x) => x !== g); }) }, "Unlink") },
      ], groups(), { empty: "No mappings - all fields are uncommon. Use AI auto-map or drag fields together." }));
    root.append(gt);

    const unm = panels.map((p) => [p.source, slotsFor(p.source_id).slice(groups().length).filter(Boolean)]).filter(([, l]) => l.length);
    if (unm.length) root.append(h("div", { class: "card" }, h("h2", {}, "Uncommon fields (flagged for manual review)"),
      unm.map(([s, l]) => h("div", { class: "row", style: { marginBottom: "6px" } }, h("b", {}, s + ":"), l.map((x) => badge(x, "uncommon")))),
      h("p", { class: "small muted" }, "To match on uncommon fields whose values differ (e.g. Counterparty Code 1-5 vs Client Type 'Current Ac - Retail'), link them and attach a mapping file.")));

    // mapping files
    const fileIn = h("input", { type: "file", accept: ".csv,.txt,.xlsx,.xls,.json", style: { display: "none" }, onchange: async () => {
      if (!fileIn.files[0]) return;
      try { const r = await api.upload(`/api/workflows/${wf.id}/mapping-files`, fileIn.files[0]); st.files.push(r); toast(`Mapping file ${r.name} uploaded (${fmt.n(r.rows)} rows)`, "ok"); draw(); } catch (e) { fail(e); }
    } });
    root.append(h("div", { class: "card" }, h("div", { class: "row between" }, h("h2", { style: { margin: 0 } }, "Mapping files"), h("button", { onclick: () => fileIn.click() }, "⤒ Upload mapping file"), fileIn),
      st.files.length ? table([{ label: "File", key: "name" }, { label: "Columns", render: (f) => (f.columns || []).join(", ") }, { label: "Rows", cls: "right", render: (f) => fmt.n(f.rows) },
        { label: "Uploaded by", render: (f) => f.uploaded_by || "you" }], st.files) : h("div", { class: "small muted", style: { marginTop: "8px" } }, "Upload a join map / translation table (e.g. join_map.txt linking gl_account_id ↔ ma_customer_key ↔ fa_key).")));
    root.append(checksBox);
    drawChecks();
    scheduleValidate();
  }

  function pairByPosition() {
    change(() => {
      const G = groups().length;
      const extra = panels.map((p) => slotsFor(p.source_id).slice(G).filter(Boolean));
      const n = Math.max(...extra.map((l) => l.length));
      for (let i = 0; i < n; i++) {
        const members = {};
        panels.forEach((p, k) => { if (extra[k][i]) members[p.source_id] = extra[k][i]; });
        if (Object.keys(members).length >= 2) groups().push(newGroup(members));
      }
    });
  }

  function attachDialog(g) {
    if (!st.files.length) { toast("Upload a mapping file first (Mapping files section below)", "err"); return; }
    const sel = h("select", {}, st.files.map((f) => h("option", { value: f.id }, `${f.name} (${(f.columns || []).join(", ")})`)));
    modal({ title: `Attach mapping file to '${g.name}'`, body: h("div", { class: "stack" }, field("Mapping file", sel),
      h("p", { class: "small muted" }, "OneRecon detects which column holds each system's values, plus effective-date and attribute columns (e.g. entity) for hierarchical roll-ups.")),
      actions: [{ label: "Cancel" }, { label: "Attach", primary: true, onClick: () => attach(g, Number(sel.value)) }] });
  }

  async function save() {
    try {
      const r = await api.put(`/api/workflows/${wf.id}/mapping`, { mapping: st.mapping });
      st.mapping = r.mapping; st.warnings = r.warnings; st.dirty = false;
      const errs = r.warnings.filter((w) => w.level === "error");
      toast(errs.length ? `Saved with ${errs.length} error(s) to resolve before running` : "Mapping saved - the AI learns from your confirmations", errs.length ? "err" : "ok");
      draw();
    } catch (e) { fail(e); }
  }

  if (!st.mapping) {
    root.append(h("div", { class: "card" }, spinner(), " Running AI field mapping (NLP label matching + data-match analysis)…"));
    await runAI(false);
  }
  draw();

  window.addEventListener("resize", () => { const w = root.querySelector(".mapwrap"); if (w) drawArrows(w, w.querySelector("svg.arrows")); }, { once: true });

  function drawArrows(wrap, svg) {
    if (!wrap || !svg) return;
    [...svg.querySelectorAll(".link")].forEach((n) => n.remove());
    svg.setAttribute("width", wrap.scrollWidth); svg.setAttribute("height", wrap.scrollHeight);
    const wr = wrap.getBoundingClientRect();
    const rowEl = (sid, f) => wrap.querySelector(`.frow[data-sid="${sid}"][data-field="${CSS.escape(f)}"]`);
    groups().forEach((g) => {
      const chain = panels.filter((p) => g.members[p.source_id]);
      for (let k = 0; k + 1 < chain.length; k++) {
        const a = rowEl(chain[k].source_id, g.members[chain[k].source_id]);
        const b = rowEl(chain[k + 1].source_id, g.members[chain[k + 1].source_id]);
        if (!a || !b) continue;
        const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
        const x1 = ra.right - wr.left + wrap.scrollLeft, y1 = ra.top + ra.height / 2 - wr.top;
        const x2 = rb.left - wr.left + wrap.scrollLeft - 4, y2 = rb.top + rb.height / 2 - wr.top;
        const c = COLORS[cls(g)] || "#999";
        const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
        const mx = (x1 + x2) / 2;
        p.setAttribute("d", `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`);
        p.setAttribute("class", "link"); p.setAttribute("fill", "none"); p.setAttribute("stroke", c); p.setAttribute("stroke-width", "2.2");
        if (g.status !== "common") p.setAttribute("stroke-dasharray", "5 4");
        p.setAttribute("marker-end", "url(#arrowhead)");
        svg.append(p);
        const head = document.createElementNS("http://www.w3.org/2000/svg", "path");
        head.setAttribute("d", `M${x2},${y2} l-7,-4 l0,8 z`); head.setAttribute("fill", c); head.setAttribute("class", "link");
        svg.append(head);
      }
    });
  }
}
