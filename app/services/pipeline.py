"""Orchestration: ingestion of a source and execution of a reconciliation run."""
from __future__ import annotations

import logging
import time
import traceback
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.models import (AuditLog, Break, BusinessRule, DataSource, IngestionLoad, MappingFile, Match, MatchLink, Notification,
                        OutboundDelivery, ReconRun, User, Workflow, utcnow)
from app.services import outbound as outbound_svc
from app.services import predictive, rca, reporting, scoring
from app.services.fingerprints import (break_content_hash, break_fingerprint, dataset_digest, file_digest,
                                       run_fingerprint)
from app.services.money import money
from app.services.object_store import ensure_local, persist
from app.services.ingestion import IngestionError, consume_queue, fetch_api, read_database, read_file
from app.services.mapping_engine import SourceView, heal_mapping, mapping_warnings
from app.services.masking import sensitive_fields
from app.services.notify import parse_recipients, send_email
from app.services.profiling import profile_frame, schema_of
from app.services.recon_engine import CATEGORY_LABELS, ROLLUP_VARIANCE, ReconSettings, ReconSource, reconcile
from app.services.rules_engine import RuleDef, directives
from app.services.storage import load_dataset, save_dataset
from app.services.validation import validate_dataset

log = logging.getLogger(__name__)


# ====================================================================== rules

def active_rules(db: Session) -> list[RuleDef]:
    return [RuleDef(code=r.code, field=r.field, rule_type=r.rule_type, param=r.param, message=r.message,
                    severity=r.severity, active=r.active, applies_to=r.applies_to or [])
            for r in db.scalars(select(BusinessRule).order_by(BusinessRule.code))]


def workflow_rules(db: Session, wf: Workflow) -> list[RuleDef]:
    rules = active_rules(db)
    sel = (wf.config or {}).get("rules", {})
    if sel.get("apply_all", True):
        return [r for r in rules if r.active]
    codes = set(sel.get("codes") or [])
    return [r for r in rules if r.active and r.code in codes]


# ====================================================================== ingestion

def _previous_load(db: Session, source: DataSource) -> tuple[IngestionLoad | None, pd.DataFrame | None]:
    """Latest earlier load of this source, or of a same-named source in another workflow (history)."""
    q = (select(IngestionLoad).join(DataSource, IngestionLoad.source_id == DataSource.id)
         .where(func.upper(DataSource.name) == source.name.upper(), IngestionLoad.status.in_(("ready", "review_required")))
         .order_by(IngestionLoad.id.desc()))
    prev = db.scalars(q.limit(1)).first()
    prev_df = None
    if prev is not None:
        src = db.get(DataSource, prev.source_id)
        if src is not None and src.dataset_path and Path(src.dataset_path).exists() and src.id != source.id:
            try:
                prev_df = load_dataset(src.dataset_path)
            except Exception:  # pragma: no cover
                prev_df = None
        elif src is not None and src.id == source.id and source.dataset_path and Path(source.dataset_path).exists():
            prev_df = load_dataset(source.dataset_path)
    return prev, prev_df


def _value_sets(df: pd.DataFrame, profile: dict) -> dict:
    return {c: sorted(map(str, df[c].dropna().unique()))[:300] for c, p in profile["columns"].items()
            if p["dtype"] == "categorical" and p["distinct"] <= 300}


