"""Broken-key scenario generator (Phase 3): FA re-keyed as if migrated, with an answer key."""
import pandas as pd
import pytest

from tests.conftest import DATASET

AUG = DATASET / "Current Data" / "august"
pytestmark = pytest.mark.skipif(not AUG.exists(), reason="dataset not present")


def _fa(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


@pytest.fixture(scope="module")
def scenario(tmp_path_factory):
    from scripts.make_broken_keys import make_scenario
    out = tmp_path_factory.mktemp("scen")
    counts = make_scenario(AUG, out)
    return out, counts


def test_rates_and_truth(scenario):
    out, counts = scenario
    orig = _fa(AUG / "fa_report_202608.csv")
    truth = pd.read_csv(out / "truth.csv", dtype=str, keep_default_na=False)
    rekeyed = truth[truth.noise != "empty"]
    assert abs(len(rekeyed) / len(orig) - 0.08) <= 0.005
    assert abs((truth.noise == "empty").sum() / len(orig) - 0.01) <= 0.005
    assert set(truth.original_key) <= set(orig.TransactionID)
    assert truth.original_key.is_unique
    assert (rekeyed.noise == "none").sum() == pytest.approx(len(rekeyed) / 2, abs=1)
    assert set(rekeyed.noise) == {"none", "date", "desc", "date+desc"}
    assert sum(counts.values()) == len(truth)
    new = _fa(out / "fa_report_202608.csv")
    assert len(new) == len(orig)
    assert rekeyed.new_key.str.match(r"^M26-[0-9A-F]{12}$").all()
    assert set(rekeyed.new_key) <= set(new.TransactionID)
    assert (new.TransactionID == "").sum() == (truth.noise == "empty").sum()
    for f in ("gl_report_202608.xml", "join_map.txt", "ma_api_server_202608.py", "README.md"):
        assert (out / f).exists()


def test_deterministic(scenario, tmp_path):
    from scripts.make_broken_keys import make_scenario
    out, _ = scenario
    make_scenario(AUG, tmp_path)
    assert (tmp_path / "fa_report_202608.csv").read_bytes() == (out / "fa_report_202608.csv").read_bytes()
    assert (tmp_path / "truth.csv").read_bytes() == (out / "truth.csv").read_bytes()


def test_amount_currency_account_untouched(scenario):
    out, _ = scenario
    orig = _fa(AUG / "fa_report_202608.csv")
    new = _fa(out / "fa_report_202608.csv")
    truth = pd.read_csv(out / "truth.csv", dtype=str, keep_default_na=False)
    # rows keep their position, so compare row by row
    cols = ["Amount", "Currency", "Country", "fa_key"]
    assert new[cols].equals(orig[cols])
    rows = truth.row.astype(int)
    assert (orig.TransactionID.iloc[rows].values == truth.original_key.values).all()
    dated = truth.noise.str.contains("date")
    shifted = (pd.to_datetime(new.TransactionDate.iloc[rows[dated]]).values
               - pd.to_datetime(orig.TransactionDate.iloc[rows[dated]]).values)
    days = pd.Series(shifted).dt.days.abs()
    assert days.between(1, 6).all()
    untouched = ~truth.noise.isin(["date", "date+desc"])
    assert (new.TransactionDate.iloc[rows[untouched]].values == orig.TransactionDate.iloc[rows[untouched]].values).all()
