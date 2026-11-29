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

def _probabilistic(anchor_res: pd.DataFrame, src_res: pd.DataFrame, anchor_all: pd.DataFrame,
                   src_all: pd.DataFrame, fields: MatchFields, cfg: MatchConfig
                   ) -> tuple[list[tuple[str, str, float, list[dict]]], dict]:
    """Returns (pairs, training_summary); pairs are (anchor_key, source_key, probability, fields)."""
    return [], {"skipped": "probabilistic matching not available"}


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
              "learned": 0, "rule": 0, "probabilistic": 0, "suggested": 0, "stale_links": 0, "excluded_twins": 0}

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
                for ak, sk, p, f in _assign_one_to_one(pairs):
                    if p >= cfg.auto_threshold:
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
