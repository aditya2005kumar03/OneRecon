import pandas as pd
import pytest

from app.services.profiling import profile_frame
from app.services.rules_engine import RuleDef, RuleError, SafeExpr, directives, evaluate_rule, parse_rules_text, resolve_field
from app.services.validation import apply_corrections, validate_dataset
from tests.synthetic import build

RULES = """R01|TransactionID|REGEX|^[A-F0-9]{16}$$|hex
R02|AccountID|REGEX|^ACC\\d{4}$$|acc
R04|Amount|RANGE|0,100000|range
R05|Currency|LOOKUP|USD,EUR,GBP|ccy
R09|KEY_SPEC|DEFINE|GL:gl_account_id;MA:ma_customer_key;FA:fa_key|keys
R10|AGGREGATE|SUM|KEYS=gl_account_id|agg
R11|DummyField1|REGEX|^.*$$|placeholder"""


def test_parse_and_evaluate_business_rules():
    rules = parse_rules_text(RULES)
    assert rules[0].param == "^[A-F0-9]{16}$"
    gl, ma, _, _ = build()
    res = {r.code: evaluate_rule(r, gl, "GL") for r in rules}
    assert res["R01"]["status"] == "passed"
    assert res["R02"]["column"] == "gl_account_id" and res["R02"]["status"] == "passed"
    assert res["R11"]["status"] == "not_applicable"
    assert res["R09"]["status"] == "directive"
    ma_res = {r.code: evaluate_rule(r, ma, "MA") for r in rules}
    assert ma_res["R04"]["failed"] == 1            # the sign-reversed amount
    assert ma_res["R05"]["failed"] == 1            # JPY not in lookup
    assert ma_res["R02"]["status"] == "not_applicable"  # customer key is not an account id
    d = directives(rules)
    assert d["key_spec"]["MA"] == "ma_customer_key" and d["aggregate"] == ["gl_account_id"]


def test_rule_field_resolution_and_errors():
    col, how = resolve_field(RuleDef("x", "AccountID", "REGEX", ".*"), ["gl_account_id", "Amount"], "GL")
    assert col == "gl_account_id"
    with pytest.raises(RuleError):
        parse_rules_text("R1|Amount|NOPE|1")
    with pytest.raises(RuleError):
        parse_rules_text("bad line")


def test_safe_expression_rules():
    df = pd.DataFrame({"Amount": ["10", "60000", "5"], "Currency": ["USD", "EUR", "USD"]})
    r = RuleDef("E1", "*", "EXPR", "Amount <= 50000 or Currency == 'USD'")
    assert evaluate_rule(r, df)["failed"] == 1
    for evil in ("__import__('os').system('x')", "Amount.__class__", "(lambda: 1)()"):
        with pytest.raises(RuleError):
            SafeExpr(evil)


def test_validation_detects_issues_and_corrections():
    _, ma, _, _ = build()
    prof = profile_frame(ma)
    v = validate_dataset(ma, prof, None, "2026-08", parse_rules_text(RULES), "MA")
    checks = {i["check"] for i in v["issues"]}
    assert {"content_duplicates", "business_rule"} <= checks
    assert v["requires_review"]
    dup = next(i for i in v["issues"] if i["check"] == "content_duplicates")
    fixed, log = apply_corrections(ma, [{"action": "exclude_rows", "issue_id": dup["id"]},
                                        {"action": "set_value", "row": 5, "column": "Currency", "value": "USD"}], v["issues"])
    assert len(fixed) == len(ma) - dup["count"] and len(log) == 2
    with pytest.raises(ValueError):
        apply_corrections(ma, [{"action": "set_value", "row": 0, "column": "nope", "value": 1}])


def test_clean_data_passes_and_schema_drift_rename_detected():
    gl, _, _, _ = build()
    clean = gl.drop(index=9).reset_index(drop=True)
    p1 = profile_frame(clean)
    v1 = validate_dataset(clean, p1, None, "2026-08", [], "GL")
    assert not v1["requires_review"], v1["issues"]
    renamed = clean.rename(columns={"gl_account_id": "GL_ACCOUNT"})
    v2 = validate_dataset(renamed, profile_frame(renamed), p1, "2026-08", [], "GL")
    assert v2["drift"]["renamed"][0]["from"] == "gl_account_id"
    assert v2["drift"]["renamed"][0]["to"] == "GL_ACCOUNT"


def test_isolation_forest_flags_extreme_amounts_only():
    gl, _, _, _ = build()
    df = pd.concat([gl] * 5, ignore_index=True)
    df["TransactionID"] = [f"{i:016X}" for i in range(len(df))]
    v = validate_dataset(df, profile_frame(df), None, None, [], "GL")
    assert not any(i["check"] == "outlier" for i in v["issues"])
    df.loc[3, "Amount"] = "9999999.99"
    v = validate_dataset(df, profile_frame(df), None, None, [], "GL")
    out = next(i for i in v["issues"] if i["check"] == "outlier")
    assert 3 in out["rows"] and out["count"] <= 3
