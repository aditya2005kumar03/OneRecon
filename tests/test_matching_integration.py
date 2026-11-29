"""Multi-pass matching end to end through the API, on the broken-key scenario of August (Phase 3 tasks 4-5)."""
import io

import pandas as pd
import pytest

from tests.conftest import DATASET

AUG = DATASET / "Current Data" / "august"
pytestmark = pytest.mark.skipif(not AUG.exists(), reason="dataset not present")


@pytest.fixture(scope="module")
def scenario(tmp_path_factory):
    from scripts.make_broken_keys import make_scenario
    out = tmp_path_factory.mktemp("broken")
    make_scenario(AUG, out)
    return out


def _ma_json() -> str:
    from tests.test_dataset_integration import _ma_frame
    return '{"data": ' + _ma_frame().to_json(orient="records") + "}"


@pytest.fixture(scope="module")
def wf(client, inv, scenario):
    r = client.post("/api/workflows", json={"name": "Broken keys Aug", "period": "2026-08"}, headers=inv)
    assert r.status_code == 201, r.text
    wid = r.json()["id"]
    files = {"GL": ("gl.xml", (scenario / "gl_report_202608.xml").read_bytes()),
             "MA": ("ma.json", _ma_json().encode()),
             "FA": ("fa.csv", (scenario / "fa_report_202608.csv").read_bytes())}
    ids = {}
    for name, (fname, content) in files.items():
        ids[name] = client.post(f"/api/workflows/{wid}/sources", json={"name": name, "method": "file"}, headers=inv).json()["id"]
        r = client.post(f"/api/sources/{ids[name]}/upload", files={"file": (fname, io.BytesIO(content))}, headers=inv)
        assert r.status_code == 200, r.text
    m = client.post(f"/api/workflows/{wid}/mapping/auto", headers=inv).json()["mapping"]
    mf = client.post(f"/api/workflows/{wid}/mapping-files",
                     files={"file": ("join_map.txt", io.BytesIO((scenario / "join_map.txt").read_bytes()))}, headers=inv).json()
    g = next(g for g in m["groups"] if g["requires_mapping_file"])
    g["mapping_file"] = client.post(f"/api/workflows/{wid}/mapping-files/bind",
                                    json={"mapping_file_id": mf["id"], "group": g}, headers=inv).json()["mapping_file"]
    assert client.put(f"/api/workflows/{wid}/mapping", json={"mapping": m}, headers=inv).status_code == 200
    for i in ids.values():
        if client.get(f"/api/sources/{i}", headers=inv).json()["status"] == "review_required":
            client.post(f"/api/sources/{i}/review", json={"decision": "go_ahead", "comment": "scenario"}, headers=inv)
    return wid


def _all_breaks(client, inv, rid, query):
    out, off = [], 0
    while True:
        page = client.get(f"/api/runs/{rid}/breaks?{query}&limit=1000&offset={off}", headers=inv).json()
        out += page["items"]
        off += 1000
        if off >= page["total"]:
            return out


def _run(client, inv, wid):
    run = client.post(f"/api/workflows/{wid}/runs", headers=inv).json()
    r = client.get(f"/api/runs/{run['id']}", headers=inv).json()
    assert r["status"] == "success", r.get("error")
    return r


@pytest.fixture(scope="module")
def first_run(client, inv, wf):
    return _run(client, inv, wf)


