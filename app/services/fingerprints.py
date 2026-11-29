"""Stable identifiers and reproducibility fingerprints (SHA-256).

* ``dataset_digest``     - content digest of an ingested dataset (order of rows and
                           columns matters; formatting is preserved because values
                           are kept as their original strings).
* ``break_fingerprint``  - stable identity of a break across runs and reloads:
                           the same transaction/field/system/break type always gets
                           the same fingerprint, so justifications can be carried
                           forward reliably.
* ``break_content_hash`` - changes when the break's values or sub-type change, so a
                           reload can tell "same break, unchanged" from "same break,
                           new numbers".
* ``run_fingerprint``    - digest over input digests, result-affecting settings,
                           the mapping and every break's content hash. Re-running
                           the same inputs with the same settings reproduces it
                           exactly; timestamps and user actions are excluded.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

VOLATILE_MAPPING_KEYS = {"saved_at", "saved_by", "version", "generated_at"}


def _h(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def dataset_digest(df: pd.DataFrame) -> str:
    h = hashlib.sha256()
    h.update(canonical_json(list(map(str, df.columns))).encode())
    h.update(df.to_csv(index=False, header=False, na_rep="\x00").encode("utf-8"))
    return h.hexdigest()


def file_digest(path: str | Path) -> str | None:
    p = Path(path)
    if not p.exists():
        return None
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def break_fingerprint(b: dict) -> str:
    return _h("v1", str(b.get("level")), str(b.get("category")), str(b.get("key")), str(b.get("field")),
              str(b.get("deviating_source")))


def break_content_hash(fingerprint: str, b: dict) -> str:
    return _h(fingerprint, str(b.get("sub_category")), canonical_json(b.get("values") or {}),
              str(b.get("difference")))


def stable_mapping(mapping: dict | None) -> dict:
    m = {k: v for k, v in (mapping or {}).items() if k not in VOLATILE_MAPPING_KEYS}
    groups = []
    for g in m.get("groups", []):
        g = {k: v for k, v in g.items() if k not in ("evidence", "confidence", "needs_confirmation", "_needsFile")}
        mf = g.get("mapping_file")
        if isinstance(mf, dict):
            g["mapping_file"] = {k: mf.get(k) for k in ("columns", "effective_from", "effective_to", "attributes")}
        groups.append(g)
    m["groups"] = groups
    return m


def run_fingerprint(input_digests: dict, settings: dict, mapping: dict | None, mapping_file_digests: dict,
                    content_hashes: list[str]) -> str:
    payload = {"inputs": input_digests, "settings": settings, "mapping": stable_mapping(mapping),
               "mapping_files": mapping_file_digests, "breaks": sorted(content_hashes)}
    return hashlib.sha256(canonical_json(payload).encode()).hexdigest()
