"""AI-enabled data validation performed during ingestion.

Checks (each produces explainable *issues*):

* schema drift vs. the previous load of the same source (new / removed /
  renamed columns, data-type changes) - renames feed self-healing mappings
* unexpected nulls (vs. history / key columns)
* duplicate keys, full duplicate rows and *content duplicates* (identical in
  every field except the identifier - typical double postings)
* numeric anomalies: Isolation Forest (unsupervised ML) on amount features,
  combined with transparent statistical reasons (fences, sign, zero, precision)
* unparseable / out-of-period dates
* unseen categorical values vs. history (e.g. a new currency code)
* business-rule violations (dynamic rules engine)

If any error/warning is found the source is paused in ``review_required`` and
a user must give a Go-Ahead or apply corrections before processing continues.
"""
from __future__ import annotations

import logging
from datetime import datetime

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app.services.nlp import name_similarity
from app.services.profiling import NUMERIC_TYPES, decimals_of, parse_dates, to_number
from app.services.rules_engine import RuleDef, evaluate_rules

log = logging.getLogger(__name__)
MAX_ROWS_LISTED = 500


def _issue(issues: list, check: str, severity: str, column: str | None, message: str, rows=None,
           samples=None, suggestion: str = "", fixes=None, **extra) -> None:
    rows = [int(r) for r in (rows or [])]
    issues.append({
        "id": f"DQ-{len(issues) + 1:03d}", "check": check, "severity": severity, "column": column,
        "message": message, "count": extra.pop("count", len(rows)), "rows": rows[:MAX_ROWS_LISTED],
        "samples": (samples or [])[:25], "suggestion": suggestion, "fixes": fixes or [], **extra,
    })


# ----------------------------------------------------------------- schema drift

def detect_schema_drift(profile: dict, previous: dict | None) -> dict:
    if not previous:
        return {"has_previous": False, "added": [], "removed": [], "renamed": [], "type_changed": []}
    cur, prev = profile["columns"], previous.get("columns", {})
    added = [c for c in cur if c not in prev]
    removed = [c for c in prev if c not in cur]
    renamed = []
    for old in list(removed):
        best, best_score, why = None, 0.0, {}
        for new in added:
            score, ev = fingerprint_similarity(prev[old], cur[new], old, new)
            if score > best_score:
                best, best_score, why = new, score, ev
        if best and best_score >= 0.7:
            renamed.append({"from": old, "to": best, "confidence": round(best_score, 3), "evidence": why})
    renamed_from = {r["from"] for r in renamed}
    renamed_to = {r["to"] for r in renamed}
    type_changed = [{"column": c, "from": prev[c]["dtype"], "to": cur[c]["dtype"]} for c in cur
                    if c in prev and prev[c]["dtype"] != cur[c]["dtype"]
                    and not ({prev[c]["dtype"], cur[c]["dtype"]} <= NUMERIC_TYPES)]
    return {"has_previous": True, "added": [c for c in added if c not in renamed_to],
            "removed": [c for c in removed if c not in renamed_from], "renamed": renamed,
            "type_changed": type_changed}


def fingerprint_similarity(p_old: dict, p_new: dict, name_old: str, name_new: str) -> tuple[float, dict]:
    """Similarity of two column fingerprints (type, pattern, top values, name)."""
    same_type = p_old["dtype"] == p_new["dtype"] or {p_old["dtype"], p_new["dtype"]} <= NUMERIC_TYPES
    pat_old = {p["pattern"] for p in p_old.get("patterns", [])}
    pat_new = {p["pattern"] for p in p_new.get("patterns", [])}
    pattern = len(pat_old & pat_new) / max(len(pat_old | pat_new), 1)
    top_old = {t["value"] for t in p_old.get("top5", [])}
    top_new = {t["value"] for t in p_new.get("top5", [])}
    values = len(top_old & top_new) / max(len(top_old | top_new), 1)
    name = name_similarity(name_old, name_new)["score"]
    score = 0.3 * same_type + 0.25 * pattern + 0.25 * values + 0.2 * name
    return score, {"type_match": same_type, "pattern_overlap": round(pattern, 2), "top_value_overlap": round(values, 2),
                   "name_similarity": round(name, 2)}


