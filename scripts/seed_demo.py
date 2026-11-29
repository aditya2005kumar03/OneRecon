"""Seed a running OneRecon server with the three monthly workflows from the dataset.

Prerequisites (in separate terminals):
    python scripts/run_ma_servers.py --dataset datasets/OneRecon_DataSet
    uvicorn app.main:app --port 8000

Then:
    python scripts/seed_demo.py --investigator investigator1 --approver approver1
    (passwords come from ONERECON_DEMO_INVESTIGATOR_PASSWORD / ONERECON_DEMO_APPROVER_PASSWORD, else the
     bootstrap passwords in .env for the two starting accounts, else a prompt)

What it does, through the public REST API only (exactly what a user does in the UI):
  1. creates workflows "GL-MA-FA June 2026", "... July 2026", "... August 2026"
  2. adds sources GL (XML upload), MA (REST API, paginated), FA (CSV upload)
  3. reviews AI validation and gives the Go-Ahead (with a reviewer comment)
  4. runs AI field mapping, uploads join_map.txt and attaches it to the linked account keys
  5. configures outbound delivery (API, files, e-mail, database) and runs the reconciliation
  6. optionally (--history-decisions) lets the demo investigator accept the AI cause on the
     July critical/high breaks and the demo approver authorise them, so August can learn
     from approved justifications. These decisions are labelled "[demo seed]" in the audit trail.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
from pathlib import Path

import httpx

MONTHS = [("June", "Historical Data/june", "202606", 5001, "2026-06"),
          ("July", "Historical Data/july", "202607", 5002, "2026-07"),
          ("August", "Current Data/august", "202608", 5003, "2026-08")]


def _bootstrap_password(username: str) -> str:
    """The .env bootstrap password for this username, if it is one of the two starting accounts."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    try:
        from app.config import get_settings
    except Exception:  # noqa: BLE001 - optional convenience only
        return ""
    s = get_settings()
    return {s.bootstrap_investigator: s.bootstrap_investigator_password,
            s.bootstrap_approver: s.bootstrap_approver_password}.get(username, "")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--dataset", default="datasets/OneRecon_DataSet")
    ap.add_argument("--ma-host", default="http://127.0.0.1")
    ap.add_argument("--investigator", default="investigator1")
    ap.add_argument("--approver", default="approver1")
    ap.add_argument("--months", default="june,july,august")
    ap.add_argument("--history-decisions", action="store_true", help="simulate maker-checker on the July run")
    ap.add_argument("--no-run-latest", action="store_true", help="prepare August but do not run it")
    a = ap.parse_args(argv)
    ds = Path(a.dataset)
    if not ds.exists():
        print(f"Dataset folder not found: {ds}", file=sys.stderr)
        return 2
    ipw = os.environ.get("ONERECON_DEMO_INVESTIGATOR_PASSWORD") or _bootstrap_password(a.investigator) \
        or getpass.getpass(f"Password for {a.investigator}: ")
    apw = os.environ.get("ONERECON_DEMO_APPROVER_PASSWORD") or _bootstrap_password(a.approver) \
        or getpass.getpass(f"Password for {a.approver}: ")
    c = httpx.Client(base_url=a.url, timeout=300, trust_env=False)

    def login(u, p):
        r = c.post("/api/auth/login", json={"username": u, "password": p})
        r.raise_for_status()
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def ok(r):
        if r.status_code >= 400:
            raise SystemExit(f"{r.request.method} {r.request.url} -> {r.status_code}: {r.text[:300]}")
        return r.json()

    inv, appr = login(a.investigator, ipw), login(a.approver, apw)
    wanted = set(a.months.lower().split(","))
    existing = {w["name"]: w for w in ok(c.get("/api/workflows", headers=inv))}
    for name, sub, tag, port, period in MONTHS:
        if name.lower() not in wanted:
            continue
        wname = f"GL-MA-FA {name} 2026"
        if wname in existing:
            print(f"- {wname} exists, skipping")
            continue
        folder = ds / sub
        wf = ok(c.post("/api/workflows", headers=inv, json={"name": wname, "period": period,
                                                              "description": f"General Ledger vs Management Accounting vs Financial Accounting - {name} 2026"}))
        wid = wf["id"]
        print(f"+ {wname} (id {wid})")
        gl = ok(c.post(f"/api/workflows/{wid}/sources", headers=inv, json={"name": "GL", "method": "file"}))
        ma = ok(c.post(f"/api/workflows/{wid}/sources", headers=inv, json={"name": "MA", "method": "api", "config": {
            "url": f"{a.ma_host}:{port}/api/ma/transactions", "data_path": "data",
            "pagination": {"type": "page", "page_param": "page", "size_param": "per_page", "page_size": 5000}}}))
        fa = ok(c.post(f"/api/workflows/{wid}/sources", headers=inv, json={"name": "FA", "method": "file"}))
        with open(folder / f"gl_report_{tag}.xml", "rb") as fh:
            ok(c.post(f"/api/sources/{gl['id']}/upload", headers=inv, files={"file": (f"gl_report_{tag}.xml", fh)}))
        s = ok(c.post(f"/api/sources/{ma['id']}/ingest", headers=inv))
        if s["status"] == "failed":
            raise SystemExit(f"MA API ingestion failed: {s['error']}\nStart: python scripts/run_ma_servers.py --dataset {ds}")
        with open(folder / f"fa_report_{tag}.csv", "rb") as fh:
            ok(c.post(f"/api/sources/{fa['id']}/upload", headers=inv, files={"file": (f"fa_report_{tag}.csv", fh)}))
        for src in (gl, ma, fa):
            d = ok(c.get(f"/api/sources/{src['id']}", headers=inv))
            v = d["validation_summary"]
            print(f"  {d['name']}: {d['records']:,} records in {d['duration_ms']} ms - {v['errors']} errors, {v['warnings']} warnings ({d['status']})")
            if d["status"] == "review_required":
                ok(c.post(f"/api/sources/{src['id']}/review", headers=inv, json={
                    "decision": "go_ahead",
                    "comment": "[demo seed] AI findings reviewed; proceed so the anomalies are reconciled and reported as breaks"}))
        m = ok(c.post(f"/api/workflows/{wid}/mapping/auto", headers=inv))["mapping"]
        with open(folder / "join_map.txt", "rb") as fh:
            mf = ok(c.post(f"/api/workflows/{wid}/mapping-files", headers=inv, files={"file": ("join_map.txt", fh)}))
        for g in m["groups"]:
            if g.get("requires_mapping_file"):
                b = ok(c.post(f"/api/workflows/{wid}/mapping-files/bind", headers=inv, json={"mapping_file_id": mf["id"], "group": g}))
                g["mapping_file"] = b["mapping_file"]
                g["status"] = "common"
                g["name"] = "Account"
        res = ok(c.put(f"/api/workflows/{wid}/mapping", headers=inv, json={"mapping": m}))
        errs = [w["message"] for w in res["warnings"] if w["level"] == "error"]
        if errs:
            raise SystemExit("Mapping errors: " + "; ".join(errs))
        ok(c.patch(f"/api/workflows/{wid}", headers=inv, json={
            "outbound": {"methods": [{"type": "api"}, {"type": "file", "formats": ["pdf", "xlsx", "csv"]},
                                     {"type": "email", "target": "recon-team@example.com"}, {"type": "database"}]},
            "alerts": {"recipients": "controller@example.com"}}))
        if name == "August":
            ok(c.get(f"/api/workflows/{wid}/forecast", headers=inv))
            if a.no_run_latest:
                print("  prepared (not run)")
                continue
        run = ok(c.post(f"/api/workflows/{wid}/runs", headers=inv))
        while True:
            time.sleep(1.5)
            r = ok(c.get(f"/api/runs/{run['id']}", headers=inv))
            if r["status"] not in ("queued", "running"):
                break
        sm = r["summary"]
        print(f"  run #{r['run_no']}: {r['status']} - {sm.get('breaks')} breaks, {sm.get('pct_reconciled')}% reconciled ({r['duration_ms']} ms)")
        if r["status"] != "success":
            print(f"  error: {r['error']}")
        if name == "July" and a.history_decisions and r["status"] == "success":
            items = ok(c.get(f"/api/runs/{run['id']}/breaks?level=transaction&priority=critical,high&limit=1000", headers=inv))["items"]
            ids = [b["id"] for b in items]
            s1 = ok(c.post("/api/breaks/bulk-submit", headers=inv, json={"ids": ids, "action": "accept_ai",
                                                                         "comment": "[demo seed] AI cause confirmed"}))
            s2 = ok(c.post("/api/breaks/bulk-decision", headers=appr, json={"ids": ids, "decision": "approve",
                                                                            "comment": "[demo seed] authorised"}))
            print(f"  maker-checker: {s1['submitted']} submitted, {s2['decided']} approved")
    print("Done. Open", a.url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
