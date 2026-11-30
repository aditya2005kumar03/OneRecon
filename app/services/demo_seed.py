"""Nightly reset of the public demo: wipe everything, then rebuild three workflows from demo/data.

The workflows are built through OneRecon's own REST API (in-process), exactly as a user or scripts/seed_demo.py
would: create the workflow, add GL (XML upload), MA (REST API - the demo's own /api/demo/ma endpoint) and FA (CSV
upload), give the validation go-ahead, auto-map, attach the join map, set outbound delivery and run.

    Demo July 2026                      history; its critical and high breaks are submitted and approved, so the
                                        August runs show learning from approved justifications
    Demo August 2026                    the current month
    Demo August 2026 (FA re-keyed)      8% of FA re-keyed and 1% without a key: the matching panel and suggestions

Identity counters are not restarted, so storage keys (which contain source and run ids) never collide with files a
warm serverless instance still has cached from before the reset.
"""
from __future__ import annotations

import logging
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import select, text

from app.config import get_settings

log = logging.getLogger(__name__)
DATA = Path(__file__).resolve().parent.parent.parent / "demo" / "data"
MA_PAGINATION = {"type": "page", "page_param": "page", "size_param": "per_page", "page_size": 5000}
SPECS = [
    {"name": "Demo July 2026", "period": "2026-07", "tag": "202607", "fa": "fa_report_202607.csv", "history": True,
     "description": "Generated GL, MA and FA data for July 2026 (history: decisions approved)"},
    {"name": "Demo August 2026", "period": "2026-08", "tag": "202608", "fa": "fa_report_202608.csv",
     "description": "Generated GL, MA and FA data for August 2026"},
    {"name": "Demo August 2026 (FA re-keyed)", "period": "2026-08", "tag": "202608",
     "fa": "fa_report_202608_rekeyed.csv",
     "description": "August with 8% of FA records under new keys and 1% without a key: see the matching panel"},
]


class SeedError(RuntimeError):
    pass


def _wipe_database() -> None:
    from app.db import dialect, get_engine
    from app.models import Base
    tables = [t.name for t in Base.metadata.sorted_tables]
    with get_engine().begin() as conn:
        if dialect() == "postgresql":
            conn.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " CASCADE"))
        else:
            for t in reversed(tables):
                conn.execute(text(f'DELETE FROM "{t}"'))


def _wipe_files() -> None:
    from app.services.object_store import get_store
    s = get_settings()
    get_store().clear()
    for d in (s.uploads_dir, s.datasets_dir, s.reports_dir, s.data_dir / "outbound", s.data_dir / "outbox"):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)


def _client():
    from fastapi.testclient import TestClient

    from app.main import app
    return TestClient(app, base_url="http://onerecon.local")  # not entered: no second startup


def _ok(r):
    if r.status_code >= 400:
        raise SeedError(f"{r.request.method} {r.request.url.path} -> {r.status_code}: {r.text[:300]}")
    return r.json()


def _login(c, username: str) -> dict:
    tok = _ok(c.post("/api/auth/login", json={"username": username, "password": username}))["token"]
    return {"Authorization": f"Bearer {tok}"}