def ingest_source(db: Session, source: DataSource, user: User, file_path: str | None = None,
                  original_name: str | None = None) -> DataSource:
    wf = source.workflow
    t0 = time.perf_counter()
    source.status = "ingesting"
    db.commit()
    try:
        cfg = source.config or {}
        if source.method == "file":
            path = file_path or source.file_path
            if not path:
                raise IngestionError("Upload a file for this source")
            df = read_file(ensure_local(path), original_name or source.file_name, cfg.get("options"))
            origin = f"file {original_name or source.file_name}"
        elif source.method == "api":
            url = str(cfg.get("url", ""))
            if url.startswith("/"):  # an endpoint of this app (the demo's MA system): call it in-process
                from fastapi.testclient import TestClient
                from app.main import app as this_app
                local = TestClient(this_app, base_url="http://onerecon.local")
                try:
                    df, origin = fetch_api({**cfg, "url": "http://onerecon.local" + url}, local)
                finally:
                    local.close()
            else:
                df, origin = fetch_api(cfg)
        elif source.method == "database":
            df, origin = read_database(cfg)
        elif source.method == "mq":
            df, origin = consume_queue(db, cfg.get("topic", ""))
        else:
            raise IngestionError(f"Unknown ingestion method '{source.method}'")
        from app import demo
        too_many = demo.check_rows(len(df))
        if too_many:
            raise IngestionError(too_many)
        load_ms = int((time.perf_counter() - t0) * 1000)
        profile = profile_frame(df)
        prev, prev_df = _previous_load(db, source)
        v = validate_dataset(df, profile, prev.profile if prev else None, wf.period, workflow_rules(db, wf),
                             source.name, (prev.profile or {}).get("value_sets") if prev else None, prev_df)
        source.load_count = (source.load_count or 0) + 1
        path = save_dataset(df, source.id, source.load_count)
        duration = int((time.perf_counter() - t0) * 1000)
        source.dataset_path = path
        source.content_sha256 = dataset_digest(df)
        source.records = int(len(df))
        source.columns = list(df.columns)
        source.duration_ms = duration
        source.ingested_at = utcnow()
        source.profile = profile
        v["load_ms"] = load_ms
        v["origin"] = origin
        v["baseline"] = (f"load #{prev.load_no} of {db.get(DataSource, prev.source_id).name} "
                         f"(workflow {db.get(DataSource, prev.source_id).workflow_id})") if prev else "none (first load)"
        source.validation = v
        source.error = None
        source.status = "review_required" if v["requires_review"] else "ready"
        source.reviewed_by = None if v["requires_review"] else "auto (no issues)"
        source.reviewed_at = None if v["requires_review"] else utcnow()
        prof_store = dict(profile)
        prof_store["value_sets"] = _value_sets(df, profile)
        db.add(IngestionLoad(source_id=source.id, load_no=source.load_count, method=source.method, origin=origin,
                             content_sha256=source.content_sha256,
                             records=len(df), duration_ms=duration, status=source.status, schema=schema_of(profile),
                             profile=prof_store, validation_summary=v["summary"], finished_at=utcnow(),
                             username=user.username))
        # self-healing mappings for renamed columns
        renames = v["drift"].get("renamed", [])
        cfg_w = dict(wf.config or {})
        if renames and cfg_w.get("mapping"):
            mapping = cfg_w["mapping"]
            changes = heal_mapping(mapping, str(source.id), renames)
            if changes:
                cfg_w["mapping"] = mapping
                wf.config = cfg_w
                audit.record(db, user, "mapping_self_healed", "workflow", wf.id, wf.id,
                             {"source": source.name, "changes": changes}, justification_source="ai", commit=False)
        audit.record(db, user, "source_ingested", "source", source.id, wf.id,
                     {"source": source.name, "method": source.method, "origin": origin, "records": len(df),
                      "duration_ms": duration, "status": source.status, "validation": v["summary"]}, commit=False)
        db.commit()
        log.info("Ingested %s: %s records in %d ms (%s)", source.name, len(df), duration, source.status)
    except Exception as exc:
        db.rollback()
        source = db.get(DataSource, source.id)
        source.status = "failed"
        source.error = str(exc) if isinstance(exc, (IngestionError, ValueError)) else f"{exc.__class__.__name__}: {exc}"
        source.duration_ms = int((time.perf_counter() - t0) * 1000)
        audit.record(db, user, "source_ingest_failed", "source", source.id, source.workflow_id,
                     {"source": source.name, "error": source.error}, commit=False)
        db.commit()
        if not isinstance(exc, (IngestionError, ValueError)):
            log.exception("Ingestion failed for source %s", source.id)
    return source


