"""Root-cause analysis (RCA) for breaks.

Two layers, both explainable:

1. **Signature analysis** - deterministic detectors over the break evidence
   (ratio, sign, precision, presence pattern, twin records, period boundary,
   mapping coverage ...) produce a cause, a confidence and a recommended action.
2. **Learning from justifications** - a classifier trained on breaks that
   investigators explained and approvers authorised in previous runs
   suggests the most likely resolution category, with the similar past
   justifications that support it. It is a suggestion only: humans decide.
"""
from __future__ import annotations

from collections import Counter

import numpy as np

from app.services import recon_engine as R

RESOLUTION_CATEGORIES = [
    "Interface / feed failure", "Timing / cut-off", "Duplicate posting", "Manual adjustment",
    "Mapping / static data", "FX / rounding", "Sign convention", "Keying error", "Key mismatch", "Data quality",
    "Accepted difference (within policy)", "Other",
]


def _fmt(v) -> str:
    try:
        return f"{float(v):,.2f}"
    except (TypeError, ValueError):
        return str(v)


def explain(b: dict, anchor: str) -> dict:
    cat, sub, ev = b["category"], b["sub_category"], b.get("evidence", {})
    dev = b.get("deviating_source") or "?"
    vals = b.get("values", {})
    key = b["key"]
    agree = ", ".join(ev.get("agreeing_sources") or [ev.get("reference") or anchor])
    ref_val = vals.get(ev.get("reference") or anchor) if isinstance(vals.get(ev.get("reference") or anchor), str | int | float) else None
    if ref_val is None and ev.get("agreeing_sources"):
        ref_val = vals.get(ev["agreeing_sources"][0])
    dev_val = vals.get(dev) if isinstance(vals.get(dev), str | int | float) else None
    cause, rec, conf, rcat = "", "", 0.5, "Other"

    if cat == R.AMOUNT_MISMATCH:
        pct = ev.get("pct")
        diff = ev.get("difference")
        if sub == "Zero amount":
            cause = (f"{dev} reports 0.00 for {key} while {agree} report {_fmt(ref_val)}. A zero normally means the "
                     f"amount failed to populate (null defaulted to 0) or the posting was voided in {dev} only.")
            rec, conf, rcat = f"Re-extract the {dev} record or confirm the void; restore the amount to {_fmt(ref_val)}.", 0.9, "Interface / feed failure"
        elif sub == "Sign reversal":
            cause = (f"{dev} carries {_fmt(dev_val)} - the same magnitude as {agree} with the opposite sign, i.e. the "
                     f"debit/credit convention is reversed in the {dev} feed.")
            rec, conf, rcat = f"Fix the Dr/Cr sign mapping in the {dev} interface for '{_desc(vals)}' transactions.", 0.95, "Sign convention"
        elif sub == "Negative amount":
            cause = (f"{dev} amount is negative ({_fmt(dev_val)}) while {agree} show {_fmt(ref_val)}; this also breaches "
                     f"the amount range rule (R04). Likely an unapproved reversal/credit note booked only in {dev}, or a "
                     f"sign error combined with a changed value.")
            rec, conf, rcat = f"Check for a reversal in {dev}; if none was intended, correct the amount to {_fmt(ref_val)}.", 0.8, "Keying error"
        elif sub in ("Magnitude error", "Decimal shift"):
            ratio = abs(ev.get("ratio") or 0)
            if sub == "Decimal shift":
                cause = (f"{dev} value is 10^{ev.get('power_of_ten')} times the {agree} value - the decimal point is shifted "
                         f"(unit/scale conversion error).")
                conf = 0.92
            else:
                cause = (f"{dev} value {_fmt(dev_val)} is {ratio:,.1f}x the {agree} value {_fmt(ref_val)} - a magnitude error "
                         f"(scale/unit conversion or a fat-finger entry), not a rate or rounding effect.")
                conf = 0.85
            rec, rcat = f"Correct the {dev} amount; review unit/scale handling for {ev.get('currency') or 'this currency'} in the {dev} load.", "Keying error"
        elif sub == "Precision anomaly":
            cause = (f"{dev} amount has {ev.get('decimals')} decimal places ({dev_val}) and differs by {pct:+.2f}% - a derived "
                     f"or recalculated value (e.g. FX conversion or allocation) was sent instead of the booked amount.")
            rec, conf, rcat = f"Make {dev} source the booked amount and round to 2 dp; check its FX/allocation step.", 0.75, "FX / rounding"
        elif sub == "Minor variance":
            cause = (f"Small variance of {pct:+.2f}% ({_fmt(diff)}) between {dev} and {agree}. Typical causes: FX revaluation "
                     f"at different rates, fees/charges netted in one system, or a partial posting.")
            rec, conf, rcat = f"Compare FX rates and fee treatment between {agree} and {dev}; accept if within policy, else adjust.", 0.6, "FX / rounding"
        elif sub == "Major variance":
            cause = (f"{dev} amount differs by {pct:+.2f}% ({_fmt(diff)}) from {agree} with no systematic pattern (not sign, "
                     f"scale or precision) - most likely a manual amendment or a wrong amount keyed in {dev}.")
            rec, conf, rcat = f"Obtain the source document and correct the {dev} amount to {_fmt(ref_val)}.", 0.55, "Keying error"
        else:
            cause = f"{dev} amount is missing or not numeric while {agree} report {_fmt(ref_val)}."
            rec, conf, rcat = f"Repair the {dev} amount field.", 0.7, "Data quality"
    elif cat == R.MISSING_RECORD:
        miss = ev.get("missing_in", [])
        pres = ev.get("present_in", [])
        base = (f"Transaction {key} ({_fmt(ev.get('amount'))}, dated {ev.get('date')}) exists in {', '.join(pres)} "
                f"but not in {', '.join(miss)}.")
        if len(pres) == 1:
            cause = base + f" It was never propagated downstream - an interface failure between {pres[0]} and {', '.join(miss)}."
            conf, rcat = 0.8, "Interface / feed failure"
        elif ev.get("near_period_end"):
            cause = base + " It is dated at period end, so it was most likely posted late (cut-off) in the missing system."
            conf, rcat = 0.8, "Timing / cut-off"
        else:
            cause = base + f" Most likely dropped by the {', '.join(miss)} extract/interface (filter or rejected record)."
            conf, rcat = 0.75, "Interface / feed failure"
        rec = f"Check the {', '.join(miss)} interface logs and extract filters for {key}; re-send or post the record."
    elif cat == R.DUPLICATE_RECORD:
        cause = (f"{key} exists only in {dev} and is identical in every field to {ev.get('twin_key')}"
                 + (" (which is matched to the anchor)" if ev.get("twin_in_anchor") else "")
                 + f" - a double posting in {dev}.")
        rec, conf, rcat = f"Reverse the duplicate entry {key} in {dev}; check {dev} for idempotent loading.", 0.95, "Duplicate posting"
    elif cat == R.DUPLICATE_KEY:
        cause = f"Key {key} appears more than once in {dev}; only the first occurrence was reconciled."
        rec, conf, rcat = f"Remove or re-key the duplicate in {dev}.", 0.9, "Duplicate posting"
    elif cat == R.UNEXPECTED_RECORD:
        cause = (f"{key} ({_fmt(ev.get('amount'))}) exists only in {dev} with no counterpart in {anchor} and no identical "
                 f"twin - a manual adjustment or an entry booked directly in {dev}.")
        rec, conf, rcat = f"Obtain support for the entry; post it in {anchor} or reverse it in {dev}.", 0.6, "Manual adjustment"
    elif cat == R.KEY_MISMATCH:
        cause = (f"{key} in {dev} has the same account, amount and a close date as {ev.get('candidate_key')} - likely the same "
                 f"transaction recorded under a different key.")
        rec, conf, rcat = f"Align the transaction identifiers between {anchor} and {dev}.", 0.8, "Mapping / static data"
    elif cat == R.TIMING_DIFFERENCE:
        days = ev.get("days") or 0
        direction = "later" if days > 0 else "earlier"
        cause = f"{dev} booked {key} {abs(days)} day(s) {direction} ({ev.get('value')}) than {ev.get('reference')} ({ev.get('reference_value')})."
        if ev.get("cross_period"):
            cause += " The date falls in a different period, so this is a cut-off break that also distorts period totals."
            conf, rcat = 0.9, "Timing / cut-off"
            rec = f"Correct the {dev} posting date or accrue the entry in the right period."
        else:
            conf, rcat = 0.8, "Timing / cut-off"
            rec = f"Align the {dev} value/posting date with {ev.get('reference')}; no P&L impact within the period."
    elif cat == R.ATTRIBUTE_MISMATCH:
        fld = b.get("field", "attribute")
        if "curr" in fld.lower():
            cause = (f"{dev} records currency {ev.get('value')} while {ev.get('reference')} records {ev.get('reference_value')} "
                     f"for the same amount - a static-data / currency-mapping error (the amount was not converted, only "
                     f"mislabelled).")
            rec, conf, rcat = f"Correct the currency code in {dev} and review its currency mapping table.", 0.85, "Mapping / static data"
        else:
            cause = f"{fld} differs: {dev} has '{ev.get('value')}' vs '{ev.get('reference_value')}' in {ev.get('reference')}."
            rec, conf, rcat = f"Align {fld} in {dev} with {ev.get('reference')}.", 0.6, "Mapping / static data"
    elif cat == R.MAPPING_BREAK:
        canon = ev.get("canonical", {})
        others = {k: v for k, v in vals.items() if k != dev}
        if dev == anchor or "not in mapping file" in sub:
            target = next((v for v in canon.values() if v), None)
            cause = (f"{dev} key {vals.get(dev)} is not in the mapping file (join map), so it cannot be linked. "
                     + (f"{', '.join(f'{k}={v}' for k, v in others.items())} map to {target}. " if target else "")
                     + f"Either the mapping file is missing an entry for {vals.get(dev)} or {dev} posted to the wrong key.")
            rec = (f"Update the mapping file: add {vals.get(dev)} <-> {' <-> '.join(str(v) for v in others.values())}"
                   + (f", or correct the {dev} key to {target}." if target else "."))
        else:
            cause = (f"{dev} key {vals.get(dev)} maps to {canon.get(dev)} but {anchor} records {canon.get(anchor)} - the "
                     f"records are attributed to different accounts.")
            rec = f"Correct the {dev} key or the mapping-file entry for {vals.get(dev)}."
        conf, rcat = 0.85, "Mapping / static data"
    elif cat in (R.ROLLUP_VARIANCE, R.TOTAL_VARIANCE):
        ex = ev.get("explained", {})
        items = ex.get("items", [])
        cnt = Counter(i["sub_category"] for i in items)
        parts = ", ".join(f"{n} x {s}" for s, n in cnt.most_common(4))
        scope = (f"{ev.get('dimension')} {ev.get('dimension_value')}" if cat == R.ROLLUP_VARIANCE else "grand total")
        cause = f"{dev} {scope} differs from {anchor} by {_fmt(ev.get('variance'))}."
        if ev.get("fully_explained") or (abs(ev.get("residual") or 0) <= 1 and items):
            cause += f" Fully explained by {ex.get('count', len(items))} transaction-level break(s){': ' + parts if parts else ''}."
            rec, conf, rcat = "Resolve the underlying transaction breaks; the roll-up clears automatically.", 0.95, "Other"
        else:
            cause += (f" {ex.get('count', len(items))} transaction break(s) explain {_fmt(ex.get('total'))}"
                      f"{' (' + parts + ')' if parts else ''}; {_fmt(ev.get('residual'))} remains unexplained - check "
                      f"aggregation filters, hierarchy mappings or entries booked to other dimension members.")
            rec, conf, rcat = "Investigate the unexplained residual at transaction level.", 0.6, "Other"
    elif cat == R.DATA_QUALITY:
        cause = f"{dev} record has an empty match key and cannot be reconciled."
        rec, conf, rcat = f"Populate the key in {dev}.", 0.9, "Data quality"
    else:
        cause, rec = f"{R.CATEGORY_LABELS.get(cat, cat)}: {sub}", "Investigate"
    return {"root_cause": cause, "recommendation": rec, "confidence": round(conf, 2), "suggested_category": rcat}