# ----------------------------------------------------------------- numeric anomalies

def numeric_anomalies(df: pd.DataFrame, col: str, prof: dict, prev_prof: dict | None,
                      reference_series: pd.Series | None = None) -> list[dict]:
    raw = df[col]
    nums = to_number(raw)
    valid = nums.dropna()
    if len(valid) < 20:
        return []
    issues: list[dict] = []
    q1, q3 = np.percentile(valid, [25, 75])
    iqr = max(q3 - q1, 1e-9)
    upper, lower = q3 + 3 * iqr, q1 - 3 * iqr
    hist_max = (prev_prof or {}).get("max")
    neg_share = (valid < 0).mean()
    zero_share = (valid == 0).mean()
    decs = raw.map(decimals_of)
    typical_dec = int(np.percentile(decs[nums.notna()], 99)) if nums.notna().any() else 2

    # Isolation Forest (unsupervised ML). Trained on the previous approved load when available
    # (novelty detection against history), otherwise on this load. The decision threshold is the
    # highest score of any "ordinary" training record, so only records more isolated than every
    # ordinary record are flagged - this keeps clean loads free of false positives.
    def _features(values: pd.Series, raw_values: pd.Series) -> np.ndarray:
        d = raw_values.map(decimals_of)
        return pd.DataFrame({
            "z": (values - med) / iqr_scale,
            "neg": (values < 0).astype(float),
            "zero": (values == 0).astype(float),
            "extra_dec": (d > typical_dec).astype(float),
        }).fillna(0).values

    train_raw = reference_series if reference_series is not None and len(reference_series) >= 20 else raw
    train_nums = to_number(train_raw)
    med = float(np.nanmedian(train_nums))
    tq1, tq3 = np.nanpercentile(train_nums, [25, 75])
    iqr_scale = max(tq3 - tq1, 1e-9)
    x_train = _features(train_nums, train_raw)
    model = IsolationForest(n_estimators=200, contamination="auto", random_state=42).fit(x_train)
    train_scores = -model.score_samples(x_train)
    ordinary = ((train_nums >= tq1 - 1.5 * iqr_scale) & (train_nums <= tq3 + 1.5 * iqr_scale)
                & (train_nums > 0) & (train_raw.map(decimals_of) <= typical_dec)).values
    threshold = float(train_scores[ordinary].max()) + 0.01 if ordinary.any() else float(np.percentile(train_scores, 99.5))
    scores = -model.score_samples(_features(nums, raw))
    ai_flag = scores > threshold

    reasons: dict[int, list[str]] = {}
    def add(mask, text):
        for i in np.flatnonzero(mask.values if isinstance(mask, pd.Series) else mask):
            reasons.setdefault(int(i), []).append(text)

    add(nums > upper, f"above statistical fence {upper:,.2f} (Q3 + 3*IQR)")
    if hist_max is not None:
        add(nums > 5 * max(hist_max, 1), f"more than 5x the previous load's maximum ({hist_max:,.2f})")
    if neg_share <= 0.01:
        add(nums < 0, f"negative value while {100 * (1 - neg_share):.2f}% of values are non-negative")
    if zero_share <= 0.01:
        add(nums == 0, "zero amount (rare in this field)")
    if (decs > typical_dec).mean() <= 0.01:
        add(decs > typical_dec, f"more than {typical_dec} decimal places (non-standard precision)")
    add((nums < lower) & (nums >= 0), f"below statistical fence {lower:,.2f}")

    flagged = sorted(set(reasons) | set(np.flatnonzero(ai_flag & (nums.notna().values))))
    if not flagged:
        return []
    samples = []
    for i in sorted(flagged, key=lambda k: -scores[k])[:25]:
        samples.append({"row": int(i), "value": raw.iloc[i], "anomaly_score": round(float(scores[i]), 3),
                        "reason": "; ".join(reasons.get(i, ["isolated by Isolation Forest (unusual feature combination)"]))})
    issues.append({"check": "outlier", "column": col, "rows": flagged, "samples": samples,
                   "message": f"{len(flagged)} anomalous value(s) in '{col}' (Isolation Forest + statistical checks)",
                   "ai_model": "IsolationForest(n_estimators=200)",
                   "ai_threshold": round(threshold, 3),
                   "ai_trained_on": "previous load" if train_raw is not raw else "current load",
                   "breakdown": _reason_counts(reasons)})
    return issues


