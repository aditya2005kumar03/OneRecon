"""Regulator-ready reports: PDF (ReportLab), Excel (openpyxl) and CSV.

Contents: executive summary, ingestion & validation evidence, field mapping,
totals reconciliation, break summary, prioritised breaks with AI explanations
and recommended actions, maker-checker status, audit-trail extract and the
compliance statement that final decisions rest with authorised personnel.
"""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from decimal import Decimal
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

from app.config import get_settings


def _status(run) -> str:
    return getattr(run, "final_status", None) or run.status
from app.services.masking import mask_value
from app.services.recon_engine import CATEGORY_LABELS

DISCLAIMER = ("Compliance statement: This report was produced by OneRecon. AI/ML root-cause analyses, priorities and "
              "recommendations are decision-support only. Final decisions on every break rest with authorised "
              "personnel (Investigator as maker, Approver as checker), whose actions are recorded in the audit trail.")

ACTION_TEMPLATES = {
    ("MAPPING_BREAK", None): "Update the mapping file (join map) for {n} key(s) in {src} or correct the keys at source",
    ("DUPLICATE_RECORD", None): "Reverse {n} duplicate posting(s) in {src} and make the {src} load idempotent",
    ("MISSING_RECORD", None): "Re-send / post {n} missing record(s) to {src}; review the {src} interface filters",
    ("UNEXPECTED_RECORD", None): "Obtain support for {n} record(s) booked only in {src}",
    ("TIMING_DIFFERENCE", None): "Align posting dates for {n} record(s) in {src}; accrue cross-period items",
    ("ATTRIBUTE_MISMATCH", None): "Correct static data ({field}) for {n} record(s) in {src}",
    ("AMOUNT_MISMATCH", "Zero amount"): "Restore {n} zeroed amount(s) in {src} (failed population)",
    ("AMOUNT_MISMATCH", "Sign reversal"): "Fix debit/credit sign mapping in {src} ({n} record(s))",
    ("AMOUNT_MISMATCH", "Negative amount"): "Review {n} negative amount(s) in {src} (unapproved reversals?)",
    ("AMOUNT_MISMATCH", "Magnitude error"): "Correct {n} magnitude/scale error(s) in {src}",
    ("AMOUNT_MISMATCH", "Decimal shift"): "Correct {n} decimal-shift error(s) in {src}",
    ("AMOUNT_MISMATCH", "Precision anomaly"): "Make {src} send booked amounts rounded to 2 dp ({n} record(s))",
    ("AMOUNT_MISMATCH", "Minor variance"): "Review FX/fee treatment for {n} small variance(s) in {src}",
    ("AMOUNT_MISMATCH", "Major variance"): "Correct {n} keyed amount(s) in {src} against source documents",
}


def recommended_actions(breaks: list) -> list[dict]:
    groups: dict = defaultdict(lambda: {"n": 0, "impact": Decimal(0), "field": ""})
    for b in breaks:
        if getattr(b, "level", None) != "transaction":
            continue
        k = (b.category, b.sub_category if b.category == "AMOUNT_MISMATCH" else None, b.deviating_source)
        g = groups[k]
        g["n"] += 1
        g["impact"] += abs(b.materiality or 0)
        g["field"] = b.field
    out = []
    for (cat, sub, src), g in sorted(groups.items(), key=lambda kv: -kv[1]["impact"]):
        tpl = ACTION_TEMPLATES.get((cat, sub)) or ACTION_TEMPLATES.get((cat, None)) or "Investigate {n} {cat} break(s) in {src}"
        out.append({"action": tpl.format(n=g["n"], src=src, field=g["field"], cat=cat), "category": cat,
                    "sub_category": sub or "", "source": src, "breaks": g["n"], "exposure": float(round(g["impact"], 2))})
    return out


def _m(v, fields, field_name, mask):
    return mask_value(v) if mask and field_name in fields and v is not None else v


