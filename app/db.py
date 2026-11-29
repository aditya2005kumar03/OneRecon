"""Database engine, sessions and schema migrations (SQLAlchemy 2.0 + Alembic).

* PostgreSQL (e.g. Supabase) is the target database; SQLite is supported for
  quick local runs and tests.
* The schema is managed by Alembic migrations (``migrations/``). On start-up the
  app runs ``alembic upgrade head`` unless ``ONERECON_AUTO_MIGRATE=false``.
* Supabase transaction pooler (port 6543) is detected and used with
  ``NullPool`` so SQLAlchemy does not pool on top of the server-side pooler.
"""
from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, pool
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal: sessionmaker | None = None


def normalise_url(url: str) -> str:
    """Use the psycopg (v3) driver for plain postgres URLs (as copied from Supabase)."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def uses_external_pooler(url: str) -> bool:
    s = get_settings()
    if s.db_pool_mode == "null":
        return True
    if s.db_pool_mode == "queue":
        return False
    return ":6543" in url or "pooler.supabase.com" in url


def _make_engine(url: str):
    url = normalise_url(url)
    kwargs: dict = {"future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    elif uses_external_pooler(url):
        kwargs["poolclass"] = pool.NullPool
        # PgBouncer/Supavisor in transaction mode cannot keep server-side prepared statements
        kwargs["connect_args"] = {"prepare_threshold": None}
    else:
        kwargs.update(pool_size=5, max_overflow=5, pool_pre_ping=True)
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _pragma(dbapi_conn, _):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    return engine


def init_engine(url: str | None = None):
    """(Re)initialise the engine; used by the app factory and by tests."""
    global _engine, _SessionLocal
    url = url or get_settings().database_url
    if url.startswith("sqlite:///") and not url.startswith("sqlite:////"):
        Path(url.replace("sqlite:///", "")).parent.mkdir(parents=True, exist_ok=True)
    _engine = _make_engine(url)
    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_engine():
    if _engine is None:
        init_engine()
    return _engine


def dialect() -> str:
    return get_engine().dialect.name


def alembic_config():
    from alembic.config import Config
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["skip_logging"] = True
    return cfg


def migrate() -> None:
    """Bring the schema to the latest Alembic revision."""
    from alembic import command
    from app import models  # noqa: F401  (register models)
    mig_url = get_settings().migration_database_url
    engine = _make_engine(mig_url) if mig_url else get_engine()
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    if tables and "alembic_version" not in tables and "workflows" in tables:
        raise RuntimeError(
            "This database was created by an older OneRecon build (before migrations). "
            "Back it up and start from an empty database (e.g. delete var/onerecon.db and re-seed).")
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    if mig_url:
        engine.dispose()
    log.info("Database schema is at the latest migration")


def create_all() -> None:
    """Kept for backwards compatibility: migrations are the source of truth."""
    migrate()


def get_db() -> Iterator[Session]:
    """FastAPI dependency."""
    if _SessionLocal is None:
        init_engine()
    db = _SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Context manager for background jobs/scripts."""
    if _SessionLocal is None:
        init_engine()
    db = _SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
