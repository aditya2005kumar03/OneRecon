"""Lineage graphs.

* ``workflow_lineage`` - how inputs connect: sources -> fields -> mapping
  groups (incl. mapping files) -> reconciliation -> outbound targets.
* ``transaction_lineage`` - end-to-end flow of one key through every system:
  raw record per source, key translation via the mapping file, the canonical
  value compared, and the breaks raised.
"""
from __future__ import annotations

import pandas as pd


def workflow_lineage(workflow, sources: list, mapping: dict, mapping_files: list, last_run=None) -> dict:
    nodes, edges = [], []
    for s in sources:
        nodes.append({"id": f"src:{s.id}", "type": "source", "label": s.name,
                      "detail": f"{s.method} · {s.records:,} records · {s.status}"})
    groups = mapping.get("groups", []) if mapping else []
    for g in groups:
        nodes.append({"id": f"grp:{g['id']}", "type": "group", "label": g["name"], "status": g.get("status"),
                      "role": g.get("role"), "detail": f"{g.get('role')} · {g.get('status')}"})
        for sid, col in g.get("members", {}).items():
            fid = f"fld:{sid}:{col}"
            nodes.append({"id": fid, "type": "field", "label": col, "source": sid})
            edges.append({"from": f"src:{sid}", "to": fid})
            edges.append({"from": fid, "to": f"grp:{g['id']}", "status": g.get("status")})
        mf = g.get("mapping_file")
        if mf:
            mid = f"mf:{mf.get('id')}"
            if not any(n["id"] == mid for n in nodes):
                name = next((m.name for m in mapping_files if str(m.id) == str(mf.get("id"))), "mapping file")
                nodes.append({"id": mid, "type": "mapping_file", "label": name,
                              "detail": "translates " + " / ".join(mf.get("columns", {}).values())})
            edges.append({"from": mid, "to": f"grp:{g['id']}", "label": "translates"})
    rid = "recon"
    label = f"Reconciliation #{last_run.run_no} ({last_run.status})" if last_run else "Reconciliation"
    nodes.append({"id": rid, "type": "recon", "label": label,
                  "detail": (f"{(last_run.stats or {}).get('breaks', {}).get('total', 0):,} breaks" if last_run else "not run yet")})
    for g in groups:
        if g.get("role") in ("key", "reconcile", "dimension", "compare"):
            edges.append({"from": f"grp:{g['id']}", "to": rid, "label": g.get("role")})
    for m in (workflow.config or {}).get("outbound", {}).get("methods", []):
        oid = f"out:{m.get('type')}"
        nodes.append({"id": oid, "type": "outbound", "label": m.get("type", "").upper(), "detail": m.get("target", "")})
        edges.append({"from": rid, "to": oid})
    # de-duplicate nodes
    seen, uniq = set(), []
    for n in nodes:
        if n["id"] not in seen:
            seen.add(n["id"])
            uniq.append(n)
    return {"nodes": uniq, "edges": edges}


def transaction_lineage(key: str, sources: list[tuple], mapping: dict, mapping_frames: dict, breaks: list) -> dict:
    """sources: list of (DataSource, DataFrame). Returns per-system steps for one key."""
    groups = mapping.get("groups", [])
    key_group = next((g for g in groups if g.get("role") == "key"), None)
    dim_group = next((g for g in groups if g.get("role") == "dimension"), None)
    anchor_sid = mapping.get("anchor_source") or (str(sources[0][0].id) if sources else None)
    systems = []
    for s, df in sources:
        sid = str(s.id)
        rec, row_idx = None, None
        if key_group and sid in key_group["members"]:
            col = key_group["members"][sid]
            hit = df.index[df[col].astype(str) == str(key)]
            if len(hit):
                row_idx = int(hit[0])
                rec = {k: v for k, v in df.loc[row_idx].items()}
        step = {"source": s.name, "source_id": sid, "method": s.method, "found": rec is not None, "row": row_idx,
                "record": rec, "translations": []}
        if rec and dim_group and dim_group.get("mapping_file") and sid in dim_group["members"]:
            mf_info = dim_group["mapping_file"]
            mf = mapping_frames.get(str(mf_info.get("id")))
            if mf is not None:
                my_col = mf_info["columns"].get(sid)
                canon_col = mf_info["columns"].get(anchor_sid) or next(iter(mf_info["columns"].values()))
                raw = rec.get(dim_group["members"][sid])
                hit = mf[mf[my_col].astype(str).str.upper() == str(raw).upper()] if my_col else pd.DataFrame()
                step["translations"].append({
                    "field": dim_group["members"][sid], "raw": raw,
                    "mapping_file_row": hit.iloc[0].to_dict() if len(hit) else None,
                    "canonical": (hit.iloc[0][canon_col] if len(hit) else None), "canonical_field": canon_col})
        systems.append(step)
    related = [{"code": b.code, "category": b.category, "sub_category": b.sub_category, "deviating_source": b.deviating_source,
                "status": b.status, "id": b.id} for b in breaks]
    nodes, edges = [], []
    for i, st in enumerate(systems):
        nodes.append({"id": f"sys{i}", "label": st["source"], "found": st["found"],
                      "detail": (f"row {st['row']}" if st["found"] else "not found")})
        if i:
            edges.append({"from": "sys0", "to": f"sys{i}",
                          "broken": any(st["source"] in str(b["deviating_source"]) for b in related)})
        for t in st["translations"]:
            nodes.append({"id": f"tr{i}", "label": f"{t['raw']} → {t['canonical'] or 'UNMAPPED'}",
                          "found": t["canonical"] is not None, "detail": "mapping file"})
            edges.append({"from": f"sys{i}", "to": f"tr{i}", "broken": t["canonical"] is None})
    return {"key": key, "systems": systems, "breaks": related, "graph": {"nodes": nodes, "edges": edges}}
