"""Multi-pass key resolution: exact key, learned links, strict rule (Phase 3 task 2)."""
import numpy as np
import pandas as pd

from app.services.matching import MatchConfig, MatchFields, resolve_keys

F = MatchFields(account="acct", amount="amt", date="dt", currency="ccy", country=None, description="desc")
CFG = MatchConfig(probabilistic_pass=False)


def frame(rows):
    """rows: (key, acct, amt_units, date, ccy, desc)"""
    df = pd.DataFrame(rows, columns=["_key", "acct", "amt", "dt", "ccy", "desc"])
    df["_key"] = df["_key"].astype(object).where(df["_key"].notna(), np.nan)
    df["amt"] = df["amt"].astype(float)
    df.insert(0, "_row", np.arange(len(df)))
    return df


GL = frame([
    ("K1", "A1", 1000, "2026-08-01", "USD", "Vendor payment"),
    ("K2", "A1", 2500, "2026-08-02", "USD", "Asset purchase"),
    ("K3", "A2", 9900, "2026-08-03", "EUR", "FX settlement"),
    ("K4", "A3", 4200, "2026-08-04", "JPY", "Tax withholding"),
])


def test_no_residual_no_work():
    fa = frame([(k, a, m, d, c, s) for k, a, m, d, c, s in GL.drop(columns="_row").itertuples(index=False)])
    r = resolve_keys("GL", {"GL": GL, "FA": fa}, F, CFG)
    assert r.key_maps == {"FA": {}} and r.matches == [] and r.suggestions == []
    st = r.stats["FA"]
    assert st["exact"] == st["records"] == 4 and st["rule"] == 0 and st["unmatched_anchor"] == 0


def test_rule_pass_matches_unique_pair():
    fa = frame([("K1", "A1", 1000, "2026-08-01", "USD", "x"),
                ("NEW2", "A1", 2500, "2026-08-04", "USD", "ASSE PURC"),
                ("K3", "A2", 9900, "2026-08-03", "EUR", "x"),
                ("K4", "A3", 4200, "2026-08-04", "JPY", "x")])
    r = resolve_keys("GL", {"GL": GL, "FA": fa}, F, CFG)
    assert r.key_maps["FA"] == {"NEW2": "K2"}
    (m,) = r.matches
    assert (m.source, m.source_key, m.anchor_key, m.pass_, m.score) == ("FA", "NEW2", "K2", "rule", 1.0)
    assert {"name": "date", "level": "2 days apart"} in m.explanation
    assert r.stats["FA"]["rule"] == 1 and r.stats["FA"]["unmatched_anchor"] == 0


def test_rule_pass_skips_ambiguous_group():
    gl = frame([("K1", "A1", 500, "2026-08-01", "USD", "a"), ("K2", "A1", 500, "2026-08-01", "USD", "b")])
    fa = frame([("N1", "A1", 500, "2026-08-01", "USD", "a"), ("N2", "A1", 500, "2026-08-01", "USD", "b")])
    r = resolve_keys("GL", {"GL": gl, "FA": fa}, F, CFG)
    assert r.key_maps["FA"] == {} and r.stats["FA"]["unmatched_source"] == 2


def test_rule_pass_date_window():
    gl = frame([("K1", "A1", 700, "2026-08-01", "USD", "a")])
    fa = frame([("N1", "A1", 700, "2026-08-05", "USD", "a")])
    assert resolve_keys("GL", {"GL": gl, "FA": fa}, F, CFG).key_maps["FA"] == {}
    wide = MatchConfig(probabilistic_pass=False, date_window_days=4)
    assert resolve_keys("GL", {"GL": gl, "FA": fa}, F, wide).key_maps["FA"] == {"N1": "K1"}


