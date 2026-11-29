"""Estimate the size of OneRecon's Vercel Python bundle (limit: 500 MB uncompressed; larger uses the
large-functions path). Installs requirements.txt for Linux / Python 3.13 into a temporary folder and adds the
project files the function includes, minus the folders vercel.json excludes.

    python scripts/check_bundle.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIMIT_MB = 500
INCLUDE = ["app", "migrations", "static", "demo/data", "web/dist", "alembic.ini"]


def size(path: Path, skip_tests: bool = True) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, dirs, files in os.walk(path):
        parts = Path(root).parts
        if skip_tests and ("tests" in parts or "__pycache__" in parts):
            continue
        total += sum((Path(root) / f).stat().st_size for f in files if not f.endswith(".pyc"))
    return total


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--target", tmp, "-r", str(ROOT / "requirements.txt"),
                        "--platform", "manylinux2014_x86_64", "--only-binary=:all:", "--python-version", "3.13"], check=True)
        deps = size(Path(tmp))
    own = sum(size(ROOT / p) for p in INCLUDE if (ROOT / p).exists())
    mb = (deps + own) / 2**20
    print(f"dependencies {deps / 2**20:.0f} MB + project {own / 2**20:.1f} MB = {mb:.0f} MB (limit {LIMIT_MB} MB)")
    return 0 if mb <= LIMIT_MB else 1


if __name__ == "__main__":
    raise SystemExit(main())
