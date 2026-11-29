"""Inbound connectors: files, REST APIs, databases and message queues.

Each connector returns ``(DataFrame[str], origin_description)``. Connectors never
see secrets directly from the UI: any ``${ENV_VAR}`` placeholder inside a URL,
header or connection string is resolved from the environment at run time.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
from defusedxml import ElementTree as SafeET
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.storage import to_string_frame

log = logging.getLogger(__name__)

SUPPORTED_FILE_TYPES = {".csv", ".txt", ".tsv", ".dat", ".xlsx", ".xlsm", ".xls", ".json", ".xml"}


class IngestionError(Exception):
    """Raised with a user-friendly message when a source cannot be read."""


_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def resolve_env(value: str) -> str:
    def _sub(m):
        name = m.group(1)
        if name not in os.environ:
            raise IngestionError(f"Environment variable '{name}' referenced in the source configuration is not set")
        return os.environ[name]
    return _ENV_RE.sub(_sub, value) if isinstance(value, str) else value


def redact(value: str) -> str:
    """Hide credentials embedded in URLs for display/audit."""
    return re.sub(r"(//[^:/@]+:)[^@]+@", r"\1****@", value or "")


# ----------------------------------------------------------------------------- files

def read_file(path: str | Path, original_name: str | None = None, options: dict | None = None) -> pd.DataFrame:
    options = options or {}
    path = Path(path)
    name = original_name or path.name
    ext = Path(name).suffix.lower()
    if ext not in SUPPORTED_FILE_TYPES:
        raise IngestionError(f"Unsupported file type '{ext}'. Supported: {', '.join(sorted(SUPPORTED_FILE_TYPES))}")
    if not path.exists() or path.stat().st_size == 0:
        raise IngestionError(f"File '{name}' is empty or missing")
    try:
        if ext in {".csv", ".txt", ".tsv", ".dat"}:
            df = _read_delimited(path, options)
        elif ext in {".xlsx", ".xlsm"}:
            df = pd.read_excel(path, sheet_name=options.get("sheet") or 0, dtype=str, engine="openpyxl")
        elif ext == ".xls":
            df = pd.read_excel(path, sheet_name=options.get("sheet") or 0, dtype=str, engine="xlrd")
        elif ext == ".json":
            df = _read_json(path.read_text(encoding=options.get("encoding", "utf-8")), options.get("data_path"))
        else:
            df = _read_xml(path, options.get("record_tag"))
    except IngestionError:
        raise
    except UnicodeDecodeError:
        raise IngestionError(f"'{name}' is not valid {options.get('encoding', 'utf-8')} text - set the encoding option")
    except Exception as exc:  # pragma: no cover - library specific messages
        raise IngestionError(f"Could not parse '{name}': {exc}") from exc
    if df.empty or len(df.columns) == 0:
        raise IngestionError(f"'{name}' contains no records")
    return to_string_frame(df)


def _read_delimited(path: Path, options: dict) -> pd.DataFrame:
    enc = options.get("encoding", "utf-8-sig")
    delimiter = options.get("delimiter")
    if not delimiter:
        with open(path, encoding=enc, newline="") as fh:
            sample = fh.read(64_000)
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",;|\t").delimiter
        except csv.Error:
            delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    return pd.read_csv(path, sep=delimiter, dtype=str, keep_default_na=False, na_values=[""],
                       encoding=enc, skipinitialspace=True)


def _find_records(obj: Any, data_path: str | None = None) -> list:
    if data_path:
        for part in data_path.split("."):
            if isinstance(obj, dict) and part in obj:
                obj = obj[part]
            else:
                raise IngestionError(f"data_path '{data_path}' not found in JSON payload")
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        # choose the largest list of objects in the payload
        best = None
        for v in obj.values():
            if isinstance(v, list) and (best is None or len(v) > len(best)):
                best = v
            elif isinstance(v, dict):
                inner = _find_records(v)
                if inner and (best is None or len(inner) > len(best)):
                    best = inner
        if best is not None:
            return best
        return [obj]
    raise IngestionError("JSON payload does not contain records")


def _read_json(text_payload: str, data_path: str | None = None) -> pd.DataFrame:
    try:
        obj = json.loads(text_payload)
    except json.JSONDecodeError:
        # JSON lines
        try:
            obj = [json.loads(line) for line in text_payload.splitlines() if line.strip()]
        except json.JSONDecodeError as exc:
            raise IngestionError(f"Invalid JSON: {exc}") from exc
    records = _find_records(obj, data_path)
    if not records:
        raise IngestionError("JSON payload contains no records")
    return pd.json_normalize(records)


def _read_xml(path: Path, record_tag: str | None = None) -> pd.DataFrame:
    tree = SafeET.parse(str(path))  # defusedxml: blocks XXE / entity expansion attacks
    root = tree.getroot()
    if record_tag:
        elements = list(root.iter(record_tag))
    else:
        # the most frequent tag among the root's children holds the records
        counts: dict[str, int] = {}
        for child in root:
            counts[child.tag] = counts.get(child.tag, 0) + 1
        if not counts:
            raise IngestionError("XML document has no child elements")
        tag = max(counts, key=counts.get)
        elements = [c for c in root if c.tag == tag]
        if len(elements) == 1 and len(list(elements[0])) and all(len(list(g)) for g in elements[0]):
            inner: dict[str, int] = {}
            for g in elements[0]:
                inner[g.tag] = inner.get(g.tag, 0) + 1
            tag = max(inner, key=inner.get)
            elements = [g for g in elements[0] if g.tag == tag]
    rows = []
    for el in elements:
        row = {f"@{k}": v for k, v in el.attrib.items()}
        for c in el:
            if len(c):
                for gc in c:
                    row[f"{c.tag}.{gc.tag}"] = (gc.text or "").strip()
            else:
                row[c.tag] = (c.text or "").strip()
        rows.append(row)
    if not rows:
        raise IngestionError("No repeating record elements found in XML")
    meta = {f"_{k}": v for k, v in root.attrib.items()}
    df = pd.DataFrame(rows)
    if meta and len(meta) <= 3:
        log.info("XML root attributes %s", meta)
    return df


# ----------------------------------------------------------------------------- REST API

def _get_path(obj: Any, path: str | None):
    if not path:
        return None
    for part in path.split("."):
        if isinstance(obj, dict) and part in obj:
            obj = obj[part]
        else:
            return None
    return obj


def fetch_api(config: dict, client: httpx.Client | None = None) -> tuple[pd.DataFrame, str]:
    url = resolve_env(config.get("url", "")).strip()
    if not url.lower().startswith(("http://", "https://")):
        raise IngestionError("API URL must start with http:// or https://")
    method = config.get("method", "GET").upper()
    headers = {k: resolve_env(v) for k, v in (config.get("headers") or {}).items()}
    # httpx replaces a URL's query string when params are passed, so move it into params (explicit params win)
    u = httpx.URL(url)
    params = {**dict(u.params), **dict(config.get("params") or {})}
    url = str(u.copy_with(query=None))
    data_path = config.get("data_path") or None
    pag = config.get("pagination") or {}
    ptype = pag.get("type", "auto")
    page_param = pag.get("page_param", "page")
    size_param = pag.get("size_param", "per_page")
    page_size = int(pag.get("page_size", 1000))
    start_page = int(pag.get("start_page", 1))
    total_pages_path = pag.get("total_pages_path", "total_pages")
    max_pages = int(pag.get("max_pages", 10_000))
    timeout = float(config.get("timeout", 30))
    retries = int(config.get("retries", 3))

    own_client = client is None
    client = client or httpx.Client(timeout=timeout, follow_redirects=True)

    def _call(p: dict) -> Any:
        last_exc = None
        for attempt in range(retries):
            try:
                r = client.request(method, url, params=p, headers=headers)
                if r.status_code >= 500:
                    raise IngestionError(f"API returned HTTP {r.status_code}")
                if r.status_code >= 400:
                    detail = r.text[:200]
                    raise IngestionError(f"API returned HTTP {r.status_code}: {detail}")
                return r.json()
            except (httpx.TransportError, IngestionError, ValueError) as exc:
                last_exc = exc
                if isinstance(exc, IngestionError) and "HTTP 4" in str(exc):
                    break
                time.sleep(min(2 ** attempt * 0.5, 4))
        if isinstance(last_exc, httpx.TransportError):
            raise IngestionError(f"Cannot reach API at {redact(url)} - is the server running? ({last_exc})")
        raise IngestionError(str(last_exc))

    try:
        records: list = []
        pages = 0
        if ptype == "none":
            payload = _call(params)
            records = _find_records(payload, data_path)
            pages = 1
        else:
            page = start_page
            while pages < max_pages:
                p = dict(params)
                if ptype in ("auto", "page"):
                    p[page_param] = page
                    p[size_param] = page_size
                elif ptype == "offset":
                    p[pag.get("offset_param", "offset")] = (page - start_page) * page_size
                    p[pag.get("limit_param", "limit")] = page_size
                payload = _call(p)
                batch = _find_records(payload, data_path)
                pages += 1
                if isinstance(payload, dict) and len(batch) == 1 and batch[0] is payload:
                    batch = []  # payload had no list of records
                records.extend(batch)
                total_pages = _get_path(payload, total_pages_path) if isinstance(payload, dict) else None
                if total_pages is not None:
                    if page - start_page + 1 >= int(total_pages):
                        break
                elif len(batch) < page_size:
                    break
                if not batch:
                    break
                page += 1
    finally:
        if own_client:
            client.close()
    if not records:
        raise IngestionError("API returned no records")
    df = to_string_frame(pd.json_normalize(records))
    return df, f"{method} {redact(url)} ({pages} page(s))"


# ----------------------------------------------------------------------------- database

_SELECT_ONLY = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|grant|merge|exec|call)\b", re.IGNORECASE)
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")


def read_database(config: dict) -> tuple[pd.DataFrame, str]:
    """Read a table or a read-only query through any SQLAlchemy URL
    (sqlite, postgresql+psycopg, mysql+pymysql, oracle+oracledb, mssql+pyodbc ...)."""
    url = resolve_env(config.get("url", "")).strip()
    if not url:
        raise IngestionError("Database connection URL is required")
    table = (config.get("table") or "").strip()
    query = (config.get("query") or "").strip()
    limit = int(config.get("limit") or 0)
    if not table and not query:
        raise IngestionError("Provide a table name or a SELECT query")
    if query:
        if not _SELECT_ONLY.match(query) or _FORBIDDEN.search(query) or ";" in query.rstrip(";"):
            raise IngestionError("Only a single read-only SELECT query is allowed")
        sql = query.rstrip(";")
    else:
        if not _IDENT.match(table):
            raise IngestionError("Invalid table name")
        sql = f"SELECT * FROM {table}"
    try:
        engine = create_engine(url)
    except Exception as exc:
        raise IngestionError(f"Invalid connection URL or missing driver: {exc}") from exc
    try:
        with engine.connect() as conn:
            df = pd.read_sql(text(sql), conn)
    except Exception as exc:
        raise IngestionError(f"Database read failed: {exc.__class__.__name__}: {str(exc)[:200]}") from exc
    finally:
        engine.dispose()
    if limit:
        df = df.head(limit)
    if df.empty:
        raise IngestionError("Query returned no rows")
    return to_string_frame(df), f"{redact(url)} :: {table or 'query'}"


# ----------------------------------------------------------------------------- message queue

def consume_queue(db: Session, topic: str, max_messages: int = 1_000_000) -> tuple[pd.DataFrame, str]:
    from app.models import MQMessage, utcnow
    from sqlalchemy import select
    msgs = db.scalars(select(MQMessage).where(MQMessage.topic == topic, MQMessage.consumed_at.is_(None))
                      .order_by(MQMessage.id).limit(max_messages)).all()
    records: list = []
    for m in msgs:
        payload = m.payload
        if isinstance(payload, list):
            records.extend(payload)
        elif isinstance(payload, dict) and isinstance(payload.get("records"), list):
            records.extend(payload["records"])
        else:
            records.append(payload)
    if not records:
        raise IngestionError(f"No unconsumed messages on topic '{topic}'")
    now = utcnow()
    for m in msgs:
        m.consumed_at = now
    db.flush()
    return to_string_frame(pd.json_normalize(records)), f"queue topic '{topic}' ({len(msgs)} messages)"


def read_mapping_table(path: str | Path, original_name: str | None = None) -> pd.DataFrame:
    """Mapping files (join maps, value translations) - same readers as data files."""
    return read_file(path, original_name)


def preview_payload(text_payload: str) -> pd.DataFrame:  # used by tests
    return _read_json(text_payload)


__all__ = ["IngestionError", "read_file", "fetch_api", "read_database", "consume_queue", "resolve_env",
           "redact", "SUPPORTED_FILE_TYPES", "io"]
