"""Exact money arithmetic.

Amounts are parsed from their original text with ``Decimal`` and converted to
integer *minor units* of 10^-d (d = ``ONERECON_MONEY_DECIMALS``, default 4, so
4-decimal values such as ``38763.7301`` stay exact). Vectorised work uses
float64 arrays that hold only integers; float64 represents every integer up to
2^53 exactly, so sums and differences are exact for amounts up to about
9 x 10^11 at 4 decimals. Larger values are rejected rather than silently rounded.
Results are converted back to ``Decimal`` for storage and display.
"""
from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

import numpy as np
import pandas as pd

from app.config import get_settings

MAX_EXACT = 2 ** 53


class MoneyOverflow(ValueError):
    pass


def decimals() -> int:
    return int(get_settings().money_decimals)


def scale() -> int:
    return 10 ** decimals()


def parse_decimal(v) -> Decimal | None:
    if v is None:
        return None
    if isinstance(v, Decimal):
        return v
    if isinstance(v, float):
        if np.isnan(v):
            return None
        v = repr(v)
    s = str(v).strip().replace(",", "")
    if not s:
        return None
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def to_units_value(v, multiplier: Decimal | None = None) -> float:
    d = parse_decimal(v)
    if d is None:
        return np.nan
    if multiplier is not None:
        d = d * multiplier
    q = d.scaleb(decimals()).quantize(Decimal(1), rounding=ROUND_HALF_EVEN)
    u = int(q)
    if abs(u) > MAX_EXACT:
        raise MoneyOverflow(f"Amount {v} exceeds the exact range supported at {decimals()} decimals")
    return float(u)


def to_units(series: pd.Series, multiplier=None) -> np.ndarray:
    m = parse_decimal(multiplier) if multiplier not in (None, "", 1, "1") else None
    return np.array([to_units_value(v, m) for v in series], dtype="float64")


def units_to_decimal(u) -> Decimal | None:
    if u is None or (isinstance(u, float) and np.isnan(u)):
        return None
    return Decimal(int(round(u))).scaleb(-decimals())


def units_to_float(u) -> float | None:
    """For JSON/display only - exactness lives in the integer units and Decimal columns."""
    d = units_to_decimal(u)
    return None if d is None else float(d)


def to_units_tolerance(amount: float | Decimal) -> float:
    """A monetary tolerance expressed in minor units (rounded up so it never shrinks)."""
    d = parse_decimal(amount) or Decimal(0)
    return float(int(d.scaleb(decimals()).to_integral_value(rounding="ROUND_CEILING")))


def money(v) -> Decimal | None:
    """Coerce anything numeric to a Decimal rounded to the money scale (for DB columns)."""
    d = parse_decimal(v)
    if d is None:
        return None
    return d.quantize(Decimal(1).scaleb(-decimals()), rounding=ROUND_HALF_EVEN)