def test_empty_key_row_can_match():
    fa = frame([("K1", "A1", 1000, "2026-08-01", "USD", "x"), (None, "A1", 2500, "2026-08-02", "USD", "x"),
                ("K3", "A2", 9900, "2026-08-03", "EUR", "x"), ("K4", "A3", 4200, "2026-08-04", "JPY", "x")])
    r = resolve_keys("GL", {"GL": GL, "FA": fa}, F, CFG)
    assert r.key_maps["FA"] == {"#row1": "K2"}
    assert r.stats["FA"]["empty_keys"] == 1


def test_learned_link_applied_and_stale_counted():
    fa = frame([("K1", "A1", 1000, "2026-08-01", "USD", "x"), ("OLD2", "A9", 1, "2026-01-01", "GBP", "x"),
                ("K3", "A2", 9900, "2026-08-03", "EUR", "x"), ("K4", "A3", 4200, "2026-08-04", "JPY", "x")])
    links = {"FA": {"OLD2": "K2", "GONE": "K9", "K1": "K1"}}
    r = resolve_keys("GL", {"GL": GL, "FA": fa}, F, CFG, links)
    assert r.key_maps["FA"] == {"OLD2": "K2"}
    assert r.matches[0].pass_ == "learned"
    assert r.stats["FA"]["learned"] == 1 and r.stats["FA"]["stale_links"] == 2


def test_twin_of_matched_row_excluded():
    # FA posts K1 twice: once under its key, once under a new key. The copy must stay a duplicate, not be
    # "matched" to the GL record K2 that happens to be missing in FA with the same account and amount.
    gl = frame([("K1", "A1", 1000, "2026-08-01", "USD", "Vendor payment"),
                ("K2", "A1", 1000, "2026-08-01", "USD", "Vendor payment")])
    fa = frame([("K1", "A1", 1000, "2026-08-01", "USD", "Vendor payment"),
                ("DUP", "A1", 1000, "2026-08-01", "USD", "Vendor payment")])
    r = resolve_keys("GL", {"GL": gl, "FA": fa}, F, CFG)
    assert r.key_maps["FA"] == {} and r.stats["FA"]["excluded_twins"] == 1


def test_missing_amount_group_skips_rule_pass():
    fields = MatchFields(account="acct", amount=None, date="dt", currency="ccy", country=None, description="desc")
    fa = frame([("NEW2", "A1", 2500, "2026-08-02", "USD", "x")])
    r = resolve_keys("GL", {"GL": GL, "FA": fa}, fields, CFG)
    assert r.key_maps["FA"] == {} and "amount" in r.stats["FA"]["rule_skipped"]
    nodate = MatchFields(account="acct", amount="amt", date=None, currency="ccy", country=None, description="desc")
    r = resolve_keys("GL", {"GL": GL, "FA": fa}, nodate, CFG)
    assert r.key_maps["FA"] == {} and "date" in r.stats["FA"]["rule_skipped"]


def test_four_sources_independent():
    fa = frame([("NEW2", "A1", 2500, "2026-08-02", "USD", "x")])
    ma = frame([("K2", "A1", 2500, "2026-08-02", "USD", "x"), ("NEW3", "A2", 9900, "2026-08-03", "EUR", "x")])
    rr = frame([("K1", "A1", 1000, "2026-08-01", "USD", "x")])
    r = resolve_keys("GL", {"GL": GL, "FA": fa, "MA": ma, "RR": rr}, F, CFG)
    assert r.key_maps == {"FA": {"NEW2": "K2"}, "MA": {"NEW3": "K3"}, "RR": {}}
    assert r.stats["RR"]["unmatched_anchor"] == 3


def test_config_from_workflow_defaults_and_overrides():
    c = MatchConfig.from_workflow({}, amount_abs_tol_units=100)
    assert (c.rule_pass, c.probabilistic_pass, c.date_window_days, c.auto_threshold, c.suggest_threshold) == \
        (True, True, 3, 0.99, 0.80)
    assert c.is_default()
    c2 = MatchConfig.from_workflow({"rule_pass": False, "auto_match_threshold": 0.995}, amount_abs_tol_units=100)
    assert not c2.rule_pass and c2.auto_threshold == 0.995 and not c2.is_default()