def _build(c, inv: dict, spec: dict) -> dict:
    tag = spec["tag"]
    wf = _ok(c.post("/api/workflows", headers=inv, json={"name": spec["name"], "period": spec["period"],
                                                         "description": spec["description"]}))
    wid = wf["id"]
    src = {}
    src["GL"] = _ok(c.post(f"/api/workflows/{wid}/sources", headers=inv, json={"name": "GL", "method": "file"}))
    src["MA"] = _ok(c.post(f"/api/workflows/{wid}/sources", headers=inv, json={"name": "MA", "method": "api", "config": {
        "url": "/api/demo/ma/transactions", "params": {"period": tag}, "data_path": "data", "pagination": MA_PAGINATION}}))
    src["FA"] = _ok(c.post(f"/api/workflows/{wid}/sources", headers=inv, json={"name": "FA", "method": "file"}))
    for name, fname in (("GL", f"gl_report_{tag}.xml"), ("FA", spec["fa"])):
        with open(DATA / fname, "rb") as fh:
            _ok(c.post(f"/api/sources/{src[name]['id']}/upload", headers=inv, files={"file": (fname, fh)}))
    _ok(c.post(f"/api/sources/{src['MA']['id']}/ingest", headers=inv))
    for name, s in src.items():
        d = _ok(c.get(f"/api/sources/{s['id']}", headers=inv))
        if d["status"] == "failed":
            raise SeedError(f"{spec['name']} {name}: {d.get('error')}")
        if d["status"] == "review_required":
            _ok(c.post(f"/api/sources/{s['id']}/review", headers=inv, json={
                "decision": "go_ahead", "comment": "Demo data: findings reviewed, proceed so they show up as breaks"}))
    m = _ok(c.post(f"/api/workflows/{wid}/mapping/auto", headers=inv))["mapping"]
    with open(DATA / f"join_map_{tag}.txt", "rb") as fh:
        mf = _ok(c.post(f"/api/workflows/{wid}/mapping-files", headers=inv, files={"file": (f"join_map_{tag}.txt", fh)}))
    for g in m["groups"]:
        if g.get("requires_mapping_file"):
            g["mapping_file"] = _ok(c.post(f"/api/workflows/{wid}/mapping-files/bind", headers=inv,
                                           json={"mapping_file_id": mf["id"], "group": g}))["mapping_file"]
            g["status"], g["name"] = "common", "Account"
    res = _ok(c.put(f"/api/workflows/{wid}/mapping", headers=inv, json={"mapping": m}))
    errs = [w["message"] for w in res["warnings"] if w["level"] == "error"]
    if errs:
        raise SeedError(f"{spec['name']} mapping: {'; '.join(errs)}")
    _ok(c.patch(f"/api/workflows/{wid}", headers=inv, json={
        "outbound": {"methods": [{"type": "api"}, {"type": "file", "formats": ["pdf", "xlsx", "csv"]},
                                 {"type": "email", "target": "recon-team@example.com"}, {"type": "database"}]},
        "alerts": {"recipients": "controller@example.com"}}))
    run = _ok(c.post(f"/api/workflows/{wid}/runs", headers=inv))
    r = _ok(c.get(f"/api/runs/{run['id']}", headers=inv))
    fa_match = (((r.get("stats") or {}).get("matching") or {}).get("sources") or {}).get("FA", {})
    return {"name": spec["name"], "id": wid, "run_id": run["id"], "run_status": r["status"],
            "breaks": (r.get("summary") or {}).get("breaks"), "error": r.get("error"),
            "matching": {k: fa_match.get(k, 0) for k in ("rule", "probabilistic", "suggested")}}


def _approve_history(c, inv: dict, appr: dict, run_id: int) -> int:
    items = _ok(c.get(f"/api/runs/{run_id}/breaks?level=transaction&priority=critical,high&limit=1000", headers=inv))["items"]
    ids = [b["id"] for b in items]
    if not ids:
        return 0
    _ok(c.post("/api/breaks/bulk-submit", headers=inv, json={"ids": ids, "action": "accept_ai",
                                                            "comment": "Demo history: AI cause confirmed"}))
    return _ok(c.post("/api/breaks/bulk-decision", headers=appr, json={"ids": ids, "decision": "approve",
                                                                     "comment": "Demo history: authorised"}))["decided"]


class ResetInProgress(RuntimeError):
    """Another reset is running; a second one would wipe it mid-way."""


_RESET_LOCK_KEY = 4_206_301  # any constant: names the advisory lock in Postgres
_local_lock = threading.Lock()


@contextmanager
def exclusive_reset():
    """Hold the reset lock for the duration, or raise ResetInProgress at once.
    Postgres: a transaction-level advisory lock. It is released when the transaction ends, so it is safe behind a
    transaction-mode pooler (Supavisor), which pins one server connection only while a transaction is open.
    SQLite (local and tests): a process lock."""
    from app.db import get_engine
    engine = get_engine()
    if engine.dialect.name == "postgresql":
        with engine.connect() as conn, conn.begin():
            if not conn.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": _RESET_LOCK_KEY}):
                raise ResetInProgress
            yield
        return
    if not _local_lock.acquire(blocking=False):
        raise ResetInProgress
    try:
        yield
    finally:
        _local_lock.release()


def reset() -> dict:
    """Wipe the demo and rebuild it, unless a reset is already running (then ResetInProgress)."""
    with exclusive_reset():
        return _rebuild()


def _rebuild() -> dict:
    """Wipe the demo and rebuild it. Returns what was built and how long each step took."""
    from app.demo import DEMO_USERS
    from app.main import bootstrap
    from app.db import session_scope
    from app.models import User
    t0 = time.perf_counter()
    timings: dict[str, float] = {}
    _wipe_database()
    _wipe_files()
    bootstrap()  # default business rules + demo accounts
    timings["wipe"] = round(time.perf_counter() - t0, 1)
    c = _client()
    inv, appr = _login(c, "demo-investigator"), _login(c, "demo-approver")
    built, approved = [], 0
    for spec in SPECS:
        t = time.perf_counter()
        b = _build(c, inv, spec)
        if spec.get("history") and b["run_status"] == "success":
            approved = _approve_history(c, inv, appr, b["run_id"])
        built.append(b)
        timings[spec["name"]] = round(time.perf_counter() - t, 1)
    with session_scope() as db:
        users = sorted(u.username for u in db.scalars(select(User)) if u.username in DEMO_USERS)
    timings["total"] = round(time.perf_counter() - t0, 1)
    log.info("Demo reset done in %.1f s", timings["total"])
    return {"workflows": built, "users": users, "approved_history": approved, "timings": timings}
