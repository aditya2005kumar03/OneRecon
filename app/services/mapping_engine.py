"""AI-driven field mapping across N ingested sources.

For every pair of fields in different sources the engine computes:

* **label similarity** (NLP: synonym lexicon + character n-gram TF-IDF)
* **data match** - share of distinct values in common after type-aware
  normalisation (numbers to 2 dp, dates to ISO, text upper-cased)
* **linked-key signal** - identifiers whose formats differ but whose numeric
  core matches (``ACC3038`` vs ``CUS-003038``) -> linked, needs a mapping file
* **type compatibility** and **learned feedback** from previous user mappings

Fields are chained source by source (``FA:Treasury Date -> MA:TransactionDate
-> RR:ValueDate``) with an optimal one-to-one assignment (Hungarian algorithm).

Classification (thresholds configurable):

* ``common``    exact label match or >= 95 % data match  (green)
* ``potential`` 75-95 % data match or strong label similarity (light green)
* ``uncommon``  no reliable match (red); *linked* uncommon groups demand a mapping file
* role ``reconcile`` marks the numeric amount fields to reconcile (yellow)
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment

from app.services.nlp import name_similarity, source_prefix_tokens
from app.services.profiling import NUMERIC_TYPES, parse_dates, to_number

TEXTUAL = {"identifier", "categorical", "text", "boolean"}
DATES = {"date", "datetime"}
SAMPLE_DISTINCT = 25_000


@dataclass
class SourceView:
    id: int
    name: str
    profile: dict
    df: pd.DataFrame


def _type_family(dtype: str) -> str:
    if dtype in NUMERIC_TYPES:
        return "numeric"
    if dtype in DATES:
        return "date"
    return "text"


def type_compatible(a: str, b: str) -> bool:
    fa, fb = _type_family(a), _type_family(b)
    if fa == fb:
        return True
    # identifiers can be numeric-looking in one system and text in another
    return {a, b} <= {"identifier", "integer", "categorical"}


def normalised_values(series: pd.Series, prof: dict) -> set[str]:
    s = series.dropna()
    if len(s) == 0:
        return set()
    uniq = pd.Series(s.unique())
    if len(uniq) > SAMPLE_DISTINCT:
        uniq = uniq.sample(SAMPLE_DISTINCT, random_state=1)
    fam = _type_family(prof["dtype"])
    if fam == "numeric":
        nums = to_number(uniq).dropna()
        return {f"{v:.2f}" for v in nums}
    if fam == "date":
        d = parse_dates(uniq, prof.get("date_format")).dropna()
        return set(d.dt.strftime("%Y-%m-%d"))
    return {str(v).strip().upper() for v in uniq}


_DIGITS = re.compile(r"\d+")


def digit_signature(values: set[str]) -> set[int]:
    out = set()
    for v in values:
        groups = _DIGITS.findall(v)
        if len(groups) == 1:
            out.add(int(groups[0]))
    return out


def _dominant_pattern(prof: dict) -> tuple[str | None, float]:
    pats = prof.get("patterns") or []
    if not pats:
        return None, 0.0
    denom = prof.get("pattern_sample") or max(prof["records"] - prof["null_count"], 1)
    return pats[0]["pattern"], pats[0]["count"] / max(denom, 1)


def overlap(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


class _Ctx:
    def __init__(self, sources: list[SourceView]):
        self.sources = sources
        self.values: dict[tuple[int, str], set[str]] = {}
        self.digits: dict[tuple[int, str], set[int]] = {}

    def vals(self, s: SourceView, col: str) -> set[str]:
        k = (s.id, col)
        if k not in self.values:
            self.values[k] = normalised_values(s.df[col], s.profile["columns"][col])
        return self.values[k]

    def digs(self, s: SourceView, col: str) -> set[int]:
        k = (s.id, col)
        if k not in self.digits:
            self.digits[k] = digit_signature(self.vals(s, col))
        return self.digits[k]


def _learned_lookup(learned: list[dict]) -> dict:
    out = {}
    for l in learned or []:
        a = (l["source_a"].upper(), l["field_a"])
        b = (l["source_b"].upper(), l["field_b"])
        out[(a, b)] = l
        out[(b, a)] = l
    return out


def pair_score(ctx: _Ctx, sa: SourceView, fa: str, sb: SourceView, fb: str, learned: dict,
               key_spec: dict, common_t: float, potential_t: float) -> dict:
    pa, pb = sa.profile["columns"][fa], sb.profile["columns"][fb]
    compat = type_compatible(pa["dtype"], pb["dtype"])
    name = name_similarity(fa, fb, source_prefix_tokens(sa.name), source_prefix_tokens(sb.name))
    va, vb = ctx.vals(sa, fa), ctx.vals(sb, fb)
    data = overlap(va, vb) if compat else 0.0
    if min(len(va), len(vb)) < 3:
        data *= 0.5  # tiny value domains overlap by chance
    linked = 0.0
    if compat and data < potential_t and {pa["dtype"], pb["dtype"]} <= {"identifier", "categorical"}:
        pat_a, share_a = _dominant_pattern(pa)
        pat_b, share_b = _dominant_pattern(pb)
        if pat_a and pat_b and pat_a != pat_b and share_a > 0.9 and share_b > 0.9:
            da, db = ctx.digs(sa, fa), ctx.digs(sb, fb)
            if len(da) >= 5 and len(db) >= 5:
                linked = overlap(da, db)
    spec_hit = key_spec.get(sa.name.upper()) == fa and key_spec.get(sb.name.upper()) == fb
    l = learned.get(((sa.name.upper(), fa), (sb.name.upper(), fb)))
    evidence = []
    cls = "uncommon"
    confidence = max(data, name["score"] * (0.9 if compat else 0.4))
    if name["exact"] and compat:
        cls, confidence = "common", max(confidence, 0.97 if data >= potential_t or data == 0 else 0.9)
        evidence.append("exact label match")
    if data >= common_t:
        cls = "common"
        evidence.append(f"{data:.1%} data match")
    elif data >= potential_t:
        if cls != "common":
            cls = "potential"
        evidence.append(f"{data:.1%} data match")
    elif data > 0:
        evidence.append(f"only {data:.1%} data match")
    if not name["exact"] and name["score"] >= 0.75 and compat:
        if cls == "uncommon":
            cls = "potential"
        evidence.append(f"label similarity {name['score']:.2f}"
                        + (f" ({', '.join(name['shared_concepts'])})" if name["shared_concepts"] else ""))
    is_linked = False
    if cls == "uncommon" and (linked >= 0.8 or spec_hit):
        is_linked = True
        confidence = max(confidence, linked * 0.9, 0.85 if spec_hit else 0)
        if linked:
            evidence.append(f"different formats but {linked:.1%} of numeric key cores match - linked fields")
        if spec_hit:
            evidence.append("declared as related keys by business rule KEY_SPEC")
    if l:
        if l["times_confirmed"] > l.get("times_rejected", 0):
            evidence.append(f"confirmed by users {l['times_confirmed']} time(s) (self-learning)")
            confidence = max(confidence, 0.96)
            if l.get("needs_mapping_file"):
                is_linked = True
                cls = "uncommon" if cls == "uncommon" else cls
            elif cls != "common":
                cls = "common" if compat else cls
        elif l.get("times_rejected", 0) > l["times_confirmed"]:
            evidence.append(f"rejected by users {l['times_rejected']} time(s)")
            cls, confidence, is_linked = "uncommon", 0.0, False
    if not compat:
        evidence.append(f"type mismatch ({pa['dtype']} vs {pb['dtype']})")
    return {"class": cls, "confidence": round(float(confidence), 4), "linked": is_linked,
            "data_match": round(data, 4), "name_similarity": name["score"], "type_compatible": compat,
            "evidence": evidence}


_RANK = {"common": 3, "potential": 2, "linked": 1, "uncommon": 0}


def _rank(p: dict) -> int:
    return _RANK[p["class"]] if p["class"] != "uncommon" else (1 if p["linked"] else 0)


def auto_map(sources: list[SourceView], learned: list[dict] | None = None, directives: dict | None = None,
             common_threshold: float = 0.95, potential_threshold: float = 0.75) -> dict:
    if len(sources) < 2:
        raise ValueError("At least two ingested sources are required for mapping")
    directives = directives or {}
    key_spec = {k.upper(): v for k, v in (directives.get("key_spec") or {}).items()}
    agg_keys = set(directives.get("aggregate") or [])
    lk = _learned_lookup(learned or [])
    ctx = _Ctx(sources)
    anchor = sources[0]
    groups: list[dict] = []
    for col in anchor.profile["columns"]:
        groups.append({"members": {anchor.id: col}, "links": {}})

    for s in sources[1:]:
        cols = list(s.profile["columns"])
        if not groups or not cols:
            continue
        scores = np.zeros((len(groups), len(cols)))
        detail: dict[tuple[int, int], tuple[dict, int, str]] = {}
        for gi, g in enumerate(groups):
            for ci, c in enumerate(cols):
                best, best_val = None, -1.0
                for sid, mcol in g["members"].items():
                    ms = next(x for x in sources if x.id == sid)
                    p = pair_score(ctx, ms, mcol, s, c, lk, key_spec, common_threshold, potential_threshold)
                    val = _rank(p) * 10 + p["confidence"]
                    if val > best_val:
                        best, best_val = (p, sid, mcol), val
                detail[(gi, ci)] = best
                scores[gi, ci] = best_val if _rank(best[0]) > 0 else 0.0
        rows, colsel = linear_sum_assignment(-scores)
        assigned = set()
        for gi, ci in zip(rows, colsel):
            if scores[gi, ci] <= 0:
                continue
            p, sid, mcol = detail[(gi, ci)]
            groups[gi]["members"][s.id] = cols[ci]
            groups[gi]["links"][f"{sid}:{mcol}|{s.id}:{cols[ci]}"] = p
            assigned.add(ci)
        for ci, c in enumerate(cols):
            if ci not in assigned:
                groups.append({"members": {s.id: c}, "links": {}})

    src_by_id = {s.id: s for s in sources}
    out_groups, unmapped = [], {str(s.id): [] for s in sources}
    n = 0
    for g in groups:
        if len(g["members"]) < 2:
            for sid, col in g["members"].items():
                unmapped[str(sid)].append(col)
            continue
        n += 1
        links = list(g["links"].values())
        linked = any(l["linked"] for l in links)
        classes = [l["class"] for l in links]
        status = "uncommon" if linked or "uncommon" in classes else ("potential" if "potential" in classes else "common")
        first_sid = next(iter(g["members"]))
        first_col = g["members"][first_sid]
        dtypes = {sid: src_by_id[sid].profile["columns"][c]["dtype"] for sid, c in g["members"].items()}
        role = _infer_role(g["members"], dtypes, src_by_id, linked, agg_keys, key_spec, status)
        evidence = []
        for key, l in g["links"].items():
            a, b = key.split("|")
            (sa, ca), (sb, cb) = a.split(":", 1), b.split(":", 1)
            evidence.append(f"{src_by_id[int(sa)].name}.{ca} ↔ {src_by_id[int(sb)].name}.{cb}: "
                            + ("; ".join(l["evidence"]) or "weak signal"))
        out_groups.append({
            "id": f"g{n}", "name": first_col, "status": status, "role": role,
            "members": {str(sid): c for sid, c in g["members"].items()},
            "confidence": round(min(l["confidence"] for l in links), 3) if links else 0.0,
            "evidence": evidence, "origin": "ai", "linked": linked,
            "requires_mapping_file": linked, "mapping_file": None,
            "data_match": round(min(l["data_match"] for l in links), 4) if links else 0.0,
        })
    out_groups.sort(key=lambda g: (["key", "dimension", "reconcile", "compare", "info"].index(g["role"]),
                                   -_RANK.get(g["status"], 0)))
    for i, g in enumerate(out_groups, 1):
        g["id"] = f"g{i}"
    return {"version": 1, "generated_at": datetime.utcnow().isoformat(timespec="seconds"), "origin": "ai",
            "anchor_source": str(anchor.id), "groups": out_groups, "unmapped": unmapped,
            "thresholds": {"common": common_threshold, "potential": potential_threshold}}


def _infer_role(members: dict, dtypes: dict, src_by_id: dict, linked: bool, agg_keys: set, key_spec: dict,
                status: str) -> str:
    cols = list(members.items())
    if linked or any(c in agg_keys for _, c in cols) or any(key_spec.get(src_by_id[sid].name.upper()) == c
                                                             for sid, c in cols):
        return "dimension"
    if all(dtypes[sid] == "decimal" for sid, _ in cols) or (
            all(dtypes[sid] in NUMERIC_TYPES for sid, _ in cols)
            and all(src_by_id[sid].profile["columns"][c]["distinct_ratio"] > 0.2 for sid, c in cols)):
        return "reconcile"
    if all(dtypes[sid] == "identifier" and src_by_id[sid].profile["columns"][c]["distinct_ratio"] >= 0.95
           for sid, c in cols) and status != "uncommon":
        return "key"
    if all(dtypes[sid] == "text" for sid, _ in cols):
        return "compare"
    return "compare"


# ------------------------------------------------------------------ mapping files

def bind_mapping_file(group: dict, mf: pd.DataFrame, sources: dict[str, SourceView]) -> dict:
    """Work out which mapping-file column holds each member field's values."""
    mf_vals = {c: {str(v).strip().upper() for v in mf[c].dropna().unique()} for c in mf.columns}
    columns, coverage = {}, {}
    used = set()
    for sid, field in group["members"].items():
        s = sources[sid]
        vals = {str(v).strip().upper() for v in s.df[field].dropna().unique()}
        best, best_cov = None, 0.0
        for c, cv in mf_vals.items():
            if c in used:
                continue
            cov = len(vals & cv) / max(len(vals), 1)
            name_bonus = 0.001 if c.lower() == field.lower() else 0
            if cov + name_bonus > best_cov:
                best, best_cov = c, cov + name_bonus
        if best is None or best_cov < 0.05:
            raise ValueError(f"Mapping file has no column matching values of {s.name}.{field}")
        columns[sid] = best
        coverage[sid] = round(min(best_cov, 1.0), 4)
        used.add(best)
    eff_from = next((c for c in mf.columns if re.search(r"(effective|valid)?_?(from|start)", c, re.I) and c not in used), None)
    eff_to = next((c for c in mf.columns if re.search(r"(effective|valid)?_?(to|end|until)", c, re.I)
                   and c not in used and c != eff_from), None)
    attributes = [c for c in mf.columns if c not in used and c not in (eff_from, eff_to)]
    return {"columns": columns, "coverage": coverage, "effective_from": eff_from, "effective_to": eff_to,
            "attributes": attributes}


