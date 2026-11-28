"""Field-label NLP used by automated mapping and rule-field resolution.

Combines (1) tokenisation of camelCase/snake_case labels, (2) a financial
synonym lexicon (incl. French labels such as COMPTE / MONTANT / DEVISE),
(3) token Jaccard similarity on canonical concepts and (4) character
n-gram TF-IDF cosine similarity. Everything is deterministic and explainable.
"""
from __future__ import annotations

import re
from functools import lru_cache

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

# concept -> surface forms
SYNONYMS: dict[str, set[str]] = {
    "account": {"account", "acct", "acc", "compte", "ledger", "gl", "nominal", "regulatory account",
                "management account", "general account", "konto", "cuenta"},
    "customer": {"customer", "client", "counterparty", "cust", "cus", "cpty", "party", "tiers"},
    "transaction": {"transaction", "txn", "trx", "trade", "deal", "operation", "posting", "entry"},
    "identifier": {"id", "key", "code", "number", "no", "num", "nbr", "ref", "reference", "identifier", "uid"},
    "date": {"date", "dt", "day", "valuedate", "value date", "posting date", "booking date", "treasury date",
             "trade date", "settlement date", "transactiondate", "asof", "as of", "datum", "fecha"},
    "amount": {"amount", "amt", "montant", "value", "balance", "sum", "total", "notional", "pnl", "profit",
               "quantity", "importe", "betrag", "mtm", "exposure"},
    "currency": {"currency", "ccy", "cur", "curr", "devise", "iso currency", "moneda"},
    "country": {"country", "ctry", "cntry", "pays", "nation", "geography", "geo", "region", "location"},
    "description": {"description", "desc", "narrative", "narration", "libelle", "label", "memo", "comment",
                    "remarks", "details", "text"},
    "entity": {"entity", "legal entity", "le", "company", "branch", "subsidiary", "book"},
    "department": {"department", "dept", "division", "unit", "cost center", "cost centre", "desk"},
    "product": {"product", "prod", "instrument", "asset class", "product type"},
    "type": {"type", "category", "class", "kind", "segment"},
}
_SURFACE_TO_CONCEPT: dict[str, str] = {}
for concept, forms in SYNONYMS.items():
    for f in forms:
        _SURFACE_TO_CONCEPT[f] = concept

_SPLIT_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def tokens(label: str, drop: set[str] | None = None) -> list[str]:
    label = label.strip()
    label = _SPLIT_CAMEL.sub(" ", label)
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", label.lower()) if p]
    drop = drop or set()
    return [p for p in parts if p not in drop]


def concepts(label: str, drop: set[str] | None = None) -> list[str]:
    toks = tokens(label, drop)
    out: list[str] = []
    i = 0
    while i < len(toks):
        two = " ".join(toks[i:i + 2])
        if len(toks) > i + 1 and two in _SURFACE_TO_CONCEPT:
            out.append(_SURFACE_TO_CONCEPT[two])
            i += 2
            continue
        out.append(_SURFACE_TO_CONCEPT.get(toks[i], toks[i]))
        i += 1
    joined = "".join(toks)
    if len(out) == 1 and joined in _SURFACE_TO_CONCEPT:
        out = [_SURFACE_TO_CONCEPT[joined]]
    if "transactiondate" == joined:
        out = ["transaction", "date"]
    return out


def normalise(label: str, drop: set[str] | None = None) -> str:
    return "".join(tokens(label, drop))


@lru_cache(maxsize=1)
def _vectorizer():
    return TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4))


def char_similarity(a: str, b: str) -> float:
    a, b = a.lower(), b.lower()
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4)).fit([a, b])
    m = vec.transform([a, b])
    return float(cosine_similarity(m[0], m[1])[0, 0])


def name_similarity(a: str, b: str, drop_a: set[str] | None = None, drop_b: set[str] | None = None) -> dict:
    """Return similarity components and the combined score in [0, 1]."""
    ca, cb = concepts(a, drop_a), concepts(b, drop_b)
    na, nb = normalise(a, drop_a), normalise(b, drop_b)
    exact = bool(na) and na == nb
    sa, sb = set(ca), set(cb)
    jacc = len(sa & sb) / len(sa | sb) if sa and sb else 0.0
    # identifier tokens are weak evidence on their own
    if sa & sb == {"identifier"}:
        jacc *= 0.5
    char = char_similarity(" ".join(tokens(a, drop_a)), " ".join(tokens(b, drop_b)))
    # synonym/semantic matches are capped below 1.0 so they surface as *potential* matches
    score = 1.0 if exact else min(0.9, max(0.9 * jacc, 0.85 * char))
    shared = sorted(sa & sb)
    return {"score": round(score, 4), "exact": exact, "concept_jaccard": round(jacc, 4),
            "char_cosine": round(char, 4), "shared_concepts": shared}


def source_prefix_tokens(source_name: str) -> set[str]:
    return set(tokens(source_name))
