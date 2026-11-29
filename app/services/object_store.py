"""Object storage for uploads, ingested datasets, mapping files and reports.

Local disk under ``ONERECON_DATA_DIR`` is always the working copy (pandas, openpyxl and
reportlab want real files). With ``ONERECON_STORAGE_BACKEND=supabase`` every file the
app writes is also pushed to a private Supabase Storage bucket, and any file that is
missing locally (fresh container, second instance, wiped disk) is pulled back on first
use. Keys are paths relative to the data dir, e.g. ``datasets/source_3_load_2.parquet``,
so DB rows keep storing the same local path in both modes.

Uses the Storage REST API with a secret key (sb_secret_..., or the legacy service_role JWT), server-side only; the key
bypasses Storage RLS, so it must never reach the browser. The bucket is created private
on first use.
"""
from __future__ import annotations

import logging
import mimetypes
import threading
from pathlib import Path
from urllib.parse import quote

import httpx

from app.config import get_settings

log = logging.getLogger("onerecon.storage")


class StorageError(RuntimeError):
    pass


class LocalStore:
    name = "local"

    def put(self, key: str, path: Path) -> None:  # file is already on disk
        return None

    def get(self, key: str, path: Path) -> bool:
        return path.exists()

    def delete(self, key: str) -> None:
        return None

    def clear(self) -> None:  # local files are cleared by the caller (demo reset)
        return None


class SupabaseStore:
    name = "supabase"

    def __init__(self, url: str, key: str, bucket: str, client: httpx.Client | None = None):
        if not url or not key:
            raise StorageError("ONERECON_SUPABASE_URL and ONERECON_SUPABASE_SERVICE_KEY are required for "
                               "ONERECON_STORAGE_BACKEND=supabase")
        self.base = url.rstrip("/") + "/storage/v1"
        self.bucket = bucket
        self.client = client or httpx.Client(timeout=60)
        # New-style secret keys (sb_secret_...) go on the apikey header only; the gateway rejects them as a
        # Bearer token. Legacy JWT service_role keys (eyJ...) are also sent as Bearer.
        self.headers = {"apikey": key}
        if key.startswith("eyJ"):
            self.headers["Authorization"] = f"Bearer {key}"
        self._ready = False
        self._lock = threading.Lock()

    def _obj(self, key: str) -> str:
        return f"{self.base}/object/{self.bucket}/{quote(key)}"

    def ensure_bucket(self) -> None:
        with self._lock:
            if self._ready:
                return
            r = self.client.post(f"{self.base}/bucket", headers=self.headers,
                                 json={"id": self.bucket, "name": self.bucket, "public": False})
            if r.status_code >= 400 and not _already_exists(r):
                raise StorageError(f"Could not create storage bucket '{self.bucket}': {r.status_code} {r.text[:200]}")
            self._ready = True

    def put(self, key: str, path: Path) -> None:
        self.ensure_bucket()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        with open(path, "rb") as fh:
            r = self.client.post(self._obj(key), content=fh.read(),
                                 headers={**self.headers, "content-type": ctype, "x-upsert": "true"})
        if r.status_code >= 400:
            raise StorageError(f"Upload of {key} failed: {r.status_code} {r.text[:200]}")

    def get(self, key: str, path: Path) -> bool:
        r = self.client.get(self._obj(key), headers=self.headers)
        if r.status_code in (400, 404):
            return False
        if r.status_code >= 400:
            raise StorageError(f"Download of {key} failed: {r.status_code} {r.text[:200]}")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(r.content)
        tmp.replace(path)
        return True

    def delete(self, key: str) -> None:
        self.client.request("DELETE", f"{self.base}/object/{self.bucket}", headers=self.headers,
                            json={"prefixes": [key]})

    def clear(self) -> None:
        """Delete every object in the bucket (demo reset)."""
        r = self.client.post(f"{self.base}/bucket/{self.bucket}/empty", headers=self.headers)
        if r.status_code >= 400 and r.status_code != 404:
            raise StorageError(f"Could not empty bucket '{self.bucket}': {r.status_code} {r.text[:200]}")


def _already_exists(r: httpx.Response) -> bool:
    if r.status_code == 409:
        return True
    try:
        body = r.json()
    except ValueError:
        return False
    return str(body.get("statusCode")) == "409" or "already exists" in str(body).lower() or body.get("error") == "Duplicate"


_store = None


def get_store():
    global _store
    if _store is None:
        s = get_settings()
        _store = (SupabaseStore(s.supabase_url, s.supabase_service_key, s.storage_bucket)
                  if s.storage_backend == "supabase" else LocalStore())
    return _store


def set_store(store) -> None:
    """Tests / scripts: swap the backend."""
    global _store
    _store = store


def key_for(path: str | Path) -> str:
    p = Path(path).resolve()
    root = get_settings().data_dir.resolve()
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        raise StorageError(f"{p} is outside the data directory; only app-managed files are stored") from None


def persist(path: str | Path | None) -> str | None:
    """Call after writing an app-managed file locally. Returns the path unchanged."""
    if not path:
        return path
    store = get_store()
    if store.name != "local":
        store.put(key_for(path), Path(path))
    return str(path)


def ensure_local(path: str | Path | None) -> str | None:
    """Return a local path that exists, fetching it from object storage when needed."""
    if not path:
        return path
    p = Path(path)
    if p.exists():
        return str(p)
    store = get_store()
    if store.name != "local":
        try:
            key = key_for(p)
        except StorageError:
            return str(p)  # not an app-managed file (e.g. a path given by a seed script)
        if store.get(key, p):
            log.info("Restored %s from %s storage", p.name, store.name)
    return str(p)