# ====================================================================== helpers for runs

def source_views(sources: list[DataSource]) -> dict[str, SourceView]:
    out = {}
    for s in sources:
        if s.dataset_path and s.profile:
            out[str(s.id)] = SourceView(s.id, s.name, s.profile, load_dataset(s.dataset_path))
    return out


def mapping_frames(db: Session, wf: Workflow) -> dict:
    out = {}
    for mf in wf.mapping_files:
        try:
            out[str(mf.id)] = read_file(ensure_local(mf.file_path), mf.name)
        except Exception as exc:  # pragma: no cover
            log.warning("Mapping file %s unreadable: %s", mf.id, exc)
    return out


def family_history(db: Session, wf: Workflow, exclude_run: int | None, limit_runs: int = 6) -> tuple[list[dict], list[dict]]:
    """Breaks from earlier successful runs of workflows reconciling the same systems."""
    names = sorted(s.name.upper() for s in wf.sources)
    runs = []
    for w in db.scalars(select(Workflow).where(Workflow.deleted_at.is_(None))):
        if sorted(s.name.upper() for s in w.sources) == names:
            for r in w.runs:
                if r.status == "success" and r.id != exclude_run:
                    runs.append(r)
    runs.sort(key=lambda r: ((r.period or ""), r.id))
    runs = runs[-limit_runs:]
    hist, per_run = [], []
    for r in runs:
        rows = db.execute(select(Break.run_id, Break.code, Break.category, Break.sub_category, Break.deviating_source,
                                 Break.account, Break.field, Break.level, Break.status, Break.resolution_category,
                                 Break.resolution_cause, Break.difference_pct, Break.key)
                          .where(Break.run_id == r.id)).all()
        items = [dict(x._mapping) for x in rows]
        hist.extend(items)
        per_run.append({"run_id": r.id, "period": r.period,
                        "records": {k: v.get("records", 0) for k, v in (r.stats or {}).get("sources", {}).items()},
                        "breaks": [i for i in items if i["level"] == "transaction"]})
    return hist, per_run


def ai_summary(stats: dict, breaks: list[dict]) -> list[str]:
    lines = []
    tx = stats.get("transactional", {})
    if tx:
        lines.append(f"{tx.get('keys_fully_reconciled', 0):,} of {tx.get('keys_total', 0):,} transactions "
                     f"({tx.get('pct_reconciled', 0)}%) reconcile across all systems with no break.")
    by = Counter((b["deviating_source"], b["category"], b["sub_category"]) for b in breaks if b["level"] == "transaction")
    per_src: dict = {}
    for (src, cat, sub), n in by.items():
        per_src.setdefault(src, Counter())[f"{CATEGORY_LABELS.get(cat, cat).lower()}" + (f" ({sub.lower()})" if cat == "AMOUNT_MISMATCH" else "")] += n
    for src, c in sorted(per_src.items(), key=lambda kv: -sum(kv[1].values())):
        top = ", ".join(f"{n} {k}" for k, n in c.most_common(4))
        lines.append(f"{src}: {sum(c.values())} transaction-level breaks - {top}.")
    for t in [b for b in breaks if b["category"] == "TOTAL_VARIANCE"]:
        ev = t["evidence"]
        lines.append(f"{t['deviating_source']} total differs from {ev.get('reference')} by {ev.get('variance'):,.2f}; "
                     f"{ev.get('explained', {}).get('count', 0)} transaction breaks explain {ev.get('explained', {}).get('total', 0):,.2f} "
                     f"(residual {ev.get('residual', 0):,.2f}).")
    roll = [b for b in breaks if b["category"] == ROLLUP_VARIANCE]
    if roll:
        expl = sum(1 for b in roll if b["evidence"].get("fully_explained"))
        lines.append(f"{len(roll)} dimensional roll-up variances; {expl} are fully explained by transaction breaks.")
    return lines


