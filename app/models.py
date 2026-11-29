"""ORM models.

Large datasets are NOT stored in the relational DB: each ingested load is
written to a Parquet file and referenced from ``DataSource.dataset_path``.
The DB holds configuration, metadata, breaks, decisions and the audit trail.
"""
from __future__ import annotations

from datetime import datetime, timezone

from decimal import Decimal

from sqlalchemy import JSON as _JSON
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


# JSONB on PostgreSQL (indexable, compact), plain JSON elsewhere (SQLite for local dev/tests)
JSON = _JSON().with_variant(JSONB(), "postgresql")
# Money is stored as exact decimals (never binary floating point)
MONEY = Numeric(24, 6, asdecimal=True)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


ROLE_INVESTIGATOR = "investigator"
ROLE_APPROVER = "approver"
ROLES = (ROLE_INVESTIGATOR, ROLE_APPROVER)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(128), default="")
    email: Mapped[str] = mapped_column(String(256), default="")
    role: Mapped[str] = mapped_column(String(32))
    password_hash: Mapped[str] = mapped_column(String(256))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(64), default="system")


class Workflow(Base):
    __tablename__ = "workflows"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    period: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="draft")
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    sources: Mapped[list["DataSource"]] = relationship(back_populates="workflow", order_by="DataSource.position",
                                                       cascade="all, delete-orphan")
    runs: Mapped[list["ReconRun"]] = relationship(back_populates="workflow", order_by="ReconRun.id.desc()",
                                                  cascade="all, delete-orphan")
    mapping_files: Mapped[list["MappingFile"]] = relationship(back_populates="workflow",
                                                              cascade="all, delete-orphan")


class DataSource(Base):
    __tablename__ = "data_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    workflow_id: Mapped[int] = mapped_column(ForeignKey("workflows.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(64))
    position: Mapped[int] = mapped_column(Integer, default=0)
    method: Mapped[str] = mapped_column(String(32))  # file | api | database | mq
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    file_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    records: Mapped[int] = mapped_column(Integer, default=0)
    columns: Mapped[list] = mapped_column(JSON, default=list)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    ingested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dataset_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    validation: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    load_count: Mapped[int] = mapped_column(Integer, default=0)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    workflow: Mapped[Workflow] = relationship(back_populates="sources")
    loads: Mapped[list["IngestionLoad"]] = relationship(back_populates="source", order_by="IngestionLoad.id",
                                                        cascade="all, delete-orphan")


class IngestionLoad(Base):
    """One row per load of a source - keeps history for drift detection and audit."""
    __tablename__ = "ingestion_loads"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("data_sources.id", ondelete="CASCADE"), index=True)
    load_no: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(32))
    origin: Mapped[str] = mapped_column(String(512), default="")
    content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    records: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="")
    schema: Mapped[list] = mapped_column(JSON, default=list)
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    validation_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    username: Mapped[str] = mapped_column(String(64), default="")

    source: Mapped[DataSource] = relationship(back_populates="loads")


class MappingFile(Base):
    __tablename__ = "mapping_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    workflow_id: Mapped[int] = mapped_column(ForeignKey("workflows.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(256))
    file_path: Mapped[str] = mapped_column(String(512))
    columns: Mapped[list] = mapped_column(JSON, default=list)
    rows: Mapped[int] = mapped_column(Integer, default=0)
    uploaded_by: Mapped[str] = mapped_column(String(64), default="")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    workflow: Mapped[Workflow] = relationship(back_populates="mapping_files")


class LearnedMapping(Base):
    """Self-learning memory of user-confirmed field links across systems."""
    __tablename__ = "learned_mappings"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_a: Mapped[str] = mapped_column(String(64), index=True)
    field_a: Mapped[str] = mapped_column(String(128))
    source_b: Mapped[str] = mapped_column(String(64), index=True)
    field_b: Mapped[str] = mapped_column(String(128))
    times_confirmed: Mapped[int] = mapped_column(Integer, default=1)
    times_rejected: Mapped[int] = mapped_column(Integer, default=0)
    needs_mapping_file: Mapped[bool] = mapped_column(Boolean, default=False)
    last_mapping_file: Mapped[str | None] = mapped_column(String(256), nullable=True)
    last_confirmed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BusinessRule(Base):
    __tablename__ = "business_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    field: Mapped[str] = mapped_column(String(128))
    rule_type: Mapped[str] = mapped_column(String(32))
    param: Mapped[str] = mapped_column(Text, default="")
    message: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[str] = mapped_column(String(16), default="error")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    applies_to: Mapped[list] = mapped_column(JSON, default=list)  # explicit column names (optional)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ReconRun(Base):
    __tablename__ = "recon_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    workflow_id: Mapped[int] = mapped_column(ForeignKey("workflows.id", ondelete="CASCADE"), index=True)
    run_no: Mapped[int] = mapped_column(Integer, default=1)
    period: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="queued")  # queued|running|success|failed
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    triggered_by: Mapped[str] = mapped_column(String(64), default="")
    progress: Mapped[str] = mapped_column(String(128), default="")
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    config_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    # sha256 over input dataset digests + result-affecting settings + sorted break fingerprints
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    report_pdf: Mapped[str | None] = mapped_column(String(512), nullable=True)
    report_xlsx: Mapped[str | None] = mapped_column(String(512), nullable=True)
    report_csv: Mapped[str | None] = mapped_column(String(512), nullable=True)

    workflow: Mapped[Workflow] = relationship(back_populates="runs")


