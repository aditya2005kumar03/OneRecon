"""Dynamic business-rules engine.

Rules use the pipe format of the provided ``business_rules.txt``::

    R01|TransactionID|REGEX|^[A-F0-9]{16}$|TransactionID must be 16-char hex

Supported validation types: REGEX, DATE, RANGE, LOOKUP, NOTNULL, LENGTH,
UNIQUE, EXPR (safe boolean expression over columns, e.g.
``Amount <= 50000 or Currency == 'USD'``).
Directive types (configure the workflow rather than validate rows):
INGEST (R08), DEFINE / KEY_SPEC (R09), SUM / AGGREGATE (R10).

Rule fields are resolved to dataset columns by exact name, explicit
``applies_to`` columns, or label NLP similarity (e.g. ``AccountID`` ->
``gl_account_id``), and every resolution is reported for transparency.
"""
from __future__ import annotations

import ast
import operator
import re
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from app.services.nlp import name_similarity, source_prefix_tokens
from app.services.profiling import to_number

VALIDATION_TYPES = {"REGEX", "DATE", "RANGE", "LOOKUP", "NOTNULL", "LENGTH", "UNIQUE", "EXPR"}
DIRECTIVE_TYPES = {"INGEST", "DEFINE", "SUM", "AGGREGATE", "KEY_SPEC"}
ALL_TYPES = VALIDATION_TYPES | DIRECTIVE_TYPES
FIELD_MATCH_THRESHOLD = 0.6


class RuleError(ValueError):
    pass


@dataclass
class RuleDef:
    code: str
    field: str
    rule_type: str
    param: str
    message: str = ""
    severity: str = "error"
    active: bool = True
    applies_to: list[str] = field(default_factory=list)


def clean_param(rule_type: str, param: str) -> str:
    param = (param or "").strip()
    if rule_type == "REGEX":
        # the dataset escapes the end anchor as "$$"
        param = param.replace("$$", "$")
    return param


def parse_rules_text(text: str) -> list[RuleDef]:
    rules = []
    for ln, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) < 4:
            raise RuleError(f"Line {ln}: expected CODE|FIELD|TYPE|PARAM|MESSAGE, got '{line[:60]}'")
        code, fld, rtype, param = (p.strip() for p in parts[:4])
        message = "|".join(parts[4:]).strip() if len(parts) > 4 else ""
        rtype = rtype.upper()
        if rtype not in ALL_TYPES:
            raise RuleError(f"Line {ln}: unsupported rule type '{rtype}'")
        rules.append(RuleDef(code=code, field=fld, rule_type=rtype, param=clean_param(rtype, param), message=message))
    return rules


def validate_rule(rule: RuleDef) -> None:
    t = rule.rule_type
    if t not in ALL_TYPES:
        raise RuleError(f"Unsupported rule type '{t}'")
    if not rule.code or not rule.field:
        raise RuleError("Rule code and field are required")
    if t == "REGEX":
        try:
            re.compile(rule.param)
        except re.error as exc:
            raise RuleError(f"Invalid regular expression: {exc}")
    elif t == "RANGE":
        lo, hi = _range(rule.param)
        if lo is not None and hi is not None and lo > hi:
            raise RuleError("RANGE min is greater than max")
    elif t == "LENGTH":
        _range(rule.param)
    elif t == "DATE":
        try:
            datetime.now().strftime(rule.param)
        except ValueError as exc:
            raise RuleError(f"Invalid date format: {exc}")
    elif t == "EXPR":
        SafeExpr(rule.param)  # raises on invalid/unsafe expression


def _range(param: str) -> tuple[float | None, float | None]:
    try:
        lo, hi = (p.strip() for p in param.split(",", 1))
        return (float(lo) if lo else None, float(hi) if hi else None)
    except ValueError:
        raise RuleError(f"RANGE/LENGTH parameter must be 'min,max', got '{param}'")


# ---------------------------------------------------------------- safe expressions

_CMP = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
        ast.Gt: operator.gt, ast.GtE: operator.ge}
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Mod: operator.mod}


