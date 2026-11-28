import pandas as pd

from app.services import rca, scoring
from app.services.mapping_engine import SourceView, auto_map, bind_mapping_file, mapping_warnings
from app.services.nlp import name_similarity
from app.services.profiling import profile_frame
from app.services.recon_engine import ReconSettings, ReconSource, reconcile
from tests.synthetic import build


def views():
    gl, ma, fa, jm = build()
    return [SourceView(1, "GL", profile_frame(gl), gl), SourceView(2, "MA", profile_frame(ma), ma),
            SourceView(3, "FA", profile_frame(fa), fa)], jm


def test_nlp_label_matching():
    assert name_similarity("COMPTE", "Account")["score"] >= 0.75
    assert name_similarity("Client", "Customer")["score"] >= 0.75
    assert name_similarity("Client", "Customer")["score"] < 1.0       # potential, not exact
    assert name_similarity("Currency", "Country")["score"] < 0.75


def test_auto_map_classifies_and_chains_fields():
    vs, jm = views()
    m = auto_map(vs)
    by = {g["name"]: g for g in m["groups"]}
    assert by["TransactionID"]["role"] == "key" and by["TransactionID"]["status"] == "common"
    assert by["Amount"]["role"] == "reconcile"
    acct = by["gl_account_id"]
    assert acct["members"] == {"1": "gl_account_id", "2": "ma_customer_key", "3": "fa_key"}
    assert acct["status"] == "uncommon" and acct["requires_mapping_file"] and acct["role"] == "dimension"
    assert any(w["level"] == "error" for w in mapping_warnings(m, {str(v.id): v for v in vs}))
    b = bind_mapping_file(acct, jm, {str(v.id): v for v in vs})
    assert b["columns"] == {"1": "gl_account_id", "2": "ma_customer_key", "3": "fa_key"}
    assert b["effective_from"] == "effective_from" and b["attributes"] == ["entity"]


def test_learned_mapping_boosts_and_rejections_suppress():
    vs, _ = views()
    vs[1].df = vs[1].df.rename(columns={"Description": "Narrative"})
    vs[1].profile = profile_frame(vs[1].df)
    learned = [{"source_a": "GL", "field_a": "Country", "source_b": "MA", "field_b": "Country",
                "times_confirmed": 0, "times_rejected": 3}]
    m = auto_map(vs, learned)
    names = {g["name"]: g for g in m["groups"]}
    assert names["Description"]["members"]["2"] == "Narrative"      # data match despite rename
    assert "2" not in names.get("Country", {"members": {}})["members"]  # rejected pair suppressed


def _recon():
    vs, jm = views()
    m = auto_map(vs)
    g = next(g for g in m["groups"] if g["requires_mapping_file"])
    g["mapping_file"] = {"id": 1, **bind_mapping_file(g, jm, {str(v.id): v for v in vs})}
    src = [ReconSource(str(v.id), v.name, v.df, v.profile) for v in vs]
    return reconcile(src, m, ReconSettings(period="2026-08"), {"1": jm})


def test_reconciliation_detects_every_injected_break():
    res = _recon()
    found = {(b["category"], b["sub_category"], b["deviating_source"]) for b in res.breaks}
    expected = {("AMOUNT_MISMATCH", "Zero amount", "MA"), ("AMOUNT_MISMATCH", "Sign reversal", "MA"),
                ("AMOUNT_MISMATCH", "Magnitude error", "FA"), ("TIMING_DIFFERENCE", "Cross-period (cut-off)", "FA"),
                ("ATTRIBUTE_MISMATCH", "Currency mismatch", "MA"), ("MISSING_RECORD", "Missing in FA", "FA"),
                ("DUPLICATE_RECORD", "Duplicate posting in MA", "MA"), ("MAPPING_BREAK", "GL key not in mapping file", "GL")}
    assert expected <= found, expected - found
    keys = {b["key"] for b in res.breaks if b["level"] == "transaction"}
    assert f"{8:016X}" not in keys                 # difference within tolerance is not a break
    for t in [b for b in res.breaks if b["category"] == "TOTAL_VARIANCE"]:
        assert abs(t["evidence"]["residual"]) < 0.01  # totals fully explained by transaction breaks
    rollups = [b for b in res.breaks if b["category"] == "ROLLUP_VARIANCE" and b["dimension"] != "Entity"]
    assert rollups and all(b["evidence"]["fully_explained"] for b in rollups)
    assert res.stats["transactional"]["keys_total"] == 61


def test_rca_and_scoring_are_explainable_and_fair():
    res = _recon()
    for b in res.breaks:
        ex = rca.explain(b, "GL")
        assert ex["root_cause"] and ex["recommendation"] and 0 < ex["confidence"] <= 1
    mag = next(b for b in res.breaks if b["sub_category"] == "Magnitude error")
    s = scoring.score_break(mag, None)
    assert set(s["breakdown"]) >= {"materiality", "risk", "history", "deadline", "fairness"}
    small = dict(mag, impact=10.0)
    assert scoring.score_break(small, None)["score"] < s["score"]
    # identical breaks on accounts of very different size score the same (no entity-size input)
    a, b = dict(mag, account="BIG"), dict(mag, account="SMALL")
    assert scoring.score_break(a, None)["score"] == scoring.score_break(b, None)["score"]


def test_learner_suggests_from_approved_history():
    res = _recon()
    zero = next(b for b in res.breaks if b["sub_category"] == "Zero amount")
    hist = [dict(zero, resolution_category="Interface / feed failure", resolution_cause="feed dropped value", code=f"X{i}")
            for i in range(5)]
    sug = rca.RCALearner(hist).suggest(zero)
    assert sug["category"] == "Interface / feed failure" and sug["examples"]
    assert rca.RCALearner(hist[:2]).suggest(zero) is None  # too little history
