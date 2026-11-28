"""Outbound delivery of reconciliation outcomes.

Methods (configured per workflow):

* ``api``      - results are always available at ``GET /api/outbound/runs/{id}``
                 (bearer token or ``X-API-Key``); optionally POSTed to a webhook URL
* ``file``     - PDF / XLSX / CSV copied into ``<data_dir>/outbound/<folder>``
* ``email``    - report e-mailed (SMTP, or .eml in the outbox when not configured)
* ``database`` - summary + breaks written to tables through any SQLAlchemy URL
"""
from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path

import httpx
import pandas as pd
from sqlalchemy import create_engine

from app.config import get_settings


def _status(run) -> str:
    return getattr(run, "final_status", None) or run.status
from app.services.ingestion import redact, resolve_env
from app.services.notify import parse_recipients, send_email

log = logging.getLogger(__name__)
METHODS = ("api", "file", "email", "database")


def validate_methods(methods: list[dict]) -> list[dict]:
    clean = []
    for m in methods or []:
        t = (m.get("type") or "").lower()
        if t not in METHODS:
            raise ValueError(f"Unknown outbound method '{t}'. Use one of {', '.join(METHODS)}")
        m = {**m, "type": t}
        if t == "email":
            parse_recipients(m.get("target"))
            if not m.get("target"):
                raise ValueError("Email outbound needs at least one recipient")
        if t == "api" and m.get("target") and not str(m["target"]).startswith(("http://", "https://")):
            raise ValueError("Webhook URL must start with http:// or https://")
        if t == "file" and m.get("target") and not re.fullmatch(r"[A-Za-z0-9_\-/]+", m["target"]):
            raise ValueError("Folder may only contain letters, digits, '-', '_' and '/'")
        clean.append(m)
    return clean


def summary_payload(run, workflow) -> dict:
    st = run.stats or {}
    return {"workflow_id": workflow.id, "workflow": workflow.name, "run_id": run.id, "run_no": run.run_no,
            "period": run.period, "status": _status(run), "started_at": str(run.started_at), "finished_at": str(run.finished_at),
            "totals": st.get("totals"), "transactional": st.get("transactional"), "breaks": st.get("breaks"),
            "error": run.error}


def deliver(run, workflow, breaks_df: pd.DataFrame, reports: dict) -> list[dict]:
    s = get_settings()
    results = []
    methods = (workflow.config or {}).get("outbound", {}).get("methods", [])
    for m in methods:
        t = m.get("type")
        try:
            if t == "api":
                target = m.get("target")
                detail = f"available at /api/outbound/runs/{run.id}"
                if target:
                    url = resolve_env(target)
                    r = httpx.post(url, json=summary_payload(run, workflow), timeout=15)
                    detail += f"; webhook {redact(url)} -> HTTP {r.status_code}"
                    status = "sent" if r.status_code < 400 else "failed"
                else:
                    status = "available"
                results.append({"method": "api", "target": target or "pull", "status": status, "detail": detail})
            elif t == "file":
                folder = (s.outbound_dir / (m.get("target") or f"workflow_{workflow.id}")).resolve()
                if s.outbound_dir.resolve() not in folder.parents and folder != s.outbound_dir.resolve():
                    raise ValueError("Invalid outbound folder")
                folder.mkdir(parents=True, exist_ok=True)
                formats = m.get("formats") or ["pdf", "xlsx", "csv"]
                copied = []
                for f in formats:
                    if reports.get(f) and Path(reports[f]).exists():
                        dst = folder / Path(reports[f]).name
                        shutil.copy2(reports[f], dst)
                        copied.append(dst.name)
                results.append({"method": "file", "target": str(folder), "status": "written",
                                "detail": ", ".join(copied) or "no report files"})
            elif t == "email":
                to = parse_recipients(m.get("target"))
                st = run.stats or {}
                body = (f"OneRecon reconciliation '{workflow.name}' run #{run.run_no} finished with status {_status(run)}.\n"
                        f"Breaks: {st.get('breaks', {}).get('total', 0)}; "
                        f"% reconciled: {st.get('transactional', {}).get('pct_reconciled', 'n/a')}\n\n"
                        "The PDF report is attached. Final decisions rest with authorised personnel.")
                status, detail = send_email(to, f"[OneRecon] {workflow.name} - run {run.run_no} {_status(run)}", body,
                                            [reports.get("pdf")] if reports.get("pdf") else [])
                results.append({"method": "email", "target": ", ".join(to), "status": status, "detail": detail})
            elif t == "database":
                url = resolve_env(m.get("target") or f"sqlite:///{(s.data_dir / 'outbound.db').as_posix()}")
                prefix = re.sub(r"[^A-Za-z0-9_]", "", m.get("table_prefix") or "onerecon_")
                eng = create_engine(url)
                try:
                    summ = pd.DataFrame([{k: (str(v) if isinstance(v, dict | list) else v)
                                          for k, v in summary_payload(run, workflow).items()}])
                    summ.to_sql(f"{prefix}runs", eng, if_exists="append", index=False)
                    if not breaks_df.empty:
                        bd = breaks_df.copy()
                        bd.insert(0, "run_id", run.id)
                        bd.to_sql(f"{prefix}breaks", eng, if_exists="append", index=False, chunksize=2000)
                finally:
                    eng.dispose()
                results.append({"method": "database", "target": redact(url), "status": "written",
                                "detail": f"{len(breaks_df)} break rows -> {prefix}breaks; summary -> {prefix}runs"})
        except Exception as exc:
            log.exception("Outbound %s failed", t)
            results.append({"method": t, "target": str(m.get("target", "")), "status": "failed",
                            "detail": f"{exc.__class__.__name__}: {exc}"})
    return results