def translation_tables(group: dict, mf: pd.DataFrame, anchor_sid: str) -> dict:
    """Return per-source dict value->canonical (anchor column of the mapping file)."""
    binding = group["mapping_file"]
    cols = binding["columns"]
    canon_col = cols.get(anchor_sid) or next(iter(cols.values()))
    tables = {}
    for sid, c in cols.items():
        sub = mf[[c, canon_col]].dropna()
        tables[sid] = dict(zip(sub[c].astype(str).str.strip().str.upper(), sub[canon_col].astype(str).str.strip()))
    return {"canonical_column": canon_col, "tables": tables}


# ------------------------------------------------------------------ validation & preview

def mapping_warnings(mapping: dict, sources: dict[str, SourceView]) -> list[dict]:
    warnings = []
    seen: dict[tuple[str, str], list[str]] = {}
    groups = mapping.get("groups", [])
    for g in groups:
        members = g.get("members", {})
        for sid, col in members.items():
            seen.setdefault((sid, col), []).append(g["name"])
        if len(members) < 2:
            warnings.append({"level": "info", "group": g["id"],
                             "message": f"'{g['name']}' is mapped in only one source and will be ignored"})
        dtypes = {}
        for sid, col in members.items():
            s = sources.get(sid)
            if s is None or col not in s.profile.get("columns", {}):
                warnings.append({"level": "error", "group": g["id"],
                                 "message": f"'{g['name']}': field '{col}' no longer exists in source {sid}"})
                continue
            dtypes[f"{s.name}"] = s.profile["columns"][col]["dtype"]
        fams = {_type_family(t) for t in dtypes.values()}
        if len(fams) > 1:
            detail = " vs ".join(f"{k}: {v}" for k, v in dtypes.items())
            warnings.append({"level": "warning", "group": g["id"],
                             "message": f"Data type mismatch in '{g['name']}' ({detail})"})
        if g.get("role") == "reconcile" and any(_type_family(t) != "numeric" for t in dtypes.values()):
            warnings.append({"level": "warning", "group": g["id"],
                             "message": f"Reconcile field '{g['name']}' is not numeric in every source"})
        if not g.get("requires_mapping_file") and not g.get("mapping_file") and g.get("role") not in ("reconcile",) \
                and len(members) >= 2 and all(sid in sources for sid in members):
            ov = value_overlap(g, sources)
            if ov is not None and ov < 0.5:
                g["requires_mapping_file"] = True
                g["data_match"] = round(ov, 4)
        if g.get("requires_mapping_file") and not g.get("mapping_file"):
            warnings.append({"level": "error", "group": g["id"],
                             "message": f"'{g['name']}' links fields with different value formats - upload a mapping file"})
    for (sid, col), names in seen.items():
        if len(names) > 1:
            s = sources.get(sid)
            warnings.append({"level": "warning", "group": None,
                             "message": f"Duplicate mapping: {s.name if s else sid}.{col} is mapped to multiple targets ({', '.join(names)})"})
    if not any(g.get("role") == "key" and len(g.get("members", {})) >= 2 for g in groups):
        if any(g.get("role") == "dimension" for g in groups):
            warnings.append({"level": "warning", "group": None,
                             "message": "No transaction match key - only aggregate/dimensional reconciliation will run"})
        else:
            warnings.append({"level": "error", "group": None,
                             "message": "No match key or dimension defined - mark at least one field as Key"})
    if not any(g.get("role") == "reconcile" for g in groups):
        warnings.append({"level": "warning", "group": None,
                         "message": "No field to reconcile (amount) selected - only presence/attribute checks will run"})
    return warnings


