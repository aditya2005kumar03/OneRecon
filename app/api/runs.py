from __future__ import annotations

import csv
import io
from collections import Counter
from datetime import datetime

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app import audit
from app.services.object_store import ensure_local
from app.api.common import break_dict, get_break, get_run, get_workflow, run_dict, workflow_fields
from app.config import get_settings
from app.db import get_db
from app.models import (ROLE_APPROVER, ROLE_INVESTIGATOR, Break, Match, MatchLink, Notification, OutboundDelivery, ReconRun, Ticket, User,
                        Workflow, utcnow)
from app.security import get_current_user, require_approver, require_investigator
from app.services import copilot, lineage, predictive, ticketing
from app.services.pipeline import family_history, finalize_reports, mapping_frames, source_views
from app.services.rca import RESOLUTION_CATEGORIES

router = APIRouter(prefix="/api", tags=["runs, breaks & reporting"])
ACTIONABLE = ("OPEN", "REJECTED")


@router.get("/runs/{rid}")
def run_detail(rid: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = get_run(db, rid)
    d = run_dict(r, full=True)
    d["workflow"] = {"id": r.workflow.id, "name": r.workflow.name}
    d["deliveries"] = [{"method": o.method, "target": o.target, "status": o.status, "detail": o.detail, "ts": o.ts}
                       for o in db.scalars(select(OutboundDelivery).where(OutboundDelivery.run_id == rid))]
    d["live_statuses"] = dict(db.execute(select(Break.status, func.count()).where(Break.run_id == rid)
                                         .group_by(Break.status)).all())
    return d


MATCH_COLUMNS = ["source", "source_key", "anchor_key", "pass", "score", "explanation"]


def _match_dict(m: Match) -> dict:
    return {"id": m.id, "source": m.source, "source_key": m.source_key, "anchor_key": m.anchor_key,
            "pass": m.pass_, "score": m.score, "explanation": m.explanation}


@router.get("/runs/{rid}/matches")
def run_matches(rid: int, pass_: str | None = Query(None, alias="pass"), source: str | None = None,
                offset: int = 0, limit: int = Query(200, le=20000),
                _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Records matched by the fallback passes (learned / rule / probabilistic), plus the run's matching stats."""
    r = get_run(db, rid)
    base = select(Match).where(Match.run_id == r.id)
    if pass_:
        base = base.where(Match.pass_.in_(pass_.split(",")))
    if source:
        base = base.where(Match.source == source)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    items = db.scalars(base.order_by(Match.id).offset(offset).limit(limit))
    return {"stats": (r.stats or {}).get("matching") or {}, "total": total, "offset": offset,
            "items": [_match_dict(m) for m in items]}


def _matches_csv(db: Session, r: ReconRun) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(MATCH_COLUMNS)
    for m in db.scalars(select(Match).where(Match.run_id == r.id).order_by(Match.id)):
        expl = "; ".join(f"{e.get('name')}: {e.get('level')}" for e in (m.explanation or []))
        w.writerow([m.source, m.source_key, m.anchor_key, m.pass_, f"{m.score:.6f}", expl])
    return buf.getvalue()


@router.get("/runs/{rid}/report/{kind}")
def download_report(rid: int, kind: str, regenerate: bool = False, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    r = get_run(db, rid)
    if kind == "matches":
        audit.record(db, user, "report_downloaded", "run", r.id, r.workflow_id, {"kind": kind})
        return Response(_matches_csv(db, r), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="onerecon_run{r.id}_matches.csv"'})
    if kind not in ("pdf", "xlsx", "csv"):
        raise HTTPException(400, "Report kind must be pdf, xlsx, csv or matches")
    if r.status in ("queued", "running"):
        raise HTTPException(409, "The run has not finished yet")
    path = getattr(r, f"report_{kind}")
    if regenerate or not path:
        finalize_reports(db, r, r.workflow)
        path = getattr(r, f"report_{kind}")
    if not path:
        raise HTTPException(404, "Report not available")
    audit.record(db, user, "report_downloaded", "run", r.id, r.workflow_id, {"kind": kind, "regenerated": regenerate})
    media = {"pdf": "application/pdf", "csv": "text/csv",
             "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}[kind]
    path = ensure_local(path)
    return FileResponse(path, media_type=media, filename=path.split("/")[-1])


# ------------------------------------------------------------------ breaks

def _filtered(db: Session, base, status, category, priority, source, level, q, account):
    if status:
        base = base.where(Break.status.in_(status.split(",")))
    if category:
        base = base.where(Break.category.in_(category.split(",")))
    if priority:
        base = base.where(Break.priority.in_(priority.split(",")))
    if source:
        base = base.where(Break.deviating_source.contains(source))
    if level:
        base = base.where(Break.level.in_(level.split(",")))
    if account:
        base = base.where(Break.account == account)
    if q:
        like = f"%{q}%"
        base = base.where(or_(Break.key.ilike(like), Break.code.ilike(like), Break.ai_root_cause.ilike(like),
                              Break.sub_category.ilike(like), Break.account.ilike(like)))
    return base


SORTS = {"risk": Break.risk_score.desc(), "-risk": Break.risk_score.asc(), "code": Break.code.asc(),
         "difference": Break.materiality.desc(), "category": Break.category.asc(), "status": Break.status.asc()}


def _page(db, base, sort, offset, limit, mask, fields):
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    items = db.scalars(base.order_by(SORTS.get(sort, Break.risk_score.desc()), Break.id).offset(offset).limit(limit))
    return {"total": total, "offset": offset, "items": [break_dict(b, mask, fields) for b in items]}


def _mask_flag(mask: int | None, user: User, db: Session, entity_id) -> bool:
    if mask is None:
        return get_settings().mask_sensitive
    if mask == 0 and get_settings().mask_sensitive:
        audit.record(db, user, "unmasked_view", "run", entity_id, details={"reason": "user toggled masking off"})
    return bool(mask)


@router.get("/runs/{rid}/breaks")
def run_breaks(rid: int, status: str | None = None, category: str | None = None, priority: str | None = None,
               source: str | None = None, level: str | None = None, q: str | None = None, account: str | None = None,
               sort: str = "risk", offset: int = 0, limit: int = Query(50, le=1000), mask: int | None = None,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = get_run(db, rid)
    base = _filtered(db, select(Break).where(Break.run_id == rid), status, category, priority, source, level, q, account)
    out = _page(db, base, sort, offset, limit, _mask_flag(mask, user, db, rid), workflow_fields(r.workflow))
    facets = db.execute(select(Break.category, Break.deviating_source, Break.status, Break.priority, Break.level,
                               func.count()).where(Break.run_id == rid)
                        .group_by(Break.category, Break.deviating_source, Break.status, Break.priority, Break.level)).all()
    out["facets"] = [dict(category=f[0], source=f[1], status=f[2], priority=f[3], level=f[4], count=f[5]) for f in facets]
    return out


@router.get("/breaks")
def workbench(status: str | None = "OPEN,REJECTED,SUBMITTED", workflow_id: int | None = None, category: str | None = None,
              priority: str | None = None, source: str | None = None, level: str | None = "transaction,aggregate,dimension",
              q: str | None = None, sort: str = "risk", offset: int = 0, limit: int = Query(50, le=1000),
              mask: int | None = None, latest_only: bool = True, user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    base = select(Break).join(ReconRun, Break.run_id == ReconRun.id).join(Workflow, Workflow.id == ReconRun.workflow_id) \
        .where(Workflow.deleted_at.is_(None))
    if workflow_id:
        base = base.where(Break.workflow_id == workflow_id)
    if latest_only:
        latest = select(func.max(ReconRun.id)).where(ReconRun.status == "success").group_by(ReconRun.workflow_id)
        base = base.where(Break.run_id.in_(latest))
    base = _filtered(db, base, status, category, priority, source, level, q, None)
    return _page(db, base, sort, offset, limit, _mask_flag(mask, user, db, "workbench"), set())


@router.get("/breaks/{bid}")
def break_detail(bid: int, mask: int | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    b = get_break(db, bid)
    wf = db.get(Workflow, b.workflow_id)
    fields = workflow_fields(wf)
    m = _mask_flag(mask, user, db, bid)
    d = break_dict(b, m, fields, full=True)
    hist = db.scalars(select(Break).where(Break.key == b.key, Break.id != b.id).order_by(Break.id.desc()).limit(10))
    d["history_same_key"] = [break_dict(h, m, fields) for h in hist]
    if b.account:
        acc = db.scalars(select(Break).where(Break.account == b.account, Break.run_id != b.run_id,
                                             Break.deviating_source == b.deviating_source).order_by(Break.id.desc()).limit(10))
        d["history_same_account"] = [break_dict(h, m, fields) for h in acc]
    from app.models import AuditLog
    d["audit"] = [{"ts": a.ts, "user": a.username, "role": a.role, "action": a.action, "details": a.details,
                   "justification_source": a.justification_source}
                  for a in db.scalars(select(AuditLog).where(AuditLog.entity_type == "break", AuditLog.entity_id == str(bid))
                                      .order_by(AuditLog.id))]
    d["tickets"] = [{"system": t.system, "ref": t.ref, "url": t.url, "status": t.status, "created_at": t.created_at}
                    for t in db.scalars(select(Ticket).where(Ticket.break_id == bid))]
    d["resolution_categories"] = RESOLUTION_CATEGORIES
    return d


class SubmitIn(BaseModel):
    action: str = Field(pattern="^(accept_ai|override)$")
    cause: str = ""
    category: str = ""
    comment: str = ""


def _claim(db: Session, b: Break, allowed: tuple[str, ...], new_status: str, action: str, **extra) -> None:
    """Move the break to `new_status` only if it is still in one of `allowed`, in one conditional UPDATE.

    The status checks before this are made on what the request read. Two requests that read the break at the same
    moment both pass them; the database applies the conditional UPDATEs one after the other, so only the first finds
    the break still in an allowed status. The other changes nothing and gets 409.
    """
    cond = [Break.id == b.id, Break.status.in_(allowed)]
    cond += [getattr(Break, col) != val for col, val in extra.pop("unless", {}).items()]
    res = db.execute(update(Break).where(*cond).values(status=new_status).execution_options(synchronize_session=False))
    if res.rowcount != 1:
        db.refresh(b)
        raise HTTPException(409, f"Break {b.code} was just changed by someone else (now {b.status}) - "
                                 f"reload it before you {action}")
    b.status = new_status


def _submit(db: Session, b: Break, body: SubmitIn, user: User, via: str = "ui"):
    if b.status not in ACTIONABLE:
        raise HTTPException(409, f"Break {b.code} is {b.status} - only OPEN or REJECTED breaks can be submitted")
    before = {"status": b.status, "cause": b.resolution_cause, "category": b.resolution_category}
    if body.action == "accept_ai":
        b.resolution_cause = b.ai_root_cause + (f" | Investigator note: {body.comment}" if body.comment else "")
        b.resolution_category = body.category or (b.ai_evidence or {}).get("suggested_category") or "Other"
        b.cause_source = "ai_accepted"
    else:
        if len(body.cause.strip()) < 5:
            raise HTTPException(400, "Provide the cause of the break (at least 5 characters) when overriding the AI")
        b.resolution_cause = body.cause.strip()
        b.resolution_category = body.category or "Other"
        b.cause_source = "ai_overridden"
    if b.resolution_category not in RESOLUTION_CATEGORIES:
        raise HTTPException(400, f"Category must be one of: {', '.join(RESOLUTION_CATEGORIES)}")
    _claim(db, b, ACTIONABLE, "SUBMITTED", "submit it")
    b.investigator_comment = body.comment or None
    b.submitted_by, b.submitted_at = user.username, utcnow()
    b.decided_by = b.decided_at = b.approver_comment = None
    audit.record(db, user, "break_submitted", "break", b.id, b.workflow_id,
                 {"code": b.code, "before": before, "cause": b.resolution_cause, "category": b.resolution_category,
                  "ai_root_cause": b.ai_root_cause, "via": via}, justification_source=b.cause_source, commit=False)


@router.post("/breaks/{bid}/submit")
def submit_cause(bid: int, body: SubmitIn, user: User = Depends(require_investigator), db: Session = Depends(get_db)):
    b = get_break(db, bid)
    _submit(db, b, body, user)
    db.commit()
    return break_dict(b, full=True)


class AcceptMatchIn(BaseModel):
    comment: str = ""


def _link_of(sm: dict) -> dict:
    if sm.get("side") == "anchor":
        return {"source": sm["source"], "source_key": sm["candidate_key"], "anchor_key": sm["anchor_key"]}
    return {"source": sm["source"], "source_key": sm["source_key"], "anchor_key": sm["candidate_key"]}


@router.post("/breaks/{bid}/accept-match")
def accept_match(bid: int, body: AcceptMatchIn, user: User = Depends(require_investigator), db: Session = Depends(get_db)):
    """Maker step for a probabilistic suggestion: 'these two records are the same transaction'.
    Nothing is linked until an approver approves; the link then applies from the next run (pass 1)."""
    b = get_break(db, bid)
    sm = (b.ai_evidence or {}).get("suggested_match")
    if not sm:
        raise HTTPException(409, f"Break {b.code} has no suggested match to accept")
    if b.status not in ACTIONABLE:
        raise HTTPException(409, f"Break {b.code} is {b.status} - only OPEN or REJECTED breaks can be submitted")
    link = _link_of(sm)
    before = {"status": b.status, "cause": b.resolution_cause, "category": b.resolution_category}
    _claim(db, b, ACTIONABLE, "SUBMITTED", "accept this match")
    other = link["source_key"] if sm.get("side") == "anchor" else link["anchor_key"]
    b.resolution_cause = (f"Same transaction as {other} in {sm['source'] if sm.get('side') == 'anchor' else 'the anchor'} "
                          f"(probabilistic match, p={float(sm['probability']):.3f})"
                          + (f" | Investigator note: {body.comment}" if body.comment else ""))
    b.resolution_category = "Key mismatch"
    b.cause_source = "match_suggestion"
    b.ai_evidence = {**(b.ai_evidence or {}), "proposed_link": link}
    b.investigator_comment = body.comment or None
    b.submitted_by, b.submitted_at = user.username, utcnow()
    b.decided_by = b.decided_at = b.approver_comment = None
    audit.record(db, user, "break_submitted", "break", b.id, b.workflow_id,
                 {"code": b.code, "before": before, "cause": b.resolution_cause, "category": b.resolution_category,
                  "proposed_link": link, "probability": sm.get("probability"), "via": "accept_match"},
                 justification_source=b.cause_source, commit=False)
    db.commit()
    return break_dict(b, full=True)


def _apply_link(db: Session, b: Break, user: User) -> None:
    """On approval of an accepted suggestion: remember the link and close the other side's break as linked."""
    from app.models import DataSource
    link = (b.ai_evidence or {}).get("proposed_link")
    if not link:
        return
    src = db.scalar(select(DataSource).where(DataSource.workflow_id == b.workflow_id, DataSource.name == link["source"]))
    if src is None:
        return
    row = db.scalar(select(MatchLink).where(MatchLink.workflow_id == b.workflow_id, MatchLink.source_id == src.id,
                                           MatchLink.source_key == link["source_key"]))
    if row is None:
        row = MatchLink(workflow_id=b.workflow_id, source_id=src.id, source_key=link["source_key"])
        db.add(row)
    row.anchor_key, row.approved_by, row.approved_at, row.run_id = link["anchor_key"], user.username, utcnow(), b.run_id
    sk = link["source_key"]
    pair_key = link["anchor_key"] if b.key != link["anchor_key"] else (f"{link['source']}{sk}" if sk.startswith("#row") else sk)
    for p in db.scalars(select(Break).where(Break.run_id == b.run_id, Break.key == pair_key, Break.id != b.id,
                                            Break.level == "transaction", Break.status.in_(ACTIONABLE))):
        if p.category not in ("MISSING_RECORD", "UNEXPECTED_RECORD", "DUPLICATE_RECORD", "KEY_MISMATCH", "DATA_QUALITY"):
            continue
        if p.deviating_source != link["source"]:
            continue  # the break also concerns another system (e.g. "Missing in MA, FA"): that part is still open
        p.status = "LINKED"
        audit.record(db, user, "break_linked", "break", p.id, p.workflow_id,
                     {"code": p.code, "linked_to": b.code, "link": link}, commit=False)
    audit.record(db, user, "match_link_approved", "workflow", b.workflow_id, b.workflow_id,
                 {"break": b.code, **link}, commit=False)


class BulkSubmitIn(SubmitIn):
    ids: list[int]


@router.post("/breaks/bulk-submit")
def bulk_submit(body: BulkSubmitIn, user: User = Depends(require_investigator), db: Session = Depends(get_db)):
    ok, skipped = 0, []
    for bid in body.ids[:5000]:
        b = db.get(Break, bid)
        if not b:
            skipped.append({"id": bid, "reason": "not found"})
            continue
        try:
            _submit(db, b, body, user, via="bulk")
            ok += 1
        except HTTPException as exc:
            skipped.append({"id": bid, "code": b.code, "reason": exc.detail})
    db.commit()
    return {"submitted": ok, "skipped": skipped}


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    comment: str = ""


def _decide(db: Session, b: Break, body: DecisionIn, user: User, via: str = "ui"):
    if b.status != "SUBMITTED":
        raise HTTPException(409, f"Break {b.code} is {b.status} - only SUBMITTED breaks can be authorised")
    if b.submitted_by == user.username:
        raise HTTPException(403, "Maker-checker: you cannot authorise a break you submitted")
    if body.decision == "reject" and len(body.comment.strip()) < 3:
        raise HTTPException(400, "A comment is required when rejecting")
    _claim(db, b, ("SUBMITTED",), "APPROVED" if body.decision == "approve" else "REJECTED",
           "decide it", unless={"submitted_by": user.username})
    b.decided_by, b.decided_at, b.approver_comment = user.username, utcnow(), body.comment or None
    if body.decision == "approve":
        _apply_link(db, b, user)
    audit.record(db, user, f"break_{'approved' if body.decision == 'approve' else 'rejected'}", "break", b.id,
                 b.workflow_id, {"code": b.code, "comment": body.comment, "cause": b.resolution_cause,
                                 "cause_source": b.cause_source, "ai_root_cause": b.ai_root_cause, "via": via},
                 justification_source=b.cause_source, commit=False)


@router.post("/breaks/{bid}/decision")
def decide(bid: int, body: DecisionIn, user: User = Depends(require_approver), db: Session = Depends(get_db)):
    b = get_break(db, bid)
    _decide(db, b, body, user)
    db.commit()
    return break_dict(b, full=True)


class BulkDecisionIn(DecisionIn):
    ids: list[int]


@router.post("/breaks/bulk-decision")
def bulk_decide(body: BulkDecisionIn, user: User = Depends(require_approver), db: Session = Depends(get_db)):
    ok, skipped = 0, []
    for bid in body.ids[:5000]:
        b = db.get(Break, bid)
        if not b:
            skipped.append({"id": bid, "reason": "not found"})
            continue
        try:
            _decide(db, b, body, user, via="bulk")
            ok += 1
        except HTTPException as exc:
            skipped.append({"id": bid, "code": b.code, "reason": exc.detail})
    db.commit()
    return {"decided": ok, "skipped": skipped}


def _read_csv_upload(file: UploadFile) -> list[dict]:
    raw = file.file.read(20 * 1024 * 1024 + 1)
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(413, "File too large (20 MB max)")
    name = (file.filename or "").lower()
    if name.endswith((".xlsx", ".xls")):
        import pandas as pd
        df = pd.read_excel(io.BytesIO(raw), dtype=str).fillna("")
        return [{k.strip().lower(): str(v).strip() for k, v in r.items()} for r in df.to_dict("records")]
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "File must be UTF-8 CSV or Excel")
    rows = list(csv.DictReader(io.StringIO(text)))
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in rows]


def _find(db: Session, row: dict) -> Break | None:
    if row.get("break_id", "").isdigit():
        return db.get(Break, int(row["break_id"]))
    code = row.get("code") or row.get("break_code")
    if code:
        return db.scalar(select(Break).where(Break.code == code))
    return None


@router.post("/breaks/decisions/upload")
def upload_decisions(file: UploadFile = File(...), user: User = Depends(require_approver), db: Session = Depends(get_db)):
    """CSV/XLSX with columns: code (or break_id), decision (approve|reject), comment."""
    rows = _read_csv_upload(file)
    ok, errors = 0, []
    for i, r in enumerate(rows, 2):
        b = _find(db, r)
        dec = (r.get("decision") or "").lower()
        if dec in ("approved", "approve", "y", "yes"):
            dec = "approve"
        elif dec in ("rejected", "reject", "n", "no"):
            dec = "reject"
        if not b:
            errors.append({"line": i, "error": "break not found"})
            continue
        try:
            _decide(db, b, DecisionIn(decision=dec, comment=r.get("comment", "")), user, via=f"file:{file.filename}")
            ok += 1
        except Exception as exc:
            errors.append({"line": i, "code": b.code, "error": getattr(exc, "detail", str(exc))})
    db.commit()
    audit.record(db, user, "decisions_file_uploaded", "file", file.filename, None, {"rows": len(rows), "applied": ok,
                                                                                    "errors": len(errors)})
    return {"rows": len(rows), "applied": ok, "errors": errors[:200]}


@router.post("/breaks/justifications/upload")
def upload_justifications(file: UploadFile = File(...), user: User = Depends(require_investigator),
                          db: Session = Depends(get_db)):
    """CSV/XLSX with columns: code (or break_id), cause, category[, action=accept_ai|override]."""
    rows = _read_csv_upload(file)
    ok, errors = 0, []
    for i, r in enumerate(rows, 2):
        b = _find(db, r)
        if not b:
            errors.append({"line": i, "error": "break not found"})
            continue
        action = r.get("action") or ("override" if r.get("cause") else "accept_ai")
        try:
            _submit(db, b, SubmitIn(action=action, cause=r.get("cause", ""), category=r.get("category", ""),
                                    comment=r.get("comment", "")), user, via=f"file:{file.filename}")
            ok += 1
        except Exception as exc:
            errors.append({"line": i, "code": b.code, "error": getattr(exc, "detail", str(exc))})
    db.commit()
    audit.record(db, user, "justifications_file_uploaded", "file", file.filename, None,
                 {"rows": len(rows), "applied": ok, "errors": len(errors)})
    return {"rows": len(rows), "applied": ok, "errors": errors[:200]}


class TicketIn(BaseModel):
    system: str = ""


@router.post("/breaks/{bid}/ticket")
def create_ticket(bid: int, body: TicketIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    b = get_break(db, bid)
    if b.status == "APPROVED":
        raise HTTPException(409, "Break is already resolved")
    seq = (db.scalar(select(func.count()).select_from(Ticket)) or 0) + 1
    try:
        t = ticketing.create_ticket(body.system, f"[OneRecon] {b.code} {b.sub_category} in {b.deviating_source}",
                                    f"{b.ai_root_cause}\n\nRecommended: {b.ai_recommendation}\nKey: {b.key}",
                                    b.priority, seq)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(502, f"Ticketing system error: {exc}")
    db.add(Ticket(break_id=b.id, system=t["system"], ref=t["ref"], url=t["url"], created_by=user.username,
                  payload={"priority": b.priority}))
    b.ticket_ref, b.ticket_url = t["ref"], t["url"]
    db.commit()
    audit.record(db, user, "ticket_created", "break", b.id, b.workflow_id, t)
    return t


@router.get("/breaks/{bid}/lineage")
def break_lineage(bid: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    b = get_break(db, bid)
    run = db.get(ReconRun, b.run_id)
    wf = run.workflow
    return _txn_lineage(db, wf, run, b.key)


def _txn_lineage(db, wf, run, key):
    views = source_views(list(wf.sources))
    mapping = (run.config_snapshot or {}).get("mapping") or (wf.config or {}).get("mapping") or {}
    srcs = [(s, views[str(s.id)].df) for s in wf.sources if str(s.id) in views]
    related = list(db.scalars(select(Break).where(Break.run_id == run.id, Break.key == key)))
    return lineage.transaction_lineage(key, srcs, mapping, mapping_frames(db, wf), related)


@router.get("/runs/{rid}/lineage/{key}")
def run_key_lineage(rid: int, key: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    run = get_run(db, rid)
    return _txn_lineage(db, run.workflow, run, key)


@router.get("/workflows/{wid}/lineage")
def workflow_lineage(wid: int, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    return lineage.workflow_lineage(wf, list(wf.sources), (wf.config or {}).get("mapping") or {}, wf.mapping_files,
                                    wf.runs[0] if wf.runs else None)


# ------------------------------------------------------------------ predictive (investigator)

@router.get("/workflows/{wid}/forecast")
def forecast(wid: int, user: User = Depends(require_investigator), db: Session = Depends(get_db)):
    wf = get_workflow(db, wid)
    current_run = wf.runs[0].id if wf.runs and wf.runs[0].period == wf.period else None
    _, per_run = family_history(db, wf, exclude_run=None)
    per_run = [p for p in per_run if p["run_id"] != current_run and (p["period"] or "") < (wf.period or "9999")] or per_run
    recs = {s.name: s.records for s in wf.sources if s.records}
    vb = {s.name: s.validation or {} for s in wf.sources}
    fc = predictive.forecast(per_run, recs, vb, wf.sources[0].name if wf.sources else None)
    fc["generated_at"] = datetime.utcnow().isoformat(timespec="seconds")
    cfg = dict(wf.config or {})
    cfg["last_forecast"] = fc
    wf.config = cfg
    db.commit()
    audit.record(db, user, "forecast_generated", "workflow", wf.id, wf.id,
                 {"runs_used": fc["runs_used"], "alerts": len(fc["alerts"])}, justification_source="ai")
    return fc


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    workflow_id: int | None = None
    run_id: int | None = None


@router.post("/copilot")
def ask(body: AskIn, user: User = Depends(require_investigator), db: Session = Depends(get_db)):
    res = copilot.answer(db, body.question, body.workflow_id, body.run_id)
    audit.record(db, user, "copilot_query", "copilot", res.get("run_id"), res.get("workflow_id"),
                 {"question": body.question, "engine": res.get("engine")}, justification_source="ai")
    return res


# ------------------------------------------------------------------ dashboard & notifications

@router.get("/dashboard")
def dashboard(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    wfs = list(db.scalars(select(Workflow).where(Workflow.deleted_at.is_(None))))
    latest_runs = [w.runs[0] for w in wfs if w.runs]
    latest_success = {}
    for w in wfs:
        r = next((r for r in w.runs if r.status == "success"), None)
        if r:
            latest_success[w.id] = r
    ids = [r.id for r in latest_success.values()]
    by_status = Counter()
    by_cat = Counter()
    by_src = Counter()
    by_pri = Counter()
    if ids:
        for st, cat, src, pri, n in db.execute(select(Break.status, Break.category, Break.deviating_source, Break.priority,
                                                      func.count()).where(Break.run_id.in_(ids))
                                               .group_by(Break.status, Break.category, Break.deviating_source, Break.priority)):
            by_status[st] += n
            if st in ACTIONABLE:
                by_cat[cat] += n
                for s in str(src or "").split(", "):
                    by_src[s] += n
                by_pri[pri] += n
    recent = db.scalars(select(ReconRun).join(Workflow).where(Workflow.deleted_at.is_(None))
                        .order_by(ReconRun.id.desc()).limit(12))
    per_wf = []
    for w in wfs:
        r = latest_success.get(w.id)
        per_wf.append({"id": w.id, "name": w.name, "period": w.period, "status": w.status,
                       "pct_reconciled": (r.stats or {}).get("transactional", {}).get("pct_reconciled") if r else None,
                       "breaks": (r.stats or {}).get("breaks", {}).get("total") if r else None})
    notes = db.scalars(select(Notification).order_by(Notification.id.desc()).limit(10))
    return {"workflows": len(wfs), "runs": sum(len(w.runs) for w in wfs),
            "running": sum(1 for r in latest_runs if r.status in ("queued", "running")),
            "failed": sum(1 for r in latest_runs if r.status == "failed"),
            "breaks_by_status": dict(by_status), "open_by_category": dict(by_cat), "open_by_source": dict(by_src),
            "open_by_priority": dict(by_pri), "per_workflow": per_wf,
            "recent_runs": [{**run_dict(r), "workflow": r.workflow.name} for r in recent],
            "notifications": [{"ts": n.ts, "level": n.level, "title": n.title, "message": n.message, "channel": n.channel,
                               "detail": n.detail, "run_id": n.run_id, "workflow_id": n.workflow_id} for n in notes]}


# ------------------------------------------------------------------ outbound API (pull)

@router.get("/outbound/runs/{rid}")
def outbound_results(rid: int, offset: int = 0, limit: int = Query(1000, le=5000),
                     x_api_key: str | None = Header(default=None), authorization: str | None = Header(default=None),
                     db: Session = Depends(get_db)):
    """Machine-to-machine delivery of results. Auth: X-API-Key (ONERECON_OUTBOUND_API_KEY) or a bearer token."""
    s = get_settings()
    ok = bool(s.outbound_api_key) and x_api_key == s.outbound_api_key
    if not ok and authorization:
        import jwt
        try:
            jwt.decode(authorization.split(" ", 1)[-1], s.secret_key, algorithms=["HS256"])
            ok = True
        except jwt.PyJWTError:
            ok = False
    if not ok:
        raise HTTPException(401, "Provide X-API-Key or a bearer token")
    r = get_run(db, rid)
    from app.services.outbound import summary_payload
    items = db.scalars(select(Break).where(Break.run_id == rid).order_by(Break.id).offset(offset).limit(limit))
    fields = workflow_fields(r.workflow)
    return {"summary": summary_payload(r, r.workflow), "offset": offset,
            "breaks": [break_dict(b, s.mask_sensitive, fields) for b in items]}


@router.get("/integrations")
def integrations(_: User = Depends(get_current_user)):
    s = get_settings()
    return {"smtp": bool(s.smtp_host), "jira": bool(s.jira_url and s.jira_token), "servicenow": bool(s.servicenow_instance),
            "llm": s.llm_enabled, "ticket_systems": ticketing.available_systems(), "mask_sensitive": s.mask_sensitive,
            "outbound_api_key": bool(s.outbound_api_key), "roles": [ROLE_INVESTIGATOR, ROLE_APPROVER],
            "resolution_categories": RESOLUTION_CATEGORIES}
