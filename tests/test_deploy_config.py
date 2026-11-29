"""Vercel deployment config stays consistent with the app (publish task 5)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_vercel_config_matches_the_app():
    from app.main import app
    cfg = json.loads((ROOT / "vercel.json").read_text())
    fn = cfg["functions"]["app/main.py"]  # Vercel's FastAPI entrypoint (app/main.py exports `app`)
    assert fn["maxDuration"] <= 300  # Hobby maximum
    for needed in ("web/dist", "demo/data", "migrations", "alembic.ini"):
        assert needed in fn["includeFiles"], needed
    assert "web/node_modules" in fn["excludeFiles"] and "datasets" in fn["excludeFiles"]
    paths = {getattr(r, "path", None) for r in app.routes}
    for cron in cfg["crons"]:
        assert cron["path"] in paths
        assert cron["schedule"] == "30 20 * * *"  # 02:00 IST
    assert (ROOT / ".python-version").read_text().strip() == "3.13"
