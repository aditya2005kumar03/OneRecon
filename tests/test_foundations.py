"""Phase 1 foundations: exact money, stable fingerprints, schema migrations."""
import json
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.services import money
from app.services.fingerprints import (break_content_hash, break_fingerprint, dataset_digest, run_fingerprint,
                                       stable_mapping)


# --- exact money -------------------------------------------------------------------------------------------------
def test_money_parsing_is_exact():
    u = money.to_units(pd.Series(["0.1", "0.2", "1,234.5678", None, "abc"]))
    assert u[0] + u[1] == money.to_units_value("0.3", None)  # 0.1 + 0.2 == 0.3 exactly, unlike float
    assert money.units_to_decimal(u[2]) == Decimal("1234.5678")
    assert np.isnan(u[3]) and np.isnan(u[4])


def test_money_sums_do_not_drift():
    vals = pd.Series(["0.10"] * 100_000)
    total = money.to_units(vals).sum()
    assert money.units_to_decimal(total) == Decimal("10000.00")
    acc = 0.0
    for _ in range(100_000):
        acc += 0.1
    assert acc != 10000.0  # naive float accumulation drifts; this is what the module avoids


def test_money_overflow_and_tolerance():
    with pytest.raises(money.MoneyOverflow):
        money.to_units_value("9" * 20, None)
    assert money.to_units_tolerance(0.01) == 100  # 0.01 at 4 decimals
    assert money.to_units_tolerance(0.00001) == 1  # rounds up, never to zero
    assert money.money("12.345678912") == Decimal("12.3457")  # stored at ONERECON_MONEY_DECIMALS (4)


def test_multiplier_applied_in_decimal():
    u = money.to_units(pd.Series(["1.005"]), 100)  # e.g. unit conversion transform
    assert money.units_to_decimal(u[0]) == Decimal("100.5")


# --- fingerprints ------------------------------------------------------------------------------------------------
BRK = {"level": "transaction", "category": "AMOUNT_MISMATCH", "sub_category": "ROUNDING", "key": "T1", "field": "Amount",
       "deviating_source": "MA", "values": {"GL": 10.0, "MA": 10.01}, "difference": "0.0100"}


def test_break_fingerprint_is_identity_content_hash_tracks_values():
    fp = break_fingerprint(BRK)
    assert fp == break_fingerprint(dict(BRK)) and len(fp) == 64
    changed = {**BRK, "values": {"GL": 10.0, "MA": 12.0}, "difference": "2.0000", "sub_category": "OTHER"}
    assert break_fingerprint(changed) == fp
    assert break_content_hash(fp, changed) != break_content_hash(fp, BRK)
    assert break_fingerprint({**BRK, "deviating_source": "FA"}) != fp


def test_dataset_digest_sensitive_to_content_not_identity():
    a = pd.DataFrame({"id": ["1", "2"], "amt": ["1.00", "2.00"]})
    assert dataset_digest(a) == dataset_digest(a.copy())
    assert dataset_digest(a) != dataset_digest(a.assign(amt=["1.00", "2.01"]))
    assert dataset_digest(a) != dataset_digest(a.rename(columns={"amt": "amount"}))


def test_run_fingerprint_ignores_volatile_mapping_metadata():
    m1 = {"groups": [{"id": "g1", "members": {"1": "a"}, "confidence": 0.9}], "saved_at": "x", "version": 3}
    m2 = {"groups": [{"id": "g1", "members": {"1": "a"}, "confidence": 0.4}], "saved_at": "y", "version": 4}
    assert stable_mapping(m1) == stable_mapping(m2)
    args = ({"GL": "d1"}, {"period": "2026-08"}, m1, {}, ["b", "a"])
    assert run_fingerprint(*args) == run_fingerprint({"GL": "d1"}, {"period": "2026-08"}, m2, {}, ["a", "b"])
    assert run_fingerprint(*args) != run_fingerprint({"GL": "d2"}, {"period": "2026-08"}, m1, {}, ["a", "b"])


# --- migrations --------------------------------------------------------------------------------------------------
def test_migrations_upgrade_downgrade_and_match_models(tmp_path):
    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine, inspect

    from app.db import alembic_config
    from app.models import Base

    url = f"sqlite:///{tmp_path / 'mig.db'}"
    cfg = alembic_config()
    cfg.attributes["url"] = url
    cfg.attributes["skip_logging"] = True
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    with eng.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []  # no drift
    assert {"breaks", "recon_runs", "audit_log"} <= set(inspect(eng).get_table_names())
    command.downgrade(cfg, "base")
    assert set(inspect(eng).get_table_names()) <= {"alembic_version"}
    eng.dispose()


def test_offline_sql_contains_supabase_lockdown():
    from app.migration_helpers import LOCKDOWN_SQL
    assert "ENABLE ROW LEVEL SECURITY" in LOCKDOWN_SQL and "REVOKE ALL" in LOCKDOWN_SQL


# --- object storage ----------------------------------------------------------------------------------------------
def test_supabase_store_write_through_and_restore(tmp_path, monkeypatch):
    import httpx
    import pandas as pd
    from app.config import get_settings
    from app.services import object_store
    from app.services.storage import load_dataset, save_dataset

    objects, buckets, seen_auth = {}, set(), set()

    def handler(req: httpx.Request):
        seen_auth.add((req.headers.get("apikey"), req.headers.get("authorization")))
        path = req.url.path
        if path == "/storage/v1/bucket" and req.method == "POST":
            bid = json.loads(req.content)["id"]
            if bid in buckets:
                return httpx.Response(400, json={"statusCode": "409", "error": "Duplicate", "message": "exists"})
            buckets.add(bid)
            return httpx.Response(200, json={"name": bid})
        prefix = "/storage/v1/object/onerecon/"
        if path.startswith(prefix):
            key = path[len(prefix):]
            if req.method == "POST":
                assert req.headers["x-upsert"] == "true"
                objects[key] = req.content
                return httpx.Response(200, json={"Key": key})
            if req.method == "GET":
                return httpx.Response(200, content=objects[key]) if key in objects else \
                    httpx.Response(400, json={"statusCode": "404", "error": "not_found"})
        return httpx.Response(500)

    store = object_store.SupabaseStore("https://proj.supabase.co", "sb_secret_x", "onerecon",
                                       httpx.Client(transport=httpx.MockTransport(handler)))
    object_store.set_store(store)
    try:
        df = pd.DataFrame({"TransactionID": ["T1", "T2"], "Amount": ["1.10", "2.20"]})
        path = save_dataset(df, 999, 1)
        key = object_store.key_for(path)
        assert key == "datasets/source_999_load_1.parquet" and key in objects and buckets == {"onerecon"}
        Path(path).unlink()  # simulate a fresh container: local copy gone
        back = load_dataset(path)
        assert back.equals(df.astype(object)) and Path(path).exists()
        store._ready = False
        save_dataset(df, 999, 2)  # bucket already exists -> tolerated
        assert seen_auth == {("sb_secret_x", None)}  # new secret keys never go in the Bearer header
        assert object_store.ensure_local(get_settings().data_dir / "datasets" / "nope.parquet").endswith("nope.parquet")
        with pytest.raises(object_store.StorageError):
            object_store.key_for(tmp_path / "outside.csv")
    finally:
        object_store.set_store(object_store.LocalStore())
