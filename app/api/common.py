"""Shared API helpers: lookups with 404s, serialisers, upload handling."""
from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.services.object_store import persist
from app.config import get_settings
from app.models import Break, DataSource, ReconRun, User, Workflow
from app.services.masking import mask_break_dict, sensitive_fields
from app.services.storage import safe_name


def get_workflow(db: Session, wid: int) -> Workflow:
    wf = db.get(Workflow, wid)
    if not wf or wf.deleted_at is not None:
        raise HTTPException(404, "Workflow not found")
    return wf


def get_source(db: Session, sid: int) -> DataSource:
    s = db.get(DataSource, sid)
    if not s or s.workflow.deleted_at is not None:
        raise HTTPException(404, "Data source not found")
    return s


def get_run(db: Session, rid: int) -> ReconRun:
    r = db.get(ReconRun, rid)
    if not r or r.workflow.deleted_at is not None:
        raise HTTPException(404, "Run not found")
    return r


def get_break(db: Session, bid: int) -> Break:
    b = db.get(Break, bid)
    if not b:
        raise HTTPException(404, "Break not found")
    return b


def save_upload(upload: UploadFile, subdir: str = "") -> tuple[str, str, int]:
    s = get_settings()
    name = safe_name(upload.filename or "upload")
    dest_dir = s.uploads_dir / subdir if subdir else s.uploads_dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{uuid.uuid4().hex[:10]}_{name}"
    from app import demo
    demo_limit = demo.upload_limit_bytes()
    limit = demo_limit or s.max_upload_mb * 1024 * 1024
    size = 0
    with open(dest, "wb") as fh:
        while chunk := upload.file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                fh.close()
                dest.unlink(missing_ok=True)
                if demo_limit:
                    raise HTTPException(403, demo.limit_message(f"files over {demo.MAX_UPLOAD_MB} MB"))
                raise HTTPException(413, f"File exceeds the {s.max_upload_mb} MB upload limit")
            fh.write(chunk)
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "Uploaded file is empty")
    return persist(dest), upload.filename or name, size


def user_dict(u: User) -> dict:
    return {"id": u.id, "username": u.username, "full_name": u.full_name, "email": u.email, "role": u.role,
            "is_active": u.is_active, "created_at": u.created_at, "created_by": u.created_by}


def source_dict(s: DataSource, full: bool = False) -> dict:
    cfg = dict(s.config or {})
    if "headers" in cfg:
        cfg["headers"] = {k: ("****" if "${" not in str(v) else v) for k, v in cfg["headers"].items()}
    if s.method == "database" and cfg.get("url"):
        from app.services.ingestion import redact
        cfg["url"] = redact(cfg["url"])
    v = s.validation or {}
    d = {"id": s.id, "workflow_id": s.workflow_id, "name": s.name, "position": s.position, "method": s.method,
         "config": cfg, "status": s.status, "file_name": s.file_name, "records": s.records, "columns": s.columns,
         "duration_ms": s.duration_ms, "ingested_at": s.ingested_at, "error": s.error, "load_count": s.load_count,
         "reviewed_by": s.reviewed_by, "reviewed_at": s.reviewed_at,
         "validation_summary": v.get("summary"), "origin": v.get("origin"), "baseline": v.get("baseline")}
    if full:
        d["validation"] = v
        d["profile"] = s.profile
    return d


def run_dict(r: ReconRun, full: bool = False) -> dict:
    st = r.stats or {}
    d = {"id": r.id, "workflow_id": r.workflow_id, "run_no": r.run_no, "period": r.period, "status": r.status,
         "progress": r.progress, "started_at": r.started_at, "finished_at": r.finished_at, "duration_ms": r.duration_ms,
         "triggered_by": r.triggered_by, "error": r.error, "fingerprint": r.fingerprint,
         "summary": {"breaks": st.get("breaks", {}).get("total"), "pct_reconciled": st.get("transactional", {}).get("pct_reconciled"),
                     "keys_total": st.get("transactional", {}).get("keys_total"),
                     "matched": st.get("transactional", {}).get("keys_fully_reconciled"),
                     "unmatched": st.get("transactional", {}).get("keys_with_breaks"),
                     "by_category": st.get("breaks", {}).get("by_category"), "statuses": st.get("statuses")},
         "reports": {"pdf": bool(r.report_pdf), "xlsx": bool(r.report_xlsx), "csv": bool(r.report_csv)}}
    if full:
        d["stats"] = st
    return d


def _dec(v):
    """Money goes over the wire as an exact decimal string; JSON numbers would round-trip through float."""
    return None if v is None else format(v.normalize() if hasattr(v, "normalize") else v, "f")


def break_dict(b: Break, mask: bool = False, fields: set | None = None, full: bool = False) -> dict:
    d = {"id": b.id, "run_id": b.run_id, "workflow_id": b.workflow_id, "code": b.code, "level": b.level,
         "category": b.category, "sub_category": b.sub_category, "key": b.key, "dimension": b.dimension,
         "account": b.account, "field": b.field, "sources": b.sources, "deviating_source": b.deviating_source,
         "values": b.values, "difference": _dec(b.difference), "difference_pct": b.difference_pct, "materiality": _dec(b.materiality),
         "fingerprint": b.fingerprint,
         "risk_score": b.risk_score, "priority": b.priority, "ai_root_cause": b.ai_root_cause,
         "ai_confidence": b.ai_confidence, "ai_recommendation": b.ai_recommendation, "status": b.status,
         "resolution_cause": b.resolution_cause, "resolution_category": b.resolution_category,
         "cause_source": b.cause_source, "submitted_by": b.submitted_by, "submitted_at": b.submitted_at,
         "decided_by": b.decided_by, "decided_at": b.decided_at, "approver_comment": b.approver_comment,
         "investigator_comment": b.investigator_comment, "ticket_ref": b.ticket_ref, "ticket_url": b.ticket_url,
         "carried_from": b.carried_from,
         "suggested_category": (b.ai_evidence or {}).get("suggested_category"),
         "suggested_match": (b.ai_evidence or {}).get("suggested_match"),
         "proposed_link": (b.ai_evidence or {}).get("proposed_link"),
         "learned": bool(b.learned_suggestion)}
    if full:
        d.update({"score_breakdown": b.score_breakdown, "ai_evidence": b.ai_evidence,
                  "learned_suggestion": b.learned_suggestion, "rules_violated": b.rules_violated})
    if mask:
        d = mask_break_dict(d, fields or set())
    return d


def workflow_fields(wf: Workflow) -> set:
    return sensitive_fields((wf.config or {}).get("mapping") or {}, (wf.config or {}).get("sensitive_fields"))


def copy_into_uploads(path: str) -> str:
    """Used by seed scripts to register dataset files without modifying them."""
    s = get_settings()
    dest = s.uploads_dir / f"{uuid.uuid4().hex[:10]}_{safe_name(Path(path).name)}"
    shutil.copy2(path, dest)
    return persist(dest)
