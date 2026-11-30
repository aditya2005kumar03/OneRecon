"""Demo mode guard rails (publish task 2). Demo mode is off by default; these tests switch it on per test."""
import io

import pytest

import app.demo as demo
from app.config import get_settings


@pytest.fixture
def demo_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    yield


def _csv(rows: int) -> bytes:
    return ("TransactionID,Amount\n" + "".join(f"T{i},{i}.00\n" for i in range(rows))).encode()


def _wf(client, inv, name):
    r = client.post("/api/workflows", json={"name": name, "period": "2026-08"}, headers=inv)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_config_reports_demo_off_by_default(client):
    assert client.get("/api/config").json() == {"demo": False, "demo_users": []}


def test_config_reports_demo_users(client, demo_on):
    cfg = client.get("/api/config").json()
    assert cfg["demo"] is True
    assert {u["username"] for u in cfg["demo_users"]} == {"demo-investigator", "demo-approver"}
    assert {u["role"] for u in cfg["demo_users"]} == {"investigator", "approver"}


def test_workflow_limit(client, inv, demo_on, monkeypatch):
    from sqlalchemy import func, select
    from app.db import session_scope
    from app.models import Workflow
    with session_scope() as db:
        n = db.scalar(select(func.count()).select_from(Workflow).where(Workflow.deleted_at.is_(None)))
    monkeypatch.setattr(demo, "MAX_WORKFLOWS", n + 1)
    _wf(client, inv, "Demo limit one")
    r = client.post("/api/workflows", json={"name": "Demo limit two"}, headers=inv)
    assert r.status_code == 403 and r.json()["detail"] == "Demo limit reached: 15 workflows. The demo resets every night." \
        .replace("15", str(n + 1))


def test_user_limit_and_protected_demo_accounts(client, appr, demo_on, monkeypatch):
    from app.db import session_scope
    from app.security import hash_password
    from app.models import ROLE_INVESTIGATOR, User
    with session_scope() as db:
        if not db.query(User).filter(User.username == "demo-investigator").first():
            db.add(User(username="demo-investigator", role=ROLE_INVESTIGATOR,
                        password_hash=hash_password("demo-investigator"), created_by="test"))
            db.commit()
        uid = db.query(User).filter(User.username == "demo-investigator").one().id
        n = db.query(User).filter(User.is_active.is_(True)).count()
    for body in ({"is_active": False}, {"password": "new-password-1"}, {"role": "approver"}):
        r = client.patch(f"/api/users/{uid}", json=body, headers=appr)
        assert r.status_code == 403 and "demo account" in r.json()["detail"], body
    assert client.patch(f"/api/users/{uid}", json={"full_name": "Demo Investigator"}, headers=appr).status_code == 200
    monkeypatch.setattr(demo, "MAX_USERS", n)
    r = client.post("/api/users", json={"username": "extra-user", "password": "password-123", "role": "investigator"},
                    headers=appr)
    assert r.status_code == 403 and r.json()["detail"].startswith("Demo limit reached")


def test_upload_size_and_row_limits(client, inv, demo_on, monkeypatch):
    wid = _wf(client, inv, "Demo uploads")
    sid = client.post(f"/api/workflows/{wid}/sources", json={"name": "GL", "method": "file"}, headers=inv).json()["id"]
    big = b"x" * (4 * 1024 * 1024 + 10)
    r = client.post(f"/api/sources/{sid}/upload", files={"file": ("big.csv", io.BytesIO(big))}, headers=inv)
    assert r.status_code == 403 and r.json()["detail"] == "Demo limit reached: files over 4 MB. The demo resets every night."
    monkeypatch.setattr(demo, "MAX_ROWS", 50)
    r = client.post(f"/api/sources/{sid}/upload", files={"file": ("rows.csv", io.BytesIO(_csv(51)))}, headers=inv)
    body = r.json()
    assert body["status"] == "failed" and "more than 50 rows" in (body.get("error") or "")
    r = client.post(f"/api/sources/{sid}/upload", files={"file": ("rows.csv", io.BytesIO(_csv(50)))}, headers=inv)
    assert r.json()["status"] != "failed"


def test_external_connections_blocked(client, inv, demo_on):
    wid = _wf(client, inv, "Demo network")
    r = client.post(f"/api/workflows/{wid}/sources", json={"name": "X", "method": "database",
                                                           "config": {"url": "postgresql://h/db", "query": "select 1"}},
                    headers=inv)
    assert r.status_code == 403 and "database" in r.json()["detail"]
    r = client.post(f"/api/workflows/{wid}/sources", json={"name": "Y", "method": "api",
                                                           "config": {"url": "http://169.254.169.254/latest"}}, headers=inv)
    assert r.status_code == 403 and "/api/demo/" in r.json()["detail"]