class Break(Base):
    __tablename__ = "breaks"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recon_runs.id", ondelete="CASCADE"), index=True)
    workflow_id: Mapped[int] = mapped_column(Integer, index=True)
    code: Mapped[str] = mapped_column(String(32), index=True)
    # Stable identity of a break across runs/reloads: sha256(level|category|sub|key|field|system)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True, default="")
    # Changes when the break's values change: sha256(fingerprint|canonical values)
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    level: Mapped[str] = mapped_column(String(16))  # transaction | dimension | aggregate
    category: Mapped[str] = mapped_column(String(48), index=True)
    sub_category: Mapped[str] = mapped_column(String(64), default="")
    key: Mapped[str] = mapped_column(String(128), index=True)
    dimension: Mapped[str] = mapped_column(String(64), default="")
    account: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    field: Mapped[str] = mapped_column(String(128), default="")
    sources: Mapped[list] = mapped_column(JSON, default=list)
    deviating_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    values: Mapped[dict] = mapped_column(JSON, default=dict)
    difference: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    difference_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    materiality: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    risk_score: Mapped[float] = mapped_column(Float, default=0.0)
    priority: Mapped[str] = mapped_column(String(16), default="low", index=True)
    score_breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    ai_root_cause: Mapped[str] = mapped_column(Text, default="")
    ai_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    ai_recommendation: Mapped[str] = mapped_column(Text, default="")
    ai_evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    learned_suggestion: Mapped[dict] = mapped_column(JSON, default=dict)
    rules_violated: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="OPEN", index=True)
    resolution_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolution_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cause_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    investigator_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approver_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ticket_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ticket_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    carried_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (Index("ix_breaks_run_status", "run_id", "status"),)


class Match(Base):
    """A record matched on something other than its key (Phase 3 multi-pass matching). Exact-key matches are
    counted in run stats, not stored row by row."""
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("recon_runs.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(64))
    source_key: Mapped[str] = mapped_column(String(128))
    anchor_key: Mapped[str] = mapped_column(String(128))
    pass_: Mapped[str] = mapped_column("pass", String(16))  # learned | rule | probabilistic
    score: Mapped[float] = mapped_column(Float, default=1.0)
    explanation: Mapped[list] = mapped_column(JSON, default=list)


class MatchLink(Base):
    """An approved link: this source key is the same transaction as this anchor key. Reused as pass 1."""
    __tablename__ = "match_links"
    id: Mapped[int] = mapped_column(primary_key=True)
    workflow_id: Mapped[int] = mapped_column(ForeignKey("workflows.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("data_sources.id", ondelete="CASCADE"))
    source_key: Mapped[str] = mapped_column(String(128))
    anchor_key: Mapped[str] = mapped_column(String(128))
    approved_by: Mapped[str] = mapped_column(String(64))
    approved_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (UniqueConstraint("workflow_id", "source_id", "source_key", name="uq_match_links_source_key"),)


class AuditLog(Base):
    """Append-only, hash-chained audit trail."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    username: Mapped[str] = mapped_column(String(64), default="system", index=True)
    role: Mapped[str] = mapped_column(String(32), default="")
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity_type: Mapped[str] = mapped_column(String(32), default="")
    entity_id: Mapped[str] = mapped_column(String(64), default="")
    workflow_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    justification_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    prev_hash: Mapped[str] = mapped_column(String(64), default="")
    hash: Mapped[str] = mapped_column(String(64), default="")


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    workflow_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    level: Mapped[str] = mapped_column(String(16), default="info")
    title: Mapped[str] = mapped_column(String(256))
    message: Mapped[str] = mapped_column(Text, default="")
    channel: Mapped[str] = mapped_column(String(32), default="in-app")
    delivered: Mapped[bool] = mapped_column(Boolean, default=False)
    detail: Mapped[str] = mapped_column(Text, default="")


class OutboundDelivery(Base):
    __tablename__ = "outbound_deliveries"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(Integer, index=True)
    method: Mapped[str] = mapped_column(String(32))
    target: Mapped[str] = mapped_column(String(512), default="")
    status: Mapped[str] = mapped_column(String(32), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Ticket(Base):
    __tablename__ = "tickets"
    id: Mapped[int] = mapped_column(primary_key=True)
    break_id: Mapped[int] = mapped_column(Integer, index=True)
    system: Mapped[str] = mapped_column(String(32))
    ref: Mapped[str] = mapped_column(String(64))
    url: Mapped[str] = mapped_column(String(512), default="")
    status: Mapped[str] = mapped_column(String(32), default="open")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)


class MQMessage(Base):
    """Minimal DB-backed message queue so workflows can ingest from a queue topic."""
    __tablename__ = "mq_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    topic: Mapped[str] = mapped_column(String(128), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
