"""Generate the lookalike data used by the public demo (no BNP data involved).

Same three systems and file formats as the hackathon dataset, with invented IDs, accounts and amounts:
    GL  - XML   <GLReport><Transaction>...  (key gl_account_id = ACCnnnn)
    MA  - JSON  {"data": [...]}, Amount as a string (key ma_customer_key = CUS-nnnnnn); the demo also serves it
                through its own REST endpoint, /api/demo/ma/transactions
    FA  - CSV   (key fa_key = FA-nnnnnn)
    join map - CSV text: gl_account_id, ma_customer_key, fa_key, entity, effective_from, effective_to

Two months (July as history, August as current) plus a re-keyed August FA (scripts/make_broken_keys.rekey_frame)
for the matching panel. Breaks are injected at roughly the hackathon August rates:

    missing in MA / FA / both, duplicate postings, records only in MA or FA, amount errors (decimal shift, sign
    reversal, zero, small and large variances), timing differences (some across the month end), currency
    mismatches, GL accounts missing from the join map.

    python scripts/make_demo_data.py              # writes demo/data (committed)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DESCRIPTIONS = ["Wire transfer - client", "Asset purchase", "Tax withholding", "Commission - trade",
                "Revenue recognition", "FX settlement", "Subscription renewal", "Interest income - Q1",
                "Payroll disbursement", "Vendor payment", "Service fee - monthly", "Processing charge",
                "Refund - disputed txn", "Insurance premium", "Loan repayment", "Dividend received"]
CURRENCIES = ["USD", "EUR", "GBP", "JPY", "INR", "AUD", "CAD", "SGD", "CHF"]
COUNTRIES = ["US", "DE", "GB", "JP", "IN", "AU", "CA", "SG", "CH", "FR"]
COLS = ["TransactionID", "TransactionDate", "Amount", "Currency", "Country", "Description"]


def _hex_id(seed: int, period: str, i: int, salt: str = "") -> str:
    return hashlib.sha256(f"demo:{seed}:{period}:{salt}:{i}".encode()).hexdigest()[:16].upper()


def _month(period: str) -> tuple[pd.Timestamp, int]:
    start = pd.Timestamp(f"{period[:4]}-{period[4:]}-01")
    return start, start.days_in_month


def _base(seed: int, period: str, n: int, n_accounts: int, rng: np.random.Generator) -> pd.DataFrame:
    start, days = _month(period)
    acct = rng.integers(1, n_accounts + 1, n)
    amounts = np.round(np.exp(rng.normal(9.6, 1.1, n)), 2).clip(10, 5_000_000)
    return pd.DataFrame({
        "TransactionID": [_hex_id(seed, period, i) for i in range(n)],
        "TransactionDate": [(start + pd.Timedelta(days=int(d))).strftime("%Y-%m-%d") for d in rng.integers(0, days, n)],
        "Amount": [f"{a:.2f}" for a in amounts],
        "Currency": rng.choice(CURRENCIES, n),
        "Country": rng.choice(COUNTRIES, n),
        "Description": rng.choice(DESCRIPTIONS, n),
        "_acct": acct,
    })


def _amount_error(a: float, kind: str, rng: np.random.Generator) -> float:
    if kind == "decimal_shift":
        return a * (100 if rng.random() < 0.5 else 10)
    if kind == "sign":
        return -a
    if kind == "zero":
        return 0.0
    if kind == "minor":
        return a * (1 + rng.uniform(0.002, 0.05) * (1 if rng.random() < 0.5 else -1))
    return a * rng.uniform(1.3, 3.0)  # major variance


def _system_copy(base: pd.DataFrame, rates: dict, rng: np.random.Generator, seed: int, period: str, tag: str
                 ) -> tuple[pd.DataFrame, dict]:
    """A downstream system's copy of the base with breaks injected. Returns (frame, counts)."""
    df = base.copy()
    n = len(df)
    counts: dict[str, int] = {}
    pick = lambda share: rng.permutation(n)[:int(round(share * n))]  # noqa: E731

    # amounts
    amt = df["Amount"].astype(float).to_numpy()
    rows = pick(rates["amount"])
    kinds = rng.choice(["decimal_shift", "sign", "zero", "minor", "major"], len(rows), p=[0.25, 0.1, 0.05, 0.35, 0.25])
    for r, k in zip(rows, kinds):
        amt[r] = _amount_error(amt[r], k, rng)
        counts[f"amount_{k}"] = counts.get(f"amount_{k}", 0) + 1
    df["Amount"] = [f"{a:.2f}" for a in amt]
    # dates
    rows = pick(rates["timing"])
    d = pd.to_datetime(df["TransactionDate"])
    shift = rng.integers(1, 4, len(rows)) * np.where(rng.random(len(rows)) < 0.7, 1, -1)
    d.iloc[rows] = d.iloc[rows] + pd.to_timedelta(shift, "D")
    df["TransactionDate"] = d.dt.strftime("%Y-%m-%d")
    counts["timing"] = len(rows)
    # currency
    rows = pick(rates["currency"])
    for r in rows:
        df.at[r, "Currency"] = rng.choice([c for c in CURRENCIES if c != df.at[r, "Currency"]])
    counts["currency"] = len(rows)
    # missing records
    drop = set(pick(rates["missing"]).tolist())
    counts["missing"] = len(drop)
    # duplicate postings (same content, new key)
    dups = df.iloc[pick(rates["duplicate"])].copy()
    dups["TransactionID"] = [_hex_id(seed, period, i, f"dup-{tag}") for i in range(len(dups))]
    counts["duplicate"] = len(dups)
    # records with no GL counterpart
    extra = df.iloc[pick(rates["unexpected"])].copy()
    extra["TransactionID"] = [_hex_id(seed, period, i, f"extra-{tag}") for i in range(len(extra))]
    extra["Amount"] = [f"{float(a) * 0.37 + 11:.2f}" for a in extra["Amount"]]
    counts["unexpected"] = len(extra)
    df = df.drop(index=sorted(drop))
    return pd.concat([df, dups, extra], ignore_index=True), counts


