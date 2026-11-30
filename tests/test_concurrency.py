"""Maker-checker under concurrency: two people acting on the same break at the same moment.

Each request loads the break, checks its status in Python, then writes. Two requests that both load the break
before either commits both see the old status, so both checks pass. The write itself must therefore be conditional
on the status the check saw, so that only one of them can change the row.
"""
import io

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.synthetic import build, gl_xml
from tests.test_api import _create_wf


@pytest.fixture(scope="module")
def run_breaks(client, inv):
    gl, ma, fa, jm = build()
    wid = _create_wf(client, inv, name="Concurrency")
    files = {"GL": ("gl.xml", gl_xml(gl)), "MA": ("ma.json", '{"data": ' + ma.to_json(orient="records") + "}"),
             "FA": ("fa.csv", fa.to_csv(index=False))}
    for name, (fname, content) in files.items():
        sid = client.post(f"/api/workflows/{wid}/sources", json={"name": name, "method": "file"}, headers=inv).json()["id"]
        assert client.post(f"/api/sources/{sid}/upload", files={"file": (fname, io.BytesIO(content.encode()))},
                           headers=inv).status_code == 200
        if client.get(f"/api/sources/{sid}", headers=inv).json()["status"] == "review_required":
            client.post(f"/api/sources/{sid}/review", json={"decision": "go_ahead", "comment": "reviewed"}, headers=inv)
    m = client.post(f"/api/workflows/{wid}/mapping/auto", headers=inv).json()["mapping"]
    mf = client.post(f"/api/workflows/{wid}/mapping-files",
                     files={"file": ("join_map.txt", io.BytesIO(jm.to_csv(index=False).encode()))}, headers=inv).json()
    g = next(g for g in m["groups"] if g["requires_mapping_file"])
    g["mapping_file"] = client.post(f"/api/workflows/{wid}/mapping-files/bind",
                                    json={"mapping_file_id": mf["id"], "group": g}, headers=inv).json()["mapping_file"]
    assert client.put(f"/api/workflows/{wid}/mapping", json={"mapping": m}, headers=inv).status_code == 200
    run = client.post(f"/api/workflows/{wid}/runs", headers=inv).json()
    assert client.get(f"/api/runs/{run['id']}", headers=inv).json()["status"] == "success"
    items = client.get(f"/api/runs/{run['id']}/breaks?level=transaction&status=OPEN&limit=50", headers=inv).json()["items"]
    assert len(items) >= 3
    return [b["id"] for b in items]


@pytest.fixture(scope="module")
def second_approver(client, appr):
    r = client.post("/api/users", json={"username": "appr2", "password": "approver-pass-2", "role": "approver"},
                    headers=appr)
    assert r.status_code in (200, 201), r.text
    return "appr2"


def _two_sessions():
    from app.db import get_engine
    return Session(get_engine(), expire_on_commit=False), Session(get_engine(), expire_on_commit=False)


def _audit_actions(code: str) -> list[str]:
    from app.db import get_engine
    from app.models import AuditLog
    with Session(get_engine()) as s:
        return [a.action for a in s.scalars(select(AuditLog).where(AuditLog.entity_type == "break")
                                           .order_by(AuditLog.id)) if (a.details or {}).get("code") == code]


def test_two_approvers_at_once_only_one_decision_lands(client, inv, run_breaks, second_approver):
    from app.api.runs import DecisionIn, _decide
    from app.models import Break, User
    bid = run_breaks[0]
    assert client.post(f"/api/breaks/{bid}/submit", json={"action": "accept_ai"}, headers=inv).status_code == 200

    s1, s2 = _two_sessions()
    try:
        b1, b2 = s1.get(Break, bid), s2.get(Break, bid)          # both requests have read SUBMITTED
        u1 = s1.scalar(select(User).where(User.username == "appr"))
        u2 = s2.scalar(select(User).where(User.username == second_approver))
        _decide(s1, b1, DecisionIn(decision="approve"), u1)
        s1.commit()                                                # first approver wins
        with pytest.raises(HTTPException) as exc:
            _decide(s2, b2, DecisionIn(decision="reject", comment="different trade"), u2)
            s2.commit()
        assert exc.value.status_code == 409, exc.value.detail
        s2.rollback()
    finally:
        s1.close()
        s2.close()

    final = client.get(f"/api/breaks/{bid}", headers=inv).json()
    assert final["status"] == "APPROVED" and final["decided_by"] == "appr"
    actions = _audit_actions(final["code"])
    assert actions.count("break_approved") == 1 and "break_rejected" not in actions


def test_two_investigators_submitting_at_once_only_one_lands(client, run_breaks):
    from app.api.runs import SubmitIn, _submit
    from app.models import Break, User
    bid = run_breaks[1]
    s1, s2 = _two_sessions()
    try:
        b1, b2 = s1.get(Break, bid), s2.get(Break, bid)          # both read OPEN
        u = s1.scalar(select(User).where(User.username == "inv"))
        u2 = s2.scalar(select(User).where(User.username == "inv"))
        _submit(s1, b1, SubmitIn(action="override", cause="Late FA posting", category="Timing / cut-off"), u)
        s1.commit()
        with pytest.raises(HTTPException) as exc:
            _submit(s2, b2, SubmitIn(action="accept_ai"), u2)
            s2.commit()
        assert exc.value.status_code == 409, exc.value.detail
        s2.rollback()
    finally:
        s1.close()
        s2.close()


def test_the_first_submission_is_the_one_kept(client, inv, run_breaks):
    final = client.get(f"/api/breaks/{run_breaks[1]}", headers=inv).json()
    assert final["status"] == "SUBMITTED"
    assert final["resolution_cause"] == "Late FA posting" and final["cause_source"] == "ai_overridden"
    assert _audit_actions(final["code"]).count("break_submitted") == 1