def test_scenario_run_matches_and_suggests(client, inv, first_run, scenario):
    st = first_run["stats"]["matching"]["sources"]["FA"]
    assert st["rule"] > 500, st
    assert st["probabilistic"] + st["suggested"] > 300, st
    m = client.get(f"/api/runs/{first_run['id']}/matches?limit=5000", headers=inv).json()
    assert m["stats"]["sources"]["FA"]["rule"] == st["rule"]
    passes = {x["pass"] for x in m["items"]}
    assert passes <= {"learned", "rule", "probabilistic"} and "rule" in passes
    auto_anchor = {x["anchor_key"] for x in m["items"] if x["source"] == "FA"}
    br = _all_breaks(client, inv, first_run["id"], "category=MISSING_RECORD")
    fa_missing = {b["key"] for b in br if "FA" in b["deviating_source"]}
    assert not (auto_anchor & fa_missing)
    # matched pairs are mostly right (precision is measured properly by scripts/evaluate_matching.py)
    truth = pd.read_csv(scenario / "truth.csv", dtype=str, keep_default_na=False)
    by_new = dict(zip(truth.new_key, truth.original_key))
    by_row = {f"#row{r}": k for r, k in zip(truth.row, truth.original_key)}
    fa_items = [x for x in m["items"] if x["source"] == "FA"]
    right = sum(1 for x in fa_items if (by_new.get(x["source_key"]) or by_row.get(x["source_key"])) == x["anchor_key"])
    assert right / len(fa_items) >= 0.99
    # suggestions sit on both sides' breaks
    sug = _all_breaks(client, inv, first_run["id"], "category=MISSING_RECORD,UNEXPECTED_RECORD,DUPLICATE_RECORD,KEY_MISMATCH,DATA_QUALITY")
    with_s = [b for b in sug if b.get("suggested_match")]
    assert len(with_s) >= 2 * st["suggested"] * 0.9
    csv = client.get(f"/api/runs/{first_run['id']}/report/matches", headers=inv)
    assert csv.status_code == 200 and csv.text.startswith("source,source_key,anchor_key,pass,score")


def test_rerun_same_fingerprint(client, inv, wf, first_run):
    again = _run(client, inv, wf)
    assert again["fingerprint"] == first_run["fingerprint"]
    assert again["stats"]["matching"]["sources"]["FA"] == first_run["stats"]["matching"]["sources"]["FA"]


# ------------------------------------------------------------------ task 5: accepting a suggestion (maker-checker)

def _links(wid):
    from sqlalchemy import select
    from app.db import session_scope
    from app.models import MatchLink
    with session_scope() as db:
        return [(x.source_key, x.anchor_key) for x in db.scalars(select(MatchLink).where(MatchLink.workflow_id == wid))]


def _suggested(client, inv, rid, side):
    items = _all_breaks(client, inv, rid, "status=OPEN")
    return [b for b in items if (b.get("suggested_match") or {}).get("side") == side]


def test_accept_match_requires_suggestion(client, inv, first_run):
    b = client.get(f"/api/runs/{first_run['id']}/breaks?category=AMOUNT_MISMATCH&limit=1", headers=inv).json()["items"][0]
    r = client.post(f"/api/breaks/{b['id']}/accept-match", json={"comment": ""}, headers=inv)
    assert r.status_code == 409 and "suggested match" in r.json()["detail"]


def test_maker_cannot_approve_own_match(client, inv, appr, first_run):
    b = _suggested(client, inv, first_run["id"], "source")[0]
    assert client.post(f"/api/breaks/{b['id']}/accept-match", json={}, headers=appr).status_code == 403
    r = client.post(f"/api/breaks/{b['id']}/accept-match", json={"comment": "same txn"}, headers=inv)
    assert r.status_code == 200
    assert client.post(f"/api/breaks/{b['id']}/decision", json={"decision": "approve"}, headers=inv).status_code == 403


def test_accept_then_reject_no_link(client, inv, appr, wf, first_run):
    b = next(x for x in _suggested(client, inv, first_run["id"], "source"))
    sm = b["suggested_match"]
    before = _links(wf)
    r = client.post(f"/api/breaks/{b['id']}/accept-match", json={"comment": "looks the same"}, headers=inv).json()
    assert r["status"] == "SUBMITTED" and r["resolution_category"] == "Key mismatch"
    assert r["cause_source"] == "match_suggestion"
    assert r["proposed_link"] == {"source": "FA", "source_key": sm["source_key"], "anchor_key": sm["candidate_key"]}
    assert client.post(f"/api/breaks/{b['id']}/decision", json={"decision": "reject", "comment": "different trade"},
                       headers=appr).json()["status"] == "REJECTED"
    assert _links(wf) == before