def _gl_xml(gl: pd.DataFrame, period: str) -> str:
    out = ["<?xml version='1.0' encoding='UTF-8'?>", f'<GLReport source="General Ledger" period="{period}">']
    for r in gl.itertuples(index=False):
        out.append("  <Transaction>")
        for k in ("TransactionID", "gl_account_id", "TransactionDate", "Amount", "Currency", "Country", "Description"):
            out.append(f"    <{k}>{escape(str(getattr(r, k)))}</{k}>")
        out.append("  </Transaction>")
    out.append("</GLReport>")
    return "\n".join(out) + "\n"


def make_month(out: Path, seed: int, period: str, n: int, n_accounts: int = 400) -> dict:
    rng = np.random.default_rng([seed, int(period)])
    base = _base(seed, period, n, n_accounts, rng)
    gl = base.assign(gl_account_id=[f"ACC{a:04d}" for a in base["_acct"]])
    ma, ma_counts = _system_copy(base, {"amount": 0.025, "timing": 0.012, "currency": 0.006, "missing": 0.008,
                                        "duplicate": 0.004, "unexpected": 0.0006}, rng, seed, period, "ma")
    fa, fa_counts = _system_copy(base, {"amount": 0.012, "timing": 0.008, "currency": 0.004, "missing": 0.008,
                                        "duplicate": 0.004, "unexpected": 0.0004}, rng, seed, period, "fa")
    ma["ma_customer_key"] = [f"CUS-{a:06d}" for a in ma["_acct"]]
    fa["fa_key"] = [f"FA-{a:06d}" for a in fa["_acct"]]

    # join map: every account except ~1% that GL uses but the map forgot (mapping breaks)
    accounts = np.arange(1, n_accounts + 1)
    unmapped = set(rng.permutation(accounts)[:max(2, n_accounts // 100)].tolist())
    jm = pd.DataFrame({"gl_account_id": [f"ACC{a:04d}" for a in accounts if a not in unmapped],
                       "ma_customer_key": [f"CUS-{a:06d}" for a in accounts if a not in unmapped],
                       "fa_key": [f"FA-{a:06d}" for a in accounts if a not in unmapped],
                       "entity": "Global", "effective_from": "2022-01-01", "effective_to": "2099-12-31"})

    out.mkdir(parents=True, exist_ok=True)
    (out / f"gl_report_{period}.xml").write_text(_gl_xml(gl, period))
    fa[COLS + ["fa_key"]].to_csv(out / f"fa_report_{period}.csv", index=False, lineterminator="\n")
    (out / f"ma_{period}.json").write_text(json.dumps(
        {"data": ma[COLS + ["ma_customer_key"]].to_dict("records"), "period": period}, separators=(",", ":")) + "\n")
    jm.to_csv(out / f"join_map_{period}.txt", index=False, lineterminator="\n")
    return {"records": n, "MA": ma_counts, "FA": fa_counts, "unmapped_accounts": len(unmapped),
            "gl_rows_unmapped": int(base["_acct"].isin(unmapped).sum())}


def make_demo_data(out: Path, seed: int = 2026, n: int = 5000) -> dict:
    from scripts.make_broken_keys import rekey_frame
    out = Path(out)
    counts = {p: make_month(out, seed, p, n) for p in ("202607", "202608")}
    fa = pd.read_csv(out / "fa_report_202608.csv", dtype=str, keep_default_na=False)
    rek, truth = rekey_frame(fa, rate=0.08, seed=seed, empty_rate=0.01)
    rek.to_csv(out / "fa_report_202608_rekeyed.csv", index=False, lineterminator="\n")
    truth.to_csv(out / "truth_rekeyed.csv", index=False, lineterminator="\n")
    counts["rekeyed"] = {k: int(v) for k, v in truth["noise"].value_counts().sort_index().items()}
    (out / "README.md").write_text(
        "# Demo data (generated)\n\n"
        f"Made by `scripts/make_demo_data.py` (seed {seed}, {n} base transactions per month). Every ID, account and "
        "amount is invented; nothing comes from the hackathon dataset. The formats match it, so the same mapping and "
        "reconciliation steps apply.\n\n"
        "| File | System |\n|---|---|\n"
        "| `gl_report_YYYYMM.xml` | General Ledger (the anchor) |\n"
        "| `ma_YYYYMM.json` | Management Accounting (also served at `/api/demo/ma/transactions`) |\n"
        "| `fa_report_YYYYMM.csv` | Financial Accounting |\n"
        "| `join_map_YYYYMM.txt` | Account mapping across the three systems |\n"
        "| `fa_report_202608_rekeyed.csv`, `truth_rekeyed.csv` | August FA with 8% new keys and 1% empty keys, and its answer key |\n\n"
        "Injected breaks per system and month:\n\n```\n" + json.dumps(counts, indent=1) + "\n```\n")
    return counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "demo" / "data"))
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--n", type=int, default=5000)
    a = ap.parse_args(argv)
    c = make_demo_data(Path(a.out), a.seed, a.n)
    print(json.dumps(c, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