def _tolerances(wf: Workflow) -> ReconSettings:
    s = get_settings()
    t = (wf.config or {}).get("tolerances", {})
    return ReconSettings(
        amount_abs_tolerance=float(t.get("amount_abs", s.default_amount_abs_tolerance)),
        amount_pct_tolerance=float(t.get("amount_pct", s.default_amount_pct_tolerance)),
        date_tolerance_days=int(t.get("date_days", s.default_date_tolerance_days)),
        aggregate_pct_tolerance=float(t.get("aggregate_pct", 0.1)),
        aggregate_abs_tolerance=float(t.get("aggregate_abs", 1.0)),
        extra_dimensions=list((wf.config or {}).get("extra_dimensions", [])),
        period=wf.period,
        matching=dict((wf.config or {}).get("matching") or {}),
    )


def learned_links(db: Session, wf: Workflow) -> dict[str, dict[str, str]]:
    """Approved match links for this workflow: source id -> {source key: anchor key}."""
    out: dict[str, dict[str, str]] = {}
    for ln in db.scalars(select(MatchLink).where(MatchLink.workflow_id == wf.id).order_by(MatchLink.id)):
        out.setdefault(str(ln.source_id), {})[ln.source_key] = ln.anchor_key
    return out


def _matching_settings_if_changed(wf: Workflow) -> dict | None:
    from app.services.matching import MatchConfig
    cfg = MatchConfig.from_workflow((wf.config or {}).get("matching"), amount_abs_tol_units=0)
    return None if cfg.is_default() else cfg.as_settings()


# ====================================================================== run