def _break_row(b, mask: bool, fields: set) -> dict:
    key = b.key
    acct = b.account
    if mask and acct:
        acct = mask_value(acct)
    if mask and b.level == "dimension" and ":" in key:
        lbl, _, val = key.partition(":")
        key = f"{lbl}:{mask_value(val)}"
    vals = b.values or {}
    vtxt = "; ".join(f"{k}={_m(v, fields, b.field, mask) if not isinstance(v, dict) else 'record'}" for k, v in vals.items())
    return {"Code": b.code, "Level": b.level, "Category": CATEGORY_LABELS.get(b.category, b.category),
            "Sub-category": b.sub_category, "Key": key, "Account": acct or "", "Field": b.field,
            "Deviating system": b.deviating_source or "", "Values": vtxt,
            "Difference": b.difference if b.difference is not None else "", "Priority": b.priority,
            "Risk score": b.risk_score, "AI root cause": b.ai_root_cause, "AI confidence": b.ai_confidence,
            "Recommended action": b.ai_recommendation, "Status": b.status,
            "Resolution category": b.resolution_category or "", "Justification": b.resolution_cause or "",
            "Justification source": b.cause_source or "", "Submitted by": b.submitted_by or "",
            "Decided by": b.decided_by or "", "Approver comment": b.approver_comment or "",
            "Ticket": b.ticket_ref or ""}


def _paths(run) -> dict:
    d = get_settings().reports_dir
    stem = f"onerecon_wf{run.workflow_id}_run{run.run_no}_{run.id}"
    return {"pdf": d / f"{stem}.pdf", "xlsx": d / f"{stem}.xlsx", "csv": d / f"{stem}_breaks.csv"}


def build_csv(run, breaks, mask: bool, fields: set) -> str:
    p = _paths(run)["csv"]
    rows = [_break_row(b, mask, fields) for b in breaks]
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else ["Code"])
        w.writeheader()
        w.writerows(rows)
    return str(p)


