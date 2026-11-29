"""Make the two starting accounts match the passwords in .env, then (optionally) run the demo seed.

    python scripts/sync_demo_users.py            # create / update investigator1 and approver1
    python scripts/sync_demo_users.py --seed     # ...and then run seed_demo.py --history-decisions

Reads ONERECON_BOOTSTRAP_{INVESTIGATOR,APPROVER}[_PASSWORD] exactly as the app does (environment, then .env),
so nothing has to be typed. Missing accounts are created; existing ones get their password reset to the
.env value and are re-activated. Every change is written to the audit trail. Passwords are never printed.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app import audit  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import init_engine, migrate, session_scope  # noqa: E402
from app.models import ROLE_APPROVER, ROLE_INVESTIGATOR, User  # noqa: E402
from app.security import hash_password  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", action="store_true", help="run scripts/seed_demo.py --history-decisions afterwards")
    a = ap.parse_args(argv)
    s = get_settings()
    accounts = [(s.bootstrap_investigator, s.bootstrap_investigator_password, ROLE_INVESTIGATOR),
                (s.bootstrap_approver, s.bootstrap_approver_password, ROLE_APPROVER)]
    for name, pwd, _ in accounts:
        if not name:
            print("A bootstrap username is empty in .env", file=sys.stderr)
            return 2
        if len(pwd) < 8:
            print(f"The .env password for {name} is {len(pwd)} characters; it must be at least 8. "
                  f"Fix the line in .env, save, and run this again.", file=sys.stderr)
            return 2
    init_engine()
    migrate()
    with session_scope() as db:
        for name, pwd, role in accounts:
            u = db.scalar(select(User).where(User.username == name))
            if u is None:
                u = User(username=name, full_name=name, role=role, password_hash=hash_password(pwd), created_by="cli")
                db.add(u)
                db.flush()
                audit.record(db, None, "user_created", "user", u.id, details={"username": name, "role": role,
                                                                              "via": "sync_demo_users"}, commit=False)
                print(f"Created {role} '{name}'")
            else:
                u.password_hash, u.is_active = hash_password(pwd), True
                audit.record(db, None, "password_reset", "user", u.id, details={"username": name,
                                                                                 "via": "sync_demo_users"}, commit=False)
                print(f"Set the password of '{name}' ({u.role}) from .env")
    if not a.seed:
        return 0
    env = {**os.environ, "ONERECON_DEMO_INVESTIGATOR_PASSWORD": accounts[0][1],
           "ONERECON_DEMO_APPROVER_PASSWORD": accounts[1][1]}
    cmd = [sys.executable, str(ROOT / "scripts" / "seed_demo.py"), "--history-decisions",
           "--investigator", accounts[0][0], "--approver", accounts[1][0]]
    print("Running the seed...", flush=True)
    return subprocess.run(cmd, env=env, cwd=ROOT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
