"""Public-demo endpoints (404 unless ONERECON_DEMO_MODE=true).

    GET  /api/demo/ma/transactions?period=202608&page=1&per_page=500   MA system, paginated like the dataset server
    GET  /api/demo/samples/{name}                                       generated sample files for building a workflow
    POST /api/demo/reset   (GET for Vercel Cron)                        nightly reset; Bearer secret required
"""
from __future__ import annotations

import hmac
import json
import os
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import FileResponse

from app import demo
from app.config import get_settings

router = APIRouter(prefix="/api/demo", tags=["demo"])
DATA = Path(__file__).resolve().parent.parent.parent / "demo" / "data"
SAMPLES = {"gl_report_202608.xml", "fa_report_202608.csv", "ma_202608.json", "join_map_202608.txt",
           "gl_report_202607.xml", "fa_report_202607.csv", "ma_202607.json", "join_map_202607.txt",
           "fa_report_202608_rekeyed.csv"}


def _require_demo() -> None:
    if not demo.on():
        raise HTTPException(404, "Not found")


@lru_cache(maxsize=4)
def _ma(period: str) -> list[dict]:
    path = DATA / f"ma_{period}.json"
    if not path.exists():
        return []
    return json.loads(path.read_text())["data"]


@router.get("/ma/transactions")
def ma_transactions(period: str = Query("202608", pattern=r"^\d{6}$"), page: int = Query(1, ge=1),
                    per_page: int = Query(500, ge=1, le=5000)):
    _require_demo()
    rows = _ma(period)
    if not rows:
        raise HTTPException(404, f"No MA data for period {period}")
    start = (page - 1) * per_page
    return {"data": rows[start:start + per_page], "period": period, "total": len(rows), "page": page,
            "per_page": per_page, "total_pages": -(-len(rows) // per_page)}


@router.get("/samples/{name}")
def sample_file(name: str):
    _require_demo()
    if name not in SAMPLES or not (DATA / name).is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(DATA / name, filename=name)


def _authorised(authorization: str | None) -> bool:
    token = (authorization or "").removeprefix("Bearer ").strip()
    secrets = [s for s in (get_settings().demo_reset_secret, os.environ.get("CRON_SECRET", "")) if s]
    return bool(token) and any(hmac.compare_digest(token, s) for s in secrets)


@router.api_route("/reset", methods=["GET", "POST"])
def reset(authorization: str | None = Header(None)):
    _require_demo()
    if not _authorised(authorization):
        raise HTTPException(401, "Not authorised")
    from app.services import demo_seed
    try:
        return demo_seed.reset()
    except demo_seed.ResetInProgress:
        raise HTTPException(409, "A demo reset is already running. Try again in a minute.")
