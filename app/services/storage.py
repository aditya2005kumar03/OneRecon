"""Dataset persistence (Parquet). All ingested values are kept as strings so the
original formatting (e.g. decimal precision) is preserved for validation and
audit; typing happens in profiling/reconciliation."""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from app.config import get_settings
from app.services.object_store import ensure_local, persist


def safe_name(name: str) -> str:
    name = Path(name).name
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:120] or "file"


def to_string_frame(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    # de-duplicate column names
    seen: dict[str, int] = {}
    cols = []
    for c in df.columns:
        if c in seen:
            seen[c] += 1
            cols.append(f"{c}_{seen[c]}")
        else:
            seen[c] = 0
            cols.append(c)
    df.columns = cols
    out = pd.DataFrame(index=range(len(df)))
    for c in df.columns:
        s = df[c].reset_index(drop=True)
        mask = s.isna()
        s = s.astype(object).where(~mask, None)
        s = s.map(lambda v: None if v is None else _fmt(v))
        s = s.map(lambda v: None if v is None or v == "" else v)
        out[c] = s.astype(object)
    return out


def _fmt(v) -> str:
    if isinstance(v, float):
        if v.is_integer():
            return str(int(v))
        return repr(v)
    return str(v).strip()


def save_dataset(df: pd.DataFrame, source_id: int, load_no: int, suffix: str = "") -> str:
    path = get_settings().datasets_dir / f"source_{source_id}_load_{load_no}{suffix}.parquet"
    df.to_parquet(path, index=False)
    return persist(path)


def load_dataset(path: str | None) -> pd.DataFrame:
    path = ensure_local(path)
    if not path or not Path(path).exists():
        raise FileNotFoundError("Dataset not found - ingest the source first")
    df = pd.read_parquet(path)
    return df.astype(object).where(df.notna(), None)