def value_overlap(group: dict, sources: dict[str, SourceView]) -> float | None:
    """Smallest pairwise data match between the members of a group (None if not computable)."""
    items = [(sources[sid], col) for sid, col in group.get("members", {}).items()
             if sid in sources and col in sources[sid].profile.get("columns", {})]
    if len(items) < 2:
        return None
    sets = [normalised_values(s.df[c], s.profile["columns"][c]) for s, c in items]
    fams = {_type_family(s.profile["columns"][c]["dtype"]) for s, c in items}
    if fams == {"date"}:
        return None
    vals = [overlap(sets[i], sets[j]) for i in range(len(sets)) for j in range(i + 1, len(sets))]
    return min(vals) if vals else None


def preview(mapping: dict, sources: dict[str, SourceView], n: int = 5) -> dict:
    groups = [g for g in mapping.get("groups", []) if len(g.get("members", {})) >= 2]
    first_rows = {}
    for sid, s in sources.items():
        cols = [(g["name"], g["members"].get(sid)) for g in groups]
        rows = []
        for i in range(min(n, len(s.df))):
            rows.append({name: (s.df.at[i, c] if c in s.df.columns else None) if c else None for name, c in cols})
        first_rows[sid] = rows
    aligned = []
    key = next((g for g in groups if g.get("role") == "key"), None)
    if key:
        idx = {}
        for sid, col in key["members"].items():
            if sid in sources and col in sources[sid].df.columns:
                idx[sid] = sources[sid].df.drop_duplicates(col).set_index(col)
        common = None
        for sid, d in idx.items():
            k = set(d.index.dropna())
            common = k if common is None else common & k
        for k in sorted(common or [])[:n]:
            row = {"key": k, "values": {}}
            for g in groups:
                row["values"][g["name"]] = {
                    sid: (k if c == key["members"].get(sid) else (idx[sid].at[k, c] if c in idx[sid].columns else None))
                    for sid, c in g["members"].items() if sid in idx}
            aligned.append(row)
    return {"groups": [g["name"] for g in groups], "first_rows": first_rows, "aligned": aligned}


