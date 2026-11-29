from __future__ import annotations

import copy

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.services.object_store import ensure_local
from app.api.common import get_workflow, save_upload
from app.config import get_settings
from app.db import get_db
from app.models import LearnedMapping, MappingFile, User, utcnow
from app.security import get_current_user
from app.services.ingestion import IngestionError, read_file
from app.services.mapping_engine import auto_map, bind_mapping_file, confirmed_pairs, mapping_warnings, preview
from app.services.pipeline import active_rules, source_views
from app.services.rules_engine import directives

router = APIRouter(prefix="/api", tags=["field mapping"])


def _views(wf):
    ready = [s for s in wf.sources if s.dataset_path and s.profile]
    if len(ready) < 2:
        raise HTTPException(400, "Ingest at least two data sources before mapping fields")
    return source_views(ready)


@router.get("/workflows/{wid}/fields")
def fields(wid: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Panels for the side-by-side field comparison view (one panel per ingested input)."""
    wf = get_workflow(db, wid)
    panels = []
    for s in wf.sources:
        cols = (s.profile or {}).get("columns", {})
        panels.append({"source_id": str(s.id), "source": s.name, "status": s.status, "records": s.records,
                       "fields": [{"name": c, "dtype": p["dtype"], "top5": p["top5"], "null_pct": p["null_pct"],
                                   "distinct": p["distinct"], "patterns": p.get("patterns", [])[:2],
                                   "min": p.get("min"), "max": p.get("max")} for c, p in cols.items()]})
    return {"panels": panels, "mapping": (wf.config or {}).get("mapping"),
            "thresholds": {"common": get_settings().mapping_common_threshold,
                           "potential": get_settings().mapping_potential_threshold}}


@router.post("/workflows/{wid}/mapping/auto")
def auto(wid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    views = _views(wf)
    learned = [{"source_a": l.source_a, "field_a": l.field_a, "source_b": l.source_b, "field_b": l.field_b,
                "times_confirmed": l.times_confirmed, "times_rejected": l.times_rejected,
                "needs_mapping_file": l.needs_mapping_file, "last_mapping_file": l.last_mapping_file}
               for l in db.scalars(select(LearnedMapping))]
    s = get_settings()
    ordered = [views[str(x.id)] for x in wf.sources if str(x.id) in views]
    m = auto_map(ordered, learned, directives(active_rules(db)), s.mapping_common_threshold, s.mapping_potential_threshold)
    # suggest previously used mapping files for linked groups
    for g in m["groups"]:
        if g.get("requires_mapping_file"):
            hint = next((l["last_mapping_file"] for l in learned if l.get("last_mapping_file") and
                         {l["field_a"], l["field_b"]} <= set(g["members"].values())), None)
            if hint:
                g["mapping_file_hint"] = hint
    cfg = dict(wf.config or {})
    cfg["last_ai_mapping"] = {"groups": [{"members": g["members"]} for g in m["groups"]]}
    wf.config = cfg
    db.commit()
    audit.record(db, user, "mapping_ai_suggested", "workflow", wf.id, wf.id,
                 {"groups": len(m["groups"]), "learned_pairs_available": len(learned)}, justification_source="ai")
    return {"mapping": m, "warnings": mapping_warnings(m, views)}


class MappingIn(BaseModel):
    mapping: dict


@router.post("/workflows/{wid}/mapping/validate")
def validate(wid: int, body: MappingIn, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    views = _views(wf)
    return {"warnings": mapping_warnings(body.mapping, views), "preview": preview(body.mapping, views)}


def _clean_mapping(m: dict, valid_sources: set[str]) -> dict:
    m = copy.deepcopy(m)
    seen_ids = set()
    for i, g in enumerate(m.get("groups", []), 1):
        g["members"] = {str(k): v for k, v in (g.get("members") or {}).items() if str(k) in valid_sources and v}
        if not g.get("id") or g["id"] in seen_ids:
            g["id"] = f"g{i}"
        seen_ids.add(g["id"])
        g.setdefault("status", "potential")
        g.setdefault("role", "compare")
        g.setdefault("name", next(iter(g["members"].values()), g["id"]))
        if g["role"] not in ("key", "dimension", "reconcile", "compare", "info"):
            raise HTTPException(400, f"Invalid role '{g['role']}'")
        if g["status"] not in ("common", "potential", "uncommon"):
            raise HTTPException(400, f"Invalid status '{g['status']}'")
    m["groups"] = [g for g in m.get("groups", []) if g["members"]]
    return m


@router.put("/workflows/{wid}/mapping")
def save_mapping(wid: int, body: MappingIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    views = _views(wf)
    m = _clean_mapping(body.mapping, set(views))
    names = {sid: v.name for sid, v in views.items()}
    old = (wf.config or {}).get("mapping") or {}
    for g in m["groups"]:
        g.pop("needs_confirmation", None)  # saving the mapping confirms self-healed groups
    m["version"] = int(old.get("version", 0)) + 1
    m["saved_at"] = utcnow().isoformat(timespec="seconds")
    m["saved_by"] = user.username
    cfg = dict(wf.config or {})
    cfg["mapping"] = m
    wf.config = cfg
    # self-learning: confirmed pairs (+1), AI pairs removed by the user (rejected +1)
    new_pairs = {(a, fa, b, fb) for a, fa, b, fb, _, _ in confirmed_pairs(m, names)}
    for a, fa, b, fb, needs_mf, mf_name in confirmed_pairs(m, names):
        lm = db.scalar(select(LearnedMapping).where(LearnedMapping.source_a == a.upper(), LearnedMapping.field_a == fa,
                                                    LearnedMapping.source_b == b.upper(), LearnedMapping.field_b == fb))
        if lm:
            lm.times_confirmed += 1
            lm.last_confirmed_at = utcnow()
            lm.needs_mapping_file = needs_mf
            lm.last_mapping_file = mf_name or lm.last_mapping_file
        else:
            db.add(LearnedMapping(source_a=a.upper(), field_a=fa, source_b=b.upper(), field_b=fb,
                                  needs_mapping_file=needs_mf, last_mapping_file=mf_name))
    ai_prev = (wf.config or {}).get("last_ai_mapping") or {}
    for a, fa, b, fb, _, _ in confirmed_pairs(ai_prev, names):
        if (a, fa, b, fb) not in new_pairs:
            lm = db.scalar(select(LearnedMapping).where(LearnedMapping.source_a == a.upper(), LearnedMapping.field_a == fa,
                                                        LearnedMapping.source_b == b.upper(), LearnedMapping.field_b == fb))
            if lm:
                lm.times_rejected += 1
            else:
                db.add(LearnedMapping(source_a=a.upper(), field_a=fa, source_b=b.upper(), field_b=fb,
                                      times_confirmed=0, times_rejected=1))
    warnings = mapping_warnings(m, views)  # also flags groups whose values need a mapping file
    cfg["mapping"] = m
    wf.config = dict(cfg)
    db.commit()
    diff = _diff(old, m, names)
    audit.record(db, user, "mapping_saved", "workflow", wf.id, wf.id,
                 {"version": m["version"], "changes": diff, "groups": len(m["groups"])},
                 justification_source="manual" if any(g.get("origin") == "manual" for g in m["groups"]) else "ai")
    return {"mapping": m, "warnings": warnings}


def _diff(old: dict, new: dict, names: dict) -> list[str]:
    def pairs(m):
        out = {}
        for g in m.get("groups", []):
            out[g["name"]] = (g.get("role"), g.get("status"), tuple(sorted((names.get(k, k), v) for k, v in g.get("members", {}).items())))
        return out
    a, b = pairs(old), pairs(new)
    changes = [f"added {k}: {v[2]}" for k, v in b.items() if k not in a]
    changes += [f"removed {k}" for k in a if k not in b]
    changes += [f"changed {k}: {a[k]} -> {b[k]}" for k in b if k in a and a[k] != b[k]]
    return changes[:50]


# ------------------------------------------------------------------ mapping files

@router.post("/workflows/{wid}/mapping-files", status_code=201)
def upload_mapping_file(wid: int, file: UploadFile = File(...), user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    path, original, _ = save_upload(file, f"wf{wid}/mapping")
    try:
        df = read_file(path, original)
    except IngestionError as exc:
        raise HTTPException(400, str(exc))
    if len(df.columns) < 2:
        raise HTTPException(400, "A mapping file needs at least two columns")
    mf = MappingFile(workflow_id=wf.id, name=original, file_path=path, columns=list(df.columns), rows=len(df),
                     uploaded_by=user.username)
    db.add(mf)
    db.commit()
    audit.record(db, user, "mapping_file_uploaded", "mapping_file", mf.id, wf.id,
                 {"name": original, "rows": len(df), "columns": list(df.columns)})
    return {"id": mf.id, "name": mf.name, "columns": mf.columns, "rows": mf.rows,
            "sample": df.head(5).to_dict("records")}


class BindIn(BaseModel):
    mapping_file_id: int
    group: dict


@router.post("/workflows/{wid}/mapping-files/bind")
def bind(wid: int, body: BindIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    mf = db.get(MappingFile, body.mapping_file_id)
    if not mf or mf.workflow_id != wf.id:
        raise HTTPException(404, "Mapping file not found")
    views = _views(wf)
    df = read_file(ensure_local(mf.file_path), mf.name)
    group = {**body.group, "members": {str(k): v for k, v in body.group.get("members", {}).items() if str(k) in views}}
    if len(group["members"]) < 2:
        raise HTTPException(400, "Map the fields of at least two sources before attaching a mapping file")
    try:
        binding = bind_mapping_file(group, df, views)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    binding.update({"id": mf.id, "name": mf.name})
    audit.record(db, user, "mapping_file_bound", "mapping_file", mf.id, wf.id,
                 {"group": group.get("name"), "columns": binding["columns"], "coverage": binding["coverage"]})
    return {"mapping_file": binding}


@router.delete("/workflows/{wid}/mapping-files/{mid}")
def delete_mapping_file(wid: int, mid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    mf = db.get(MappingFile, mid)
    if not mf or mf.workflow_id != wf.id:
        raise HTTPException(404, "Mapping file not found")
    used = [g["name"] for g in ((wf.config or {}).get("mapping") or {}).get("groups", [])
            if (g.get("mapping_file") or {}).get("id") == mid]
    if used:
        raise HTTPException(409, f"Mapping file is used by: {', '.join(used)}")
    db.delete(mf)
    db.commit()
    audit.record(db, user, "mapping_file_deleted", "mapping_file", mid, wf.id, {"name": mf.name})
    return {"ok": True}


@router.get("/reference/fx")
def fx_reference(_: User = Depends(get_current_user)):
    """Illustrative reference FX rates (to USD) for optional currency normalisation; edit per workflow."""
    import csv
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent.parent / "sample_data" / "fx_rates.csv"
    rates = {}
    if path.exists():
        for r in csv.DictReader(path.open(encoding="utf-8")):
            rates[r["currency"].upper()] = float(r["rate_to_usd"])
    return {"base": "USD", "rates": rates, "note": "Illustrative reference rates - replace with official rates."}


@router.get("/learned-mappings")
def learned(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [{"source_a": l.source_a, "field_a": l.field_a, "source_b": l.source_b, "field_b": l.field_b,
             "times_confirmed": l.times_confirmed, "times_rejected": l.times_rejected,
             "needs_mapping_file": l.needs_mapping_file, "last_mapping_file": l.last_mapping_file,
             "last_confirmed_at": l.last_confirmed_at} for l in db.scalars(select(LearnedMapping))]
