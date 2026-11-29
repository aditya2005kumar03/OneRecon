"""Test configuration: isolated data dir + DB per session (SQLite by default), synchronous runs."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

TMP = Path(tempfile.mkdtemp(prefix="onerecon_test_"))
os.environ.update({
    "ONERECON_DATA_DIR": str(TMP),
    # ONERECON_TEST_DATABASE_URL lets the same suite run against PostgreSQL (CI / Supabase parity).
    "ONERECON_DATABASE_URL": os.environ.get("ONERECON_TEST_DATABASE_URL") or f"sqlite:///{TMP / 'test.db'}",
    "ONERECON_SECRET_KEY": "test-secret-key-0123456789-abcdefghijklmnop",
    "ONERECON_BOOTSTRAP_APPROVER": "appr",
    "ONERECON_BOOTSTRAP_APPROVER_PASSWORD": "approver-pass-1",
    "ONERECON_BOOTSTRAP_INVESTIGATOR": "inv",
    "ONERECON_BOOTSTRAP_INVESTIGATOR_PASSWORD": "investigator-pass-1",
    "ONERECON_OUTBOUND_API_KEY": "outbound-test-key",
    "ONERECON_SMTP_HOST": "",
})
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DATASET = ROOT / "datasets" / "OneRecon_DataSet"


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    import app.runner
    app.runner.SYNC = True
    from app.main import app as fastapi_app
    with TestClient(fastapi_app) as c:
        yield c


def _login(client, u, p):
    r = client.post("/api/auth/login", json={"username": u, "password": p})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def inv(client):
    return _login(client, "inv", "investigator-pass-1")


@pytest.fixture(scope="session")
def appr(client):
    return _login(client, "appr", "approver-pass-1")
