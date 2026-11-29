"""API-level positive and negative scenarios, including the full maker-checker flow."""
import io

from tests.synthetic import build, gl_xml


def _create_wf(client, inv, name="Synthetic Aug"):
    r = client.post("/api/workflows", json={"name": name, "period": "2026-08"}, headers=inv)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_auth_and_roles(client, inv, appr):
    assert client.get("/api/workflows").status_code == 401
    assert client.post("/api/auth/login", json={"username": "inv", "password": "wrong"}).status_code == 401
    assert client.get("/api/workflows", headers={"Authorization": "Bearer junk"}).status_code == 401
    r = client.post("/api/users", json={"username": "bob", "password": "longpassword", "role": "investigator"}, headers=inv)
    assert r.status_code == 403  # only approvers manage users
    r = client.post("/api/users", json={"username": "bob", "password": "longpassword", "role": "investigator"}, headers=appr)
    assert r.status_code == 201
    assert client.post("/api/users", json={"username": "bob", "password": "longpassword", "role": "investigator"}, headers=appr).status_code == 409
    assert client.post("/api/users", json={"username": "eve", "password": "short", "role": "approver"}, headers=appr).status_code == 422
    assert client.post("/api/users", json={"username": "eve", "password": "longpassword", "role": "admin"}, headers=appr).status_code == 400


def test_workflow_validation(client, inv):
    assert client.post("/api/workflows", json={"name": "   "}, headers=inv).status_code == 400
    assert client.post("/api/workflows", json={"name": "x", "period": "Augustish"}, headers=inv).status_code == 400
    wid = _create_wf(client, inv, "Dup name")
    assert client.post("/api/workflows", json={"name": "dup NAME"}, headers=inv).status_code == 409
    assert client.post(f"/api/workflows/{wid}/runs", headers=inv).status_code == 400  # < 2 sources
    assert client.post(f"/api/workflows/{wid}/sources", json={"name": "X", "method": "ftp"}, headers=inv).status_code == 400
    assert client.post(f"/api/workflows/{wid}/sources", json={"name": "X", "method": "api", "config": {"url": "nope"}}, headers=inv).status_code == 400
    r = client.patch(f"/api/workflows/{wid}", json={"outbound": {"methods": [{"type": "email", "target": "not-an-email"}]}}, headers=inv)
    assert r.status_code == 400
    assert client.delete(f"/api/workflows/{wid}", headers=inv).status_code == 200
    assert client.get(f"/api/workflows/{wid}", headers=inv).status_code == 404


