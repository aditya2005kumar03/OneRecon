"""Field profiling and type inference.

Produces, per column: inferred data type, null statistics, distinct count,
top-5 values by frequency (used by the field tooltips), value patterns
(e.g. ``ACC9999``), numeric/date ranges and decimal precision.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime

import numpy as np
import pandas as pd

DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d", "%d-%m-%Y", "%Y%m%d", "%d-%b-%Y",
                "%d %b %Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"]
_NUM_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")
_BOOL = {"true", "false", "yes", "no", "y", "n", "0", "1", "t", "f"}

NUMERIC_TYPES = {"integer", "decimal"}


def pattern_of(value: str, max_len: int = 24) -> str:
    out = []
    for ch in value[:max_len]:
        if ch.isdigit():
            out.append("9")
        elif ch.isalpha():
            out.append("A" if ch.isupper() else "a")
        else:
            out.append(ch)
    p = "".join(out)
    return p + ("…" if len(value) > max_len else "")


def to_number(series: pd.Series) -> pd.Series:
    s = series.astype(object).where(series.notna(), None)
    s = s.map(lambda v: v.replace(",", "") if isinstance(v, str) and re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", v) else v)
    return pd.to_numeric(s, errors="coerce")


def decimals_of(value: str) -> int:
    if not isinstance(value, str) or "." not in value or "e" in value.lower():
        return 0
    return len(value.split(".", 1)[1])


def detect_date_format(values: list[str]) -> tuple[str | None, float]:
    if not values:
        return None, 0.0
    best, best_ratio = None, 0.0
    for fmt in DATE_FORMATS:
        ok = 0
        for v in values:
            try:
                datetime.strptime(v, fmt)
                ok += 1
            except (ValueError, TypeError):
                pass
        ratio = ok / len(values)
        if ratio > best_ratio:
            best, best_ratio = fmt, ratio
        if ratio == 1.0:
            break
    return best, best_ratio


def parse_dates(series: pd.Series, fmt: str | None) -> pd.Series:
    if fmt:
        return pd.to_datetime(series, format=fmt, errors="coerce")
    return pd.to_datetime(series, errors="coerce")


def infer_type(series: pd.Series) -> dict:
    non_null = series.dropna()
    non_null = non_null[non_null.astype(str).str.len() > 0]
    n = len(non_null)
    if n == 0:
        return {"dtype": "empty"}
    sample = non_null.sample(min(n, 3000), random_state=7).astype(str).tolist() if n > 3000 else non_null.astype(str).tolist()
    num_ok = sum(1 for v in sample if _NUM_RE.match(v.replace(",", "")))
    num_ratio = num_ok / len(sample)
    distinct_ratio = non_null.nunique() / n
    if num_ratio >= 0.98:
        has_dot = any("." in v for v in sample)
        lead_zero = sum(1 for v in sample if len(v) > 1 and v.startswith("0") and "." not in v) / len(sample)
        if not has_dot and (lead_zero > 0.1 or (distinct_ratio > 0.95 and len(set(len(v) for v in sample)) == 1)):
            return {"dtype": "identifier", "parse_ratio": num_ratio}
        return {"dtype": "decimal" if has_dot else "integer", "parse_ratio": num_ratio}
    fmt, date_ratio = detect_date_format(sample[:500])
    if date_ratio >= 0.95:
        return {"dtype": "datetime" if "H" in (fmt or "") else "date", "date_format": fmt, "parse_ratio": date_ratio}
    lowered = {v.lower() for v in sample}
    if lowered <= _BOOL and len(lowered) <= 4:
        return {"dtype": "boolean"}
    lengths = {len(v) for v in sample}
    if distinct_ratio >= 0.98 and len(lengths) <= 2 and not any(" " in v for v in sample[:500]):
        return {"dtype": "identifier"}
    patterns = Counter(pattern_of(v) for v in sample)
    top_pattern_share = patterns.most_common(1)[0][1] / len(sample)
    if distinct_ratio > 0.9 and top_pattern_share > 0.9:
        return {"dtype": "identifier"}
    if top_pattern_share > 0.95 and not any(" " in v for v in sample[:200]) and non_null.nunique() > 50:
        return {"dtype": "identifier"}
    if non_null.nunique() <= 100 or distinct_ratio < 0.05:
        return {"dtype": "categorical"}
    return {"dtype": "text"}


def profile_column(series: pd.Series) -> dict:
    total = len(series)
    nulls = int(series.isna().sum())
    non_null = series.dropna().astype(str)
    info = infer_type(series)
    vc = non_null.value_counts()
    top5 = [{"value": str(k), "count": int(v)} for k, v in vc.head(5).items()]
    pat_sample = non_null if len(non_null) <= 20000 else non_null.sample(20000, random_state=3)
    pat = Counter(pattern_of(v) for v in pat_sample)
    prof = {
        "dtype": info["dtype"],
        "records": total,
        "null_count": nulls,
        "null_pct": round(100 * nulls / total, 3) if total else 0.0,
        "distinct": int(vc.shape[0]),
        "distinct_ratio": round(vc.shape[0] / max(len(non_null), 1), 4),
        "top5": top5,
        "patterns": [{"pattern": p, "count": c} for p, c in pat.most_common(3)],
        "pattern_sample": int(len(pat_sample)),
        "min_length": int(non_null.str.len().min()) if len(non_null) else 0,
        "max_length": int(non_null.str.len().max()) if len(non_null) else 0,
    }
    if "date_format" in info:
        prof["date_format"] = info["date_format"]
        d = parse_dates(non_null, info["date_format"]).dropna()
        if len(d):
            prof["min"], prof["max"] = d.min().strftime("%Y-%m-%d"), d.max().strftime("%Y-%m-%d")
    if info["dtype"] in NUMERIC_TYPES:
        nums = to_number(non_null).dropna()
        if len(nums):
            prof.update({
                "min": float(nums.min()), "max": float(nums.max()), "mean": round(float(nums.mean()), 4),
                "std": round(float(nums.std(ddof=0)), 4), "sum": round(float(nums.sum()), 2),
                "p01": float(np.percentile(nums, 1)), "p99": float(np.percentile(nums, 99)),
                "negatives": int((nums < 0).sum()), "zeros": int((nums == 0).sum()),
            })
            decs = non_null.map(decimals_of)
            prof["max_decimals"] = int(decs.max())
            prof["typical_decimals"] = int(decs.mode().iloc[0]) if len(decs) else 0
    return prof


def profile_frame(df: pd.DataFrame) -> dict:
    return {"records": int(len(df)), "columns": {c: profile_column(df[c]) for c in df.columns}}


def schema_of(profile: dict) -> list[dict]:
    return [{"name": c, "dtype": p["dtype"]} for c, p in profile.get("columns", {}).items()]
