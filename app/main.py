"""OneRecon FastAPI application factory.

Run:  uvicorn app.main:app --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from app import audit
from app.config import get_settings
from app.db import init_engine, migrate, session_scope
from app.logging_config import configure_logging
from app.models import ROLE_APPROVER, ROLE_INVESTIGATOR, BusinessRule, User
from app.security import hash_password
from app.services.rules_engine import parse_rules_text

log = logging.getLogger("onerecon")
ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
DEFAULT_RULES = ROOT / "sample_data" / "business_rules.txt"


def bootstrap() -> None:
    s = get_settings()
    with session_scope() as db:
        if not db.scalar(select(func.count()).select_from(BusinessRule)) and DEFAULT_RULES.exists():
            rules = parse_rules_text(DEFAULT_RULES.read_text(encoding="utf-8"))
            for r in rules:
                db.add(BusinessRule(code=r.code, field=r.field, rule_type=r.rule_type, param=r.param, message=r.message))
            log.info("Loaded %d default business rules", len(rules))
        # Each configured bootstrap account is created if it does not exist yet (never overwritten), so a
        # password added to .env after the first start still takes effect on the next start.
        created = []
        for uname, pwd, role in ((s.bootstrap_approver, s.bootstrap_approver_password, ROLE_APPROVER),
                                 (s.bootstrap_investigator, s.bootstrap_investigator_password, ROLE_INVESTIGATOR)):
            if not uname or db.scalar(select(User).where(User.username == uname)):
                continue
            if not pwd:
                log.warning("Bootstrap user %s not created: its password is empty in the environment/.env", uname)
                continue
            if len(pwd) < 8:
                log.warning("Bootstrap user %s not created: password must be at least 8 characters", uname)
                continue
            db.add(User(username=uname, full_name=uname, role=role, password_hash=hash_password(pwd)))
            created.append(uname)
        if s.demo_mode:  # the public demo's shared accounts (password = username, shown on the sign-in page)
            from app.demo import DEMO_USERS
            for uname, role in DEMO_USERS.items():
                if not db.scalar(select(User).where(User.username == uname)):
                    db.add(User(username=uname, full_name=uname.replace("-", " ").title(), role=role,
                                password_hash=hash_password(uname)))
                    created.append(uname)
        if created:
            db.flush()
            audit.record(db, None, "users_bootstrapped", "user", ",".join(created), commit=False)
            log.info("Bootstrapped users: %s", ", ".join(created))
        elif not db.scalar(select(func.count()).select_from(User)):
            log.warning("No users exist. Create one with: python scripts/create_user.py <username> <role>")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    configure_logging(s.log_level, s.logs_dir)
    init_engine(s.database_url)
    if s.auto_migrate:
        migrate()
    bootstrap()
    log.info("OneRecon started (db=%s)", s.database_url.split("@")[-1])
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="OneRecon", version="1.0.0", lifespan=lifespan,
                  description="Workflow-driven, AI-assisted multi-system reconciliation")
    from app.api import admin, auth, demo, mapping, runs, workflows
    for r in (auth.router, workflows.router, mapping.router, runs.router, admin.router, demo.router):
        app.include_router(r)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        msgs = []
        for e in exc.errors():
            loc = ".".join(str(x) for x in e.get("loc", []) if x not in ("body", "query"))
            msgs.append(f"{loc}: {e.get('msg')}" if loc else e.get("msg"))
        return JSONResponse(status_code=422, content={"detail": "; ".join(msgs)})

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal error - see server log for details"})

    @app.get("/api/config")
    def public_config():
        """What the UI needs before sign-in (demo mode and its public accounts)."""
        from app import demo
        return demo.config_payload()

    @app.api_route("/api/health", methods=["GET", "HEAD"])  # uptime monitors check with HEAD
    def health():
        """Up only if the database answers too: a monitor should go red when the database is unreachable.
        The cheap query also counts as database activity, so a free Supabase project is not paused as idle."""
        from sqlalchemy import text
        from app import db as dbmod
        try:
            with dbmod.get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as exc:  # report the state, never the connection details
            log.warning("Health check: database unreachable (%s)", exc.__class__.__name__)
            return JSONResponse(status_code=503, content={"status": "error", "service": "OneRecon",
                                                          "database": "unreachable"})
        return {"status": "ok", "service": "OneRecon", "database": "ok"}

    _mount_frontends(app)
    return app


def _mount_frontends(app: FastAPI) -> None:
    """React build at / (with a fallback so deep links survive a refresh); classic UI at /classic."""
    if FRONTEND.exists():
        app.mount("/static", StaticFiles(directory=FRONTEND), name="static")

        @app.get("/classic", include_in_schema=False)
        def classic():
            return FileResponse(FRONTEND / "index.html")

    dist = Path(get_settings().web_dist).resolve()
    if not (dist / "index.html").exists():
        if FRONTEND.exists():
            @app.get("/", include_in_schema=False)
            def index():
                return FileResponse(FRONTEND / "index.html")
        return
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path == "api" or path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and dist in candidate.parents:
            return FileResponse(candidate)
        # The page is tiny and names the hashed assets of this build, so it is never cached or revalidated: the
        # mtime/size validator FileResponse would add matches across Vercel deploys (fixed mtime, same size).
        return HTMLResponse((dist / "index.html").read_bytes(), headers={"Cache-Control": "no-store"})


app = create_app()
