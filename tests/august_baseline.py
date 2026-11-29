"""Engine-level baseline for real August: break counts and a digest of every break's identity + content.

Phase 3 must not change real August (spec anti-goal). Regenerate only on an intentional engine change:
    python -m tests.august_baseline --write
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "august_baseline.json"


def august_reconcile(settings_kw: dict | None = None):
    from app.services.ingestion import read_file
    from app.services.mapping_engine import SourceView, auto_map, bind_mapping_file
    from app.services.profiling import profile_frame
    from app.services.recon_engine import ReconSettings, ReconSource, reconcile
    from tests.conftest import DATASET
    from tests.test_dataset_integration import _ma_frame
    d = DATASET / "Current Data" / "august"
    gl, fa, jm = read_file(d / "gl_report_202608.xml"), read_file(d / "fa_report_202608.csv"), read_file(d / "join_map.txt")
    ma = _ma_frame()
    vs = [SourceView(1, "GL", profile_frame(gl), gl), SourceView(2, "MA", profile_frame(ma), ma), SourceView(3, "FA", profile_frame(fa), fa)]
    m = auto_map(vs)
    acct = next(g for g in m["groups"] if g["requires_mapping_file"])
    acct["mapping_file"] = {"id": 1, **bind_mapping_file(acct, jm, {str(v.id): v for v in vs})}
    res = reconcile([ReconSource(str(v.id), v.name, v.df, v.profile) for v in vs], m,
                    ReconSettings(period="2026-08", **(settings_kw or {})), {"1": jm})
    return res


def summarise(res) -> dict:
    from app.services.fingerprints import break_content_hash, break_fingerprint
    counts: dict[str, int] = {}
    ids = []
    for b in res.breaks:
        k = f"{b['category']}|{b['deviating_source']}"
        counts[k] = counts.get(k, 0) + 1
        fp = break_fingerprint(b)
        ids.append(fp + ":" + break_content_hash(fp, b))
    return {"total": len(res.breaks), "counts": dict(sorted(counts.items())),
            "digest": hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()}


if __name__ == "__main__":
    import os
    import tempfile
    os.environ.setdefault("ONERECON_DATA_DIR", tempfile.mkdtemp())
    s = summarise(august_reconcile())
    if "--write" in sys.argv:
        FIXTURE.write_text(json.dumps(s, indent=2) + "\n")
    print(json.dumps(s, indent=2))
