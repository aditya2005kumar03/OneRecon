"""Audit trail helper.

Every state-changing action calls :func:`record`. Entries are hash-chained
(SHA-256 of previous hash + entry content) so tampering is detectable via
:func:`verify_chain`.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import AuditLog, User, utcnow

log = logging.getLogger("onerecon.audit")
_lock = threading.Lock()


def _digest(prev_hash: str, entry: AuditLog) -> str:
    body = json.dumps({
        "ts": entry.ts.isoformat(), "user": entry.username, "role": entry.role, "action": entry.action,
        "entity_type": entry.entity_type, "entity_id": entry.entity_id, "workflow_id": entry.workflow_id,
        "details": entry.details, "justification_source": entry.justification_source,
    }, sort_keys=True, default=str)
    return hashlib.sha256((prev_hash + body).encode()).hexdigest()


def record(db: Session, user: User | str | None, action: str, entity_type: str = "", entity_id=None,
           workflow_id: int | None = None, details: dict | None = None,
           justification_source: str | None = None, commit: bool = True) -> AuditLog:
    username = user.username if isinstance(user, User) else (user or "system")
    role = user.role if isinstance(user, User) else ("system" if not user else "")
    with _lock:
        if db.get_bind().dialect.name == "postgresql":
            # serialise chain appends across processes/workers (released at commit)
            db.execute(text("SELECT pg_advisory_xact_lock(7316002)"))
        last = db.scalar(select(AuditLog).order_by(AuditLog.id.desc()).limit(1))
        prev = last.hash if last else ""
        entry = AuditLog(ts=utcnow(), username=username, role=role, action=action, entity_type=entity_type,
                         entity_id=str(entity_id) if entity_id is not None else "", workflow_id=workflow_id,
                         details=json.loads(json.dumps(details or {}, default=str)),
                         justification_source=justification_source, prev_hash=prev)
        entry.hash = _digest(prev, entry)
        db.add(entry)
        if commit:
            db.commit()
        else:
            db.flush()
    log.info("AUDIT %s by %s on %s:%s", action, username, entity_type, entity_id)
    return entry


def verify_chain(db: Session) -> dict:
    prev = ""
    count = 0
    for entry in db.scalars(select(AuditLog).order_by(AuditLog.id)):
        if entry.prev_hash != prev or _digest(prev, entry) != entry.hash:
            return {"valid": False, "broken_at": entry.id, "checked": count}
        prev = entry.hash
        count += 1
    return {"valid": True, "checked": count}