class SafeExpr:
    """Whitelisted, vectorised expression evaluator (no attribute access, no calls
    except len/abs/upper/lower/isnull/notnull, no imports)."""
    FUNCS = {"len", "abs", "upper", "lower", "isnull", "notnull", "num"}

    def __init__(self, expr: str):
        try:
            self.tree = ast.parse(expr, mode="eval")
        except SyntaxError as exc:
            raise RuleError(f"Invalid expression: {exc.msg}")
        self.names: set[str] = set()
        self._check(self.tree.body)

    def _check(self, node):
        if isinstance(node, ast.BoolOp | ast.UnaryOp):
            for v in (node.values if isinstance(node, ast.BoolOp) else [node.operand]):
                self._check(v)
        elif isinstance(node, ast.Compare):
            if any(type(op) not in _CMP and not isinstance(op, ast.In | ast.NotIn) for op in node.ops):
                raise RuleError("Unsupported comparison operator")
            self._check(node.left)
            for c in node.comparators:
                self._check(c)
        elif isinstance(node, ast.BinOp):
            if type(node.op) not in _BIN:
                raise RuleError("Unsupported arithmetic operator")
            self._check(node.left)
            self._check(node.right)
        elif isinstance(node, ast.Name):
            self.names.add(node.id)
        elif isinstance(node, ast.Constant):
            if not isinstance(node.value, str | int | float | bool) and node.value is not None:
                raise RuleError("Unsupported constant")
        elif isinstance(node, ast.List | ast.Tuple):
            for e in node.elts:
                self._check(e)
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in self.FUNCS or node.keywords:
                raise RuleError(f"Only these functions are allowed: {', '.join(sorted(self.FUNCS))}")
            for a in node.args:
                self._check(a)
        else:
            raise RuleError(f"Unsupported syntax: {type(node).__name__}")

    def evaluate(self, df: pd.DataFrame, resolver) -> pd.Series:
        return self._eval(self.tree.body, df, resolver)

    def _eval(self, node, df, resolver):
        if isinstance(node, ast.BoolOp):
            vals = [self._as_bool(self._eval(v, df, resolver)) for v in node.values]
            out = vals[0]
            for v in vals[1:]:
                out = (out & v) if isinstance(node.op, ast.And) else (out | v)
            return out
        if isinstance(node, ast.UnaryOp):
            v = self._eval(node.operand, df, resolver)
            if isinstance(node.op, ast.Not):
                return ~self._as_bool(v)
            if isinstance(node.op, ast.USub):
                return -v
            return v
        if isinstance(node, ast.Compare):
            left = self._eval(node.left, df, resolver)
            result = None
            for op, comp in zip(node.ops, node.comparators):
                right = self._eval(comp, df, resolver)
                if isinstance(op, ast.In | ast.NotIn):
                    r = pd.Series(left).isin(right if isinstance(right, list) else [right])
                    r = ~r if isinstance(op, ast.NotIn) else r
                else:
                    l2, r2 = self._align(left, right)
                    r = _CMP[type(op)](l2, r2)
                result = r if result is None else (result & r)
                left = right
            return result
        if isinstance(node, ast.BinOp):
            l2, r2 = self._align(self._eval(node.left, df, resolver), self._eval(node.right, df, resolver), numeric=True)
            return _BIN[type(node.op)](l2, r2)
        if isinstance(node, ast.Name):
            col = resolver(node.id)
            if col is None:
                raise RuleError(f"Column '{node.id}' not found")
            return df[col]
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.List | ast.Tuple):
            return [self._eval(e, df, resolver) for e in node.elts]
        if isinstance(node, ast.Call):
            arg = self._eval(node.args[0], df, resolver) if node.args else None
            f = node.func.id
            s = pd.Series(arg)
            if f == "len":
                return s.astype(str).str.len().where(s.notna(), 0)
            if f == "abs":
                return to_number(s).abs()
            if f == "upper":
                return s.astype(str).str.upper()
            if f == "lower":
                return s.astype(str).str.lower()
            if f == "isnull":
                return s.isna()
            if f == "notnull":
                return s.notna()
            if f == "num":
                return to_number(s)
        raise RuleError("Unsupported expression")

    @staticmethod
    def _as_bool(v):
        if isinstance(v, pd.Series):
            return v.fillna(False).astype(bool)
        return bool(v)

    @staticmethod
    def _align(left, right, numeric: bool = False):
        def conv(x, other):
            if isinstance(x, pd.Series) and (numeric or isinstance(other, int | float) and not isinstance(other, bool)):
                return to_number(x)
            return x
        return conv(left, right), conv(right, left)


# ---------------------------------------------------------------- field resolution

def resolve_field(rule: RuleDef, columns: list[str], source_name: str = "") -> tuple[str | None, str]:
    if rule.applies_to:
        for c in rule.applies_to:
            if c in columns:
                return c, "explicit applies_to"
        return None, "applies_to columns not present"
    for c in columns:
        if c.lower() == rule.field.lower():
            return c, "exact name"
    drop = source_prefix_tokens(source_name)
    best, best_score = None, 0.0
    for c in columns:
        sim = name_similarity(rule.field, c, drop_b=drop)
        if sim["score"] > best_score:
            best, best_score = c, sim["score"]
    if best is not None and best_score >= FIELD_MATCH_THRESHOLD:
        return best, f"label similarity {best_score:.2f}"
    return None, "no matching field"


