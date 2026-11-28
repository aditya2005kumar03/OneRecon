"""Business rules, audit trail and message-queue endpoints."""
from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.api.common import get_source
from app.db import get_db
from app.models import AuditLog, BusinessRule, MQMessage, User
from app.security import get_current_user
from app.services.rules_engine import ALL_TYPES, RuleDef, RuleError, clean_param, evaluate_rule, parse_rules_text, validate_rule
from app.services.storage import load_dataset

router = APIRouter(prefix="/api", tags=["rules, audit, queue"])


def rule_dict(r: BusinessRule) -> dict:
    return {"id": r.id, "code": r.code, "field": r.field, "rule_type": r.rule_type, "param": r.param,
            "message": r.message, "severity": r.severity, "active": r.active, "applies_to": r.applies_to,
            "created_by": r.created_by, "updated_at": r.updated_at}


class RuleIn(BaseModel):
    code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    field: str = Field(min_length=1, max_length=128)
    rule_type: str
    param: str = ""
    message: str = ""
    severity: str = "error"
    active: bool = True
    applies_to: list[str] = []


def _validated(body: RuleIn) -> RuleDef:
    t = body.rule_type.upper()
    if t not in ALL_TYPES:
        raise HTTPException(400, f"rule_type must be one of {', '.join(sorted(ALL_TYPES))}")
    if body.severity not in ("error", "warning"):
        raise HTTPException(400, "severity must be error or warning")
    rd = RuleDef(code=body.code, field=body.field, rule_type=t, param=clean_param(t, body.param), message=body.message,
                 severity=body.severity, active=body.active, applies_to=body.applies_to)
    try:
        validate_rule(rd)
    except RuleError as exc:
        raise HTTPException(400, str(exc))
    return rd


