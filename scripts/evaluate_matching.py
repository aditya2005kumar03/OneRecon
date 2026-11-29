"""Measure the matching passes against a scenario's answer key (truth.csv).

The reconciliation engine never sees the answer key; only this script does.

Two ways to get the matches:
    # in-process: reconcile the scenario folder directly (no server needed) and write the results doc
    python scripts/evaluate_matching.py --scenario datasets/scenarios/august_broken_keys --out docs/matching-results.md

    # from a run on a running server (e.g. the seeded "GL-MA-FA August 2026 (FA re-keyed)" workflow)
    python scripts/evaluate_matching.py --run 7 --truth datasets/scenarios/august_broken_keys/truth.csv

Definitions
    denominator  rows in truth.csv whose original key exists in the anchor (GL); others can never be matched
    tp / fp      a matched pair is a true positive when truth maps its source key to that anchor key
    precision    tp / (tp + fp), per pass and for all automatic passes together
    recall       tp / denominator
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PASSES = ("learned", "rule", "probabilistic")


def _ratio(a: int, b: int) -> float:
    return round(a / b, 6) if b else 0.0


def evaluate(matches: list[dict], suggestions: list[dict], truth: pd.DataFrame, anchor_keys: set[str],
             source: str = "FA") -> dict:
    t = truth.fillna("")
    keyed = {(nk if nk else f"#row{int(r)}"): (ok, nz) for nk, r, ok, nz in
             zip(t["new_key"], t["row"], t["original_key"], t["noise"])}
    reachable = {k: v for k, v in keyed.items() if v[0] in anchor_keys}
    denom = len(reachable)
    ms = [m for m in matches if m["source"] == source]
    sg = [s for s in suggestions if s["source"] == source]
    right = lambda x: keyed.get(x["source_key"], (None,))[0] == x["anchor_key"]  # noqa: E731
    passes = {}
    for p in PASSES:
        xs = [m for m in ms if m["pass"] == p]
        tp = sum(1 for m in xs if right(m))
        passes[p] = {"matched": len(xs), "tp": tp, "fp": len(xs) - tp, "precision": _ratio(tp, len(xs)) if xs else 1.0,
                     "recall": _ratio(tp, denom)}
    auto_tp = sum(1 for m in ms if right(m))
    sug_ok = sum(1 for s in sg if right(s))
    found_auto = {m["source_key"] for m in ms if right(m)}
    found_any = found_auto | {s["source_key"] for s in sg if right(s)}
    by_noise = {}
    for nz in sorted({v[1] for v in reachable.values()}):
        rows = [k for k, v in reachable.items() if v[1] == nz]
        by_noise[nz] = {"rows": len(rows), "automatic": _ratio(sum(k in found_auto for k in rows), len(rows)),
                        "with_suggestions": _ratio(sum(k in found_any for k in rows), len(rows))}
    return {
        "source": source, "truth_rows": len(keyed), "denominator": denom,
        "passes": passes,
        "automatic": {"matched": len(ms), "tp": auto_tp, "fp": len(ms) - auto_tp,
                      "precision": _ratio(auto_tp, len(ms)) if ms else 1.0, "recall": _ratio(auto_tp, denom)},
        "suggested": {"count": len(sg), "correct": sug_ok, "precision": _ratio(sug_ok, len(sg)) if sg else 1.0},
        "automatic_plus_suggested_recall": _ratio(len(found_any & set(reachable)), denom),
        "by_noise": by_noise,
        "missed": denom - len(found_any & set(reachable)),
    }


# ------------------------------------------------------------------ getting matches

def from_engine(scenario: Path, dataset: Path) -> tuple[list[dict], list[dict], set[str], dict]:
    """Reconcile the scenario folder in-process, exactly as a run does (auto-mapping + the join map)."""
    os.environ.setdefault("ONERECON_DATA_DIR", tempfile.mkdtemp(prefix="onerecon_eval_"))
    import httpx
    from app.services.ingestion import fetch_api, read_file
    from app.services.mapping_engine import SourceView, auto_map, bind_mapping_file
    from app.services.profiling import profile_frame
    from app.services.recon_engine import ReconSettings, ReconSource, reconcile
    from scripts.run_ma_servers import find_script, load_app
    gl = read_file(next(scenario.glob("gl_report_*.xml")))
    fa = read_file(next(scenario.glob("fa_report_*.csv")))
    jm = read_file(scenario / "join_map.txt")
    ma_script = next(scenario.glob("ma_api_server_*.py"))
    flask_app = load_app(ma_script).test_client()

    def handler(req):
        r = flask_app.get(req.url.raw_path.decode())
        return httpx.Response(r.status_code, content=r.data, headers={"content-type": "application/json"})
    ma, _ = fetch_api({"url": "http://ma.local/api/ma/transactions", "data_path": "data",
                       "pagination": {"page_size": 5000}}, httpx.Client(transport=httpx.MockTransport(handler)))
    vs = [SourceView(1, "GL", profile_frame(gl), gl), SourceView(2, "MA", profile_frame(ma), ma),
          SourceView(3, "FA", profile_frame(fa), fa)]
    m = auto_map(vs)
    acct = next(g for g in m["groups"] if g["requires_mapping_file"])
    acct["mapping_file"] = {"id": 1, **bind_mapping_file(acct, jm, {str(v.id): v for v in vs})}
    period = next(scenario.glob("fa_report_*.csv")).stem[-6:]
    res = reconcile([ReconSource(str(v.id), v.name, v.df, v.profile) for v in vs], m,
                    ReconSettings(period=f"{period[:4]}-{period[4:]}"), {"1": jm})
    return (res.matching["matches"], res.matching["suggestions"], set(gl["TransactionID"].astype(str)),
            res.stats["matching"])


def from_api(url: str, run_id: int, user: str, password: str) -> tuple[list[dict], list[dict], dict]:
    import httpx
    c = httpx.Client(base_url=url, timeout=120, trust_env=False)
    tok = c.post("/api/auth/login", json={"username": user, "password": password}).raise_for_status().json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    m = c.get(f"/api/runs/{run_id}/matches?limit=20000", headers=h).raise_for_status().json()
    sugg, seen, off = [], set(), 0
    q = "category=MISSING_RECORD,UNEXPECTED_RECORD,DUPLICATE_RECORD,KEY_MISMATCH,DATA_QUALITY"
    while True:
        page = c.get(f"/api/runs/{run_id}/breaks?{q}&limit=1000&offset={off}", headers=h).raise_for_status().json()
        for b in page["items"]:
            sm = b.get("suggested_match")
            if sm and sm.get("side") == "source" and (sm["source_key"], sm["candidate_key"]) not in seen:
                seen.add((sm["source_key"], sm["candidate_key"]))
                sugg.append({"source": sm["source"], "source_key": sm["source_key"], "anchor_key": sm["candidate_key"],
                             "probability": sm["probability"]})
        off += 1000
        if off >= page["total"]:
            break
    return m["items"], sugg, m["stats"]


# ------------------------------------------------------------------ report

def _pct(x: float) -> str:
    return f"{100 * x:.2f}%"


def markdown(r: dict, stats: dict, scenario_note: str) -> str:
    src = stats.get("sources", {}).get(r["source"], {})
    tr = src.get("probabilistic_training", {})
    lines = [
        "# Matching results (Phase 3)", "",
        f"Generated by `scripts/evaluate_matching.py` on {date.today().isoformat()}. {scenario_note}", "",
        "## Headline", "",
        f"- **{_pct(r['automatic_plus_suggested_recall'])}** of re-keyed and empty-key FA records were recovered "
        f"(matched automatically or suggested to an investigator), out of {r['denominator']:,} recoverable records.",
        f"- Automatic matches: **{r['automatic']['matched']:,}** at **{_pct(r['automatic']['precision'])} precision** "
        f"({r['automatic']['fp']} wrong), recall {_pct(r['automatic']['recall'])}.",
        f"- Suggestions for a person to confirm: {r['suggested']['count']}, of which {r['suggested']['correct']} are right.",
        f"- Not recovered: {r['missed']}.", "",
        "## By pass", "",
        "| Pass | Matched | Correct | Wrong | Precision | Share of recoverable records |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for p in PASSES:
        x = r["passes"][p]
        lines.append(f"| {p} | {x['matched']:,} | {x['tp']:,} | {x['fp']} | {_pct(x['precision'])} | {_pct(x['recall'])} |")
    lines += ["", "## By kind of damage", "",
              "| Noise in the scenario | Rows | Matched automatically | Matched or suggested |", "|---|---:|---:|---:|"]
    for nz, x in r["by_noise"].items():
        lines.append(f"| {nz} | {x['rows']:,} | {_pct(x['automatic'])} | {_pct(x['with_suggestions'])} |")
    lines += ["", "## Known limits", "",
              "- A record with two independent differences (for example a shifted date on top of an amount or "
              "currency that already disagreed with GL) scores below the suggestion threshold and stays a "
              "missing/unexpected pair of breaks. That is deliberate: precision is preferred to recall.",
              "- When a re-keyed record and a duplicate posting of it look identical, the data cannot say which "
              "one is the original. The probabilistic pass sends such contested pairs to a person "
              f"({src.get('ambiguous', 0)} here); the strict rule pass can still pick the duplicate when only it "
              "falls inside the date window, which is where the few wrong automatic matches come from.",
              "- The scenario is synthetic (generated from real August with a fixed seed). Thresholds were checked "
              "on a different seed (7) before this report was produced on seed 42.",
              "", "## Settings", "",
              f"- Passes and thresholds: `{json.dumps(stats.get('config', {}))}`",
              f"- Probabilistic model: trained by `{tr.get('method')}` on {tr.get('label_pairs', 0):,} exact-key pairs "
              f"(seed {tr.get('seed')}), prior {tr.get('prior', 0):.6f}, fields {', '.join(tr.get('fields', []))}.",
              f"- Duplicate postings kept out of the fallback passes: {src.get('excluded_twins', 0)}.", "",
              "## How to reproduce", "",
              "```",
              "python scripts/make_broken_keys.py",
              "python scripts/evaluate_matching.py --scenario datasets/scenarios/august_broken_keys --out docs/matching-results.md",
              "```", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", help="scenario folder (in-process evaluation)")
    ap.add_argument("--dataset", default=str(ROOT / "datasets" / "OneRecon_DataSet"))
    ap.add_argument("--run", type=int, help="run id on a server (API evaluation)")
    ap.add_argument("--truth", help="truth.csv (defaults to <scenario>/truth.csv)")
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--user", default="investigator1")
    ap.add_argument("--out", help="write the markdown report here")
    a = ap.parse_args(argv)
    if not a.scenario and not a.run:
        ap.error("give --scenario or --run")
    truth_path = Path(a.truth or Path(a.scenario) / "truth.csv")
    truth = pd.read_csv(truth_path, dtype={"new_key": str, "original_key": str, "noise": str}, keep_default_na=False)
    if a.scenario:
        matches, sugg, anchor_keys, stats = from_engine(Path(a.scenario), Path(a.dataset))
        note = f"Scenario: `{Path(a.scenario).as_posix()}` (see its README.md)."
    else:
        import getpass
        pw = os.environ.get("ONERECON_DEMO_INVESTIGATOR_PASSWORD") or getpass.getpass(f"Password for {a.user}: ")
        matches, sugg, stats = from_api(a.url, a.run, a.user, pw)
        from app.services.ingestion import read_file
        gl = read_file(next(truth_path.parent.glob("gl_report_*.xml")))
        anchor_keys = set(gl["TransactionID"].astype(str))
        note = f"Run {a.run} on {a.url}."
    r = evaluate(matches, sugg, truth, anchor_keys)
    print(json.dumps(r, indent=2))
    if a.out:
        Path(a.out).write_text(markdown(r, stats, note))
        print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
