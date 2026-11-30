"""Demo endpoints and the nightly reset (publish task 3)."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
import pytest

from app.config import get_settings

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def demo_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    monkeypatch.setattr(get_settings(), "demo_reset_secret", "s3cret-reset")


def test_demo_endpoints_404_when_off(client):
    assert client.post("/api/demo/reset", headers={"Authorization": "Bearer x"}).status_code == 404
    assert client.get("/api/demo/ma/transactions?period=202608").status_code == 404
    assert client.get("/api/demo/samples/fa_report_202608.csv").status_code == 404


def test_reset_requires_secret(client, demo_on, monkeypatch):
    calls = []
    monkeypatch.setattr("app.services.demo_seed.reset", lambda: calls.append(1) or {"ok": True})
    assert client.post("/api/demo/reset").status_code == 401
    assert client.post("/api/demo/reset", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert calls == []
    r = client.post("/api/demo/reset", headers={"Authorization": "Bearer s3cret-reset"})
    assert r.status_code == 200 and r.json() == {"ok": True} and calls == [1]
    monkeypatch.setenv("CRON_SECRET", "cron-xyz")  # Vercel Cron sends this one, with GET
    assert client.get("/api/demo/reset", headers={"Authorization": "Bearer cron-xyz"}).status_code == 200


def test_overlapping_reset_is_refused_not_interleaved(client, demo_on, monkeypatch):
    """A second reset while one is running (a double-clicked Run, a retried cron) must not wipe the first mid-way."""
    from app.services import demo_seed
    started = []
    monkeypatch.setattr(demo_seed, "_rebuild", lambda: started.append(1) or {"ok": True})
    with demo_seed.exclusive_reset():
        r = client.post("/api/demo/reset", headers={"Authorization": "Bearer s3cret-reset"})
    assert r.status_code == 409, r.text
    assert "already running" in r.json()["detail"]
    assert started == []
    r = client.post("/api/demo/reset", headers={"Authorization": "Bearer s3cret-reset"})  # lock released
    assert r.status_code == 200 and started == [1]


def test_ma_endpoint_pages_like_the_dataset_server(client, demo_on):
    r = client.get("/api/demo/ma/transactions?period=202608&page=2&per_page=1000").json()
    full = json.loads((ROOT / "demo" / "data" / "ma_202608.json").read_text())["data"]
    assert r["page"] == 2 and r["per_page"] == 1000 and r["total"] == len(full)
    assert r["total_pages"] == -(-len(full) // 1000) and r["data"] == full[1000:2000]
    assert client.get("/api/demo/ma/transactions?period=199901").status_code == 404


def test_samples_allow_list(client, demo_on):
    r = client.get("/api/demo/samples/fa_report_202608.csv")
    assert r.status_code == 200 and r.text.startswith("TransactionID,")
    for bad in ("..%2F.env", "truth_rekeyed.csv", "README.md", "nope.csv"):
        assert client.get(f"/api/demo/samples/{bad}").status_code == 404, bad


def test_supabase_store_clear_empties_bucket():
    from app.services import object_store
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path))
        return httpx.Response(200, json={"message": "Successfully emptied"})
    store = object_store.SupabaseStore("https://p.supabase.co", "sb_secret_x", "onerecon-demo",
                                       httpx.Client(transport=httpx.MockTransport(handler)))
    store.clear()
    assert ("POST", "/storage/v1/bucket/onerecon-demo/empty") in seen


SCRIPT = r"""
import json, time
from app.services import demo_seed
out = []
for _ in range(2):
    t = time.perf_counter()
    out.append({"result": demo_seed.reset(), "secs": round(time.perf_counter() - t, 1)})
print("RESULT " + json.dumps(out))
"""


def test_full_reset_is_repeatable():
    tmp = Path(tempfile.mkdtemp(prefix="onerecon_demo_"))
    env = {**os.environ, "ONERECON_DATA_DIR": str(tmp), "ONERECON_DATABASE_URL": f"sqlite:///{tmp / 'demo.db'}",
           "ONERECON_SECRET_KEY": "demo-test-secret-0123456789-abcdefghij", "ONERECON_DEMO_MODE": "true",
           "ONERECON_BOOTSTRAP_INVESTIGATOR": "", "ONERECON_BOOTSTRAP_APPROVER": "", "ONERECON_SMTP_HOST": ""}
    env.pop("ONERECON_TEST_DATABASE_URL", None)
    p = subprocess.run([sys.executable, "-c", "import app.db as d; d.migrate()\n" + SCRIPT], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=900)
    line = next((ln for ln in p.stdout.splitlines() if ln.startswith("RESULT ")), None)
    assert line, p.stdout[-2000:] + p.stderr[-4000:]
    first, second = (x["result"] for x in json.loads(line[7:]))
    for r in (first, second):
        assert [w["name"] for w in r["workflows"]] == ["Demo July 2026", "Demo August 2026", "Demo August 2026 (FA re-keyed)"]
        assert all(w["run_status"] == "success" for w in r["workflows"]), r
        assert r["users"] == ["demo-approver", "demo-investigator"]
        assert r["approved_history"] > 0
        assert r["workflows"][2]["matching"]["rule"] > 0
    assert [w["breaks"] for w in first["workflows"]] == [w["breaks"] for w in second["workflows"]]