# ------------------------------------------------------------------ self-healing & learning

def heal_mapping(mapping: dict, source_id: str, renames: list[dict]) -> list[str]:
    changes = []
    for r in renames:
        for g in mapping.get("groups", []):
            if g.get("members", {}).get(source_id) == r["from"]:
                g["members"][source_id] = r["to"]
                g["origin"] = "healed"
                g["needs_confirmation"] = True
                g.setdefault("evidence", []).append(
                    f"self-healed: '{r['from']}' renamed to '{r['to']}' (confidence {r['confidence']:.0%})")
                changes.append(f"{g['name']}: {r['from']} -> {r['to']}")
        um = mapping.get("unmapped", {}).get(source_id, [])
        if r["to"] in um and any(c.endswith(f"-> {r['to']}") for c in changes):
            um.remove(r["to"])
    return changes


def confirmed_pairs(mapping: dict, names: dict[str, str]) -> list[tuple[str, str, str, str, bool, str | None]]:
    pairs = []
    for g in mapping.get("groups", []):
        items = list(g.get("members", {}).items())
        mf = (g.get("mapping_file") or {}).get("name")
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                (sa, fa), (sb, fb) = items[i], items[j]
                if sa in names and sb in names:
                    pairs.append((names[sa], fa, names[sb], fb, bool(g.get("requires_mapping_file")), mf))
    return pairs
