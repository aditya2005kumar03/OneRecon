"""Alembic environment for OneRecon.

URL resolution: ONERECON_MIGRATION_DATABASE_URL (env or .env) (direct connection, preferred for
Supabase) -> ONERECON_DATABASE_URL -> app default. Supports offline mode
(`alembic upgrade head --sql`) to produce a SQL script you can review or apply.
"""
from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import get_settings
from app.db import Base, normalise_url, uses_external_pooler
import app.models  # noqa: F401  (register tables)

config = context.config
if config.config_file_name is not None and not config.attributes.get("skip_logging"):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _url() -> str:
    explicit = config.attributes.get("url")
    if explicit:
        return explicit
    s = get_settings()  # reads the environment and .env
    return normalise_url(s.migration_database_url or s.database_url)


def run_migrations_offline() -> None:
    url = _url()
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True,
                      dialect_opts={"paramstyle": "named"}, compare_type=True,
                      render_as_batch=url.startswith("sqlite"))
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _run(connection)
        return
    url = _url()
    pg_pooler = url.startswith("postgresql") and uses_external_pooler(url)
    connect_args = {"prepare_threshold": None} if pg_pooler else {}
    engine = create_engine(url, poolclass=pool.NullPool, connect_args=connect_args)
    with engine.connect() as conn:
        _run(conn)
    engine.dispose()


def _run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True,
                      render_as_batch=connection.dialect.name == "sqlite")
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