def _reason_counts(reasons: dict[int, list[str]]) -> dict:
    out: dict[str, int] = {}
    for rs in reasons.values():
        for r in rs:
            key = r.split(" (")[0].split(" while")[0]
            out[key] = out.get(key, 0) + 1
    return out


# ----------------------------------------------------------------- main entry

def validate_dataset(df: pd.DataFrame, profile: dict, previous_profile: dict | None = None,
                     period: str | None = None, rules: list[RuleDef] | None = None,
                     source_name: str = "", previous_values: dict | None = None,
                     previous_df: pd.DataFrame | None = None) -> dict:
    issues: list[dict] = []
    cols = profile["columns"]

    # 1. schema drift
    drift = detect_schema_drift(profile, previous_profile)
    for r in drift["renamed"]:
        _issue(issues, "schema_drift", "warning", r["to"],
               f"Column '{r['from']}' from the previous load appears to be renamed to '{r['to']}' "
               f"(confidence {r['confidence']:.0%}). Mappings can self-heal.", suggestion="Confirm the rename",
               fixes=["accept"], rename=r, count=1)
    for c in drift["added"]:
        _issue(issues, "schema_drift", "warning", c, f"New column '{c}' not present in the previous load",
               suggestion="Review whether it should be mapped", count=1)
    for c in drift["removed"]:
        _issue(issues, "schema_drift", "error", c, f"Column '{c}' present in the previous load is missing",
               suggestion="Check the extract or rename the column back", fixes=["rename_column"], count=1)
    for t in drift["type_changed"]:
        _issue(issues, "schema_drift", "warning", t["column"],
               f"Data type of '{t['column']}' changed from {t['from']} to {t['to']}", count=1)

    prev_cols = (previous_profile or {}).get("columns", {})

    # 2. nulls
    for c, p in cols.items():
        if p["null_count"]:
            prev_null = prev_cols.get(c, {}).get("null_pct")
            unexpected = p["dtype"] == "identifier" or (prev_null is not None and p["null_pct"] > prev_null + 1)
            rows = df.index[df[c].isna()].tolist()
            msg = f"{p['null_count']} null value(s) in '{c}' ({p['null_pct']:.2f}%)"
            if prev_null is not None:
                msg += f" - previous load had {prev_null:.2f}%"
            _issue(issues, "nulls", "error" if unexpected else "warning", c, msg, rows=rows,
                   suggestion="Fill the values or exclude the rows", fixes=["fill_nulls", "exclude_rows"])

    # 3. duplicates
    full_dup = df.duplicated(keep="first")
    if full_dup.any():
        _issue(issues, "duplicates", "error", None, f"{int(full_dup.sum())} fully duplicated row(s)",
               rows=df.index[full_dup].tolist(), suggestion="Drop exact duplicates", fixes=["drop_duplicates"])
    id_cols = [c for c, p in cols.items() if p["dtype"] == "identifier" and p["distinct_ratio"] >= 0.98]
    for c in id_cols:
        dup = df[c].duplicated(keep=False) & df[c].notna()
        if dup.any():
            _issue(issues, "duplicates", "error", c, f"{int(dup.sum())} row(s) share a duplicated '{c}' value",
                   rows=df.index[dup].tolist(),
                   samples=[{"row": int(i), "value": df.at[i, c]} for i in df.index[dup][:25]],
                   suggestion="Keep one record per key", fixes=["exclude_rows"])
    content_cols = [c for c in df.columns if c not in id_cols]
    if id_cols and len(content_cols) >= 3:
        cdup = df.duplicated(subset=content_cols, keep="first") & ~full_dup
        if cdup.any():
            first_of = df[df.duplicated(subset=content_cols, keep=False)].groupby(content_cols, dropna=False).head(1)
            key_map = {tuple(r[content_cols]): r[id_cols[0]] for _, r in first_of.iterrows()}
            samples = [{"row": int(i), "value": df.at[i, id_cols[0]],
                        "reason": f"identical to {key_map.get(tuple(df.loc[i, content_cols]), '?')} in every field except {', '.join(id_cols)}"}
                       for i in df.index[cdup][:25]]
            _issue(issues, "content_duplicates", "warning", id_cols[0],
                   f"{int(cdup.sum())} record(s) duplicate another record in every field except {', '.join(id_cols)} "
                   "- possible double posting", rows=df.index[cdup].tolist(), samples=samples,
                   suggestion="Investigate double postings; exclude if confirmed", fixes=["exclude_rows"])

    # 4. numeric anomalies (AI) and precision
    for c, p in cols.items():
        if p["dtype"] in NUMERIC_TYPES and p["distinct"] > 20:
            ref = previous_df[c] if previous_df is not None and c in previous_df.columns else None
            for found in numeric_anomalies(df, c, p, prev_cols.get(c), ref):
                _issue(issues, found.pop("check"), "warning", found.pop("column"), found.pop("message"),
                       rows=found.pop("rows"), samples=found.pop("samples"),
                       suggestion="Confirm the values with the source system or correct them",
                       fixes=["exclude_rows", "set_value"], **found)

    # 5. dates
    for c, p in cols.items():
        if p["dtype"] in ("date", "datetime"):
            parsed = parse_dates(df[c], p.get("date_format"))
            bad = parsed.isna() & df[c].notna()
            if bad.any():
                _issue(issues, "format", "error", c, f"{int(bad.sum())} unparseable date(s) in '{c}' "
                       f"(expected {p.get('date_format')})", rows=df.index[bad].tolist(),
                       samples=[{"row": int(i), "value": df.at[i, c]} for i in df.index[bad][:25]],
                       fixes=["set_value", "exclude_rows"])
            if period:
                start, end = period_bounds(period)
                if start is not None:
                    outside = parsed.notna() & ((parsed < start) | (parsed > end))
                    if outside.any():
                        _issue(issues, "period", "warning", c,
                               f"{int(outside.sum())} record(s) dated outside the reconciliation period {period} "
                               "(possible cut-off / timing issue)", rows=df.index[outside].tolist(),
                               samples=[{"row": int(i), "value": df.at[i, c]} for i in df.index[outside][:25]],
                               fixes=["exclude_rows", "set_value"])

    # 6. categorical novelty vs. history
    for c, p in cols.items():
        prev = (previous_values or {}).get(c)
        if p["dtype"] == "categorical" and prev and p["distinct"] <= 200:
            new_vals = sorted(set(df[c].dropna().unique()) - set(prev))
            if new_vals and len(new_vals) <= 20:
                rows = df.index[df[c].isin(new_vals)].tolist()
                _issue(issues, "novel_values", "warning", c,
                       f"Value(s) never seen in previous loads of '{c}': {', '.join(map(str, new_vals[:8]))}",
                       rows=rows, fixes=["set_value", "exclude_rows"])

    # 7. business rules
    rule_results = evaluate_rules(rules or [], df, source_name)
    for rr in rule_results:
        if rr.get("status") == "failed":
            _issue(issues, "business_rule", "error" if rr["severity"] == "error" else "warning", rr.get("column"),
                   f"{rr['code']} {rr['message'] or rr['type']}: {rr['failed']} of {rr['checked']} record(s) fail",
                   rows=rr.get("failed_rows", []), samples=rr.get("samples", []), rule=rr["code"],
                   fixes=["set_value", "exclude_rows"])
        rr.pop("failed_rows", None)

    sev = [i["severity"] for i in issues]
    summary = {"errors": sev.count("error"), "warnings": sev.count("warning"), "info": sev.count("info"),
               "records": int(len(df)), "rules_checked": sum(1 for r in rule_results if r.get("status") in ("passed", "failed")),
               "rules_failed": sum(1 for r in rule_results if r.get("status") == "failed")}
    return {"issues": issues, "summary": summary, "requires_review": bool(summary["errors"] or summary["warnings"]),
            "drift": drift, "rule_results": rule_results, "validated_at": datetime.utcnow().isoformat(timespec="seconds")}


