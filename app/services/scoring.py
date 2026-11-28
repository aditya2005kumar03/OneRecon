"""Break prioritisation (explainable risk scoring).

score = 35% materiality + 40% inherent risk of the break type
      + 15% historical frequency + 10% deadline proximity

* Materiality uses the absolute monetary impact relative to a materiality
  cap with a concave curve (impact/cap)^0.4 (optionally
  FX-normalised). It deliberately does NOT use entity/account size, so small
  entities are never deprioritised (ethical-AI guardrail).
* Every component is stored so users can see why a break got its priority.
"""
from __future__ import annotations

import math
from datetime import date

from app.services import recon_engine as R
from app.services.rca import smoothed_rate

WEIGHTS = {"materiality": 0.35, "risk": 0.40, "history": 0.15, "deadline": 0.10}

TYPE_RISK = {
    (R.AMOUNT_MISMATCH, "Sign reversal"): 90, (R.AMOUNT_MISMATCH, "Magnitude error"): 90,
    (R.AMOUNT_MISMATCH, "Decimal shift"): 90, (R.AMOUNT_MISMATCH, "Negative amount"): 85,
    (R.AMOUNT_MISMATCH, "Zero amount"): 75, (R.AMOUNT_MISMATCH, "Major variance"): 70,
    (R.AMOUNT_MISMATCH, "Precision anomaly"): 60, (R.AMOUNT_MISMATCH, "Minor variance"): 35,
    R.MISSING_RECORD: 80, R.DUPLICATE_RECORD: 80, R.DUPLICATE_KEY: 75, R.UNEXPECTED_RECORD: 70,
    R.KEY_MISMATCH: 55, R.MAPPING_BREAK: 80, R.ATTRIBUTE_MISMATCH: 60, R.DATA_QUALITY: 65,
    (R.TIMING_DIFFERENCE, "Cross-period (cut-off)"): 70, R.TIMING_DIFFERENCE: 30,
    R.TOTAL_VARIANCE: 85, R.ROLLUP_VARIANCE: 50,
}


def priority_label(score: float) -> str:
    if score >= 70:
        return "critical"
    if score >= 50:
        return "high"
    if score >= 35:
        return "medium"
    return "low"


def materiality_score(impact: float, cap: float) -> float:
    impact = abs(impact or 0.0)
    if impact <= 0:
        return 0.0
    return round(100.0 * min(1.0, impact / cap) ** 0.4, 2)


def score_break(b: dict, freq: dict | None, materiality_cap: float = 1_000_000.0,
                deadline: date | None = None, today: date | None = None, fx_rates: dict | None = None) -> dict:
    ev = b.get("evidence") or {}
    impact = b.get("impact") or 0.0
    if b["category"] in (R.TIMING_DIFFERENCE, R.ATTRIBUTE_MISMATCH, R.MAPPING_BREAK):
        impact = ev.get("amount") or impact  # exposure of the mis-stated record
    if b["category"] == R.ROLLUP_VARIANCE and ev.get("residual") is not None and ev.get("fully_explained"):
        impact = abs(ev.get("residual") or 0.0) + 0.1 * abs(impact)
    cur = (b.get("currency") or ev.get("currency") or "")
    fx_note = ""
    if fx_rates and cur and str(cur).upper() in fx_rates:
        impact = impact * fx_rates[str(cur).upper()]
        fx_note = f" (converted from {cur})"
    m = materiality_score(impact, materiality_cap)
    risk = TYPE_RISK.get((b["category"], b.get("sub_category")), TYPE_RISK.get(b["category"], 50))
    if b["category"] == R.ROLLUP_VARIANCE and ev.get("fully_explained"):
        risk = 20
    hist, hist_note = 0.0, "no history"
    if freq and freq.get("runs"):
        n_type = freq["by_type"].get((b["category"], str(b.get("deviating_source"))), 0)
        n_acct = freq["by_account"].get((str(b.get("account")), str(b.get("deviating_source"))), 0) if b.get("account") else 0
        p_acct = smoothed_rate(n_acct, freq["runs"])
        p_type = min(1.0, n_type / max(freq["runs"], 1) / 500.0)  # >=500 per run => systemic
        hist = round(100 * max(p_acct, p_type), 2)
        hist_note = f"{n_acct} prior break(s) on this account/source, {n_type} of this type across {freq['runs']} run(s)"
    dl, dl_note = 50.0, "no close deadline set"
    if deadline:
        today = today or date.today()
        days = (deadline - today).days
        dl = 100.0 if days <= 0 else max(0.0, 100.0 - days * 10)
        dl_note = f"{days} day(s) to close deadline"
    if b["category"] == R.TIMING_DIFFERENCE and ev.get("cross_period"):
        dl = max(dl, 80.0)
        dl_note += "; crosses period boundary"
    total = (WEIGHTS["materiality"] * m + WEIGHTS["risk"] * risk + WEIGHTS["history"] * hist
             + WEIGHTS["deadline"] * dl)
    total = round(total, 2)
    return {
        "score": total, "priority": priority_label(total), "materiality_amount": round(abs(impact), 2),
        "breakdown": {
            "materiality": {"score": m, "weight": WEIGHTS["materiality"], "note": f"impact {abs(impact):,.2f}{fx_note} vs materiality cap {materiality_cap:,.0f}"},
            "risk": {"score": risk, "weight": WEIGHTS["risk"], "note": f"inherent risk of '{b.get('sub_category') or b['category']}'"},
            "history": {"score": hist, "weight": WEIGHTS["history"], "note": hist_note},
            "deadline": {"score": dl, "weight": WEIGHTS["deadline"], "note": dl_note},
            "fairness": "entity/account size is not a scoring input",
        },
    }
