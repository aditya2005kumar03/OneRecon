"""Reconciliation engine (N sources, anchor = first source).

1. **Canonicalisation** - mapped fields renamed to mapping groups, typed
   (amounts -> float, dates -> ISO), linked keys translated through mapping
   files (with effective dating), optional transforms.
2. **Transactional reconciliation** - records matched on the key group(s)
   (e.g. TransactionID); presence, amount (tolerance), date (timing) and
   attribute comparisons; duplicates and fuzzy re-pairing of unmatched records.
3. **Monetary reconciliation** - totals per source (e.g. FA total = RR segments).
4. **Dimensional reconciliation** - roll-ups by dimension (e.g. account,
   entity, currency) with each variance explained by its contributing
   transaction-level breaks plus any unexplained residual.

Every break carries machine-readable *evidence* used by RCA, scoring and lineage.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from app.services.money import to_units, to_units_tolerance, units_to_decimal, units_to_float
from app.services.profiling import decimals_of, parse_dates
from app.services.validation import period_bounds

log = logging.getLogger(__name__)

MISSING_RECORD = "MISSING_RECORD"
DUPLICATE_RECORD = "DUPLICATE_RECORD"
DUPLICATE_KEY = "DUPLICATE_KEY"
UNEXPECTED_RECORD = "UNEXPECTED_RECORD"
KEY_MISMATCH = "KEY_MISMATCH"
AMOUNT_MISMATCH = "AMOUNT_MISMATCH"
TIMING_DIFFERENCE = "TIMING_DIFFERENCE"
ATTRIBUTE_MISMATCH = "ATTRIBUTE_MISMATCH"
MAPPING_BREAK = "MAPPING_BREAK"
DATA_QUALITY = "DATA_QUALITY"
ROLLUP_VARIANCE = "ROLLUP_VARIANCE"
TOTAL_VARIANCE = "TOTAL_VARIANCE"

CATEGORY_LABELS = {
    MISSING_RECORD: "Missing record", DUPLICATE_RECORD: "Duplicate posting", DUPLICATE_KEY: "Duplicate key",
    UNEXPECTED_RECORD: "Unexpected record", KEY_MISMATCH: "Key mismatch", AMOUNT_MISMATCH: "Amount mismatch",
    TIMING_DIFFERENCE: "Timing difference", ATTRIBUTE_MISMATCH: "Attribute mismatch",
    MAPPING_BREAK: "Mapping break", DATA_QUALITY: "Data quality", ROLLUP_VARIANCE: "Roll-up variance",
    TOTAL_VARIANCE: "Total variance",
}


@dataclass
class ReconSource:
    id: str
    name: str
    df: pd.DataFrame
    profile: dict


@dataclass
class ReconSettings:
    amount_abs_tolerance: float = 0.01
    amount_pct_tolerance: float = 0.1  # percent
    date_tolerance_days: int = 0
    aggregate_pct_tolerance: float = 0.1
    aggregate_abs_tolerance: float = 1.0
    fuzzy_date_window_days: int = 5
    extra_dimensions: list[str] = field(default_factory=list)  # group ids
    include_mapping_attributes: bool = True
    case_insensitive: bool = True
    period: str | None = None
    matching: dict = field(default_factory=dict)  # workflow "matching" block (app/services/matching.py)
    learned_links: dict = field(default_factory=dict)  # source id -> {source key: anchor key}


@dataclass
class ReconResult:
    breaks: list[dict]
    stats: dict
    canonical: dict[str, pd.DataFrame]
    matching: dict | None = None  # {"stats", "matches", "suggestions"} with source names


# ------------------------------------------------------------------ canonicalisation

def _group_kind(g: dict, sources: dict[str, ReconSource]) -> str:
    if g.get("role") == "reconcile":
        return "amount"
    dtypes = {sources[sid].profile["columns"].get(c, {}).get("dtype") for sid, c in g["members"].items() if sid in sources}
    if dtypes & {"date", "datetime"} and dtypes <= {"date", "datetime"}:
        return "date"
    return "text"


def _apply_transform(s: pd.Series, t: dict | None) -> pd.Series:
    if not t:
        return s
    out = s.astype(object)
    if t.get("trim", True):
        out = out.map(lambda v: v.strip() if isinstance(v, str) else v)
    if t.get("case") == "upper":
        out = out.map(lambda v: v.upper() if isinstance(v, str) else v)
    elif t.get("case") == "lower":
        out = out.map(lambda v: v.lower() if isinstance(v, str) else v)
    if t.get("regex_extract"):
        ex = out.astype(str).str.extract(t["regex_extract"], expand=False)
        out = ex.where(out.notna(), None)
    if t.get("strip_prefix"):
        p = t["strip_prefix"]
        out = out.map(lambda v: v[len(p):] if isinstance(v, str) and v.startswith(p) else v)
    if t.get("value_map"):
        vm = t["value_map"]
        out = out.map(lambda v: vm.get(v, v))
    return out


def canonicalise(src: ReconSource, groups: list[dict], kinds: dict[str, str], mapping_frames: dict,
                 anchor_sid: str, fx: dict | None = None, date_group: str | None = None) -> pd.DataFrame:
    df = src.df
    out = pd.DataFrame({"_row": np.arange(len(df))})
    for g in groups:
        col = g["members"].get(src.id)
        gid = g["id"]
        if not col or col not in df.columns:
            continue
        raw = _apply_transform(df[col].reset_index(drop=True), (g.get("transforms") or {}).get(src.id))
        out[f"{gid}__raw"] = raw.values
        kind = kinds[gid]
        if kind == "amount":
            # exact integer minor units (see app/services/money.py)
            scale = (g.get("transforms") or {}).get(src.id, {}).get("multiply")
            out[gid] = to_units(raw, scale)
            out[f"{gid}__dec"] = raw.map(decimals_of).values
        elif kind == "date":
            fmt = src.profile["columns"][col].get("date_format")
            d = parse_dates(raw, fmt)
            out[gid] = d.dt.strftime("%Y-%m-%d").where(d.notna(), None).values
        else:
            out[gid] = raw.map(lambda v: str(v).strip() if v is not None else None).values
    # linked keys through mapping files
    for g in groups:
        mf_info = g.get("mapping_file")
        gid = g["id"]
        if not mf_info or gid not in out.columns:
            continue
        mf = mapping_frames.get(str(mf_info.get("id")))
        if mf is None:
            continue
        cols = mf_info["columns"]
        canon_col = cols.get(anchor_sid) or next(iter(cols.values()))
        my_col = cols.get(src.id)
        if my_col is None:
            continue
        sub_cols = [my_col, canon_col] + [c for c in (mf_info.get("effective_from"), mf_info.get("effective_to")) if c]
        sub_cols += [a for a in mf_info.get("attributes", []) if a not in sub_cols]
        sub = mf[list(dict.fromkeys(sub_cols))].copy()
        sub["__k"] = sub[my_col].astype(str).str.strip().str.upper()
        left = pd.DataFrame({"_row": out["_row"], "__k": out[gid].astype(str).str.strip().str.upper()})
        if date_group and date_group in out.columns:
            left["__d"] = out[date_group]
        m = left.merge(sub, on="__k", how="left")
        ef, et = mf_info.get("effective_from"), mf_info.get("effective_to")
        if ef and et and "__d" in m.columns:
            valid = m[canon_col].notna() & ((m["__d"].isna()) | ((m[ef].isna() | (m[ef] <= m["__d"])) &
                                                                 (m[et].isna() | (m[et] >= m["__d"]))))
            m.loc[~valid, canon_col] = None
        m = m.sort_values(["_row", canon_col], na_position="last").drop_duplicates("_row")
        m = m.set_index("_row").reindex(out["_row"])
        out[f"{gid}__canon"] = m[canon_col].values
        out[f"{gid}__mapped"] = m[canon_col].notna().values
        for a in mf_info.get("attributes", []):
            out[f"{gid}__attr__{a}"] = m[a].values
    # optional FX normalisation of amounts into a base currency
    if fx and fx.get("rates") and fx.get("currency_group") in out.columns:
        rates = fx["rates"]
        for g in groups:
            if kinds[g["id"]] == "amount" and g["id"] in out.columns:
                r = out[fx["currency_group"]].map(lambda c: rates.get(str(c).upper()) if c else None).astype(float)
                out[f"{g['id']}__base"] = out[g["id"]] * r
    return out


# ------------------------------------------------------------------ helpers

def _amount_signature(ref: float, val: float, dec: int) -> tuple[str, dict]:
    """ref/val are exact integer minor units."""
    ev: dict = {}
    if pd.isna(val) or pd.isna(ref):
        return "Non-numeric or missing amount", ev
    diff = val - ref
    ev["difference"] = units_to_float(diff)
    ev["difference_exact"] = str(units_to_decimal(diff))
    if ref:
        ev["ratio"] = round(float(val / ref), 6)
        ev["pct"] = round(float(diff / abs(ref) * 100), 4)
    ev["decimals"] = int(dec)
    if val == 0 and ref != 0:
        return "Zero amount", ev
    if ref != 0 and val + ref == 0:
        return "Sign reversal", ev
    if val < 0 <= ref:
        return "Negative amount", ev
    if ref and (abs(val / ref) >= 10 or abs(val / ref) <= 0.1):
        r = abs(val / ref)
        lg = np.log10(r)
        if abs(lg - round(lg)) < 0.01:
            ev["power_of_ten"] = int(round(lg))
            return "Decimal shift", ev
        return "Magnitude error", ev
    if dec > 2:
        return "Precision anomaly", ev
    if ref and abs(diff / ref) <= 0.10:
        return "Minor variance", ev
    return "Major variance", ev


def _month(d: str | None) -> str | None:
    return d[:7] if isinstance(d, str) and len(d) >= 7 else None


def _rec(frame: pd.DataFrame, i: int, groups: list[dict], names: dict) -> dict:
    row = frame.iloc[i]
    return {names[g["id"]]: (None if pd.isna(row.get(f"{g['id']}__raw")) else row.get(f"{g['id']}__raw"))
            for g in groups if f"{g['id']}__raw" in frame.columns}


# ------------------------------------------------------------------ main

def reconcile(sources: list[ReconSource], mapping: dict, settings: ReconSettings,
              mapping_frames: dict | None = None, fx: dict | None = None) -> ReconResult:
    if len(sources) < 2:
        raise ValueError("At least two sources are required")
    mapping_frames = mapping_frames or {}
    by_id = {s.id: s for s in sources}
    anchor = sources[0]
    groups = [g for g in mapping.get("groups", []) if len([m for m in g.get("members", {}) if m in by_id]) >= 2]
    if not groups:
        raise ValueError("No mapped fields - complete the field mapping first")
    for g in groups:
        if g.get("requires_mapping_file") and not g.get("mapping_file"):
            raise ValueError(f"Field group '{g['name']}' needs a mapping file before reconciliation")
    names = {g["id"]: g["name"] for g in groups}
    kinds = {g["id"]: _group_kind(g, by_id) for g in groups}
    key_groups = [g["id"] for g in groups if g.get("role") == "key"]
    amount_groups = [g["id"] for g in groups if g.get("role") == "reconcile"]
    dim_groups = [g["id"] for g in groups if g.get("role") == "dimension"]
    compare_groups = [g["id"] for g in groups if g.get("role") == "compare"]
    date_group = next((gid for gid in compare_groups + key_groups if kinds[gid] == "date"), None)
    currency_group = next((g["id"] for g in groups if "curr" in g["name"].lower() or "ccy" in g["name"].lower()), None)
    if fx is not None:
        fx = {**fx, "currency_group": currency_group}

    canon = {s.id: canonicalise(s, groups, kinds, mapping_frames, anchor.id, fx, date_group) for s in sources}
    breaks: list[dict] = []
    tol_abs = to_units_tolerance(settings.amount_abs_tolerance)  # minor units
    tol_pct = settings.amount_pct_tolerance / 100.0

    def dim_value(frame: pd.DataFrame, i: int, gid: str):
        col = f"{gid}__canon" if f"{gid}__canon" in frame.columns else gid
        v = frame.iloc[i].get(col) if col in frame.columns else None
        if (v is None or pd.isna(v)) and gid in frame.columns:
            raw = frame.iloc[i].get(gid)
            return None if raw is None or pd.isna(raw) else str(raw)
        return v

    primary_dim = dim_groups[0] if dim_groups else None

    def account_of(sid: str, i: int):
        return dim_value(canon[sid], i, primary_dim) if primary_dim else None

    def add(level, category, sub, key, field_name, present, deviating, values, rows, evidence, impact=0.0,
            difference=None, difference_pct=None, account=None, dimension="", currency=None):
        """impact / difference are exact integer minor units; converted once here."""
        impact_units = 0.0 if impact is None or (isinstance(impact, float) and np.isnan(impact)) else float(impact)
        diff_dec = units_to_decimal(difference) if difference is not None else None
        breaks.append({
            "level": level, "category": category, "sub_category": sub, "key": str(key), "field": field_name,
            "sources": present, "deviating_source": deviating, "values": values, "rows": rows,
            "evidence": evidence, "impact_units": impact_units, "impact": units_to_float(impact_units) or 0.0,
            "difference": str(diff_dec) if diff_dec is not None else None,
            "difference_pct": difference_pct, "account": account, "dimension": dimension, "currency": currency,
        })

    stats: dict = {"sources": {}, "anchor": anchor.name,
                   "settings": {k: v for k, v in settings.__dict__.items() if k != "learned_links"}}
    for s in sources:
        f = canon[s.id]
        st = {"records": int(len(f))}
        for gid in amount_groups:
            if gid in f.columns:
                st[f"total_{names[gid]}"] = units_to_float(np.nansum(f[gid].values))
        stats["sources"][s.name] = st

    # ============================================================== transactional
    key_stats = {}
    matching_out = None
    if key_groups:
        wide_parts = []
        dedup: dict[str, pd.DataFrame] = {}
        held_null: dict[str, pd.DataFrame] = {}
        key_label = "+".join(names[k] for k in key_groups)
        for s in sources:
            f = canon[s.id]
            if not all(k in f.columns for k in key_groups):
                continue
            key = f[key_groups[0]].astype(object)
            for k in key_groups[1:]:
                key = key.astype(str) + "|" + f[k].astype(str)
            nullkey = key.isna() | key.astype(str).str.strip().isin(["", "nan", "None"])
            f = f.assign(_key=key.where(~nullkey, np.nan).values)
            held_null[s.id] = f[nullkey.values]  # reported after key resolution (a match may fill the key)
            f = f[~nullkey.values]
            dup = f["_key"].duplicated(keep="first")
            for i in np.flatnonzero(dup.values):
                k = f.iloc[i]["_key"]
                first_i = int(np.flatnonzero((f["_key"] == k).values)[0])
                add("transaction", DUPLICATE_KEY, f"Duplicate key in {s.name}", k, key_label,
                    [s.name], s.name, {s.name: _rec(f, i, groups, names), f"{s.name} (first)": _rec(f, first_i, groups, names)},
                    {s.name: int(f.iloc[i]["_row"])}, {"first_row": int(f.iloc[first_i]["_row"])},
                    impact=float(f.iloc[i][amount_groups[0]]) if amount_groups and amount_groups[0] in f.columns else 0.0,
                    account=account_of(s.id, int(f.iloc[i]["_row"])))
            f = f[~dup]
            dedup[s.id] = f

        # ---- multi-pass key resolution (app/services/matching.py): re-key records whose key is broken
        if anchor.id in dedup and len(dedup) >= 2:
            matching_out = _resolve(anchor, sources, dedup, held_null, groups, names, kinds, primary_dim,
                                    amount_groups, date_group, currency_group, settings, tol_abs)
            stats["matching"] = matching_out["stats"]

        for s in sources:
            if s.id not in held_null:
                continue
            f = held_null[s.id]
            for i in range(len(f)):
                add("transaction", DATA_QUALITY, "Null match key", f"{s.name}#row{int(f.iloc[i]['_row'])}",
                    key_label, [s.name], s.name, {s.name: _rec(f, i, groups, names)},
                    {s.name: int(f.iloc[i]["_row"])}, {"reason": "match key is empty"})
        for s in sources:
            if s.id in dedup:
                wide_parts.append(dedup[s.id].set_index("_key").add_prefix(f"{s.id}::"))
        wide = pd.concat(wide_parts, axis=1, join="outer")
        present = pd.DataFrame({s.id: wide[f"{s.id}::_row"].notna() for s in sources if s.id in dedup})
        sids = list(present.columns)
        n_present = present.sum(axis=1)
        all_present = n_present == len(sids)

        # content-duplicate detection (same content, different key) inside each source
        content_cols = [g for g in amount_groups + compare_groups + dim_groups]
        twins: dict[tuple[str, str], str] = {}
        for sid in sids:
            f = dedup[sid]
            cols = [c for c in content_cols if c in f.columns]
            if len(cols) < 2:
                continue
            h = pd.util.hash_pandas_object(f[cols].astype(str), index=False)
            f2 = pd.DataFrame({"k": f["_key"].values, "h": h.values})
            dups = f2[f2.duplicated("h", keep=False)]
            for _, grp in dups.groupby("h"):
                keys = list(grp["k"])
                for k in keys:
                    others = [o for o in keys if o != k]
                    twins[(sid, k)] = others[0]

        # ---- presence breaks
        anchor_present = present[anchor.id] if anchor.id in present else pd.Series(False, index=present.index)
        missing_idx = present.index[~all_present]
        amount_gid = amount_groups[0] if amount_groups else None
        date_gid = date_group
        for k in missing_idx:
            pres = [s for s in sids if present.at[k, s]]
            miss = [s for s in sids if not present.at[k, s]]
            pres_names = [by_id[s].name for s in pres]
            miss_names = [by_id[s].name for s in miss]
            vals, rows = {}, {}
            ref_sid = pres[0]
            for s in pres:
                ri = int(wide.at[k, f"{s}::_row"])
                vals[by_id[s].name] = _rec(canon[s], ri, groups, names)
                rows[by_id[s].name] = ri
            ri0 = rows[by_id[ref_sid].name]
            amt = float(canon[ref_sid].iloc[ri0][amount_gid]) if amount_gid and amount_gid in canon[ref_sid].columns else 0.0
            amt = 0.0 if np.isnan(amt) else amt  # minor units
            acct = account_of(ref_sid, ri0)
            d = canon[ref_sid].iloc[ri0].get(date_gid) if date_gid else None
            ev = {"present_in": pres_names, "missing_in": miss_names, "amount": units_to_float(amt),
                  "amount_units": amt, "date": d}
            if d and settings.period:
                ps, pe = period_bounds(settings.period)
                if ps is not None:
                    ev["near_period_end"] = bool(pd.Timestamp(d) >= pe - pd.Timedelta(days=2))
            if anchor_present.get(k, False):
                sub = (f"Missing in {', '.join(miss_names)}" if len(pres) > 1
                       else f"Only in {anchor.name} - not propagated to {', '.join(miss_names)}")
                add("transaction", MISSING_RECORD, sub, k, "record", pres_names, ", ".join(miss_names), vals, rows, ev,
                    impact=-amt, account=acct)
            else:
                twin = next((twins.get((s, k)) for s in pres if twins.get((s, k))), None)
                if twin is not None:
                    ev["twin_key"] = twin
                    ev["twin_in_anchor"] = bool(twin in present.index and anchor_present.get(twin, False))
                    add("transaction", DUPLICATE_RECORD, f"Duplicate posting in {', '.join(pres_names)}", k, "record",
                        pres_names, ", ".join(pres_names), vals, rows, ev, impact=amt, account=acct)
                else:
                    add("transaction", UNEXPECTED_RECORD, f"Only in {', '.join(pres_names)} - no {anchor.name} counterpart",
                        k, "record", pres_names, ", ".join(pres_names), vals, rows, ev, impact=amt, account=acct)

        # ---- fuzzy re-pairing: unexpected record that resembles a missing record
        unexpected = [b for b in breaks if b["category"] == UNEXPECTED_RECORD]
        missing = [b for b in breaks if b["category"] == MISSING_RECORD]
        if unexpected and missing and amount_gid:
            idx: dict[tuple, list[dict]] = {}
            for b in missing:
                idx.setdefault((b["account"], b["evidence"]["amount_units"]), []).append(b)
            for b in unexpected:
                cands = idx.get((b["account"], b["evidence"]["amount_units"]), [])
                for c in cands:
                    if b["deviating_source"] in c["deviating_source"]:
                        d1, d2 = b["evidence"].get("date"), c["evidence"].get("date")
                        if d1 and d2 and abs((pd.Timestamp(d1) - pd.Timestamp(d2)).days) <= settings.fuzzy_date_window_days:
                            b["category"] = KEY_MISMATCH
                            b["sub_category"] = f"Same transaction under different key in {b['deviating_source']}"
                            b["evidence"]["candidate_key"] = c["key"]
                            c["evidence"]["candidate_key"] = b["key"]
                            break

        if matching_out and matching_out["suggestions"]:
            _attach_suggestions(breaks, matching_out["suggestions"])

        # ---- matched comparisons
        cmp_idx = present.index[n_present >= 2]
        sub_wide = wide.loc[cmp_idx]
        pres_sub = present.loc[cmp_idx]

        def values_for(gid: str) -> pd.DataFrame:
            return pd.DataFrame({s: sub_wide.get(f"{s}::{gid}") for s in sids if f"{s}::{gid}" in sub_wide.columns})

        for gid in amount_groups:
            V = values_for(gid)
            if V.shape[1] < 2:
                continue
            arr = V.to_numpy(dtype=float)
            ref = arr[:, 0].copy()  # anchor
            if anchor.id not in V.columns:
                ref = np.nanmedian(arr, axis=1)
            # majority: if anchor disagrees with all others which agree with each other, others are reference
            if arr.shape[1] >= 3:
                others = arr[:, 1:]
                agree_others = np.nanmax(others, axis=1) - np.nanmin(others, axis=1) <= tol_abs
                # the others agree, so use the first available one (keeps exact integer units)
                first_idx = np.argmax(~np.isnan(others), axis=1)
                other_ref = others[np.arange(len(others)), first_idx]
                anchor_off = np.abs(arr[:, 0] - other_ref) > np.maximum(tol_abs, np.ceil(tol_pct * np.abs(other_ref)))
                flip = agree_others & anchor_off & (np.sum(~np.isnan(others), axis=1) >= 2)
                ref = np.where(flip, other_ref, ref)
            else:
                flip = np.zeros(len(ref), dtype=bool)
            tol = np.maximum(tol_abs, np.ceil(tol_pct * np.abs(ref)))  # minor units
            for j, s in enumerate(V.columns):
                col = arr[:, j]
                presm = pres_sub[s].values
                bad = presm & ((np.abs(col - ref) > tol) | (np.isnan(col) != np.isnan(ref)))
                for i in np.flatnonzero(bad):
                    if np.isnan(ref[i]) and np.isnan(col[i]):
                        continue
                    k = cmp_idx[i]
                    if j == 0 and not flip[i] and anchor.id in V.columns:
                        continue
                    ri = int(sub_wide.iloc[i][f"{s}::_row"])
                    dec = int(sub_wide.iloc[i].get(f"{s}::{gid}__dec") or 0)
                    sig, ev = _amount_signature(ref[i], col[i], dec)
                    vals, rows = {}, {}
                    for s2 in V.columns:
                        if pres_sub.at[k, s2]:
                            vals[by_id[s2].name] = sub_wide.iloc[i].get(f"{s2}::{gid}__raw")
                            rows[by_id[s2].name] = int(sub_wide.iloc[i][f"{s2}::_row"])
                    ev["reference"] = "majority" if flip[i] else anchor.name
                    ev["agreeing_sources"] = [by_id[s2].name for s2 in V.columns
                                              if s2 != s and pres_sub.at[k, s2] and abs(arr[i, list(V.columns).index(s2)] - ref[i]) <= tol[i]]
                    cur = sub_wide.iloc[i].get(f"{s}::{currency_group}") if currency_group else None
                    ev["currency"] = cur
                    add("transaction", AMOUNT_MISMATCH, sig, k, names[gid],
                        [by_id[x].name for x in V.columns if pres_sub.at[k, x]], by_id[s].name, vals, rows, ev,
                        impact=float(col[i] - ref[i]) if not (np.isnan(col[i]) or np.isnan(ref[i])) else float(np.nan_to_num(ref[i])),
                        difference=(col[i] - ref[i]) if not (np.isnan(col[i]) or np.isnan(ref[i])) else None,
                        difference_pct=ev.get("pct"), account=account_of(s, ri),
                        currency=cur)

        for gid in compare_groups + dim_groups + [g for g in key_groups if kinds[g] == "date"]:
            canon_col = f"{gid}__canon" if any(f"{s}::{gid}__canon" in sub_wide.columns for s in sids) else gid
            V = pd.DataFrame({s: sub_wide.get(f"{s}::{canon_col}") for s in sids if f"{s}::{canon_col}" in sub_wide.columns})
            if V.shape[1] < 2:
                continue
            is_dim = gid in dim_groups
            refcol = V.columns[0]
            refv = V[refcol]
            for s in V.columns:
                if s == refcol and not is_dim:
                    continue
                cur = V[s]
                both = pres_sub[s] & pres_sub[refcol]
                if kinds[gid] == "date":
                    dr = pd.to_datetime(refv, errors="coerce")
                    dc = pd.to_datetime(cur, errors="coerce")
                    days = (dc - dr).dt.days
                    bad = both & (days.abs() > settings.date_tolerance_days)
                elif is_dim:
                    mapped_col = f"{s}::{gid}__mapped"
                    unmapped = both & (~sub_wide[mapped_col].astype(bool) if mapped_col in sub_wide.columns else False)
                    if s == refcol:
                        bad = unmapped
                    else:
                        a = refv.astype(str).str.upper()
                        b = cur.astype(str).str.upper()
                        bad = both & ((a != b) | unmapped)
                else:
                    a = refv.astype(str).str.strip()
                    b = cur.astype(str).str.strip()
                    if settings.case_insensitive:
                        a, b = a.str.upper(), b.str.upper()
                    bad = both & (a != b) & ~(refv.isna() & cur.isna())
                for k in V.index[bad.fillna(False).values]:
                    i = sub_wide.index.get_loc(k)
                    ri = int(sub_wide.iloc[i][f"{s}::_row"])
                    vals = {by_id[x].name: sub_wide.iloc[i].get(f"{x}::{gid}__raw") for x in V.columns if pres_sub.at[k, x]}
                    rows = {by_id[x].name: int(sub_wide.iloc[i][f"{x}::_row"]) for x in V.columns if pres_sub.at[k, x]}
                    ev = {"reference": by_id[refcol].name, "reference_value": refv.at[k], "value": cur.at[k]}
                    if kinds[gid] == "date":
                        dd = int((pd.Timestamp(cur.at[k]) - pd.Timestamp(refv.at[k])).days) if cur.at[k] and refv.at[k] else None
                        ev["days"] = dd
                        cross = _month(cur.at[k]) != _month(refv.at[k])
                        ev["cross_period"] = cross
                        sub = "Cross-period (cut-off)" if cross else ("Booked later" if (dd or 0) > 0 else "Booked earlier")
                        cat = TIMING_DIFFERENCE
                    elif is_dim:
                        mapped_col = f"{s}::{gid}__mapped"
                        is_unmapped = mapped_col in sub_wide.columns and not bool(sub_wide.iloc[i][mapped_col])
                        ref_mapped_col = f"{refcol}::{gid}__mapped"
                        ref_unmapped = ref_mapped_col in sub_wide.columns and not bool(sub_wide.iloc[i][ref_mapped_col])
                        ev["unmapped_in"] = [by_id[x].name for x in V.columns
                                             if f"{x}::{gid}__mapped" in sub_wide.columns and pres_sub.at[k, x]
                                             and not bool(sub_wide.iloc[i][f"{x}::{gid}__mapped"])]
                        ev["canonical"] = {by_id[x].name: V.at[k, x] for x in V.columns if pres_sub.at[k, x]}
                        if s == refcol:
                            if not is_unmapped:
                                continue
                            sub = f"{by_id[s].name} key not in mapping file"
                        elif ref_unmapped and not is_unmapped:
                            continue  # reported once on the anchor
                        else:
                            sub = (f"{by_id[s].name} key not in mapping file" if is_unmapped
                                   else f"{by_id[s].name} maps to a different {names[gid]}")
                        cat = MAPPING_BREAK
                    else:
                        sub = f"{names[gid]} mismatch"
                        cat = ATTRIBUTE_MISMATCH
                    amt = float(sub_wide.iloc[i].get(f"{refcol}::{amount_gid}") or 0) if amount_gid else 0.0
                    amt = 0.0 if np.isnan(amt) else amt
                    ev["amount"] = units_to_float(amt)
                    ev["amount_units"] = amt
                    add("transaction", cat, sub, k, names[gid], list(vals), by_id[s].name, vals, rows, ev,
                        impact=0.0, account=account_of(refcol, int(sub_wide.iloc[i][f"{refcol}::_row"])) if primary_dim else None)

        txn_break_keys = {b["key"] for b in breaks if b["level"] == "transaction"}
        fully = [k for k in present.index[all_present] if str(k) not in txn_break_keys]
        key_stats = {"keys_total": int(len(present)), "keys_in_all_sources": int(all_present.sum()),
                     "keys_fully_reconciled": int(len(fully)),
                     "keys_with_breaks": int(len(txn_break_keys)),
                     "pct_reconciled": round(100.0 * len(fully) / max(len(present), 1), 2)}
        for s in sids:
            key_stats.setdefault("present", {})[by_id[s].name] = int(present[s].sum())
    stats["transactional"] = key_stats

    # ============================================================== monetary (totals)
    # all sums/differences below are exact integer minor units
    agg_abs_units = to_units_tolerance(settings.aggregate_abs_tolerance)
    agg_pct = settings.aggregate_pct_tolerance / 100.0
    totals = {}
    for gid in amount_groups:
        tot = {s.name: float(np.nansum(canon[s.id][gid].values)) for s in sources if gid in canon[s.id].columns}
        totals[names[gid]] = tot
        a = tot.get(anchor.name)
        if a is None:
            continue
        for sname, v in tot.items():
            if sname == anchor.name:
                continue
            diff = v - a
            tol = max(agg_abs_units, float(np.ceil(agg_pct * abs(a))))
            if abs(diff) > tol:
                contrib = _contributions(breaks, sname, None)
                add("aggregate", TOTAL_VARIANCE, f"{sname} total differs from {anchor.name}", f"TOTAL:{names[gid]}",
                    names[gid], [anchor.name, sname], sname,
                    {anchor.name: units_to_float(a), sname: units_to_float(v)}, {},
                    {"reference": anchor.name, "variance": units_to_float(diff), "variance_exact": str(units_to_decimal(diff)),
                     "explained": contrib, "residual": units_to_float(diff - contrib["total_units"]),
                     "tolerance": units_to_float(tol)},
                    impact=diff, difference=diff, difference_pct=round(diff / a * 100, 4) if a else None,
                    dimension="TOTAL")
    stats["totals"] = {k: {s: units_to_float(v) for s, v in t.items()} for k, t in totals.items()}
    stats["totals_exact"] = {k: {s: str(units_to_decimal(v)) for s, v in t.items()} for k, t in totals.items()}

    # ============================================================== dimensional (roll-ups)
    dims: list[tuple[str, str, str]] = []  # (label, group id, column suffix)
    for gid in dim_groups:
        dims.append((names[gid], gid, "__canon" if any(f"{gid}__canon" in canon[s.id].columns for s in sources) else ""))
        if settings.include_mapping_attributes:
            g = next(x for x in groups if x["id"] == gid)
            for a in (g.get("mapping_file") or {}).get("attributes", []):
                dims.append((a.capitalize(), gid, f"__attr__{a}"))
    for gid in settings.extra_dimensions:
        if gid in names and gid not in dim_groups:
            dims.append((names[gid], gid, ""))
    rollup_stats = {}
    for gid_amt in amount_groups:
        for label, gid, suffix in dims:
            sums = {}
            for s in sources:
                f = canon[s.id]
                col = f"{gid}{suffix}"
                if col not in f.columns or gid_amt not in f.columns:
                    continue
                keyser = f[col].where(f[col].notna(), None)
                if suffix == "__canon":
                    raw = f[gid].astype(object)
                    if s.id == anchor.id:
                        keyser = keyser.where(keyser.notna(), raw)  # anchor's own value is authoritative
                    else:
                        keyser = keyser.where(keyser.notna(), raw.map(lambda v: f"UNMAPPED:{v}"))
                sums[s.name] = f.groupby(keyser.fillna("UNMAPPED"))[gid_amt].sum()
            if anchor.name not in sums or len(sums) < 2:
                continue
            table = pd.DataFrame(sums).fillna(0.0)
            n_breaks = 0
            for sname in table.columns:
                if sname == anchor.name:
                    continue
                diff = table[sname] - table[anchor.name]
                tol = np.maximum(agg_abs_units, np.ceil(agg_pct * table[anchor.name].abs()))
                for dv in table.index[(diff.abs() > tol).values]:
                    d = float(diff.at[dv])
                    acct_filter = dv if label == names.get(gid) else None
                    if acct_filter is not None:
                        contrib = _contributions(breaks, sname, acct_filter)
                    elif len(table) == 1:
                        contrib = _contributions(breaks, sname, None)  # single hierarchy node = whole source
                    else:
                        contrib = {"total": 0.0, "total_units": 0.0, "items": [], "count": 0}
                    residual_units = d - contrib["total_units"]
                    explained = contrib["count"] > 0 and abs(residual_units) <= max(agg_abs_units, abs(d) * 0.01)
                    sub = (f"Explained by {contrib['count']} transaction break(s)" if explained
                           else f"{sname} {label} total differs from {anchor.name}")
                    a_val = float(table.at[dv, anchor.name])
                    add("dimension", ROLLUP_VARIANCE, sub, f"{label}:{dv}", names[gid_amt], [anchor.name, sname], sname,
                        {anchor.name: units_to_float(a_val), sname: units_to_float(float(table.at[dv, sname]))},
                        {}, {"dimension": label, "dimension_value": str(dv), "variance": units_to_float(d),
                             "explained": contrib, "residual": units_to_float(residual_units),
                             "fully_explained": bool(explained)},
                        impact=d, difference=d, difference_pct=round(d / a_val * 100, 4) if a_val else None,
                        account=str(dv) if label == names.get(gid) else None, dimension=label)
                    n_breaks += 1
            rollup_stats[f"{label}/{names[gid_amt]}"] = {"members": int(len(table)), "breaks": n_breaks}
    stats["dimensional"] = rollup_stats

    by_cat: dict[str, int] = {}
    by_src: dict[str, int] = {}
    by_level: dict[str, int] = {}
    for b in breaks:
        by_cat[b["category"]] = by_cat.get(b["category"], 0) + 1
        by_level[b["level"]] = by_level.get(b["level"], 0) + 1
        for s in str(b["deviating_source"] or "").split(", "):
            if s:
                by_src[s] = by_src.get(s, 0) + 1
    stats["breaks"] = {"total": len(breaks), "by_category": by_cat, "by_source": by_src, "by_level": by_level}
    return ReconResult(breaks=breaks, stats=stats, canonical=canon, matching=matching_out)


def _contributions(breaks: list[dict], source_name: str, account) -> dict:
    """Exact sum (minor units) of signed transaction-level impacts for a source (optionally one account)."""
    items, total = [], 0.0
    for b in breaks:
        if b["level"] != "transaction" or b["category"] in (TIMING_DIFFERENCE, ATTRIBUTE_MISMATCH, DATA_QUALITY):
            continue
        devs = str(b["deviating_source"] or "").split(", ")
        if b["category"] == MAPPING_BREAK:
            if source_name not in b["sources"]:
                continue
        elif source_name not in devs:
            continue
        if account is not None and str(b.get("account")) != str(account):
            if b["category"] != MAPPING_BREAK:
                continue
        impact = b["impact_units"]
        if b["category"] == MAPPING_BREAK:
            canon = b["evidence"].get("canonical", {})
            amt = b["evidence"].get("amount_units", 0.0)
            if account is None:
                continue
            anchor_val = b.get("account")
            src_val = canon.get(source_name)
            if str(src_val) == str(account) and str(anchor_val) != str(account):
                impact = amt
            elif str(anchor_val) == str(account) and str(src_val) != str(account):
                impact = -amt
            else:
                continue
        total += impact
        items.append({"key": b["key"], "category": b["category"], "sub_category": b["sub_category"],
                      "impact": units_to_float(impact)})
    return {"total": units_to_float(total), "total_units": total, "items": items[:50], "count": len(items)}


# ------------------------------------------------------------------ multi-pass key resolution glue

def _group_named(groups: list[dict], *words: str) -> str | None:
    for g in groups:
        n = g["name"].lower()
        if any(w in n for w in words):
            return g["id"]
    return None


def _resolve(anchor: ReconSource, sources: list[ReconSource], dedup: dict, held_null: dict, groups, names, kinds,
             primary_dim, amount_groups, date_group, currency_group, settings: ReconSettings, tol_abs) -> dict:
    """Run app.services.matching.resolve_keys and rewrite dedup / held_null in place through its key maps."""
    from app.services.matching import MatchConfig, MatchFields, resolve_keys
    cfg = MatchConfig.from_workflow(settings.matching, amount_abs_tol_units=tol_abs)
    country = _group_named(groups, "country", "cty")
    desc = _group_named(groups, "desc", "narrative", "memo")
    text_ok = lambda gid: gid if gid and kinds.get(gid) == "text" else None  # noqa: E731
    fields = MatchFields(account="_acct" if primary_dim else None,
                         amount=amount_groups[0] if amount_groups else None, date=date_group,
                         currency=currency_group, country=text_ok(country), description=text_ok(desc))
    cols = [c for c in (fields.amount, fields.date, fields.currency, fields.country, fields.description) if c]
    frames = {}
    for sid, f in dedup.items():
        both = pd.concat([f, held_null.get(sid, f.iloc[:0])], ignore_index=True)
        fr = both[["_key", "_row"] + [c for c in cols if c in both.columns]].copy()
        if primary_dim:
            canon_col = f"{primary_dim}__canon"
            acct = both[canon_col] if canon_col in both.columns else both.get(primary_dim)
            if acct is not None and sid == anchor.id and primary_dim in both.columns:
                acct = acct.where(acct.notna(), both[primary_dim])  # the anchor's own account is authoritative
            fr["_acct"] = acct.values if acct is not None else None
        frames[sid] = fr
    res = resolve_keys(anchor.id, frames, fields, cfg, settings.learned_links)
    for sid, kmap in res.key_maps.items():
        if not kmap:
            continue
        f = dedup[sid]
        dedup[sid] = f.assign(_key=f["_key"].map(lambda k: kmap.get(k, k)).values)
        nulls = held_null.get(sid)
        if nulls is not None and len(nulls):
            rk = ("#row" + nulls["_row"].astype(int).astype(str)).map(kmap)
            got = rk.notna().values
            if got.any():
                dedup[sid] = pd.concat([dedup[sid], nulls[got].assign(_key=rk[got].values)])
                held_null[sid] = nulls[~got]
    by_id = {s.id: s.name for s in sources}
    return {
        "stats": {"anchor": anchor.name, "config": cfg.as_settings(),
                  "sources": {by_id[sid]: st for sid, st in res.stats.items()},
                  "matched": len(res.matches), "suggested": len(res.suggestions)},
        "matches": [{"source": by_id[m.source], "source_key": m.source_key, "anchor_key": m.anchor_key,
                     "pass": m.pass_, "score": m.score, "explanation": m.explanation} for m in res.matches],
        "suggestions": [{"source": by_id[x.source], "source_key": x.source_key, "anchor_key": x.anchor_key,
                         "probability": x.probability, "fields": x.fields} for x in res.suggestions],
    }


def _attach_suggestions(breaks: list[dict], suggestions: list[dict]) -> None:
    """Put each suggestion on both sides' breaks: the anchor record's MISSING break and the source record's
    UNEXPECTED / DUPLICATE / KEY_MISMATCH / null-key break. The highest probability wins if several apply."""
    side_a: dict[str, list[dict]] = {}
    side_s: dict[str, list[dict]] = {}
    for b in breaks:
        if b["level"] != "transaction":
            continue
        if b["category"] == MISSING_RECORD:
            side_a.setdefault(str(b["key"]), []).append(b)
        elif b["category"] in (UNEXPECTED_RECORD, DUPLICATE_RECORD, KEY_MISMATCH, DATA_QUALITY):
            side_s.setdefault(str(b["key"]), []).append(b)

    def put(b, sug):
        cur = b["evidence"].get("suggested_match")
        if cur is None or sug["probability"] > cur["probability"]:
            b["evidence"]["suggested_match"] = sug

    for x in suggestions:
        common = {"source": x["source"], "probability": x["probability"], "fields": x["fields"]}
        for b in side_a.get(x["anchor_key"], []):
            if x["source"] in str(b["deviating_source"]).split(", "):
                put(b, {**common, "side": "anchor", "anchor_key": x["anchor_key"], "candidate_key": x["source_key"]})
        skey = f"{x['source']}{x['source_key']}" if x["source_key"].startswith("#row") else x["source_key"]
        for b in side_s.get(skey, []):
            if b["deviating_source"] == x["source"] or x["source"] in b["sources"]:
                put(b, {**common, "side": "source", "source_key": x["source_key"], "candidate_key": x["anchor_key"]})