@router.get("/rules")
def list_rules(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [rule_dict(r) for r in db.scalars(select(BusinessRule).order_by(BusinessRule.code))]


@router.post("/rules", status_code=201)
def create_rule(body: RuleIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rd = _validated(body)
    if db.scalar(select(BusinessRule).where(BusinessRule.code == rd.code)):
        raise HTTPException(409, f"Rule {rd.code} already exists")
    r = BusinessRule(code=rd.code, field=rd.field, rule_type=rd.rule_type, param=rd.param, message=rd.message,
                     severity=rd.severity, active=rd.active, applies_to=rd.applies_to, created_by=user.username)
    db.add(r)
    db.commit()
    audit.record(db, user, "rule_created", "rule", r.code, details=rule_dict(r))
    return rule_dict(r)


@router.put("/rules/{code}")
def update_rule(code: str, body: RuleIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = db.scalar(select(BusinessRule).where(BusinessRule.code == code))
    if not r:
        raise HTTPException(404, "Rule not found")
    before = rule_dict(r)
    rd = _validated(body)
    r.field, r.rule_type, r.param, r.message = rd.field, rd.rule_type, rd.param, rd.message
    r.severity, r.active, r.applies_to = rd.severity, rd.active, rd.applies_to
    db.commit()
    audit.record(db, user, "rule_updated", "rule", r.code, details={"before": before, "after": rule_dict(r)})
    return rule_dict(r)


@router.delete("/rules/{code}")
def delete_rule(code: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = db.scalar(select(BusinessRule).where(BusinessRule.code == code))
    if not r:
        raise HTTPException(404, "Rule not found")
    before = rule_dict(r)
    db.delete(r)
    db.commit()
    audit.record(db, user, "rule_deleted", "rule", code, details=before)
    return {"ok": True}


@router.post("/rules/upload")
def upload_rules(file: UploadFile = File(...), replace: bool = False, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    raw = file.file.read(2 * 1024 * 1024)
    try:
        rules = parse_rules_text(raw.decode("utf-8-sig"))
        for r in rules:
            validate_rule(r)
    except (RuleError, UnicodeDecodeError) as exc:
        raise HTTPException(400, f"Invalid rules file: {exc}")
    created = updated = 0
    for rd in rules:
        r = db.scalar(select(BusinessRule).where(BusinessRule.code == rd.code))
        if r:
            if not replace:
                continue
            r.field, r.rule_type, r.param, r.message = rd.field, rd.rule_type, rd.param, rd.message
            updated += 1
        else:
            db.add(BusinessRule(code=rd.code, field=rd.field, rule_type=rd.rule_type, param=rd.param,
                                message=rd.message, created_by=user.username))
            created += 1
    db.commit()
    audit.record(db, user, "rules_uploaded", "rule", file.filename, details={"created": created, "updated": updated,
                                                                             "total_in_file": len(rules)})
    return {"created": created, "updated": updated, "total_in_file": len(rules)}


class RuleTestIn(RuleIn):
    source_id: int


@router.post("/rules/test")
def test_rule(body: RuleTestIn, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rd = _validated(body)
    s = get_source(db, body.source_id)
    try:
        df = load_dataset(s.dataset_path)
    except FileNotFoundError as exc:
        raise HTTPException(400, str(exc))
    res = evaluate_rule(rd, df, s.name)
    res.pop("failed_rows", None)
    return res


# ------------------------------------------------------------------ audit

@router.get("/audit")
def list_audit(action: str | None = None, username: str | None = None, workflow_id: int | None = None,
               entity_type: str | None = None, q: str | None = None, offset: int = 0, limit: int = Query(100, le=1000),
               _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    base = select(AuditLog)
    if action:
        base = base.where(AuditLog.action.in_(action.split(",")))
    if username:
        base = base.where(AuditLog.username == username)
    if workflow_id:
        base = base.where(AuditLog.workflow_id == workflow_id)
    if entity_type:
        base = base.where(AuditLog.entity_type == entity_type)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    rows = db.scalars(base.order_by(AuditLog.id.desc()).offset(offset).limit(limit))
    items = [{"id": a.id, "ts": a.ts, "username": a.username, "role": a.role, "action": a.action,
              "entity_type": a.entity_type, "entity_id": a.entity_id, "workflow_id": a.workflow_id, "details": a.details,
              "justification_source": a.justification_source, "hash": a.hash[:12]} for a in rows]
    if q:
        items = [i for i in items if q.lower() in str(i).lower()]
    actions = [a for (a,) in db.execute(select(AuditLog.action).distinct())]
    return {"total": total, "items": items, "actions": sorted(actions)}


@router.get("/audit/verify")
def verify(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return audit.verify_chain(db)


@router.get("/audit/export")
def export_audit(workflow_id: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    base = select(AuditLog).order_by(AuditLog.id)
    if workflow_id:
        base = base.where(AuditLog.workflow_id == workflow_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "timestamp_utc", "user", "role", "action", "entity_type", "entity_id", "workflow_id",
                "justification_source", "details", "hash", "prev_hash"])
    for a in db.scalars(base):
        w.writerow([a.id, a.ts, a.username, a.role, a.action, a.entity_type, a.entity_id, a.workflow_id,
                    a.justification_source or "", a.details, a.hash, a.prev_hash])
    audit.record(db, user, "audit_exported", "audit", workflow_id or "all")
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=onerecon_audit_trail.csv"})


# ------------------------------------------------------------------ message queue

@router.post("/mq/{topic}", status_code=201)
def publish(topic: str, payload: dict | list, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not topic.replace("-", "").replace("_", "").replace(".", "").isalnum():
        raise HTTPException(400, "Invalid topic name")
    msgs = payload if isinstance(payload, list) and all(isinstance(x, dict) and "records" in x for x in payload) else [payload]
    for m in msgs:
        db.add(MQMessage(topic=topic, payload=m))
    db.commit()
    audit.record(db, user, "mq_published", "topic", topic, details={"messages": len(msgs)})
    return {"topic": topic, "published": len(msgs)}


@router.get("/mq/{topic}")
def topic_stats(topic: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    pending = db.scalar(select(func.count()).select_from(MQMessage).where(MQMessage.topic == topic,
                                                                         MQMessage.consumed_at.is_(None)))
    total = db.scalar(select(func.count()).select_from(MQMessage).where(MQMessage.topic == topic))
    return {"topic": topic, "pending": pending, "total": total}
