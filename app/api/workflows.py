from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit, demo
from app.api.common import get_source, get_workflow, run_dict, save_upload, source_dict
from app.db import get_db
from app.models import DataSource, IngestionLoad, ReconRun, User, Workflow, utcnow
from app.security import get_current_user
from app.services.outbound import validate_methods
from app.services.pipeline import ingest_source
from app.services.fingerprints import dataset_digest
from app.services.storage import load_dataset, save_dataset
from app.services.validation import apply_corrections, period_bounds, validate_dataset

router = APIRouter(prefix="/api", tags=["workflows & ingestion"])

DEFAULT_CONFIG = {
    "tolerances": {"amount_abs": 0.01, "amount_pct": 0.1, "date_days": 0, "aggregate_pct": 0.1, "aggregate_abs": 1.0},
    "rules": {"apply_all": True, "codes": []},
    "outbound": {"methods": [{"type": "api"}, {"type": "file", "formats": ["pdf", "xlsx", "csv"]}], "on_failure": True},
    "alerts": {"recipients": ""},
    "materiality_cap": 1000000,
    "extra_dimensions": [],
    "steps": ["Details", "Data sources", "Validation", "Field mapping", "Rules & tolerances", "Outbound", "Run"],
}


class WorkflowIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    period: str | None = None


class WorkflowPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    period: str | None = None
    tolerances: dict | None = None
    rules: dict | None = None
    outbound: dict | None = None
    alerts: dict | None = None
    materiality_cap: float | None = None
    extra_dimensions: list[str] | None = None
    close_deadline: str | None = None
    fx: dict | None = None
    sensitive_fields: list[str] | None = None
    matching: dict | None = None


def _check_matching(cur: dict, new: dict) -> dict:
    from app.services.matching import DEFAULTS
    m = {**DEFAULTS, **(cur or {}), **{k: v for k, v in new.items() if k in DEFAULTS}}
    try:
        m["rule_pass"], m["probabilistic_pass"] = bool(m["rule_pass"]), bool(m["probabilistic_pass"])
        m["match_date_window_days"] = int(m["match_date_window_days"])
        auto, sug = float(m["auto_match_threshold"]), float(m["suggest_threshold"])
    except (TypeError, ValueError):
        raise HTTPException(400, "Matching settings must be numbers and true/false values")
    if not 0 <= m["match_date_window_days"] <= 31:
        raise HTTPException(400, "The matching date window must be between 0 and 31 days")
    if not (0.5 <= sug < auto <= 1):
        raise HTTPException(400, "Thresholds must satisfy 0.5 <= suggest threshold < automatic threshold <= 1")
    m["auto_match_threshold"], m["suggest_threshold"] = auto, sug
    return m


def _check_period(p: str | None):
    if p and period_bounds(p)[0] is None:
        raise HTTPException(400, "Period must look like 2026-08, 202608 or 2026-08-01:2026-08-31")


def workflow_summary(db: Session, wf: Workflow) -> dict:
    last = wf.runs[0] if wf.runs else None
    return {"id": wf.id, "name": wf.name, "description": wf.description, "period": wf.period, "status": wf.status,
            "created_by": wf.created_by, "created_at": wf.created_at, "updated_at": wf.updated_at,
            "sources": [{"id": s.id, "name": s.name, "method": s.method, "status": s.status, "records": s.records}
                        for s in wf.sources],
            "mapping_ready": bool((wf.config or {}).get("mapping")),
            "runs": len(wf.runs), "last_run": run_dict(last) if last else None}


