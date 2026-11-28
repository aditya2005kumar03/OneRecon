"""Create a OneRecon user directly in the database (alternative to the Users screen).

    python scripts/create_user.py alice investigator            # prompts for the password
    python scripts/create_user.py bob approver --password-env BOB_PASSWORD
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app import audit  # noqa: E402
from app.db import create_all, init_engine, session_scope  # noqa: E402
from app.models import ROLES, User  # noqa: E402
from app.security import hash_password  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("username")
    ap.add_argument("role", choices=ROLES)
    ap.add_argument("--full-name", default="")
    ap.add_argument("--email", default="")
    ap.add_argument("--password-env", help="read the password from this environment variable")
    a = ap.parse_args(argv)
    pwd = os.environ.get(a.password_env, "") if a.password_env else getpass.getpass("Password (min 8 chars): ")
    if len(pwd) < 8:
        print("Password must be at least 8 characters", file=sys.stderr)
        return 2
    init_engine()
    create_all()
    with session_scope() as db:
        if db.scalar(select(User).where(User.username == a.username)):
            print(f"User {a.username} already exists", file=sys.stderr)
            return 1
        u = User(username=a.username, role=a.role, full_name=a.full_name or a.username, email=a.email,
                 password_hash=hash_password(pwd), created_by="cli")
        db.add(u)
        db.flush()
        audit.record(db, None, "user_created", "user", u.id, details={"username": u.username, "role": u.role, "via": "cli"},
                     commit=False)
    print(f"Created {a.role} '{a.username}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
