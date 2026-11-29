"""Integration test on the provided dataset (skipped if datasets/OneRecon_DataSet is absent).

MA is consumed through the dataset's own Flask API (in-process test client, no network);
engine results are checked against an independent pandas computation.
"""
import httpx
import pandas as pd
import pytest

from tests.conftest import DATASET

pytestmark = pytest.mark.skipif(not DATASET.exists(), reason="dataset not present")


def _ma_frame(month="august"):
    from scripts.run_ma_servers import find_script, load_app
    from app.services.ingestion import fetch_api
    flask_app = load_app(find_script(DATASET, month)).test_client()

    def handler(req):
        r = flask_app.get(req.url.raw_path.decode())
        return httpx.Response(r.status_code, content=r.data, headers={"content-type": "application/json"})
    df, _ = fetch_api({"url": "http://ma.local/api/ma/transactions", "data_path": "data",
                       "pagination": {"page_size": 5000}}, httpx.Client(transport=httpx.MockTransport(handler)))
    return df


def test_august_three_way_matches_independent_computation():
    from app.services.ingestion import read_file
    from app.services.mapping_engine import SourceView, auto_map, bind_mapping_file
    from app.services.profiling import profile_frame
    from app.services.recon_engine import ReconSettings, ReconSource, reconcile
    d = DATASET / "Current Data" / "august"
    gl, fa, jm = read_file(d / "gl_report_202608.xml"), read_file(d / "fa_report_202608.csv"), read_file(d / "join_map.txt")
    ma = _ma_frame()
    assert (len(gl), len(ma), len(fa)) == (22105, 22039, 22019)
    vs = [SourceView(1, "GL", profile_frame(gl), gl), SourceView(2, "MA", profile_frame(ma), ma), SourceView(3, "FA", profile_frame(fa), fa)]
    m = auto_map(vs)
    acct = next(g for g in m["groups"] if g["requires_mapping_file"])
    assert set(acct["members"].values()) == {"gl_account_id", "ma_customer_key", "fa_key"}
    acct["mapping_file"] = {"id": 1, **bind_mapping_file(acct, jm, {str(v.id): v for v in vs})}
    res = reconcile([ReconSource(str(v.id), v.name, v.df, v.profile) for v in vs], m, ReconSettings(period="2026-08"), {"1": jm})
    cnt = pd.Series([(b["category"], b["deviating_source"]) for b in res.breaks]).value_counts()

    g, mm, f = set(gl.TransactionID), set(ma.TransactionID), set(fa.TransactionID)
    assert cnt[("MISSING_RECORD", "FA")] == len((g & mm) - f)
    assert cnt[("MISSING_RECORD", "MA")] == len((g & f) - mm)
    assert cnt[("MISSING_RECORD", "MA, FA")] == len(g - mm - f)
    assert cnt[("DUPLICATE_RECORD", "MA")] + cnt[("UNEXPECTED_RECORD", "MA")] == len(mm - g)
    assert cnt[("MAPPING_BREAK", "GL")] == (~gl.gl_account_id.isin(jm.gl_account_id)).sum()
    x = gl.merge(ma, on="TransactionID", suffixes=("_gl", "_ma"))
    a, b = x.Amount_gl.astype(float), x.Amount_ma.astype(float)
    expected_amount = ((a - b).abs() > (a.abs() * 0.001).clip(lower=0.01)).sum()
    assert cnt[("AMOUNT_MISMATCH", "MA")] == expected_amount
    assert cnt[("TIMING_DIFFERENCE", "MA")] == (x.TransactionDate_gl != x.TransactionDate_ma).sum()
    assert cnt[("ATTRIBUTE_MISMATCH", "MA")] == (x.Currency_gl != x.Currency_ma).sum()
    for t in [b for b in res.breaks if b["category"] == "TOTAL_VARIANCE"]:
        assert abs(t["evidence"]["residual"]) < 0.01


def test_june_is_fully_reconciled():
    from app.services.ingestion import read_file
    from app.services.mapping_engine import SourceView, auto_map, bind_mapping_file
    from app.services.profiling import profile_frame
    from app.services.recon_engine import ReconSettings, ReconSource, reconcile
    d = DATASET / "Historical Data" / "june"
    gl, fa, jm = read_file(d / "gl_report_202606.xml"), read_file(d / "fa_report_202606.csv"), read_file(d / "join_map.txt")
    ma = _ma_frame("june")
    vs = [SourceView(1, "GL", profile_frame(gl), gl), SourceView(2, "MA", profile_frame(ma), ma), SourceView(3, "FA", profile_frame(fa), fa)]
    m = auto_map(vs)
    acct = next(g for g in m["groups"] if g["requires_mapping_file"])
    acct["mapping_file"] = {"id": 1, **bind_mapping_file(acct, jm, {str(v.id): v for v in vs})}
    res = reconcile([ReconSource(str(v.id), v.name, v.df, v.profile) for v in vs], m, ReconSettings(period="2026-06"), {"1": jm})
    assert res.breaks == [] and res.stats["transactional"]["pct_reconciled"] == 100.0


def test_august_matches_baseline():
    """Phase 3 anti-goal: the matching passes must not change real August (counts + every break's content)."""
    import json
    from tests.august_baseline import FIXTURE, august_reconcile, summarise
    res = august_reconcile()
    assert summarise(res) == json.loads(FIXTURE.read_text())
    m = res.stats["matching"]["sources"]
    assert all(s["learned"] == s["rule"] == s["probabilistic"] == s["suggested"] == 0 for s in m.values()), m
