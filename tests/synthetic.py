"""Small synthetic GL / MA / FA datasets with known, injected breaks."""
import json

import pandas as pd

N = 60


def base_rows():
    rows = []
    for i in range(N):
        rows.append({"TransactionID": f"{i:016X}", "acct": 1000 + (i % 12), "TransactionDate": f"2026-08-{(i % 27) + 1:02d}",
                     "Amount": f"{1000 + i * 37.25:.2f}", "Currency": ["USD", "EUR", "GBP"][i % 3],
                     "Country": ["US", "DE", "GB", "IN"][i % 4], "Description": ["Fee", "Wire transfer", "Payroll", "Refund"][i % 4]})
    return rows


def build():
    """Returns gl, ma, fa DataFrames (str) and the join map, plus the expected injected breaks."""
    rows = base_rows()
    gl = pd.DataFrame([{"TransactionID": r["TransactionID"], "gl_account_id": f"ACC{r['acct']:04d}",
                        "TransactionDate": r["TransactionDate"], "Amount": r["Amount"], "Currency": r["Currency"],
                        "Country": r["Country"], "Description": r["Description"]} for r in rows])
    ma = pd.DataFrame([{"TransactionID": r["TransactionID"], "TransactionDate": r["TransactionDate"], "Amount": r["Amount"],
                        "Currency": r["Currency"], "Country": r["Country"], "Description": r["Description"],
                        "ma_customer_key": f"CUS-{r['acct']:06d}"} for r in rows])
    fa = pd.DataFrame([{"TransactionID": r["TransactionID"], "TransactionDate": r["TransactionDate"], "Amount": r["Amount"],
                        "Currency": r["Currency"], "Country": r["Country"], "Description": r["Description"],
                        "fa_key": f"FA-{r['acct']:06d}"} for r in rows])
    # injected breaks
    ma.loc[1, "Amount"] = "0.00"                                         # zero amount (MA)
    ma.loc[2, "Amount"] = f"{-float(gl.loc[2, 'Amount']):.2f}"           # sign reversal (MA)
    fa.loc[3, "Amount"] = f"{float(gl.loc[3, 'Amount']) * 40:.2f}"      # magnitude error (FA)
    fa.loc[4, "TransactionDate"] = "2026-09-01"                          # cross-period timing (FA)
    ma.loc[5, "Currency"] = "JPY"                                         # currency mismatch (MA)
    fa = fa.drop(index=6)                                                 # missing in FA
    dup = ma.loc[7].copy(); dup["TransactionID"] = "FFFFFFFFFFFFFFF1"     # duplicate posting in MA
    ma = pd.concat([ma, dup.to_frame().T], ignore_index=True)
    ma.loc[8, "Amount"] = f"{float(gl.loc[8, 'Amount']) + 0.001:.3f}"     # within tolerance - NOT a break
    gl.loc[9, "gl_account_id"] = "ACC9999"                                # GL key missing from join map
    jm = pd.DataFrame([{"gl_account_id": f"ACC{a:04d}", "ma_customer_key": f"CUS-{a:06d}", "fa_key": f"FA-{a:06d}",
                        "entity": "Global", "effective_from": "2022-01-01", "effective_to": "2099-12-31"} for a in range(1000, 1012)])
    return gl.reset_index(drop=True), ma.reset_index(drop=True), fa.reset_index(drop=True), jm


def gl_xml(gl: pd.DataFrame) -> str:
    parts = ["<?xml version='1.0' encoding='UTF-8'?>", '<GLReport source="General Ledger" period="202608">']
    for r in gl.to_dict("records"):
        parts.append("<Transaction>" + "".join(f"<{k}>{v}</{k}>" for k, v in r.items()) + "</Transaction>")
    parts.append("</GLReport>")
    return "\n".join(parts)


def ma_json(ma: pd.DataFrame) -> str:
    return json.dumps({"data": ma.to_dict("records"), "total": len(ma)})