def test_end_to_end_workflow(client, inv, appr):
    gl, ma, fa, jm = build()
    wid = _create_wf(client, inv)
    ids = {}
    for name in ("GL", "MA", "FA"):
        ids[name] = client.post(f"/api/workflows/{wid}/sources", json={"name": name, "method": "file"}, headers=inv).json()["id"]
    files = {"GL": ("gl.xml", gl_xml(gl)), "MA": ("ma.json", '{"data": ' + ma.to_json(orient="records") + "}"),
             "FA": ("fa.csv", fa.to_csv(index=False))}
    for name, (fname, content) in files.items():
        r = client.post(f"/api/sources/{ids[name]}/upload", files={"file": (fname, io.BytesIO(content.encode()))}, headers=inv)
        assert r.status_code == 200 and r.json()["records"] > 0, r.text
    statuses = {n: client.get(f"/api/sources/{i}", headers=inv).json()["status"] for n, i in ids.items()}
    assert statuses["MA"] == "review_required"          # duplicates, rule failures -> paused for a human
    # mapping before review is allowed, but a run is blocked until Go-Ahead
    m = client.post(f"/api/workflows/{wid}/mapping/auto", headers=inv).json()["mapping"]
    mf = client.post(f"/api/workflows/{wid}/mapping-files", files={"file": ("join_map.txt", io.BytesIO(jm.to_csv(index=False).encode()))}, headers=inv).json()
    g = next(g for g in m["groups"] if g["requires_mapping_file"])
    g["mapping_file"] = client.post(f"/api/workflows/{wid}/mapping-files/bind", json={"mapping_file_id": mf["id"], "group": g}, headers=inv).json()["mapping_file"]
    r = client.put(f"/api/workflows/{wid}/mapping", json={"mapping": m}, headers=inv)
    assert r.status_code == 200 and not [w for w in r.json()["warnings"] if w["level"] == "error"]
    assert client.post(f"/api/workflows/{wid}/runs", headers=inv).status_code == 400
    for n, i in ids.items():
        if statuses[n] == "review_required":
            assert client.post(f"/api/sources/{i}/review", json={"decision": "go_ahead", "comment": ""}, headers=inv).status_code == 400
            assert client.post(f"/api/sources/{i}/review", json={"decision": "go_ahead", "comment": "reviewed"}, headers=inv).status_code == 200
    client.patch(f"/api/workflows/{wid}", json={"outbound": {"methods": [{"type": "api"}, {"type": "file"}, {"type": "email", "target": "a@b.com"}, {"type": "database"}]}}, headers=inv)
    run = client.post(f"/api/workflows/{wid}/runs", headers=inv).json()
    r = client.get(f"/api/runs/{run['id']}", headers=inv).json()
    assert r["status"] == "success", r["error"]
    assert {d["method"]: d["status"] for d in r["deliveries"]} == {"api": "available", "file": "written", "email": "queued", "database": "written"}
    br = client.get(f"/api/runs/{run['id']}/breaks?level=transaction&limit=100", headers=inv).json()
    assert br["total"] >= 8
    b1, b2, b3 = br["items"][:3]
    # maker-checker
    assert client.post(f"/api/breaks/{b1['id']}/submit", json={"action": "accept_ai"}, headers=appr).status_code == 403
    assert client.post(f"/api/breaks/{b1['id']}/decision", json={"decision": "approve"}, headers=appr).status_code == 409
    assert client.post(f"/api/breaks/{b1['id']}/submit", json={"action": "override", "cause": "x"}, headers=inv).status_code == 400
    ok = client.post(f"/api/breaks/{b1['id']}/submit", json={"action": "accept_ai"}, headers=inv)
    assert ok.status_code == 200 and ok.json()["cause_source"] == "ai_accepted"
    assert client.post(f"/api/breaks/{b2['id']}/submit", json={"action": "override", "cause": "Late FA posting", "category": "Timing / cut-off"}, headers=inv).json()["cause_source"] == "ai_overridden"
    assert client.post(f"/api/breaks/{b1['id']}/decision", json={"decision": "approve"}, headers=inv).status_code == 403
    assert client.post(f"/api/breaks/{b2['id']}/decision", json={"decision": "reject", "comment": ""}, headers=appr).status_code == 400
    assert client.post(f"/api/breaks/{b1['id']}/decision", json={"decision": "approve"}, headers=appr).json()["status"] == "APPROVED"
    assert client.post(f"/api/breaks/{b2['id']}/decision", json={"decision": "reject", "comment": "need evidence"}, headers=appr).json()["status"] == "REJECTED"
    # file-based bulk approvals
    client.post("/api/breaks/bulk-submit", json={"ids": [b3["id"]], "action": "accept_ai"}, headers=inv)
    csv = f"code,decision,comment\n{b3['code']},approve,ok\nNOPE-1,approve,x\n"
    res = client.post("/api/breaks/decisions/upload", files={"file": ("d.csv", io.BytesIO(csv.encode()))}, headers=appr).json()
    assert res["applied"] == 1 and len(res["errors"]) == 1
    # reports, lineage, outbound API, copilot
    for kind in ("pdf", "xlsx", "csv"):
        rr = client.get(f"/api/runs/{run['id']}/report/{kind}", headers=inv)
        assert rr.status_code == 200 and len(rr.content) > 500
    lin = client.get(f"/api/breaks/{b1['id']}/lineage", headers=inv).json()
    assert len(lin["systems"]) == 3
    assert client.get(f"/api/outbound/runs/{run['id']}").status_code == 401
    assert client.get(f"/api/outbound/runs/{run['id']}", headers={"X-API-Key": "outbound-test-key"}).json()["summary"]["status"] == "success"
    ans = client.post("/api/copilot", json={"question": "Why does MA not match GL?", "workflow_id": wid}, headers=inv).json()
    assert "MA" in ans["answer"] and ans["engine"] == "deterministic"
    assert client.post("/api/copilot", json={"question": "hi"}, headers=appr).status_code == 403
    assert client.get(f"/api/workflows/{wid}/forecast", headers=appr).status_code == 403
    assert client.get(f"/api/workflows/{wid}/forecast", headers=inv).status_code == 200
    # reproducibility: identical inputs + settings => identical run fingerprint; breaks keep a stable identity
    assert len(r["fingerprint"]) == 64 and all(len(x["fingerprint"]) == 64 for x in br["items"])
    run2 = client.post(f"/api/workflows/{wid}/runs", headers=inv).json()
    r2 = client.get(f"/api/runs/{run2['id']}", headers=inv).json()
    assert r2["status"] == "success" and r2["fingerprint"] == r["fingerprint"]
    br2 = client.get(f"/api/runs/{run2['id']}/breaks?level=transaction&limit=100", headers=inv).json()
    again = next(x for x in br2["items"] if x["fingerprint"] == b1["fingerprint"])
    assert again["code"] != b1["code"]  # display code is per run; fingerprint is the durable id
    prev = client.get(f"/api/breaks/{again['id']}", headers=inv).json()["learned_suggestion"]["previous_justification"]
    assert prev["break_code"] == b1["code"] and prev["status"] == "APPROVED" and prev["unchanged"] is True


def test_audit_trail_is_tamper_evident(client, inv):
    assert client.get("/api/audit/verify", headers=inv).json()["valid"] is True
    from app.db import session_scope
    from app.models import AuditLog
    from sqlalchemy import select
    with session_scope() as db:
        e = db.scalars(select(AuditLog).order_by(AuditLog.id).limit(1)).first()
        original = dict(e.details)
        e.details = {"tampered": True}
    v = client.get("/api/audit/verify", headers=inv).json()
    assert v["valid"] is False
    with session_scope() as db:
        db.scalars(select(AuditLog).order_by(AuditLog.id).limit(1)).first().details = original
    assert client.get("/api/audit/verify", headers=inv).json()["valid"] is True


def test_rules_api_dynamic_rules(client, inv):
    r = client.post("/api/rules", json={"code": "R90", "field": "Amount", "rule_type": "EXPR", "param": "Amount < 0"}, headers=inv)
    assert r.status_code == 201
    assert client.post("/api/rules", json={"code": "R91", "field": "Amount", "rule_type": "REGEX", "param": "("}, headers=inv).status_code == 400
    assert client.post("/api/rules", json={"code": "R92", "field": "x", "rule_type": "EXPR", "param": "__import__('os')"}, headers=inv).status_code == 400
    assert client.delete("/api/rules/R90", headers=inv).status_code == 200