def execute_run(run_id: int) -> None:
    from app.db import session_scope
    t0 = time.perf_counter()
    with session_scope() as db:
        run = db.get(ReconRun, run_id)
        wf = run.workflow
        user = db.scalar(select(User).where(User.username == run.triggered_by))
        run.status, run.started_at, run.progress = "running", utcnow(), "loading data"
        wf.status = "running"
        db.commit()
        result_breaks: list[dict] = []
        try:
            sources = list(wf.sources)
            if len(sources) < 2:
                raise ValueError("A workflow needs at least two data sources")
            not_ready = [s.name for s in sources if s.status != "ready"]
            if not_ready:
                raise ValueError(f"Sources not ready (ingest / review pending): {', '.join(not_ready)}")
            mapping = (wf.config or {}).get("mapping")
            if not mapping:
                raise ValueError("Field mapping has not been configured")
            views = source_views(sources)
            errs = [w["message"] for w in mapping_warnings(mapping, views) if w["level"] == "error"]
            if errs:
                raise ValueError("Mapping invalid: " + "; ".join(errs))
            run.config_snapshot = {"mapping": mapping, "tolerances": (wf.config or {}).get("tolerances", {}),
                                   "sources": [{"id": s.id, "name": s.name, "method": s.method, "records": s.records,
                                                "load": s.load_count} for s in sources]}
            rsrc = [ReconSource(str(s.id), s.name, views[str(s.id)].df, s.profile) for s in sources]
            run.progress = "reconciling"
            db.commit()
            fx_cfg = (wf.config or {}).get("fx") or {}
            fx = fx_cfg if fx_cfg.get("enabled") and fx_cfg.get("rates") else None
            rsettings = _tolerances(wf)
            rsettings.learned_links = learned_links(db, wf)
            res = reconcile(rsrc, mapping, rsettings, mapping_frames(db, wf), fx)
            result_breaks = res.breaks
            run.progress = "analysing breaks"
            db.commit()

            hist, per_run = family_history(db, wf, run.id)
            freq = rca.frequency_index([h for h in hist if h["level"] == "transaction"])
            learner = rca.RCALearner([h for h in hist if h["status"] == "APPROVED"])
            prev_same = {}
            for r in wf.runs:
                if r.id != run.id and r.status == "success":
                    for b in db.scalars(select(Break).where(Break.run_id == r.id, Break.status.in_(("APPROVED", "SUBMITTED")))
                                        .order_by(Break.id.desc())):
                        prev_same.setdefault(b.fingerprint, b)  # most recent decision per stable break identity
            deadline = None
            if (wf.config or {}).get("close_deadline"):
                try:
                    deadline = date.fromisoformat(wf.config["close_deadline"])
                except ValueError:
                    deadline = None
            cap = float((wf.config or {}).get("materiality_cap", 1_000_000))
            fx_rates = fx.get("rates") if fx else None
            anchor = sources[0].name
            rows = []
            for i, b in enumerate(result_breaks, 1):
                ex = rca.explain(b, anchor)
                sc = scoring.score_break(b, freq, cap, deadline, fx_rates=fx_rates)
                learned = learner.suggest(b) or {}
                fp = break_fingerprint(b)
                ch = break_content_hash(fp, b)
                prev = prev_same.get(fp)
                if prev:
                    learned = {**learned, "previous_justification": {
                        "break_code": prev.code, "status": prev.status, "category": prev.resolution_category,
                        "cause": prev.resolution_cause, "by": prev.submitted_by,
                        "unchanged": prev.content_hash == ch}}
                status = "LINKED" if b["category"] == ROLLUP_VARIANCE and b["evidence"].get("fully_explained") else "OPEN"
                ev = dict(b["evidence"])
                ev["rows"] = b.get("rows", {})
                ev["suggested_category"] = ex["suggested_category"]
                rows.append(dict(
                    run_id=run.id, workflow_id=wf.id, code=f"W{wf.id}R{run.run_no}-{i:05d}", fingerprint=fp,
                    content_hash=ch, level=b["level"],
                    category=b["category"], sub_category=b["sub_category"], key=str(b["key"])[:128],
                    dimension=b.get("dimension") or "", account=(str(b["account"])[:64] if b.get("account") else None),
                    field=b["field"] or "", sources=b["sources"], deviating_source=b["deviating_source"],
                    values=_jsonable(b["values"]), difference=money(b.get("difference")),
                    difference_pct=_num(b.get("difference_pct")), materiality=money(sc["materiality_amount"]),
                    risk_score=sc["score"], priority=sc["priority"], score_breakdown=sc["breakdown"],
                    ai_root_cause=ex["root_cause"], ai_confidence=ex["confidence"], ai_recommendation=ex["recommendation"],
                    ai_evidence=_jsonable(ev), learned_suggestion=_jsonable(learned),
                    rules_violated=_rules_for(b), status=status, carried_from=prev.id if prev else None,
                    created_at=utcnow()))
            db.bulk_insert_mappings(Break, rows)
            if res.matching and res.matching["matches"]:
                db.bulk_insert_mappings(Match, [
                    dict(run_id=run.id, source=m["source"], source_key=str(m["source_key"])[:128],
                         anchor_key=str(m["anchor_key"])[:128], pass_=m["pass"], score=float(m["score"]),
                         explanation=_jsonable(m["explanation"])) for m in res.matching["matches"]])
            run.progress = "reporting"
            stats = res.stats
            stats["priorities"] = dict(Counter(r["priority"] for r in rows if r["status"] == "OPEN"))
            stats["statuses"] = dict(Counter(r["status"] for r in rows))
            stats["learning"] = {"history_breaks": len(hist), "history_runs": freq.get("runs", 0),
                                 "approved_examples": learner.size,
                                 "carried_forward": sum(1 for r in rows if r["carried_from"])}
            fc = (wf.config or {}).get("last_forecast")
            if fc:
                stats["prediction_backtest"] = predictive.backtest(fc, result_breaks)
            stats["ai_summary"] = ai_summary(stats, result_breaks)
            inputs = {s.name: s.content_sha256 for s in sources}
            mf_digests = {str(m.id): file_digest(ensure_local(m.file_path)) for m in wf.mapping_files}
            result_settings = {"tolerances": (wf.config or {}).get("tolerances", {}), "period": wf.period,
                               "extra_dimensions": (wf.config or {}).get("extra_dimensions", []),
                               "fx": (wf.config or {}).get("fx") if fx else None,
                               "money_decimals": get_settings().money_decimals}
            if _matching_settings_if_changed(wf):  # only when not the defaults: earlier fingerprints stay valid
                result_settings["matching"] = _matching_settings_if_changed(wf)
            run.fingerprint = run_fingerprint(inputs, result_settings, mapping, mf_digests,
                                              [r["content_hash"] for r in rows])
            stats["reproducibility"] = {"run_fingerprint": run.fingerprint, "input_digests": inputs,
                                        "mapping_file_digests": mf_digests,
                                        "note": "same inputs + settings => same fingerprint"}
            run.stats = _jsonable(stats)
            run.status = "success"  # final status; kept as 'running' in the DB until reports/outbound finish
            db.flush()
            audit.record(db, user or run.triggered_by, "run_completed", "run", run.id, wf.id,
                         {"breaks": len(rows), "pct_reconciled": stats.get("transactional", {}).get("pct_reconciled"),
                          "by_category": stats["breaks"]["by_category"]})
        except Exception as exc:
            db.rollback()
            run = db.get(ReconRun, run_id)
            wf = run.workflow
            run.status, wf.status = "failed", "failed"
            run.error = str(exc) if isinstance(exc, (ValueError, IngestionError)) else f"{exc.__class__.__name__}: {exc}"
            if not isinstance(exc, (ValueError, IngestionError)):
                log.error("Run %s failed: %s", run_id, traceback.format_exc())
            db.commit()
            audit.record(db, user or run.triggered_by, "run_failed", "run", run.id, wf.id, {"error": run.error})
        # reports + outbound (for successful and failed runs); the run stays 'running' until done
        run = db.get(ReconRun, run_id)
        final_status = run.status
        run.final_status = final_status
        run.status, run.progress = "running", "reporting & outbound delivery"
        db.commit()
        try:
            run = db.get(ReconRun, run_id)
            run.final_status = final_status
            wf = run.workflow
            finalize_reports(db, run, wf)
            if final_status == "success" or (wf.config or {}).get("outbound", {}).get("on_failure", True):
                deliver_outbound(db, run, wf)
            if final_status == "success":
                alert_critical(db, run, wf)
        except Exception:
            log.exception("Post-run reporting/outbound failed for run %s", run_id)
        run = db.get(ReconRun, run_id)
        run.status = final_status
        run.workflow.status = final_status
        run.finished_at = utcnow()
        run.duration_ms = int((time.perf_counter() - t0) * 1000)
        run.progress = "done"
        db.commit()
        log.info("Run %s finished: %s in %d ms", run_id, run.status, run.duration_ms)


