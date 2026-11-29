"""Public-demo guard rails (ONERECON_DEMO_MODE=true). Off by default: none of this applies on a normal install.

The demo is shared by every visitor and reset every night (app/services/demo_seed.py), so the limits only need
to stop one visitor from spoiling it for the others before the next reset.
"""
from __future__ import annotations

import json
import posixpath
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ROLE_APPROVER, ROLE_INVESTIGATOR, User, Workflow

# demo accounts: the password is the username (published on the sign-in page)
DEMO_USERS = {"demo-investigator": ROLE_INVESTIGATOR, "demo-approver": ROLE_APPROVER}
MAX_WORKFLOWS = 15
MAX_USERS = 10
MAX_UPLOAD_MB = 4
MAX_ROWS = 10_000
MA_PREFIX = "/api/demo/"


def on() -> bool:
    return bool(get_settings().demo_mode)


def limit_message(what: str) -> str:
    return f"Demo limit reached: {what}. The demo resets every night."


def check_limit(db: Session, kind: str) -> None:
    if not on():
        return
    if kind == "workflows":
        n = db.scalar(select(func.count()).select_from(Workflow).where(Workflow.deleted_at.is_(None)))
        if n >= MAX_WORKFLOWS:
            raise HTTPException(403, limit_message(f"{MAX_WORKFLOWS} workflows"))
    elif kind == "users":
        n = db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True)))
        if n >= MAX_USERS:
            raise HTTPException(403, limit_message(f"{MAX_USERS} users"))


def upload_limit_bytes() -> int | None:
    return MAX_UPLOAD_MB * 1024 * 1024 if on() else None


def check_rows(n: int) -> str | None:
    """Message when a loaded file is over the demo row limit (the load then fails with it), else None."""
    if on() and n > MAX_ROWS:
        return limit_message(f"files of more than {MAX_ROWS:,} rows")
    return None


def protect_demo_user(username: str, role=None, is_active=None, password=None) -> None:
    if not on() or username not in DEMO_USERS:
        return
    if (is_active is False) or password or (role is not None and role != DEMO_USERS[username]):
        raise HTTPException(403, "This is a shared demo account: it can't be deactivated, and its role and "
                                 "password can't be changed.")


MA_PATH = MA_PREFIX + "ma/"


def _uses_env(value) -> bool:
    """True if a visitor-supplied config references a server environment variable (${NAME})."""
    return "${" in json.dumps(value, default=str)


def _ma_only(url: str) -> bool:
    path = urlsplit(url).path
    return url.startswith("/") and posixpath.normpath(path).startswith(MA_PATH.rstrip("/") + "/")


def check_source(method: str, config: dict) -> None:
    """No connections out of the demo server: database sources are off, API sources must use the demo's own MA,
    and no config may pull in the server's environment variables (they hold the demo's secrets)."""
    if not on():
        return
    if method == "database":
        raise HTTPException(403, "The demo can't connect to external databases. Run OneRecon locally to try "
                                 "database sources.")
    if _uses_env(config):
        raise HTTPException(403, "The demo doesn't allow ${...} environment variables in source settings.")
    if method == "api" and not _ma_only(str(config.get("url", ""))):
        raise HTTPException(403, f"In the demo, API sources must use the built-in endpoint, for example "
                                 f"{MA_PATH}transactions?period=202608.")


def check_outbound(methods: list[dict]) -> None:
    if not on():
        return
    for m in methods or []:
        kind = (m.get("type") or "").lower()
        if kind == "api" and m.get("target"):
            raise HTTPException(403, "The demo can't call external webhooks. The API delivery still works as a "
                                     "pull endpoint; leave the webhook URL empty.")
        if kind == "database" and m.get("target"):
            raise HTTPException(403, "The demo can't write to external databases. Leave the database target empty "
                                     "to use the built-in one.")
        if _uses_env(m):
            raise HTTPException(403, "The demo doesn't allow ${...} environment variables in delivery settings.")


def config_payload() -> dict:
    if not on():
        return {"demo": False, "demo_users": []}
    return {"demo": True, "demo_users": [{"username": u, "password": u, "role": r} for u, r in DEMO_USERS.items()]}