def _desc(vals: dict) -> str:
    for v in vals.values():
        if isinstance(v, dict) and v.get("Description"):
            return v["Description"]
    return "these"


# ------------------------------------------------------------------ learning from justifications

def break_features(b: dict) -> dict:
    ev = b.get("evidence") or {}
    pct = abs(ev.get("pct") or b.get("difference_pct") or 0)
    return {
        "category": b.get("category"), "sub": b.get("sub_category", "")[:40],
        "source": str(b.get("deviating_source")), "field": b.get("field"),
        "pct_bucket": "na" if not pct else ("<1" if pct < 1 else "<10" if pct < 10 else "<100" if pct < 100 else ">=100"),
    }


class RCALearner:
    """k-NN style learner over categorical break features (exact-match weighted voting).

    Trained on approved breaks (label = resolution category chosen by the
    investigator and authorised by the approver). Transparent: the suggestion
    lists the similar past breaks and their justifications.
    """
    WEIGHTS = {"category": 3.0, "sub": 2.0, "source": 1.5, "field": 1.0, "pct_bucket": 0.5}

    def __init__(self, history: list[dict]):
        self.samples = [(break_features(h), h) for h in history if h.get("resolution_category")]

    @property
    def size(self) -> int:
        return len(self.samples)

    def suggest(self, b: dict, k: int = 15) -> dict | None:
        if len(self.samples) < 3:
            return None
        f = break_features(b)
        scored = []
        for sf, h in self.samples:
            sim = sum(w for kk, w in self.WEIGHTS.items() if sf.get(kk) == f.get(kk))
            if sf["category"] != f["category"]:
                continue
            scored.append((sim, h))
        if not scored:
            return None
        scored.sort(key=lambda x: -x[0])
        top = scored[:k]
        votes: Counter = Counter()
        for sim, h in top:
            votes[h["resolution_category"]] += sim
        label, weight = votes.most_common(1)[0]
        total = sum(votes.values()) or 1
        examples = [{"code": h.get("code"), "run_id": h.get("run_id"), "cause": (h.get("resolution_cause") or "")[:240],
                     "category": h["resolution_category"], "similarity": round(sim / sum(self.WEIGHTS.values()), 2)}
                    for sim, h in top if h["resolution_category"] == label][:3]
        return {"category": label, "confidence": round(weight / total * min(1.0, len(top) / 5), 2),
                "based_on": len(top), "examples": examples,
                "text": f"{len([1 for _, h in top if h['resolution_category'] == label])} of {len(top)} similar approved "
                        f"breaks were justified as '{label}'."}


def frequency_index(history: list[dict]) -> dict:
    """Counts of past breaks per (category, source) and per (account, source) for scoring/prediction."""
    by_type: Counter = Counter()
    by_account: Counter = Counter()
    runs = set()
    for h in history:
        runs.add(h.get("run_id"))
        by_type[(h["category"], str(h.get("deviating_source")))] += 1
        if h.get("account"):
            by_account[(str(h["account"]), str(h.get("deviating_source")))] += 1
    return {"by_type": by_type, "by_account": by_account, "runs": max(len(runs), 0)}


def smoothed_rate(count: int, runs: int, alpha: float = 1.0, beta: float = 3.0) -> float:
    """Beta-binomial smoothed recurrence probability (avoids over-reacting to one run)."""
    if runs <= 0:
        return 0.0
    return float((min(count, runs) + alpha) / (runs + alpha + beta))


__all__ = ["explain", "RCALearner", "frequency_index", "smoothed_rate", "RESOLUTION_CATEGORIES", "np"]