def _rules_for(b: dict) -> list[str]:
    out = []
    if b["category"] == "AMOUNT_MISMATCH" and b["sub_category"] in ("Negative amount", "Magnitude error", "Decimal shift", "Sign reversal"):
        out.append("R04")
    if b["category"] == "TIMING_DIFFERENCE" and b["evidence"].get("cross_period"):
        out.append("PERIOD")
    return out


def _num(v):
    try:
        if v is None or pd.isna(v):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _jsonable(obj):
    import json
    import math

    def conv(o):
        if isinstance(o, dict):
            return {str(k): conv(v) for k, v in o.items()}
        if isinstance(o, (list, tuple, set)):
            return [conv(v) for v in o]
        if isinstance(o, float):
            return None if math.isnan(o) or math.isinf(o) else o
        if hasattr(o, "item") and callable(o.item):
            try:
                return conv(o.item())
            except Exception:
                return str(o)
        if isinstance(o, (pd.Timestamp, datetime, date)):
            return o.isoformat()
        if o is pd.NaT:
            return None
        return o
    return json.loads(json.dumps(conv(obj), default=str))


def break_frame(breaks: list[Break]) -> pd.DataFrame:
    return pd.DataFrame([{
        "code": b.code, "level": b.level, "category": b.category, "sub_category": b.sub_category, "key": b.key,
        "account": b.account, "field": b.field, "deviating_source": b.deviating_source,
        "difference": float(b.difference) if b.difference is not None else None,
        "difference_exact": format(b.difference, "f") if b.difference is not None else None,
        "fingerprint": b.fingerprint, "difference_pct": b.difference_pct, "priority": b.priority, "risk_score": b.risk_score,
        "ai_root_cause": b.ai_root_cause, "ai_recommendation": b.ai_recommendation, "status": b.status,
        "resolution_category": b.resolution_category, "resolution_cause": b.resolution_cause} for b in breaks])


