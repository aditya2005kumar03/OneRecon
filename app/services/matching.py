"""Multi-pass key resolution (Phase 3).

Runs inside the transactional reconciliation, after each source's match key is built and before the wide outer
join. For every non-anchor source S it finds S records that are the same transaction as an anchor record but carry
a different (or empty) key, and returns a map  S key -> anchor key.  The engine rewrites S keys through the map,
so everything downstream (amount/date/attribute comparison, roll-ups, RCA, lineage) is unchanged.

Passes, each on what the previous ones left unmatched ("residual"):
  0. exact key        - as before; counted, never stored row by row
  1. learned          - links an approver accepted on an earlier run of this workflow
  2. rule             - same account (through the join map), exact amount, same currency, dates within a window,
                        and the pair is mutually unique (each side has exactly one candidate)
  3. probabilistic    - Splink (see _probabilistic); confident pairs are matched, middling ones become suggestions

Records in S that are content twins of an S record already matched on its key are kept out of passes 1-3:
they are duplicate postings and must stay visible as breaks, not be "matched" away.

Frames passed in carry `_key` (NaN when empty), `_row` and the columns named in MatchFields.
An S record with an empty key is addressed as  "#row<_row>".
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

DEFAULTS = {"rule_pass": True, "probabilistic_pass": True, "match_date_window_days": 3,
            "auto_match_threshold": 0.99, "suggest_threshold": 0.80}


@dataclass
class MatchConfig:
    rule_pass: bool = True
    probabilistic_pass: bool = True
    date_window_days: int = 3
    auto_threshold: float = 0.99
    suggest_threshold: float = 0.80
    amount_abs_tol_units: float = 100
    seed: int = 42

    @classmethod
    def from_workflow(cls, cfg: dict | None, amount_abs_tol_units: float) -> "MatchConfig":
        c = {**DEFAULTS, **{k: v for k, v in (cfg or {}).items() if k in DEFAULTS and v is not None}}
        return cls(rule_pass=bool(c["rule_pass"]), probabilistic_pass=bool(c["probabilistic_pass"]),
                   date_window_days=int(c["match_date_window_days"]),
                   auto_threshold=float(c["auto_match_threshold"]), suggest_threshold=float(c["suggest_threshold"]),
                   amount_abs_tol_units=float(amount_abs_tol_units))

    def as_settings(self) -> dict:
        return {"rule_pass": self.rule_pass, "probabilistic_pass": self.probabilistic_pass,
                "match_date_window_days": self.date_window_days, "auto_match_threshold": self.auto_threshold,
                "suggest_threshold": self.suggest_threshold}

    def is_default(self) -> bool:
        return self.as_settings() == DEFAULTS


@dataclass
class MatchFields:
    account: str | None
    amount: str | None
    date: str | None
    currency: str | None
    country: str | None
    description: str | None


@dataclass
class Match:
    source: str
    source_key: str
    anchor_key: str
    pass_: str  # "learned" | "rule" | "probabilistic"
    score: float
    explanation: list[dict]


@dataclass
class Suggestion:
    source: str
    source_key: str
    anchor_key: str
    probability: float
    fields: list[dict]


@dataclass
class ResolveResult:
    key_maps: dict[str, dict[str, str]]
    matches: list[Match]
    suggestions: list[Suggestion]
    stats: dict = field(default_factory=dict)


# ------------------------------------------------------------------ helpers

def source_keys(df: pd.DataFrame) -> pd.Series:
    """The key each record is addressed by: its _key, or '#row<n>' when the key is empty."""
    k = df["_key"]
    empty = k.isna() | (k.astype(str).str.strip() == "")
    return k.astype(object).where(~empty, "#row" + df["_row"].astype(int).astype(str))


def _days_label(d: int) -> str:
    return "same day" if d == 0 else f"{d} day{'s' if d != 1 else ''} apart"


def _content_hash(df: pd.DataFrame, cols: list[str]) -> pd.Series:
    return pd.util.hash_pandas_object(df[cols].astype(str), index=False)


def _usable(name: str | None, *frames: pd.DataFrame) -> bool:
    return bool(name) and all(name in f.columns for f in frames)


# ------------------------------------------------------------------ pass 2: strict rule

def _rule_pass(a_res: pd.DataFrame, s_res: pd.DataFrame, fields: MatchFields, cfg: MatchConfig
               ) -> tuple[list[tuple[str, str, list[dict]]], str | None]:
    missing = [n for n, col in (("account", fields.account), ("amount", fields.amount), ("date", fields.date))
               if not _usable(col, a_res, s_res)]
    if missing:
        return [], f"no {', '.join(missing)} field mapped"
    block = [fields.account, fields.amount] + ([fields.currency] if _usable(fields.currency, a_res, s_res) else [])
    a = a_res[block + [fields.date]].assign(_ak=a_res["_skey"].values).dropna(subset=block)
    s = s_res[block + [fields.date]].assign(_sk=s_res["_skey"].values).dropna(subset=block)
    if a.empty or s.empty:
        return [], None
    cand = a.merge(s, on=block, suffixes=("_a", "_s"))
    if cand.empty:
        return [], None
    days = (pd.to_datetime(cand[f"{fields.date}_s"], errors="coerce")
            - pd.to_datetime(cand[f"{fields.date}_a"], errors="coerce")).dt.days.abs()
    cand = cand.assign(_days=days)[days.le(cfg.date_window_days).fillna(False).values]
    if cand.empty:
        return [], None
    na = cand.groupby("_ak")["_sk"].transform("size")
    ns = cand.groupby("_sk")["_ak"].transform("size")
    uniq = cand[(na == 1) & (ns == 1)].sort_values("_ak")
    out = []
    for ak, sk, d in zip(uniq["_ak"], uniq["_sk"], uniq["_days"]):
        expl = [{"name": "account", "level": "exact"}, {"name": "amount", "level": "exact"}]
        if len(block) == 3:
            expl.append({"name": "currency", "level": "exact"})
        expl.append({"name": "date", "level": _days_label(int(d))})
        out.append((ak, sk, expl))
    return out, None


# ------------------------------------------------------------------ pass 3: probabilistic (Splink)

MIN_LABEL_PAIRS = 50
FIELD_ORDER = ("account", "amount", "date", "currency", "country", "description")


def _splink_frame(df: pd.DataFrame, fields: MatchFields, label: pd.Series | None) -> pd.DataFrame:
    """Normalised table for Splink: one column per field that is mapped, plus unique_id (and _label)."""
    out = pd.DataFrame({"unique_id": df["_skey"].astype(str).values})
    for name in FIELD_ORDER:
        col = getattr(fields, name)
        if not col or col not in df.columns:
            continue
        v = df[col]
        if name == "amount":
            out[name] = pd.to_numeric(v, errors="coerce").astype(float).values
        elif name == "date":
            out[name] = pd.to_datetime(v, errors="coerce").values
        elif name == "description":
            out[name] = (v.astype(object).where(v.notna(), None)
                         .map(lambda x: " ".join(str(x).lower().replace("-", " ").split()) if x is not None else None).values)
        else:
            out[name] = v.astype(object).where(v.notna(), None).map(lambda x: str(x).strip().upper() if x is not None else None).values
    if label is not None:
        out["_label"] = label.values
    return out


def _comparisons(present: list[str], cfg: MatchConfig):
    """(comparison, {gamma value: plain-words label}) per mapped field; levels are explicit so labels are ours."""
    import splink.comparison_level_library as cll
    import splink.comparison_library as cl

    def custom(name, levels):  # levels: top (strongest) first; ElseLevel appended; gamma counts down to 0
        lv = [cll.NullLevel(name)] + [x for x, _ in levels] + [cll.ElseLevel()]
        n = len(levels)
        labels = {-1: "missing"} | {n - i: lab for i, (_, lab) in enumerate(levels)} | {0: "different"}
        return cl.CustomComparison(comparison_levels=lv, output_column_name=name), labels

    out = {}
    for name in present:
        if name in ("account", "currency", "country"):
            out[name] = custom(name, [(cll.ExactMatchLevel(name), "exact")])
        elif name == "amount":
            out[name] = custom(name, [(cll.ExactMatchLevel(name), "exact"),
                                      (cll.AbsoluteDifferenceLevel(name, cfg.amount_abs_tol_units), "within tolerance"),
                                      (cll.PercentageDifferenceLevel(name, 0.01), "within 1%")])
        elif name == "date":
            out[name] = custom(name, [(cll.ExactMatchLevel(name), "same day")] + [
                (cll.AbsoluteDateDifferenceLevel(name, input_is_string=False, threshold=t, metric="day"),
                 f"within {t} day{'s' if t != 1 else ''}") for t in (1, 3, 7)])
        elif name == "description":
            out[name] = custom(name, [(cll.ExactMatchLevel(name), "exact"),
                                      (cll.JaroWinklerLevel(name, 0.9), "very similar"),
                                      (cll.JaroWinklerLevel(name, 0.7), "similar")])
    return out


def _smooth(model: dict, n_m: float, n_u: float) -> dict:
    """Laplace (add-one) smoothing of m and u per comparison.

    Labelled training only sees levels that occur among true pairs; a level never seen (e.g. 'within 3 days' when
    every keyed pair has the same date) would otherwise fall back to an arbitrary Splink default. Add-one keeps it
    small but finite and proportional to how much evidence the training had.
    """
    for c in model.get("comparisons", []):
        levels = [lv for lv in c["comparison_levels"] if not lv.get("is_null_level")]
        k = len(levels)
        for key, n in (("m_probability", n_m), ("u_probability", n_u)):
            counts = [(lv.get(key) or 0.0) * n for lv in levels]
            for lv, cnt in zip(levels, counts):
                lv[key] = (cnt + 1.0) / (n + k)
    return model


def _probabilistic(anchor_res: pd.DataFrame, src_res: pd.DataFrame, anchor_all: pd.DataFrame,
                   src_all: pd.DataFrame, fields: MatchFields, cfg: MatchConfig
                   ) -> tuple[list[tuple[str, str, float, list[dict]]], dict]:
    """Returns (pairs, training_summary); pairs are (anchor_key, source_key, probability, fields).

    Trained on the FULL tables: records already matched on their key (pass 0) are known true pairs, so they are
    labels for the m-probabilities; u-probabilities come from random pairs (fixed seed). Prediction runs on the
    residual tables only, with the prior set to the residual's expected match rate.
    """
    try:
        import splink  # noqa: F401
        from splink import DuckDBAPI, Linker, SettingsCreator, block_on
    except ImportError:
        return [], {"skipped": "Splink is not installed (pip install splink)"}
    present = [n for n in FIELD_ORDER if _usable(getattr(fields, n), anchor_all, src_all)]
    if not {"account", "amount"} & set(present) or len(present) < 3:
        return [], {"skipped": "too few mapped fields for probabilistic matching"}
    for noisy in ("splink", "duckdb"):
        logging.getLogger(noisy).setLevel(logging.ERROR)

    comps = _comparisons(present, cfg)
    blocking = [block_on(n) for n in ("account", "amount", "date") if n in present]

    # labels: key for records matched on key; a unique dummy for everything else (never pairs up)
    a_keys = set(anchor_all["_skey"])
    a_lab = anchor_all["_skey"].astype(str)
    s_on_key = src_all["_skey"].isin(a_keys) & ~src_all["_skey"].astype(str).str.startswith("#row")
    s_lab = src_all["_skey"].astype(str).where(s_on_key, "~s~" + src_all["_skey"].astype(str))
    n_label_pairs = int(s_on_key.sum())
    summary: dict = {"seed": cfg.seed, "label_pairs": n_label_pairs, "fields": present}

    def settings(prior: float | None = None, trained: dict | None = None):
        if trained is not None:
            return {**trained, "probability_two_random_records_match": prior}
        return SettingsCreator(link_type="link_only", unique_id_column_name="unique_id",
                               comparisons=[c for c, _ in comps.values()],
                               blocking_rules_to_generate_predictions=blocking,
                               retain_intermediate_calculation_columns=True)

    try:
        db = DuckDBAPI()
        train = Linker([db.register(_splink_frame(anchor_all, fields, a_lab), dataset_display_name="anchor"),
                        db.register(_splink_frame(src_all, fields, s_lab), dataset_display_name="source")],
                       settings(), log_level=logging.ERROR)
        train.training.estimate_u_using_random_sampling(max_pairs=2e5, seed=cfg.seed)
        method = "labels"
        if n_label_pairs >= MIN_LABEL_PAIRS:
            train.training.estimate_m_from_label_column("_label")
        else:
            method = "em"
            train.training.estimate_parameters_using_expectation_maximisation(
                block_on(present[0]), fix_u_probabilities=True)
        trained = _smooth(train.misc.save_model_to_json(), max(n_label_pairs, 1), 2e5)
    except Exception as exc:  # training must never fail a run
        log.warning("Probabilistic matching training failed: %s", exc)
        return [], {**summary, "skipped": f"training failed: {exc.__class__.__name__}"}
    summary["method"] = method
    na, ns = len(anchor_res), len(src_res)
    prior = float(min(0.5, max(1e-9, min(na, ns) / max(na * ns, 1))))
    summary["prior"] = prior
    summary["comparisons"] = {
        c["output_column_name"]: [{"level": comps[c["output_column_name"]][1].get(
            len([x for x in c["comparison_levels"] if not x.get("is_null_level")]) - 1 - i, lv.get("label_for_charts")),
            "m": lv.get("m_probability"), "u": lv.get("u_probability")}
            for i, lv in enumerate([x for x in c["comparison_levels"] if not x.get("is_null_level")])]
        for c in trained.get("comparisons", [])}

    try:
        db2 = DuckDBAPI()
        pred = Linker([db2.register(_splink_frame(anchor_res, fields, None), dataset_display_name="anchor"),
                       db2.register(_splink_frame(src_res, fields, None), dataset_display_name="source")],
                      settings(prior, trained), log_level=logging.ERROR)
        df = pred.inference.predict(threshold_match_probability=cfg.suggest_threshold).as_pandas_dataframe()
    except Exception as exc:
        log.warning("Probabilistic matching prediction failed: %s", exc)
        return [], {**summary, "skipped": f"prediction failed: {exc.__class__.__name__}"}
    pairs = []
    for row in df.to_dict("records"):
        if row["source_dataset_l"] == "anchor":
            ak, sk = row["unique_id_l"], row["unique_id_r"]
        else:
            ak, sk = row["unique_id_r"], row["unique_id_l"]
        expl = [{"name": n, "level": comps[n][1].get(int(row[f"gamma_{n}"]), str(row[f"gamma_{n}"])),
                 "weight": round(float(row[f"mw_{n}"]), 3)} for n in present]
        pairs.append((str(ak), str(sk), round(float(row["match_probability"]), 6), expl))
    summary["candidates"] = len(pairs)
    return pairs, summary


def _assign_one_to_one(pairs: list[tuple[str, str, float, list[dict]]]):
    """Greedy by descending probability; each record used once. Deterministic tie-break on keys."""
    used_a, used_s, out = set(), set(), []
    for ak, sk, p, f in sorted(pairs, key=lambda t: (-t[2], t[0], t[1])):
        if ak in used_a or sk in used_s:
            continue
        used_a.add(ak)
        used_s.add(sk)
        out.append((ak, sk, p, f))
    return out


# ------------------------------------------------------------------ main

def resolve_keys(anchor_id: str, frames: dict[str, pd.DataFrame], fields: MatchFields, cfg: MatchConfig,
                 links: dict[str, dict[str, str]] | None = None) -> ResolveResult:
    links = links or {}
    anchor = frames[anchor_id]
    anchor = anchor[anchor["_key"].notna()].assign(_skey=lambda d: d["_key"].astype(str).values)
    anchor_keys = set(anchor["_skey"])
    key_maps: dict[str, dict[str, str]] = {}
    matches: list[Match] = []
    suggestions: list[Suggestion] = []
    stats: dict = {}

    for sid, s_all in frames.items():
        if sid == anchor_id:
            continue
        s_all = s_all.assign(_skey=source_keys(s_all).values)
        has_key = s_all["_key"].notna() & (s_all["_key"].astype(str).str.strip() != "")
        on_key = has_key & s_all["_skey"].isin(anchor_keys)
        s_keys = set(s_all.loc[has_key, "_skey"])
        a_res = anchor[~anchor["_skey"].isin(s_keys)]
        s_res = s_all[~on_key]
        st = {"records": int(len(s_all)), "exact": int(on_key.sum()), "empty_keys": int((~has_key).sum()),
              "learned": 0, "rule": 0, "probabilistic": 0, "suggested": 0, "stale_links": 0, "excluded_twins": 0,
              "ambiguous": 0}

        # duplicate postings: S residual records whose content equals an S record matched on its key
        cols = [c for c in (fields.amount, fields.date, fields.account, fields.description) if _usable(c, s_all)]
        if len(cols) >= 2 and len(s_res) and on_key.any():
            h_all = _content_hash(s_all, cols)
            matched_h = set(h_all[on_key.values])
            twin = h_all[~on_key.values].isin(matched_h).values
            st["excluded_twins"] = int(twin.sum())
            s_res = s_res[~twin]

        kmap: dict[str, str] = {}
        taken_a: set[str] = set()

        def take(ak: str, sk: str, pass_: str, score: float, expl: list[dict]):
            kmap[sk] = ak
            taken_a.add(ak)
            matches.append(Match(sid, sk, ak, pass_, float(score), expl))
            st[pass_] += 1

        # pass 1: learned links
        pool_a, pool_s = set(a_res["_skey"]), set(s_res["_skey"])
        for sk, ak in sorted(links.get(sid, {}).items()):
            if sk in pool_s and ak in pool_a and ak not in taken_a and sk not in kmap:
                take(ak, sk, "learned", 1.0, [{"name": "link", "level": "approved earlier"}])
            else:
                st["stale_links"] += 1

        def residual():
            return a_res[~a_res["_skey"].isin(taken_a)], s_res[~s_res["_skey"].isin(kmap.keys())]

        # pass 2: strict rule
        if cfg.rule_pass:
            ar, sr = residual()
            if len(ar) and len(sr):
                pairs, skipped = _rule_pass(ar, sr, fields, cfg)
                if skipped:
                    st["rule_skipped"] = skipped
                for ak, sk, expl in pairs:
                    take(ak, sk, "rule", 1.0, expl)

        # pass 3: probabilistic
        if cfg.probabilistic_pass:
            ar, sr = residual()
            if len(ar) and len(sr):
                pairs, summary = _probabilistic(ar, sr, anchor, s_all, fields, cfg)
                st["probabilistic_training"] = summary
                # contested: another plausible (>= suggest threshold) candidate exists for either record, e.g. a
                # re-keyed original and its duplicate posting. The data cannot decide, so a person does.
                n_a, n_s = {}, {}
                for ak, sk, p, _ in pairs:
                    if p >= cfg.suggest_threshold:
                        n_a[ak] = n_a.get(ak, 0) + 1
                        n_s[sk] = n_s.get(sk, 0) + 1
                st["ambiguous"] = 0
                for ak, sk, p, f in _assign_one_to_one(pairs):
                    contested = n_a.get(ak, 0) > 1 or n_s.get(sk, 0) > 1
                    if contested and p >= cfg.suggest_threshold:
                        st["ambiguous"] += 1
                    if p >= cfg.auto_threshold and not contested:
                        take(ak, sk, "probabilistic", p, f)
                    elif p >= cfg.suggest_threshold:
                        suggestions.append(Suggestion(sid, sk, ak, float(p), f))
                        st["suggested"] += 1

        ar, sr = residual()
        st["unmatched_anchor"] = int(len(ar))
        st["unmatched_source"] = int(len(sr))
        key_maps[sid] = kmap
        stats[sid] = st
    return ResolveResult(key_maps, matches, suggestions, stats)
