"""AI Copilot - natural-language questions over reconciliation results.

A transparent intent engine (keyword/entity extraction over the question)
grounds every answer in the run's breaks and statistics, returning the facts
it used. If an LLM is configured it only rephrases those facts.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Break, ReconRun, Workflow
from app.services import llm
from app.services.recon_engine import CATEGORY_LABELS
from app.services.reporting import recommended_actions

FULL_NAMES = {"general ledger": "GL", "management accounting": "MA", "financial accounting": "FA",
              "regulatory reporting": "RR", "risk": "RISK", "middle office": "MO", "traders": "TRADERS"}
TERMS = {
    "timing difference": "A transaction booked on different dates in two systems. Within a period it has no P&L "
                         "effect; across a period boundary it is a cut-off break that distorts period totals.",
    "cut-off": "A record dated in a different period in one system - it moves the amount into another month's totals.",
    "duplicate posting": "A record that is identical to another in every field except its identifier - usually a "
                         "double load or a resubmitted message.",
    "mapping break": "The key of a record cannot be translated through the mapping file (e.g. join map), or maps to a "
                     "different account than the anchor system uses.",
    "roll-up variance": "A difference between dimension totals (e.g. per account or entity). OneRecon explains each "
                        "one by the transaction-level breaks underneath it.",
    "materiality": "The monetary size of a break's impact. OneRecon scores it on a log scale and never uses entity "
                   "size, so small entities are not deprioritised.",
    "maker checker": "Investigators (makers) submit the cause of a break; approvers (checkers) authorise or reject "
                     "it. Every step is in the audit trail.",
    "tolerance": "The allowed difference before a mismatch counts as a break (default 0.01 absolute or 0.1%).",
}
CAT_WORDS = {
    "duplicate": "DUPLICATE_RECORD", "missing": "MISSING_RECORD", "timing": "TIMING_DIFFERENCE", "date": "TIMING_DIFFERENCE",
    "currency": "ATTRIBUTE_MISMATCH", "mapping": "MAPPING_BREAK", "join map": "MAPPING_BREAK", "amount": "AMOUNT_MISMATCH",
    "unexpected": "UNEXPECTED_RECORD", "roll-up": "ROLLUP_VARIANCE", "rollup": "ROLLUP_VARIANCE", "total": "TOTAL_VARIANCE",
}
SUB_WORDS = {"zero": "Zero amount", "sign": "Sign reversal", "negative": "Negative amount", "magnitude": "Magnitude error",
             "scale": "Magnitude error", "precision": "Precision anomaly", "decimal": "Precision anomaly",
             "minor": "Minor variance", "major": "Major variance", "cut-off": "Cross-period (cut-off)",
             "cutoff": "Cross-period (cut-off)"}

SUGGESTIONS = ["Why does MA not match GL?", "How many critical breaks are open?", "Show the top 5 breaks",
               "What should we fix first?", "Explain the duplicate postings in FA", "Forecast breaks for next period"]


def _resolve_run(db: Session, workflow_id: int | None, run_id: int | None) -> ReconRun | None:
    if run_id:
        return db.get(ReconRun, run_id)
    q = select(ReconRun).where(ReconRun.status == "success")
    if workflow_id:
        q = q.where(ReconRun.workflow_id == workflow_id)
    return db.scalars(q.order_by(ReconRun.id.desc()).limit(1)).first()


def _systems(question: str, names: list[str]) -> list[str]:
    q = question.lower()
    found = []
    for full, short in FULL_NAMES.items():
        if full in q and short in names:
            found.append((q.index(full), short))
    for n in names:
        for m in re.finditer(rf"\b{re.escape(n.lower())}('s)?\b", q):
            found.append((m.start(), n))
    found.sort()
    out = []
    for _, n in found:
        if n not in out:
            out.append(n)
    return out


def _fmt(v) -> str:
    return f"{v:,.2f}" if isinstance(v, int | float | Decimal) else str(v)


def answer(db: Session, question: str, workflow_id: int | None = None, run_id: int | None = None) -> dict:
    q = (question or "").strip()
    if not q:
        return {"answer": "Ask me about breaks, systems, accounts or transactions.", "suggestions": SUGGESTIONS}
    run = _resolve_run(db, workflow_id, run_id)
    if run is None:
        return {"answer": "There is no successful reconciliation run yet. Run a workflow first, then ask me about it.",
                "suggestions": []}
    wf: Workflow = run.workflow
    names = [s.name for s in wf.sources]
    anchor = (run.stats or {}).get("anchor") or names[0]
    breaks = list(db.scalars(select(Break).where(Break.run_id == run.id)))
    txn = [b for b in breaks if b.level == "transaction"]
    ql = q.lower()
    facts: dict = {"workflow": wf.name, "run": run.run_no, "period": run.period}
    refs: list[Break] = []
    text = ""

    m_code = re.search(r"\bW\d+R\d+-\d{3,}\b", q, re.I)
    m_txn = re.search(r"\b[A-F0-9]{16}\b", q.upper())
    m_acct = re.search(r"\b(ACC\d{3,}|CUS-\d{3,}|FA-\d{3,})\b", q.upper())
    systems = _systems(q, names)
    cat = next((c for w, c in CAT_WORDS.items() if w in ql), None)
    sub = next((s for w, s in SUB_WORDS.items() if w in ql), None)

    def filt(items):
        out = items
        if cat:
            out = [b for b in out if b.category == cat]
        if sub:
            out = [b for b in out if b.sub_category == sub]
        if systems and not (("why" in ql or "match" in ql) and len(systems) >= 2):
            out = [b for b in out if any(s in str(b.deviating_source) for s in systems)]
        if "open" in ql:
            out = [b for b in out if b.status in ("OPEN", "REJECTED")]
        if "approved" in ql:
            out = [b for b in out if b.status == "APPROVED"]
        if "critical" in ql:
            out = [b for b in out if b.priority == "critical"]
        elif "high" in ql and "priority" in ql:
            out = [b for b in out if b.priority in ("critical", "high")]
        return out

    if m_code:
        b = next((x for x in breaks if x.code.upper() == m_code.group(0).upper()), None)
        if b:
            refs = [b]
            text = (f"**{b.code}** - {CATEGORY_LABELS.get(b.category)} / {b.sub_category} in {b.deviating_source} "
                    f"(priority {b.priority}, score {b.risk_score:.0f}).\n\n**Why:** {b.ai_root_cause}\n\n"
                    f"**Recommended action:** {b.ai_recommendation}\n\nStatus: {b.status}"
                    + (f" - justification: {b.resolution_cause}" if b.resolution_cause else ""))
        else:
            text = f"I could not find break {m_code.group(0)} in run #{run.run_no}."
    elif m_txn:
        k = m_txn.group(0)
        refs = [b for b in breaks if b.key == k]
        if refs:
            text = f"Transaction **{k}** has {len(refs)} break(s):\n" + "\n".join(
                f"- {b.code}: {b.sub_category} in {b.deviating_source} - {b.ai_root_cause}" for b in refs)
        else:
            text = f"Transaction {k} reconciled cleanly in run #{run.run_no} (no breaks)."
    elif m_acct:
        a = m_acct.group(0)
        refs = [b for b in breaks if str(b.account).upper() == a or a in str(b.values).upper()]
        c = Counter(f"{b.sub_category} ({b.deviating_source})" for b in refs if b.level == "transaction")
        text = (f"Account **{a}**: {len(refs)} break(s) in run #{run.run_no}. "
                + ("Mostly: " + ", ".join(f"{n} x {k}" for k, n in c.most_common(5)) if c else "No transaction-level breaks."))
    elif any(w in ql for w in ("predict", "forecast", "expect", "next period", "next month")):
        fc = (wf.config or {}).get("last_forecast")
        if fc and fc.get("expected"):
            top = fc["expected"][:6]
            text = "Forecast from historical patterns:\n" + "\n".join(
                f"- {e['source']}: ~{e['forecast']} {CATEGORY_LABELS.get(e['category'], e['category']).lower()} break(s) "
                f"(history {e['history']}, trend {e['trend']})" for e in top)
            if fc.get("alerts"):
                text += "\n\nProactive alerts:\n" + "\n".join(f"- {a['text']}" for a in fc["alerts"][:4])
            facts["forecast"] = top
        else:
            text = "No forecast yet - open the workflow's Review & Run step to generate one from history."
    elif ("why" in ql or "not match" in ql or "mismatch" in ql or "differ" in ql) and systems:
        a, b2 = (systems + [anchor])[:2] if len(systems) == 1 else systems[:2]
        if a == b2:
            b2 = anchor if a != anchor else names[1]
        pair = {a, b2}
        other = (pair - {anchor}).pop() if anchor in pair else a
        rel = [x for x in txn if other in str(x.deviating_source) or (anchor not in pair and b2 in str(x.deviating_source))]
        if cat:
            rel = [x for x in rel if x.category == cat]
        tot = (run.stats or {}).get("totals", {})
        lines = []
        for fld, t in tot.items():
            if a in t and b2 in t:
                lines.append(f"{fld}: {a} {_fmt(t[a])} vs {b2} {_fmt(t[b2])} (difference {_fmt(t[a] - t[b2])}).")
        c = Counter((x.category, x.sub_category) for x in rel)
        imp = Counter()
        for x in rel:
            imp[(x.category, x.sub_category)] += abs(x.materiality or 0)
        parts = [f"- {n} x {CATEGORY_LABELS.get(k[0])} / {k[1]} (exposure {_fmt(imp[k])})" for k, n in c.most_common(8)]
        refs = sorted(rel, key=lambda x: -x.risk_score)[:5]
        text = (f"**Why {a} does not match {b2}** (run #{run.run_no}, {run.period or 'no period'}):\n"
                + ("\n".join(lines) + "\n" if lines else "")
                + f"{len(rel)} transaction-level break(s) involve {other}:\n" + "\n".join(parts)
                + "\n\nHighest-risk examples:\n" + "\n".join(f"- {x.code}: {x.ai_root_cause}" for x in refs))
        acts = [ac for ac in recommended_actions(rel)][:3]
        if acts:
            text += "\n\n**Fix first:**\n" + "\n".join(f"{i}. {ac['action']}" for i, ac in enumerate(acts, 1))
        facts.update({"systems": [a, b2], "breakdown": {f"{k[0]}/{k[1]}": n for k, n in c.items()}})
    elif any(w in ql for w in ("what should", "recommend", "fix first", "action", "next step")):
        acts = recommended_actions(filt([b for b in txn if b.status in ("OPEN", "REJECTED")]))[:8]
        text = "Recommended actions, largest exposure first:\n" + "\n".join(
            f"{i}. {a['action']} - {a['breaks']} break(s), exposure {_fmt(a['exposure'])}" for i, a in enumerate(acts, 1))
        facts["actions"] = acts
    elif any(w in ql for w in ("top", "biggest", "largest", "highest", "worst", "riskiest", "show")):
        n = int(re.search(r"\b(\d{1,2})\b", ql).group(1)) if re.search(r"\b(\d{1,2})\b", ql) else 5
        refs = sorted(filt(txn), key=lambda x: -x.risk_score)[:n]
        text = f"Top {len(refs)} break(s) by risk score:\n" + "\n".join(
            f"- {b.code} [{b.priority} {b.risk_score:.0f}] {b.sub_category} in {b.deviating_source}, key {b.key}: {b.ai_root_cause}"
            for b in refs)
    elif any(w in ql for w in ("how many", "count", "number of", "total breaks")):
        items = filt(breaks if cat in ("ROLLUP_VARIANCE", "TOTAL_VARIANCE") else txn)
        c = Counter(f"{CATEGORY_LABELS.get(b.category)} / {b.sub_category}" for b in items)
        text = f"{len(items)} break(s) match" + (":\n" + "\n".join(f"- {k}: {v}" for k, v in c.most_common(10)) if items else ".")
        facts["count"] = len(items)
    elif any(w in ql for w in ("status", "progress", "reconciled", "summary", "overview")):
        tx = (run.stats or {}).get("transactional", {})
        st = Counter(b.status for b in breaks)
        text = (f"Run #{run.run_no} of '{wf.name}' ({run.status}). {tx.get('pct_reconciled', 'n/a')}% of "
                f"{tx.get('keys_total', 0):,} transactions fully reconciled. Breaks: {len(breaks):,} "
                f"(open {st.get('OPEN', 0)}, submitted {st.get('SUBMITTED', 0)}, approved {st.get('APPROVED', 0)}, "
                f"rejected {st.get('REJECTED', 0)}, linked roll-ups {st.get('LINKED', 0)}).\n\n"
                + "\n".join(f"- {line}" for line in (run.stats or {}).get("ai_summary", [])))
    elif any(w in ql for w in ("what is", "what's", "meaning", "define", "what does")) and any(t in ql for t in TERMS):
        t = next(t for t in TERMS if t in ql)
        text = f"**{t.title()}**: {TERMS[t]}"
    elif cat or sub:
        items = filt(txn if cat not in ("ROLLUP_VARIANCE", "TOTAL_VARIANCE") else breaks)
        c = Counter(b.deviating_source for b in items)
        refs = sorted(items, key=lambda x: -x.risk_score)[:5]
        label = sub or CATEGORY_LABELS.get(cat, cat)
        text = (f"{len(items)} '{label}' break(s): " + ", ".join(f"{k}: {v}" for k, v in c.most_common())
                + ("\n\nTypical cause: " + refs[0].ai_root_cause if refs else "")
                + ("\n\nRecommended: " + refs[0].ai_recommendation if refs else ""))
    else:
        text = ("I can answer questions such as:\n" + "\n".join(f"- {s}" for s in SUGGESTIONS)
                + "\n\nYou can also paste a break code (e.g. W1R1-00012), a transaction ID or an account.")

    facts["breaks"] = [{"code": b.code, "category": b.category, "sub_category": b.sub_category,
                        "source": b.deviating_source, "root_cause": b.ai_root_cause} for b in refs]
    polished = llm.complete(f"Question: {q}\n\nFacts (JSON):\n{json.dumps(facts, default=str)[:6000]}\n\n"
                            f"Draft answer:\n{text}\n\nRewrite the draft answer clearly using only these facts.")
    return {"answer": polished or text, "engine": "llm+facts" if polished else "deterministic",
            "run_id": run.id, "workflow_id": wf.id,
            "breaks": [{"id": b.id, "code": b.code} for b in refs], "suggestions": SUGGESTIONS[:4],
            "disclaimer": "AI assists; final decisions rest with authorised personnel."}