def _column_resolver(columns: list[str], source_name: str):
    def _r(name: str):
        c, _ = resolve_field(RuleDef("x", name, "REGEX", ".*"), columns, source_name)
        return c
    return _r


# ---------------------------------------------------------------- evaluation

def evaluate_rule(rule: RuleDef, df: pd.DataFrame, source_name: str = "", max_samples: int = 10) -> dict:
    res = {"code": rule.code, "field": rule.field, "type": rule.rule_type, "param": rule.param,
           "message": rule.message, "severity": rule.severity, "source": source_name}
    if rule.rule_type in DIRECTIVE_TYPES:
        res.update(status="directive", detail="Workflow directive (configures keys/aggregation)")
        return res
    cols = list(df.columns)
    if rule.rule_type == "EXPR":
        col, how = None, "expression"
        try:
            expr = SafeExpr(rule.param)
            resolver = _column_resolver(cols, source_name)
            if any(resolver(n) is None for n in expr.names):
                res.update(status="not_applicable", detail="expression references missing columns", checked=0, failed=0)
                return res
            passed = SafeExpr._as_bool(expr.evaluate(df, resolver))
        except RuleError as exc:
            res.update(status="error", detail=str(exc), checked=0, failed=0)
            return res
        failed_mask = ~passed
        values = df.loc[failed_mask].head(max_samples).to_dict("records")
    else:
        col, how = resolve_field(rule, cols, source_name)
        if col is None:
            res.update(status="not_applicable", detail=f"field '{rule.field}' not present ({how})", checked=0, failed=0)
            return res
        s = df[col]
        failed_mask = _failures(rule, s)
        values = s[failed_mask].head(max_samples).tolist()
    failed_idx = list(df.index[failed_mask][:max_samples])
    n_failed = int(failed_mask.sum())
    res.update(status="passed" if n_failed == 0 else "failed", column=col, resolution=how,
               checked=int(len(df)), failed=n_failed,
               samples=[{"row": int(i), "value": v} for i, v in zip(failed_idx, values)])
    res["failed_rows"] = [int(i) for i in df.index[failed_mask]]
    return res


def _failures(rule: RuleDef, s: pd.Series) -> pd.Series:
    t, p = rule.rule_type, rule.param
    notnull = s.notna()
    if t == "NOTNULL":
        return ~notnull
    if t == "UNIQUE":
        return s.duplicated(keep=False) & notnull
    sv = s.astype(str)
    if t == "REGEX":
        rx = re.compile(p)
        return notnull & ~sv.map(lambda v: bool(rx.fullmatch(v)) if "^" not in p else bool(rx.search(v)))
    if t == "DATE":
        parsed = pd.to_datetime(s, format=p, errors="coerce")
        return notnull & parsed.isna()
    if t == "RANGE":
        lo, hi = _range(p)
        nums = to_number(s)
        bad = nums.isna() & notnull
        if lo is not None:
            bad |= nums < lo
        if hi is not None:
            bad |= nums > hi
        return bad
    if t == "LOOKUP":
        allowed = {x.strip() for x in p.split(",") if x.strip()}
        return notnull & ~sv.isin(allowed)
    if t == "LENGTH":
        lo, hi = _range(p)
        ln = sv.str.len()
        bad = pd.Series(False, index=s.index)
        if lo is not None:
            bad |= ln < lo
        if hi is not None:
            bad |= ln > hi
        return bad & notnull
    raise RuleError(f"Unsupported rule type {t}")


def evaluate_rules(rules: list[RuleDef], df: pd.DataFrame, source_name: str = "") -> list[dict]:
    return [evaluate_rule(r, df, source_name) for r in rules if r.active]


# ---------------------------------------------------------------- directives

def directives(rules: list[RuleDef]) -> dict:
    """Extract workflow directives: key specs per system and aggregation keys."""
    out: dict = {"key_spec": {}, "aggregate": [], "ingest": []}
    for r in rules:
        if not r.active:
            continue
        if r.rule_type in ("DEFINE", "KEY_SPEC"):
            for part in r.param.split(";"):
                if ":" in part:
                    sysname, col = part.split(":", 1)
                    out["key_spec"][sysname.strip().upper()] = col.strip()
        elif r.rule_type in ("SUM", "AGGREGATE"):
            m = re.search(r"KEYS\s*=\s*([A-Za-z0-9_,]+)", r.param)
            if m:
                out["aggregate"].extend(k.strip() for k in m.group(1).split(",") if k.strip())
        elif r.rule_type == "INGEST":
            out["ingest"].append(r.message or r.param)
    return out