def finalize_reports(db: Session, run: ReconRun, wf: Workflow) -> dict:
    breaks = list(db.scalars(select(Break).where(Break.run_id == run.id).order_by(Break.risk_score.desc())))
    audit_rows = list(db.scalars(select(AuditLog).where(AuditLog.workflow_id == wf.id).order_by(AuditLog.id.desc()).limit(200)))
    mapping = (run.config_snapshot or {}).get("mapping") or (wf.config or {}).get("mapping") or {}
    fields = sensitive_fields(mapping, (wf.config or {}).get("sensitive_fields"))
    paths = reporting.build_all(run, wf, breaks, list(wf.sources), mapping, audit_rows, get_settings().mask_sensitive,
                                fields, (run.stats or {}).get("ai_summary"))
    run.report_pdf, run.report_xlsx, run.report_csv = (persist(paths.get(k)) for k in ("pdf", "xlsx", "csv"))
    db.commit()
    return paths


def deliver_outbound(db: Session, run: ReconRun, wf: Workflow) -> list[dict]:
    breaks = list(db.scalars(select(Break).where(Break.run_id == run.id)))
    res = outbound_svc.deliver(run, wf, break_frame(breaks),
                               {"pdf": run.report_pdf, "xlsx": run.report_xlsx, "csv": run.report_csv})
    for r in res:
        db.add(OutboundDelivery(run_id=run.id, method=r["method"], target=r["target"], status=r["status"], detail=r["detail"]))
        audit.record(db, "system", "outbound_delivered", "run", run.id, wf.id, r, commit=False)
    db.commit()
    return res


def alert_critical(db: Session, run: ReconRun, wf: Workflow) -> None:
    crit = list(db.scalars(select(Break).where(Break.run_id == run.id, Break.priority == "critical",
                                               Break.status == "OPEN").order_by(Break.risk_score.desc())))
    if not crit:
        return
    title = f"{len(crit)} critical break(s) in '{wf.name}' run #{run.run_no}"
    lines = [f"- {b.code} {CATEGORY_LABELS.get(b.category, b.category)} / {b.sub_category} in {b.deviating_source} "
             f"(score {b.risk_score:.0f}): {b.ai_root_cause[:160]}" for b in crit[:20]]
    body = title + "\n\n" + "\n".join(lines) + "\n\nReview in OneRecon. Final decisions rest with authorised personnel."
    recips = []
    for src in (get_settings().alert_recipients, (wf.config or {}).get("alerts", {}).get("recipients")):
        try:
            recips += parse_recipients(src)
        except ValueError:
            pass
    status, detail = ("in-app", "no e-mail recipients configured")
    if recips:
        status, detail = send_email(sorted(set(recips)), f"[OneRecon ALERT] {title}", body)
    db.add(Notification(run_id=run.id, workflow_id=wf.id, level="critical", title=title, message="\n".join(lines[:10]),
                        channel="email" if recips else "in-app", delivered=status in ("sent", "queued"), detail=detail))
    audit.record(db, "system", "critical_alert", "run", run.id, wf.id, {"count": len(crit), "status": status, "detail": detail})