def period_bounds(period: str):
    """Accepts 'YYYY-MM', 'YYYYMM', 'YYYY-MM-DD:YYYY-MM-DD'."""
    try:
        p = period.strip()
        if ":" in p:
            a, b = p.split(":", 1)
            return pd.Timestamp(a), pd.Timestamp(b)
        p = p.replace("-", "").replace("/", "")
        if len(p) == 6:
            start = pd.Timestamp(f"{p[:4]}-{p[4:]}-01")
            end = start + pd.offsets.MonthEnd(0)
            return start, end
    except Exception:
        pass
    return None, None


# ----------------------------------------------------------------- corrections

def apply_corrections(df: pd.DataFrame, corrections: list[dict], issues: list[dict] | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Apply manual corrections; returns the corrected frame and a change log."""
    df = df.copy()
    log_lines: list[str] = []
    by_id = {i["id"]: i for i in (issues or [])}
    drop_rows: set[int] = set()
    for c in corrections:
        action = c.get("action")
        if action == "exclude_rows":
            rows = set(int(r) for r in c.get("rows", []))
            if c.get("issue_id") and c["issue_id"] in by_id:
                rows |= set(by_id[c["issue_id"]]["rows"])
            rows &= set(df.index)
            drop_rows |= rows
            log_lines.append(f"excluded {len(rows)} row(s)" + (f" for {c['issue_id']}" if c.get("issue_id") else ""))
        elif action == "set_value":
            r, col = int(c["row"]), c["column"]
            if col not in df.columns or r not in df.index:
                raise ValueError(f"Invalid cell {r}/{col}")
            old = df.at[r, col]
            df.at[r, col] = None if c.get("value") in (None, "") else str(c["value"])
            log_lines.append(f"row {r} '{col}': '{old}' -> '{c.get('value')}'")
        elif action == "fill_nulls":
            col = c["column"]
            if col not in df.columns:
                raise ValueError(f"Unknown column {col}")
            n = int(df[col].isna().sum())
            df[col] = df[col].where(df[col].notna(), str(c.get("value", "")))
            log_lines.append(f"filled {n} null(s) in '{col}' with '{c.get('value')}'")
        elif action == "drop_duplicates":
            dup = df.duplicated(keep="first")
            drop_rows |= set(df.index[dup])
            log_lines.append(f"dropped {int(dup.sum())} exact duplicate row(s)")
        elif action == "rename_column":
            old, new = c["from"], c["to"]
            if old not in df.columns:
                raise ValueError(f"Unknown column {old}")
            df = df.rename(columns={old: new})
            log_lines.append(f"renamed column '{old}' -> '{new}'")
        else:
            raise ValueError(f"Unknown correction action '{action}'")
    if drop_rows:
        df = df.drop(index=sorted(drop_rows)).reset_index(drop=True)
    return df, log_lines
