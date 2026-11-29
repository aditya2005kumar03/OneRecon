"""Pass 3: probabilistic matching with Splink (Phase 3 task 3)."""
import builtins

import numpy as np
import pandas as pd
import pytest

from app.services.matching import MatchConfig, MatchFields, _assign_one_to_one, resolve_keys

pytest.importorskip("splink")

F = MatchFields(account="acct", amount="amt", date="dt", currency="ccy", country="cty", description="desc")
SPLINK_ONLY = MatchConfig(rule_pass=False)
DESCS = ["Vendor payment", "Asset purchase", "FX settlement", "Tax withholding", "Payroll disbursement",
         "Commission - trade", "Refund - disputed txn", "Interest income - Q1"]


def world(n_anchor=200, n_rekey=30, n_unrelated=5, seed=3):
    rng = np.random.default_rng(seed)
    a = pd.DataFrame({
        "_key": [f"K{i:04d}" for i in range(n_anchor)],
        "acct": rng.choice([f"A{i:03d}" for i in range(60)], n_anchor),
        "amt": rng.integers(10_000, 50_000_000, n_anchor).astype(float),
        "dt": (pd.Timestamp("2026-08-01") + pd.to_timedelta(rng.integers(0, 30, n_anchor), "D")).strftime("%Y-%m-%d"),
        "ccy": rng.choice(["USD", "EUR", "JPY", "GBP"], n_anchor),
        "cty": rng.choice(["DE", "IN", "US", "CA"], n_anchor),
        "desc": rng.choice(DESCS, n_anchor),
    })
    s = a.copy()
    rekey = rng.choice(n_anchor, n_rekey, replace=False)
    truth = {}
    for j, i in enumerate(sorted(rekey)):
        new = f"M26-{j:04d}"
        truth[new] = s.at[i, "_key"]
        s.at[i, "_key"] = new
        shift = int(rng.integers(1, 7)) * (1 if j % 2 else -1)
        s.at[i, "dt"] = (pd.Timestamp(s.at[i, "dt"]) + pd.Timedelta(days=shift)).strftime("%Y-%m-%d")
        if j % 3 == 0:
            s.at[i, "desc"] = " ".join(w[:4].upper() for w in s.at[i, "desc"].split() if w != "-")
    junk = pd.DataFrame({
        "_key": [f"X{i}" for i in range(n_unrelated)], "acct": [f"Z{i}" for i in range(n_unrelated)],
        "amt": rng.integers(10_000, 50_000_000, n_unrelated).astype(float),
        "dt": ["2026-08-15"] * n_unrelated, "ccy": ["USD"] * n_unrelated, "cty": ["US"] * n_unrelated,
        "desc": ["Vendor payment"] * n_unrelated})
    s = pd.concat([s, junk], ignore_index=True)
    for f in (a, s):
        f.insert(0, "_row", np.arange(len(f)))
    return a, s, truth


def test_recovers_noisy_rekeyed():
    a, s, truth = world()
    r = resolve_keys("GL", {"GL": a, "FA": s}, F, SPLINK_ONLY)
    found = {m.source_key: m.anchor_key for m in r.matches} | {x.source_key: x.anchor_key for x in r.suggestions}
    correct = sum(1 for k, v in found.items() if truth.get(k) == v)
    assert correct >= 27, r.stats
    auto = {m.source_key for m in r.matches}
    assert not any(k.startswith("X") for k in auto)
    assert all(m.pass_ == "probabilistic" and m.score >= 0.99 for m in r.matches)
    assert all(0.80 <= x.probability < 0.99 for x in r.suggestions)
    m0 = r.matches[0]
    names = [f["name"] for f in m0.explanation]
    assert names == ["account", "amount", "date", "currency", "country", "description"]
    assert all({"name", "level", "weight"} <= set(f) for f in m0.explanation)
    tr = r.stats["FA"]["probabilistic_training"]
    assert tr["method"] == "labels" and tr["label_pairs"] == 170 and tr["seed"] == 42


def test_one_to_one_assignment():
    pairs = [("A1", "S1", 0.95, []), ("A1", "S2", 0.99, []), ("A2", "S2", 0.97, []), ("A2", "S1", 0.90, [])]
    out = _assign_one_to_one(pairs)
    assert [(a, s) for a, s, _, _ in out] == [("A1", "S2"), ("A2", "S1")]


def test_deterministic_twice():
    a, s, _ = world()
    r1 = resolve_keys("GL", {"GL": a, "FA": s}, F, SPLINK_ONLY)
    r2 = resolve_keys("GL", {"GL": a, "FA": s}, F, SPLINK_ONLY)
    assert [(m.source_key, m.anchor_key, m.score) for m in r1.matches] == \
        [(m.source_key, m.anchor_key, m.score) for m in r2.matches]
    assert [(x.source_key, x.anchor_key, x.probability) for x in r1.suggestions] == \
        [(x.source_key, x.anchor_key, x.probability) for x in r2.suggestions]


def test_falls_back_without_labels():
    a, s, _ = world(n_anchor=40, n_rekey=25, n_unrelated=2)
    r = resolve_keys("GL", {"GL": a, "FA": s}, F, SPLINK_ONLY)
    tr = r.stats["FA"]["probabilistic_training"]
    assert tr.get("method") == "em" or "skipped" in tr


def test_skipped_when_splink_missing(monkeypatch):
    real = builtins.__import__

    def fake(name, *args, **kw):
        if name == "splink" or name.startswith("splink."):
            raise ImportError("no splink")
        return real(name, *args, **kw)

    monkeypatch.setattr(builtins, "__import__", fake)
    a, s, _ = world(n_anchor=60, n_rekey=5)
    r = resolve_keys("GL", {"GL": a, "FA": s}, F, SPLINK_ONLY)
    assert "skipped" in r.stats["FA"]["probabilistic_training"] and r.matches == []


def test_competing_twins_are_suggested_not_auto_matched():
    # two FA records with identical content compete for one GL record (a re-keyed original and its duplicate
    # posting): the data cannot tell which is the original, so a person decides.
    a, s, _ = world()
    i = int(s.index[s["_key"] == "M26-0000"][0])
    twin = s.loc[[i]].assign(_key="DUP-1", _row=len(s))
    s2 = pd.concat([s, twin], ignore_index=True)
    r = resolve_keys("GL", {"GL": a, "FA": s2}, F, SPLINK_ONLY)
    target = next(m.anchor_key for m in resolve_keys("GL", {"GL": a, "FA": s}, F, SPLINK_ONLY).matches
                  if m.source_key == "M26-0000")
    assert not [m for m in r.matches if m.anchor_key == target]
    assert [x for x in r.suggestions if x.anchor_key == target]
    assert r.stats["FA"]["ambiguous"] >= 1