@router.get("/workflows")
def list_workflows(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wfs = db.scalars(select(Workflow).where(Workflow.deleted_at.is_(None)).order_by(Workflow.updated_at.desc()))
    return [workflow_summary(db, w) for w in wfs]


@router.post("/workflows", status_code=201)
def create_workflow(body: WorkflowIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Workflow name is mandatory")
    _check_period(body.period)
    demo.check_limit(db, "workflows")
    if db.scalar(select(Workflow).where(func.lower(Workflow.name) == name.lower(), Workflow.deleted_at.is_(None))):
        raise HTTPException(409, "A workflow with this name already exists")
    wf = Workflow(name=name, description=body.description, period=body.period or None, config=dict(DEFAULT_CONFIG),
                  created_by=user.username)
    db.add(wf)
    db.commit()
    audit.record(db, user, "workflow_created", "workflow", wf.id, wf.id, {"name": name, "period": body.period})
    return workflow_summary(db, wf)


@router.get("/workflows/{wid}")
def get_workflow_detail(wid: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    d = workflow_summary(db, wf)
    d["config"] = wf.config
    d["sources"] = [source_dict(s) for s in wf.sources]
    d["mapping_files"] = [{"id": m.id, "name": m.name, "columns": m.columns, "rows": m.rows,
                           "uploaded_by": m.uploaded_by, "uploaded_at": m.uploaded_at} for m in wf.mapping_files]
    d["run_history"] = [run_dict(r) for r in wf.runs[:25]]
    return d


@router.patch("/workflows/{wid}")
def update_workflow(wid: int, body: WorkflowPatch, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    before = {"name": wf.name, "period": wf.period, "description": wf.description}
    cfg = dict(wf.config or {})
    changes = {}
    if body.name is not None:
        n = body.name.strip()
        if not n:
            raise HTTPException(400, "Workflow name is mandatory")
        dup = db.scalar(select(Workflow).where(func.lower(Workflow.name) == n.lower(), Workflow.id != wid,
                                               Workflow.deleted_at.is_(None)))
        if dup:
            raise HTTPException(409, "A workflow with this name already exists")
        wf.name = n
        changes["name"] = [before["name"], n]
    if body.period is not None:
        _check_period(body.period)
        wf.period = body.period or None
        changes["period"] = [before["period"], wf.period]
    if body.description is not None:
        wf.description = body.description
    if body.tolerances is not None:
        t = {**cfg.get("tolerances", {}), **body.tolerances}
        for k in ("amount_abs", "amount_pct", "date_days", "aggregate_pct", "aggregate_abs"):
            if k in t:
                try:
                    if float(t[k]) < 0:
                        raise ValueError
                except (TypeError, ValueError):
                    raise HTTPException(400, f"Tolerance '{k}' must be a non-negative number")
        cfg["tolerances"] = t
        changes["tolerances"] = t
    if body.matching is not None:
        cfg["matching"] = _check_matching(cfg.get("matching") or {}, body.matching)
        changes["matching"] = cfg["matching"]
    if body.outbound is not None:
        demo.check_outbound(body.outbound.get("methods", []))
        try:
            methods = validate_methods(body.outbound.get("methods", []))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        cfg["outbound"] = {**body.outbound, "methods": methods}
        changes["outbound"] = cfg["outbound"]
    if body.close_deadline is not None:
        if body.close_deadline:
            try:
                date.fromisoformat(body.close_deadline)
            except ValueError:
                raise HTTPException(400, "close_deadline must be YYYY-MM-DD")
        cfg["close_deadline"] = body.close_deadline or None
        changes["close_deadline"] = body.close_deadline
    for f in ("rules", "alerts", "materiality_cap", "extra_dimensions", "fx", "sensitive_fields"):
        v = getattr(body, f)
        if v is not None:
            cfg[f] = v
            changes[f] = v
    wf.config = cfg
    db.commit()
    audit.record(db, user, "workflow_updated", "workflow", wf.id, wf.id, {"changes": changes})
    return get_workflow_detail(wid, user, db)


@router.delete("/workflows/{wid}")
def delete_workflow(wid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    if wf.status == "running":
        raise HTTPException(409, "Cannot delete a workflow while a reconciliation is running")
    wf.deleted_at = utcnow()
    db.commit()
    audit.record(db, user, "workflow_deleted", "workflow", wf.id, wf.id, {"name": wf.name})
    return {"ok": True}


# ------------------------------------------------------------------ sources

class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    method: str
    config: dict = {}


@router.post("/workflows/{wid}/sources", status_code=201)
def add_source(wid: int, body: SourceIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    if body.method not in ("file", "api", "database", "mq"):
        raise HTTPException(400, "Method must be one of file, api, database, mq")
    demo.check_source(body.method, body.config)
    name = body.name.strip()
    if any(s.name.lower() == name.lower() for s in wf.sources):
        raise HTTPException(409, f"Source '{name}' already exists in this workflow")
    if body.method == "api" and not str(body.config.get("url", "")).startswith(("http://", "https://", "${", demo.MA_PREFIX)):
        raise HTTPException(400, "API sources need a URL starting with http:// or https://")
    if body.method == "database" and not body.config.get("url"):
        raise HTTPException(400, "Database sources need a connection URL")
    if body.method == "mq" and not body.config.get("topic"):
        raise HTTPException(400, "Message-queue sources need a topic")
    s = DataSource(workflow_id=wf.id, name=name, method=body.method, config=body.config,
                   position=max([x.position for x in wf.sources], default=-1) + 1)
    db.add(s)
    db.commit()
    audit.record(db, user, "source_added", "source", s.id, wf.id, {"name": name, "method": body.method})
    return source_dict(s)


@router.patch("/sources/{sid}")
def update_source(sid: int, body: dict, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_source(db, sid)
    if "name" in body and body["name"].strip():
        s.name = body["name"].strip()
    if "config" in body and isinstance(body["config"], dict):
        cfg = dict(s.config or {})
        cfg.update(body["config"])
        demo.check_source(s.method, cfg)
        s.config = cfg
    if "position" in body:
        s.position = int(body["position"])
    db.commit()
    audit.record(db, user, "source_updated", "source", s.id, s.workflow_id, {"changes": body})
    return source_dict(s)


@router.delete("/sources/{sid}")
def delete_source(sid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_source(db, sid)
    wid, name = s.workflow_id, s.name
    db.delete(s)
    db.commit()
    audit.record(db, user, "source_removed", "source", sid, wid, {"name": name})
    return {"ok": True}


@router.post("/sources/{sid}/upload")
def upload_source_file(sid: int, file: UploadFile = File(...), user: User = Depends(get_current_user),
                       db: Session = Depends(get_db)):
    s = get_source(db, sid)
    if s.method != "file":
        raise HTTPException(400, "This source is not a file source")
    path, original, size = save_upload(file, f"wf{s.workflow_id}")
    s.file_path, s.file_name = path, original
    db.commit()
    s = ingest_source(db, s, user, path, original)
    return source_dict(s, full=True)


@router.post("/sources/{sid}/ingest")
def ingest(sid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_source(db, sid)
    if s.method == "file" and not s.file_path:
        raise HTTPException(400, "Upload a file first")
    s = ingest_source(db, s, user)
    return source_dict(s, full=True)


@router.get("/sources/{sid}")
def source_detail(sid: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return source_dict(get_source(db, sid), full=True)


@router.get("/sources/{sid}/loads")
def source_loads(sid: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_source(db, sid)
    loads = db.scalars(select(IngestionLoad).where(IngestionLoad.source_id == sid).order_by(IngestionLoad.id.desc()))
    return [{"load_no": l.load_no, "method": l.method, "origin": l.origin, "records": l.records,
             "duration_ms": l.duration_ms, "status": l.status, "validation": l.validation_summary,
             "finished_at": l.finished_at, "user": l.username} for l in loads]


@router.get("/sources/{sid}/rows")
def source_rows(sid: int, offset: int = 0, limit: int = 50, issue_id: str | None = None, q: str | None = None,
                _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_source(db, sid)
    try:
        df = load_dataset(s.dataset_path)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    idx = list(range(len(df)))
    if issue_id:
        issue = next((i for i in (s.validation or {}).get("issues", []) if i["id"] == issue_id), None)
        if not issue:
            raise HTTPException(404, "Issue not found")
        idx = issue["rows"]
    if q:
        mask = df.astype(str).apply(lambda c: c.str.contains(q, case=False, regex=False)).any(axis=1)
        idx = [i for i in idx if mask.iloc[i]]
    limit = max(1, min(limit, 500))
    page = idx[offset:offset + limit]
    rows = [{"_row": int(i), **{k: v for k, v in df.iloc[i].items()}} for i in page if i < len(df)]
    return {"total": len(idx), "offset": offset, "columns": list(df.columns), "rows": rows}


class ReviewIn(BaseModel):
    decision: str  # go_ahead | correct
    comment: str = ""
    corrections: list[dict] = []


@router.post("/sources/{sid}/review")
def review_source(sid: int, body: ReviewIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Human-in-the-loop gate after AI validation: Go-Ahead or manual correction."""
    s = get_source(db, sid)
    if s.status not in ("review_required", "ready"):
        raise HTTPException(409, f"Source is '{s.status}' - nothing to review")
    if body.decision == "go_ahead":
        if not body.comment.strip() and (s.validation or {}).get("summary", {}).get("errors"):
            raise HTTPException(400, "A comment is required to proceed despite validation errors")
        s.status, s.reviewed_by, s.reviewed_at = "ready", user.username, utcnow()
        v = dict(s.validation or {})
        v["go_ahead"] = {"by": user.username, "at": utcnow().isoformat(), "comment": body.comment}
        s.validation = v
        db.commit()
        audit.record(db, user, "validation_go_ahead", "source", s.id, s.workflow_id,
                     {"source": s.name, "comment": body.comment, "summary": v.get("summary")},
                     justification_source="manual")
        return source_dict(s, full=True)
    if body.decision != "correct" or not body.corrections:
        raise HTTPException(400, "decision must be 'go_ahead' or 'correct' with a list of corrections")
    df = load_dataset(s.dataset_path)
    try:
        fixed, changes = apply_corrections(df, body.corrections, (s.validation or {}).get("issues"))
    except (ValueError, KeyError) as exc:
        raise HTTPException(400, f"Invalid correction: {exc}")
    from app.services.pipeline import workflow_rules
    from app.services.profiling import profile_frame
    s.load_count += 1
    s.dataset_path = save_dataset(fixed, s.id, s.load_count, "_corrected")
    s.content_sha256 = dataset_digest(fixed)
    s.profile = profile_frame(fixed)
    prev = db.scalars(select(IngestionLoad).where(IngestionLoad.source_id == s.id).order_by(IngestionLoad.id.desc())).first()
    v = validate_dataset(fixed, s.profile, None, s.workflow.period, workflow_rules(db, s.workflow), s.name,
                         (prev.profile or {}).get("value_sets") if prev else None)
    v["origin"] = (s.validation or {}).get("origin")
    v["baseline"] = (s.validation or {}).get("baseline")
    v["corrections"] = (s.validation or {}).get("corrections", []) + [{"by": user.username, "at": utcnow().isoformat(),
                                                                       "changes": changes, "comment": body.comment}]
    s.validation = v
    s.records = len(fixed)
    s.columns = list(fixed.columns)
    s.status = "review_required" if v["requires_review"] else "ready"
    if s.status == "ready":
        s.reviewed_by, s.reviewed_at = user.username, utcnow()
    db.add(IngestionLoad(source_id=s.id, load_no=s.load_count, method="correction", origin="manual correction",
                         records=len(fixed), status=s.status, profile=s.profile, validation_summary=v["summary"],
                         finished_at=utcnow(), username=user.username))
    db.commit()
    audit.record(db, user, "validation_corrected", "source", s.id, s.workflow_id,
                 {"source": s.name, "changes": changes, "comment": body.comment}, justification_source="manual")
    return source_dict(s, full=True)


@router.post("/workflows/{wid}/runs", status_code=202)
def start_run(wid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.runner import submit
    wf = get_workflow(db, wid)
    if wf.status == "running" or any(r.status in ("queued", "running") for r in wf.runs):
        raise HTTPException(409, "A reconciliation is already running for this workflow")
    if len(wf.sources) < 2:
        raise HTTPException(400, "Add at least two data sources")
    pending = [s.name for s in wf.sources if s.status != "ready"]
    if pending:
        raise HTTPException(400, f"Sources not ready (ingest or review pending): {', '.join(pending)}")
    if not (wf.config or {}).get("mapping"):
        raise HTTPException(400, "Configure the field mapping first")
    n = (db.scalar(select(func.max(ReconRun.run_no)).where(ReconRun.workflow_id == wid)) or 0) + 1
    run = ReconRun(workflow_id=wid, run_no=n, period=wf.period, status="queued", triggered_by=user.username)
    db.add(run)
    wf.status = "running"
    db.commit()
    audit.record(db, user, "run_started", "run", run.id, wid, {"run_no": n})
    submit(run.id)
    return run_dict(run)


@router.get("/workflows/{wid}/runs")
def list_runs(wid: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    return [run_dict(r) for r in wf.runs]
