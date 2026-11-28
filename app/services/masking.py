"""Masking of sensitive identifiers (account numbers, customer keys) for demos and reports."""
from __future__ import annotations

import re

SENSITIVE_HINTS = re.compile(r"(account|acct|acc_|customer|client|cust|iban|card|fa_key|_key$|ssn|passport)", re.I)


def mask_value(v) -> str | None:
    if v is None:
        return None
    s = str(v)
    if len(s) <= 4:
        return "•" * len(s)
    m = re.match(r"^([A-Za-z]+[-_]?)?(.*)$", s)
    prefix, rest = (m.group(1) or ""), m.group(2)
    if len(rest) <= 2:
        return prefix + "•" * len(rest)
    return prefix + "•" * (len(rest) - 2) + rest[-2:]


def sensitive_fields(mapping: dict, extra: list[str] | None = None) -> set[str]:
    out = set(extra or [])
    for g in (mapping or {}).get("groups", []):
        if g.get("role") == "dimension" or SENSITIVE_HINTS.search(g.get("name", "")):
            out.add(g["name"])
            out.update(g.get("members", {}).values())
    return out


def mask_record(rec: dict, fields: set[str]) -> dict:
    return {k: (mask_value(v) if k in fields else v) for k, v in rec.items()}


def mask_break_dict(d: dict, fields: set[str], key_is_sensitive: bool = False) -> dict:
    d = dict(d)
    if d.get("account"):
        d["account"] = mask_value(d["account"])
    if d.get("field") in fields:
        d["values"] = {k: mask_value(v) if not isinstance(v, dict) else mask_record(v, fields)
                       for k, v in (d.get("values") or {}).items()}
    else:
        d["values"] = {k: mask_record(v, fields) if isinstance(v, dict) else v for k, v in (d.get("values") or {}).items()}
    if key_is_sensitive or (isinstance(d.get("key"), str) and ":" in d["key"] and d.get("dimension")):
        if d.get("level") == "dimension":
            label, _, val = d["key"].partition(":")
            d["key"] = f"{label}:{mask_value(val)}"
    for txt in ("ai_root_cause", "ai_recommendation"):
        if d.get(txt):
            d[txt] = re.sub(r"\b([A-Z]{2,4}-?)(\d{2,})(\d{2})\b", lambda m: m.group(1) + "•" * len(m.group(2)) + m.group(3), d[txt])
    return d
