"""Predictive reconciliation & proactive alerts.

* **Break forecast** - per (break type, system) the volume-normalised break
  rate of previous runs is projected forward with Holt's linear trend
  (double exponential smoothing) and scaled to the current load size.
* **Watch-list** - accounts that broke in previous runs, ranked by a
  Beta-binomial smoothed recurrence probability.
* **Pre-run signals** - issues already visible in the ingested data
  (duplicates, out-of-range amounts, cut-off dates, record-count gaps)
  translated into breaks that are expected before the run happens.
* **Back-testing** - after a run, predictions are scored against actual
  breaks (precision / recall) so users can judge how far to trust them.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from app.services.rca import smoothed_rate


def holt_forecast(series: list[float], alpha: float = 0.6, beta: float = 0.3) -> float:
    if not series:
        return 0.0
    if len(series) == 1:
        return float(series[0])
    level, trend = series[0], series[1] - series[0]
    for x in series[1:]:
        prev = level
        level = alpha * x + (1 - alpha) * (level + trend)
        trend = beta * (level - prev) + (1 - beta) * trend
    return max(0.0, level + trend)


def forecast(history: list[dict], current_records: dict[str, int] | None = None,
             validation_by_source: dict[str, dict] | None = None, anchor: str | None = None) -> dict:
    """history: [{run_id, period, records: {src: n}, breaks: [{category, deviating_source, account}]}] oldest first."""
    current_records = current_records or {}
    runs = len(history)
    series: dict[tuple, list[float]] = defaultdict(list)
    keys = set()
    for h in history:
        for b in h["breaks"]:
            if b.get("level", "transaction") == "transaction":
                keys.add((b["category"], str(b.get("deviating_source"))))
    for h in history:
        cnt = Counter((b["category"], str(b.get("deviating_source"))) for b in h["breaks"]
                      if b.get("level", "transaction") == "transaction")
        total_recs = max(sum(h.get("records", {}).values()), 1)
        for k in keys:
            series[k].append(cnt.get(k, 0) * 1000.0 / total_recs)
    cur_total = sum(current_records.values()) or (sum(history[-1].get("records", {}).values()) if history else 0)
    expected = []
    for (cat, src), rates in series.items():
        rate = holt_forecast(rates)
        n = rate * cur_total / 1000.0
        hist_counts = [round(r * max(sum(h.get("records", {}).values()), 1) / 1000.0) for r, h in zip(rates, history)]
        trend = "up" if len(rates) >= 2 and rates[-1] > rates[-2] * 1.1 else (
            "down" if len(rates) >= 2 and rates[-1] < rates[-2] * 0.9 else "flat")
        expected.append({"category": cat, "source": src, "history": hist_counts, "forecast": round(n),
                         "rate_per_1000": round(rate, 3), "trend": trend})
    expected.sort(key=lambda e: -e["forecast"])

    acct_counts: Counter = Counter()
    acct_runs: dict = defaultdict(set)
    acct_types: dict = defaultdict(Counter)
    for h in history:
        for b in h["breaks"]:
            if b.get("account") and b.get("level", "transaction") == "transaction":
                k = (str(b["account"]), str(b.get("deviating_source")))
                acct_runs[k].add(h["run_id"])
                acct_counts[k] += 1
                acct_types[k][b["category"]] += 1
    watch = []
    for k, rs in acct_runs.items():
        p = smoothed_rate(len(rs), runs)
        watch.append({"account": k[0], "source": k[1], "runs_with_breaks": len(rs), "runs": runs,
                      "prior_breaks": acct_counts[k], "probability": round(p, 3),
                      "typical": acct_types[k].most_common(1)[0][0]})
    watch.sort(key=lambda w: (-w["probability"], -w["prior_breaks"]))

    alerts = []
    for e in expected[:6]:
        if e["forecast"] >= 5:
            alerts.append({"level": "warning" if e["trend"] != "up" else "critical",
                           "text": f"{e['source']} is expected to produce ~{e['forecast']} '{e['category'].replace('_', ' ').lower()}' "
                                   f"break(s) this period (history {e['history']}, trend {e['trend']}). Review the {e['source']} feed before close."})
    for w in watch[:5]:
        if w["runs_with_breaks"] >= 2 or (runs == 1 and w["prior_breaks"] >= 2):
            alerts.append({"level": "info",
                           "text": f"{w['source']} often breaks on account {w['account']} ({w['runs_with_breaks']} of {w['runs']} "
                                   f"run(s), mostly {w['typical'].replace('_', ' ').lower()}); flag for review."})

    signals = []
    vb = validation_by_source or {}
    for src, v in vb.items():
        for issue in v.get("issues", []):
            chk = issue.get("check")
            if chk == "content_duplicates":
                signals.append({"source": src, "expect": "DUPLICATE_RECORD", "count": issue["count"],
                                "text": f"{issue['count']} probable double posting(s) detected in {src} at ingestion"})
            elif chk == "outlier":
                signals.append({"source": src, "expect": "AMOUNT_MISMATCH", "count": issue["count"],
                                "text": f"{issue['count']} anomalous amount(s) in {src} are likely to break"})
            elif chk == "period":
                signals.append({"source": src, "expect": "TIMING_DIFFERENCE", "count": issue["count"],
                                "text": f"{issue['count']} {src} record(s) dated outside the period - expect cut-off breaks"})
    if anchor and anchor in current_records:
        for src, n in current_records.items():
            if src != anchor and n < current_records[anchor]:
                signals.append({"source": src, "expect": "MISSING_RECORD", "count": current_records[anchor] - n,
                                "text": f"{src} has {current_records[anchor] - n:,} fewer records than {anchor} - expect at least that many missing records"})
    return {"runs_used": runs, "expected": expected, "watchlist": watch[:50], "alerts": alerts, "signals": signals,
            "method": "Holt linear trend on volume-normalised break rates; Beta(1,3)-smoothed account recurrence"}


def backtest(prediction: dict, actual_breaks: list[dict]) -> dict:
    actual_accounts = {(str(b.get("account")), str(b.get("deviating_source"))) for b in actual_breaks
                       if b.get("level") == "transaction" and b.get("account")}
    flagged = [(w["account"], w["source"]) for w in prediction.get("watchlist", []) if w["probability"] >= 0.3]
    hits = sum(1 for f in flagged if f in actual_accounts)
    exp = {(e["category"], e["source"]): e["forecast"] for e in prediction.get("expected", [])}
    act = Counter((b["category"], str(b.get("deviating_source"))) for b in actual_breaks if b.get("level") == "transaction")
    errors = [{"category": c, "source": s, "forecast": f, "actual": act.get((c, s), 0)} for (c, s), f in exp.items()]
    mape_items = [abs(e["forecast"] - e["actual"]) / e["actual"] for e in errors if e["actual"]]
    return {"watchlist_flagged": len(flagged), "watchlist_hits": hits,
            "watchlist_precision": round(hits / len(flagged), 3) if flagged else None,
            "volume_errors": errors, "volume_mape": round(sum(mape_items) / len(mape_items), 3) if mape_items else None}
