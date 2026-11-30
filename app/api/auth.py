from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit, demo
from app.api.common import user_dict
from app.db import get_db
from app.models import ROLES, User
from app.security import create_token, get_current_user, hash_password, require_approver, verify_password

router = APIRouter(prefix="/api", tags=["auth & users"])


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


def _login_details(request: Request) -> dict:
    # The public demo's audit trail is readable by every visitor, so it keeps no visitor addresses.
    if demo.on():
        return {}
    return {"ip": request.client.host if request.client else ""}


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == body.username.strip()))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        audit.record(db, body.username.strip()[:64], "login_failed", "user", body.username.strip()[:64],
                     details=_login_details(request))
        raise HTTPException(401, "Invalid username or password")
    audit.record(db, user, "login", "user", user.id, details=_login_details(request))
    return {"token": create_token(user), "user": user_dict(user)}


@router.get("/auth/me")
def me(user: User = Depends(get_current_user)):
    return user_dict(user)


@router.post("/auth/logout")
def logout(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    audit.record(db, user, "logout", "user", user.id)
    return {"ok": True}


class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=128)
    role: str
    full_name: str = ""
    email: str = ""


class UserPatch(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)
    full_name: str | None = None
    email: str | None = None


@router.get("/users")
def list_users(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [user_dict(u) for u in db.scalars(select(User).order_by(User.username))]


@router.post("/users", status_code=201)
def create_user(body: UserIn, actor: User = Depends(require_approver), db: Session = Depends(get_db)):
    if body.role not in ROLES:
        raise HTTPException(400, f"Role must be one of {', '.join(ROLES)}")
    demo.check_limit(db, "users")
    if db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(409, "Username already exists")
    u = User(username=body.username, full_name=body.full_name, email=body.email, role=body.role,
             password_hash=hash_password(body.password), created_by=actor.username)
    db.add(u)
    db.commit()
    audit.record(db, actor, "user_created", "user", u.id, details={"username": u.username, "role": u.role})
    return user_dict(u)


@router.patch("/users/{uid}")
def update_user(uid: int, body: UserPatch, actor: User = Depends(require_approver), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found")
    demo.protect_demo_user(u.username, body.role, body.is_active, body.password)
    changes = {}
    if body.role is not None:
        if body.role not in ROLES:
            raise HTTPException(400, f"Role must be one of {', '.join(ROLES)}")
        changes["role"] = [u.role, body.role]
        u.role = body.role
    if body.is_active is not None:
        if u.id == actor.id and not body.is_active:
            raise HTTPException(400, "You cannot deactivate yourself")
        changes["is_active"] = [u.is_active, body.is_active]
        u.is_active = body.is_active
    if body.password:
        u.password_hash = hash_password(body.password)
        changes["password"] = "reset"
    for f in ("full_name", "email"):
        v = getattr(body, f)
        if v is not None:
            changes[f] = [getattr(u, f), v]
            setattr(u, f, v)
    db.commit()
    audit.record(db, actor, "user_updated", "user", u.id, details={"username": u.username, "changes": changes})
    return user_dict(u)