def build_xlsx(run, workflow, breaks, sources, mapping, audit_rows, mask: bool, fields: set) -> str:
    p = _paths(run)["xlsx"]
    wb = Workbook()
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="0B5D4B")

    def sheet(ws, header, rows, widths=None):
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill = head, fill
        for r in rows:
            ws.append(r)
        ws.freeze_panes = "A2"
        for i, h in enumerate(header, 1):
            ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(h, min(max(len(str(h)) + 4, 12), 60))

    ws = wb.active
    ws.title = "Summary"
    st = run.stats or {}
    ws.append(["OneRecon reconciliation report"])
    ws["A1"].font = Font(bold=True, size=14)
    for k, v in [("Workflow", workflow.name), ("Period", run.period or workflow.period or ""), ("Run", run.run_no),
                 ("Status", _status(run)), ("Started", str(run.started_at or "")), ("Finished", str(run.finished_at or "")),
                 ("Triggered by", run.triggered_by), ("Records reconciled (keys)", st.get("transactional", {}).get("keys_total")),
                 ("% fully reconciled", st.get("transactional", {}).get("pct_reconciled")),
                 ("Total breaks", st.get("breaks", {}).get("total")), ("Error", run.error or ""),
                 ("Generated", datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")), ("", ""), ("Compliance", DISCLAIMER)]:
        ws.append([k, v])
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 100
    ws.cell(ws.max_row, 2).alignment = Alignment(wrap_text=True)

    rows = [_break_row(b, mask, fields) for b in breaks]
    if rows:
        sheet(wb.create_sheet("Breaks"), list(rows[0].keys()), [list(r.values()) for r in rows],
              {"AI root cause": 80, "Recommended action": 60, "Values": 50, "Justification": 50})
    cnt = Counter((b.category, b.sub_category, b.deviating_source, b.status) for b in breaks)
    sheet(wb.create_sheet("By category"), ["Category", "Sub-category", "System", "Status", "Breaks"],
          [[CATEGORY_LABELS.get(c, c), s, d, stt, n] for (c, s, d, stt), n in sorted(cnt.items())])
    tot_rows = []
    for fld, t in (st.get("totals") or {}).items():
        anchor = st.get("anchor")
        for sname, v in t.items():
            tot_rows.append([fld, sname, v, round(v - t.get(anchor, 0), 2) if anchor else ""])
    sheet(wb.create_sheet("Totals"), ["Field", "System", "Total", "Variance vs anchor"], tot_rows)
    sheet(wb.create_sheet("Sources"), ["Source", "Method", "Records", "Ingestion ms", "Status", "Validation errors",
                                       "Validation warnings", "Reviewed by"],
          [[s.name, s.method, s.records, s.duration_ms, s.status, (s.validation or {}).get("summary", {}).get("errors"),
            (s.validation or {}).get("summary", {}).get("warnings"), s.reviewed_by or ""] for s in sources])
    names = {str(s.id): s.name for s in sources}
    sheet(wb.create_sheet("Mapping"), ["Group", "Role", "Status", "Origin", "Members", "Mapping file"],
          [[g["name"], g.get("role"), g.get("status"), g.get("origin"),
            "; ".join(f"{names.get(k, k)}.{v}" for k, v in g.get("members", {}).items()),
            (g.get("mapping_file") or {}).get("name", "")] for g in (mapping or {}).get("groups", [])])
    acts = recommended_actions(breaks)
    sheet(wb.create_sheet("Recommended actions"), ["Action", "Category", "Sub-category", "System", "Breaks", "Exposure"],
          [[a["action"], a["category"], a["sub_category"], a["source"], a["breaks"], a["exposure"]] for a in acts],
          {"Action": 90})
    sheet(wb.create_sheet("Audit trail"), ["Timestamp", "User", "Role", "Action", "Entity", "Details", "Justification source"],
          [[str(a.ts), a.username, a.role, a.action, f"{a.entity_type}:{a.entity_id}", str(a.details)[:500],
            a.justification_source or ""] for a in audit_rows], {"Details": 90})
    wb.save(p)
    return str(p)


def build_pdf(run, workflow, breaks, sources, mapping, audit_rows, mask: bool, fields: set,
              ai_summary: list[str] | None = None) -> str:
    p = _paths(run)["pdf"]
    doc = SimpleDocTemplate(str(p), pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm, title=f"OneRecon - {workflow.name}")
    ss = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=ss["BodyText"], fontSize=9, leading=12)
    small = ParagraphStyle("small", parent=body, fontSize=7.5, leading=9.5, alignment=TA_LEFT)
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], textColor=colors.HexColor("#0B5D4B"))
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=colors.HexColor("#0B5D4B"), spaceBefore=8)
    green = colors.HexColor("#0B5D4B")

    def table(data, widths=None, font=8):
        t = Table(data, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), green), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), font), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#C8D3CF")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F7F5")]),
        ]))
        return t

    def P(x, st=small):
        return Paragraph(str(x if x is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), st)

    st = run.stats or {}
    tx = st.get("transactional", {})
    def esc(x):
        return str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    els = [Paragraph("OneRecon Reconciliation Report", h1),
           Paragraph(f"Workflow: <b>{esc(workflow.name)}</b> &nbsp; Period: {esc(run.period or workflow.period or 'n/a')} "
                     f"&nbsp; Run #{run.run_no} &nbsp; Status: <b>{esc(_status(run).upper())}</b> &nbsp; Generated "
                     f"{datetime.utcnow():%Y-%m-%d %H:%M} UTC &nbsp; Triggered by {esc(run.triggered_by)}", body)]
    els += [Spacer(1, 4), table([[P(DISCLAIMER, body)]], [265 * mm]), Spacer(1, 6)]
    if _status(run) == "failed":
        els += [Paragraph("Run failed", h2), P(run.error or "unknown error", body)]

    els.append(Paragraph("Executive summary", h2))
    by_status = Counter(b.status for b in breaks)
    by_pri = Counter(b.priority for b in breaks if b.status in ("OPEN", "SUBMITTED", "REJECTED"))
    kpi = [["Keys", "In all systems", "Fully reconciled", "% reconciled", "Breaks", "Open", "Submitted", "Approved",
            "Critical open", "High open"],
           [tx.get("keys_total", "-"), tx.get("keys_in_all_sources", "-"), tx.get("keys_fully_reconciled", "-"),
            f"{tx.get('pct_reconciled', '-')}%", len(breaks), by_status.get("OPEN", 0) + by_status.get("REJECTED", 0),
            by_status.get("SUBMITTED", 0), by_status.get("APPROVED", 0), by_pri.get("critical", 0), by_pri.get("high", 0)]]
    els.append(table(kpi))
    if ai_summary:
        els.append(Spacer(1, 4))
        for line in ai_summary:
            els.append(P("• " + line, body))
    totals = st.get("totals") or {}
    if totals:
        els.append(Paragraph("Monetary reconciliation (totals)", h2))
        anchor = st.get("anchor")
        rows = [["Field", "System", "Records", "Total", f"Variance vs {anchor}", "%"]]
        for fld, t in totals.items():
            for sname, v in t.items():
                a = t.get(anchor, 0)
                rows.append([fld, sname, (st.get("sources", {}).get(sname, {}) or {}).get("records", ""), f"{v:,.2f}",
                             f"{v - a:,.2f}", f"{(v - a) / a * 100:.3f}%" if a else ""])
        els.append(table(rows))

    els.append(Paragraph("Data ingestion & validation", h2))
    rows = [["Source", "Method", "Records", "Time (ms)", "Errors", "Warnings", "Status", "Go-ahead by"]]
    for s in sources:
        sm = (s.validation or {}).get("summary", {})
        rows.append([s.name, s.method, f"{s.records:,}", s.duration_ms, sm.get("errors", 0), sm.get("warnings", 0),
                     s.status, s.reviewed_by or "-"])
    els.append(table(rows))

    names = {str(s.id): s.name for s in sources}
    els.append(Paragraph("Field mapping used", h2))
    rows = [["Group", "Role", "Status", "Origin", "Members", "Mapping file"]]
    for g in (mapping or {}).get("groups", []):
        rows.append([g["name"], g.get("role"), g.get("status"), g.get("origin"),
                     P(" → ".join(f"{names.get(k, k)}:{v}" for k, v in g.get("members", {}).items())),
                     (g.get("mapping_file") or {}).get("name", "")])
    els.append(table(rows, [40 * mm, 22 * mm, 22 * mm, 20 * mm, 120 * mm, 40 * mm]))

    els.append(Paragraph("Break summary", h2))
    cnt = Counter((CATEGORY_LABELS.get(b.category, b.category), b.deviating_source or "") for b in breaks)
    src_names = sorted({k[1] for k in cnt})
    cats = sorted({k[0] for k in cnt})
    rows = [["Category"] + src_names + ["Total"]]
    for c in cats:
        rows.append([c] + [cnt.get((c, s), 0) for s in src_names] + [sum(cnt.get((c, s), 0) for s in src_names)])
    els.append(table(rows))

    els.append(Paragraph("Recommended actions", h2))
    rows = [["#", "Recommended action", "Breaks", "Exposure"]]
    for i, a in enumerate(recommended_actions(breaks)[:15], 1):
        rows.append([i, P(a["action"]), a["breaks"], f"{a['exposure']:,.2f}"])
    els.append(table(rows, [10 * mm, 190 * mm, 25 * mm, 35 * mm]))

    els.append(PageBreak())
    els.append(Paragraph("Top priority breaks with AI root-cause analysis", h2))
    rows = [["Code", "Type", "Key", "System", "Diff", "Priority", "AI root cause", "Recommended action", "Status / justification"]]
    prio = sorted([b for b in breaks if b.level == "transaction"], key=lambda b: -b.risk_score)[:40]
    for b in prio:
        r = _break_row(b, mask, fields)
        rows.append([b.code, P(f"{r['Category']} - {b.sub_category}"), P(r["Key"]), b.deviating_source,
                     f"{b.difference:,.2f}" if b.difference is not None else "", f"{b.priority} ({b.risk_score:.0f})",
                     P(b.ai_root_cause), P(b.ai_recommendation),
                     P(f"{b.status}" + (f": {b.resolution_cause}" if b.resolution_cause else ""))])
    els.append(table(rows, [20 * mm, 28 * mm, 26 * mm, 14 * mm, 20 * mm, 18 * mm, 70 * mm, 45 * mm, 28 * mm], font=7))

    els.append(Paragraph("Audit trail (latest entries)", h2))
    rows = [["Timestamp (UTC)", "User", "Role", "Action", "Entity", "Justification source", "Details"]]
    for a in audit_rows[:60]:
        rows.append([str(a.ts)[:19], a.username, a.role, a.action, f"{a.entity_type}:{a.entity_id}",
                     a.justification_source or "", P(str(a.details)[:220])])
    els.append(table(rows, [32 * mm, 25 * mm, 22 * mm, 35 * mm, 30 * mm, 25 * mm, 96 * mm], font=7))
    els += [Spacer(1, 8), table([[P(DISCLAIMER, body)]], [265 * mm])]

    def _footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.grey)
        canvas.drawString(14 * mm, 8 * mm, f"OneRecon · {workflow.name} · run {run.run_no} · "
                                           "Final decisions rest with authorised personnel")
        canvas.drawRightString(283 * mm, 8 * mm, f"Page {_doc.page}")
        canvas.restoreState()

    doc.build(els, onFirstPage=_footer, onLaterPages=_footer)
    return str(p)


def build_all(run, workflow, breaks, sources, mapping, audit_rows, mask: bool, fields: set,
              ai_summary: list[str] | None = None) -> dict:
    out = {}
    for kind, fn in (("csv", lambda: build_csv(run, breaks, mask, fields)),
                     ("xlsx", lambda: build_xlsx(run, workflow, breaks, sources, mapping, audit_rows, mask, fields)),
                     ("pdf", lambda: build_pdf(run, workflow, breaks, sources, mapping, audit_rows, mask, fields, ai_summary))):
        out[kind] = fn()
    return out


def report_paths(run) -> dict:
    return {k: str(v) for k, v in _paths(run).items() if Path(v).exists()}
