"""Lookalike demo data (publish/demo task 1): generated, deterministic, every break type, no BNP values."""
import pandas as pd
import pytest

from tests.conftest import DATASET


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    from scripts.make_demo_data import make_demo_data
    out = tmp_path_factory.mktemp("demo")
    counts = make_demo_data(out)
    return out, counts


def _reconcile(out, period, fa_name=None):
    from app.services.ingestion import read_file
    from app.services.mapping_engine import SourceView, auto_map, bind_mapping_file
    from app.services.profiling import profile_frame
    from app.services.recon_engine import ReconSettings, ReconSource, reconcile
    gl = read_file(out / f"gl_report_{period}.xml")
    fa = read_file(out / (fa_name or f"fa_report_{period}.csv"))
    ma = read_file(out / f"ma_{period}.json")
    jm = read_file(out / f"join_map_{period}.txt")
    vs = [SourceView(1, "GL", profile_frame(gl), gl), SourceView(2, "MA", profile_frame(ma), ma),
          SourceView(3, "FA", profile_frame(fa), fa)]
    m = auto_map(vs)
    acct = next(g for g in m["groups"] if g["requires_mapping_file"])
    acct["mapping_file"] = {"id": 1, **bind_mapping_file(acct, jm, {str(v.id): v for v in vs})}
    return reconcile([ReconSource(str(v.id), v.name, v.df, v.profile) for v in vs], m,
                     ReconSettings(period=f"{period[:4]}-{period[4:]}"), {"1": jm})


def test_deterministic(data, tmp_path):
    from scripts.make_demo_data import make_demo_data
    out, _ = data
    make_demo_data(tmp_path)
    for f in sorted(out.iterdir()):
        assert (tmp_path / f.name).read_bytes() == f.read_bytes(), f.name


def test_files_and_sizes(data):
    out, counts = data
    for p in ("202607", "202608"):
        for f in (f"gl_report_{p}.xml", f"fa_report_{p}.csv", f"ma_{p}.json", f"join_map_{p}.txt"):
            assert (out / f).exists(), f
            assert (out / f).stat().st_size < 4 * 1024 * 1024  # fits the demo upload limit
    assert (out / "fa_report_202608_rekeyed.csv").exists() and (out / "truth_rekeyed.csv").exists()
    assert 4500 <= counts["202608"]["records"] <= 5500


def test_break_mix(data):
    out, _ = data
    res = _reconcile(out, "202608")
    cats = pd.Series([b["category"] for b in res.breaks]).value_counts()
    for c in ("MISSING_RECORD", "DUPLICATE_RECORD", "AMOUNT_MISMATCH", "TIMING_DIFFERENCE", "ATTRIBUTE_MISMATCH",
              "MAPPING_BREAK", "ROLLUP_VARIANCE", "TOTAL_VARIANCE"):
        assert cats.get(c, 0) > 0, (c, cats.to_dict())
    keys = res.stats["transactional"]["keys_total"]
    for c in ("MISSING_RECORD", "AMOUNT_MISMATCH", "TIMING_DIFFERENCE"):
        assert 0.01 * keys <= cats[c] <= 0.10 * keys, (c, cats[c], keys)
    subs = {b["sub_category"] for b in res.breaks if b["category"] == "AMOUNT_MISMATCH"}
    assert {"Decimal shift", "Sign reversal"} <= subs


def test_rekeyed_matching_finds_work(data):
    out, _ = data
    res = _reconcile(out, "202608", "fa_report_202608_rekeyed.csv")
    fa = res.stats["matching"]["sources"]["FA"]
    assert fa["rule"] > 0 and fa["rule"] + fa["probabilistic"] + fa["suggested"] > 100


@pytest.mark.skipif(not DATASET.exists(), reason="dataset not present")
def test_no_bnp_values(data):
    from app.services.ingestion import read_file
    out, _ = data
    real = set(read_file(DATASET / "Current Data" / "august" / "gl_report_202608.xml")["TransactionID"])
    mine = set(read_file(out / "gl_report_202608.xml")["TransactionID"])
    assert not (real & mine)