def test_accept_then_approve_creates_link_and_next_run_uses_it(client, inv, appr, wf, first_run):
    b = _suggested(client, inv, first_run["id"], "anchor")[0]
    sm = b["suggested_match"]
    anchor_key, source_key = sm["anchor_key"], sm["candidate_key"]
    r = client.post(f"/api/breaks/{b['id']}/accept-match", json={"comment": ""}, headers=inv).json()
    assert r["proposed_link"] == {"source": "FA", "source_key": source_key, "anchor_key": anchor_key}
    assert "probabilistic match" in r["resolution_cause"]
    d = client.post(f"/api/breaks/{b['id']}/decision", json={"decision": "approve"}, headers=appr).json()
    assert d["status"] == "APPROVED"
    assert (source_key, anchor_key) in _links(wf)
    pair_key = f"FA{source_key}" if source_key.startswith("#row") else source_key
    paired = [x for x in _all_breaks(client, inv, first_run["id"], f"q={pair_key}") if x["key"] == pair_key]
    assert paired and all(x["status"] == "LINKED" for x in paired)
    nxt = _run(client, inv, wf)
    m = client.get(f"/api/runs/{nxt['id']}/matches?pass=learned", headers=inv).json()["items"]
    assert any(x["source_key"] == source_key and x["anchor_key"] == anchor_key for x in m)
    assert nxt["stats"]["matching"]["sources"]["FA"]["learned"] >= 1
    missing = [x for x in _all_breaks(client, inv, nxt["id"], "category=MISSING_RECORD") if x["key"] == anchor_key]
    assert not [x for x in missing if "FA" in x["deviating_source"]]


def test_matching_settings_validated_and_saved(client, inv):
    wid = client.post("/api/workflows", json={"name": "Matching settings", "period": "2026-08"}, headers=inv).json()["id"]
    bad = client.patch(f"/api/workflows/{wid}", json={"matching": {"auto_match_threshold": 0.8, "suggest_threshold": 0.9}}, headers=inv)
    assert bad.status_code == 400 and "suggest" in bad.json()["detail"].lower()
    assert client.patch(f"/api/workflows/{wid}", json={"matching": {"match_date_window_days": -1}}, headers=inv).status_code == 400
    ok = client.patch(f"/api/workflows/{wid}", json={"matching": {"rule_pass": False, "auto_match_threshold": 0.995}}, headers=inv)
    assert ok.status_code == 200
    m = ok.json()["config"]["matching"]
    assert m["rule_pass"] is False and m["auto_match_threshold"] == 0.995 and m["suggest_threshold"] == 0.8


def test_link_does_not_close_a_break_that_also_concerns_another_system(client, inv, appr, first_run):
    # The GL record is missing in FA *and* MA. Approving the FA link must not close the break, because the
    # MA side is still a genuine break.
    from app.db import session_scope
    from app.models import Break
    b = _suggested(client, inv, first_run["id"], "source")[0]
    anchor_key = b["suggested_match"]["candidate_key"]
    with session_scope() as db:
        m = db.query(Break).filter(Break.run_id == first_run["id"], Break.key == anchor_key,
                                   Break.category == "MISSING_RECORD").one()
        m.deviating_source, mid = "MA, FA", m.id
        db.commit()
    assert client.post(f"/api/breaks/{b['id']}/accept-match", json={}, headers=inv).status_code == 200
    assert client.post(f"/api/breaks/{b['id']}/decision", json={"decision": "approve"}, headers=appr).json()["status"] == "APPROVED"
    assert client.get(f"/api/breaks/{mid}", headers=inv).json()["status"] == "OPEN"
