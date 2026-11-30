"""The React build is served at / with a fallback so deep links survive a refresh; the API is untouched."""
from fastapi.testclient import TestClient


def _client(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id=root>react</div>")
    (dist / "assets" / "app-123.js").write_text("console.log(1)")
    (dist / "favicon.svg").write_text("<svg/>")
    monkeypatch.setenv("ONERECON_WEB_DIST", str(dist))
    from app.config import get_settings
    get_settings.cache_clear()
    from app.main import create_app
    try:
        return TestClient(create_app())
    finally:
        get_settings.cache_clear()


def test_deep_links_return_the_react_app(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    for path in ("/", "/runs/12", "/workflows/3/mapping", "/breaks"):
        r = c.get(path)
        assert r.status_code == 200 and "react" in r.text, path


def test_assets_and_root_files_are_served(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    assert c.get("/assets/app-123.js").text == "console.log(1)"
    assert c.get("/favicon.svg").text == "<svg/>"
    assert c.get("/assets/missing.js").status_code == 404


def test_api_paths_are_never_swallowed(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    r = c.get("/api/does-not-exist")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
    assert c.get("/api/health").json()["status"] == "ok"


def test_classic_ui_stays_available(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    r = c.get("/classic")
    assert r.status_code == 200 and "/static/js/app.js" in r.text


def test_without_a_build_the_classic_ui_is_served_at_root(tmp_path, monkeypatch):
    monkeypatch.setenv("ONERECON_WEB_DIST", str(tmp_path / "nope"))
    from app.config import get_settings
    get_settings.cache_clear()
    from app.main import create_app
    try:
        r = TestClient(create_app()).get("/")
    finally:
        get_settings.cache_clear()
    assert r.status_code == 200 and "/static/js/app.js" in r.text


def test_index_is_never_revalidated_against_an_old_build(tmp_path, monkeypatch):
    """Vercel gives every bundled file the same 2018 timestamp, and a rebuilt index.html can have the same size.
    A validator built from mtime and size then matches the previous deploy's page: the browser gets 304, keeps
    the old page, and that page asks for asset hashes that no longer exist (a blank screen after every deploy)."""
    c = _client(tmp_path, monkeypatch)
    index = tmp_path / "dist" / "index.html"
    old = c.get("/login")
    index.write_text(index.read_text().replace("react", "REACT"))   # new build, same size
    for name in ("etag", "last-modified"):
        assert name not in old.headers, name                        # nothing to revalidate against
    assert old.headers["cache-control"] == "no-store"
    conditional = {"If-None-Match": old.headers.get("etag", "*"), "If-Modified-Since": old.headers.get("date", "")}
    new = c.get("/login", headers=conditional)
    assert new.status_code == 200 and "REACT" in new.text


def test_health_answers_head_for_uptime_monitors(tmp_path, monkeypatch):
    """UptimeRobot checks with HEAD; a 405 there shows the site as down although it is up."""
    c = _client(tmp_path, monkeypatch)
    r = c.head("/api/health")
    assert r.status_code == 200 and r.content == b""
    assert c.get("/api/health").json()["status"] == "ok"


def test_health_checks_the_database(tmp_path, monkeypatch):
    """An uptime monitor should see 'down' when the database is unreachable, not only when the server is."""
    c = _client(tmp_path, monkeypatch)
    ok = c.get("/api/health")
    assert ok.status_code == 200 and ok.json() == {"status": "ok", "service": "OneRecon", "database": "ok"}

    from sqlalchemy import create_engine
    import app.db
    broken = create_engine(f"sqlite:///{tmp_path}/no/such/dir/x.db")
    monkeypatch.setattr(app.db, "get_engine", lambda: broken)
    down = c.get("/api/health")
    assert down.status_code == 503
    assert down.json() == {"status": "error", "service": "OneRecon", "database": "unreachable"}  # no details leaked
    assert c.head("/api/health").status_code == 503