@pytest.mark.parametrize("config", [
    {"url": "/api/demo/reset"},                                                  # nightly reset endpoint
    {"url": "/api/demo/ma/../reset"},                                            # dot segments
    {"url": "/api/demo/ma/transactions", "headers": {"Authorization": "Bearer ${CRON_SECRET}"}},
    {"url": "/api/demo/ma/transactions?period=${ONERECON_DATABASE_URL}"},        # secret into an echoed param
    {"url": "/api/demo/ma/transactions", "params": {"period": "${ONERECON_SECRET_KEY}"}},
])
def test_demo_api_source_only_reaches_ma_without_env_vars(client, inv, demo_on, config):
    wid = _wf(client, inv, "Demo api " + str(abs(hash(str(config))))[:6])
    r = client.post(f"/api/workflows/{wid}/sources", json={"name": "MA", "method": "api", "config": config}, headers=inv)
    assert r.status_code == 403, r.text
    ok = client.post(f"/api/workflows/{wid}/sources", json={"name": "MA2", "method": "api", "config": {
        "url": "/api/demo/ma/transactions?period=202608", "data_path": "data"}}, headers=inv)
    assert ok.status_code == 201, ok.text
    bad = client.patch(f"/api/sources/{ok.json()['id']}", json={"config": config}, headers=inv)
    assert bad.status_code == 403, bad.text


@pytest.mark.parametrize("method", [
    {"type": "database", "target": "postgresql://attacker.example.com/db"},
    {"type": "database", "target": "${ONERECON_DATABASE_URL}"},
    {"type": "api", "target": "${ONERECON_SUPABASE_URL}"},
])
def test_demo_outbound_targets_blocked(client, inv, demo_on, method):
    wid = _wf(client, inv, "Demo out " + str(abs(hash(str(method))))[:6])
    r = client.patch(f"/api/workflows/{wid}", json={"outbound": {"methods": [method]}}, headers=inv)
    assert r.status_code == 403, r.text
    ok = client.patch(f"/api/workflows/{wid}", json={"outbound": {"methods": [{"type": "database"},
                                                                              {"type": "email", "target": "a@example.com"}]}},
                      headers=inv)
    assert ok.status_code == 200, ok.text


def test_runs_inline_in_demo_mode(monkeypatch, demo_on):
    import app.runner as runner
    called = []
    monkeypatch.setattr(runner, "SYNC", False)
    monkeypatch.setattr("app.services.pipeline.execute_run", lambda rid: called.append(rid))
    runner.submit(123)
    assert called == [123]


def test_no_limits_when_demo_off(client, inv, monkeypatch):
    monkeypatch.setattr(demo, "MAX_WORKFLOWS", 0)
    _wf(client, inv, "Not a demo")


def test_outbound_webhook_blocked(client, inv, demo_on):
    wid = _wf(client, inv, "Demo webhook")
    r = client.patch(f"/api/workflows/{wid}", json={"outbound": {"methods": [{"type": "api", "target": "https://example.com/hook"}]}},
                     headers=inv)
    assert r.status_code == 403 and "webhook" in r.json()["detail"]
    ok = client.patch(f"/api/workflows/{wid}", json={"outbound": {"methods": [{"type": "api"}, {"type": "file"}]}}, headers=inv)
    assert ok.status_code == 200


def test_api_url_query_is_kept_with_pagination():
    import httpx
    from app.services.ingestion import fetch_api
    seen = []

    def handler(req):
        seen.append(dict(req.url.params))
        return httpx.Response(200, json={"data": [{"a": 1}], "total_pages": 1})
    df, _ = fetch_api({"url": "http://ma.local/api/x?period=202607", "data_path": "data",
                       "pagination": {"type": "page", "page_size": 10}}, httpx.Client(transport=httpx.MockTransport(handler)))
    assert len(df) == 1 and seen[0]["period"] == "202607" and seen[0]["page"] == "1"


def _last_login_details(username):
    import json
    from sqlalchemy import select
    from app.db import session_scope
    from app.models import AuditLog
    with session_scope() as db:
        row = db.scalars(select(AuditLog).where(AuditLog.username == username, AuditLog.action.in_(("login", "login_failed")))
                         .order_by(AuditLog.id.desc())).first()
        d = row.details
        return json.loads(d) if isinstance(d, str) else (d or {})


def test_demo_audit_does_not_record_visitor_ip(client, demo_on):
    # Every demo visitor can read the audit trail, so it must not show other visitors' addresses.
    from app.db import session_scope
    from app.security import hash_password
    from app.models import ROLE_INVESTIGATOR, User
    with session_scope() as db:
        if not db.query(User).filter(User.username == "demo-investigator").first():
            db.add(User(username="demo-investigator", role=ROLE_INVESTIGATOR,
                        password_hash=hash_password("demo-investigator"), created_by="test"))
            db.commit()
    assert client.post("/api/auth/login", json={"username": "demo-investigator", "password": "demo-investigator"}).status_code == 200
    assert "ip" not in _last_login_details("demo-investigator")
    assert client.post("/api/auth/login", json={"username": "nobody-demo", "password": "wrong"}).status_code == 401
    assert "ip" not in _last_login_details("nobody-demo")


def test_audit_records_ip_outside_demo(client, inv):
    assert client.post("/api/auth/login", json={"username": "nobody-real", "password": "wrong"}).status_code == 401
    assert "ip" in _last_login_details("nobody-real")
