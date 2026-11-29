# Publish and Live Demo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A public GitHub repository and a resetting live demo of OneRecon on Vercel, running on lookalike data with
its own Supabase project.

**Architecture:**
- A demo mode (off by default) adds an MA mock endpoint, sample-file downloads, guard rails, inline runs and a
  secret-protected nightly reset that reseeds generated data in-process.
- Vercel serves the React build as static files and runs FastAPI as one Python function for `/api/*`.
- A Vercel Cron job triggers the reset.

**Tech Stack:** FastAPI, SQLAlchemy, pandas (with `fastparquet` on Vercel), React, Vercel Python runtime and Cron,
Supabase (Postgres and Storage).

**Spec:** `docs/superpowers/specs/2026-11-29-publish-and-demo-design.md`

## Global Constraints

- `ONERECON_DEMO_MODE` defaults to false. With it off, nothing changes; the existing suite must stay green.
- **Demo accounts:**
  - `demo-investigator` / `demo-investigator` (role investigator);
  - `demo-approver` / `demo-approver` (role approver).
- **Guard rails:**
  - uploads of at most 4 MB and at most 10,000 rows;
  - at most 15 workflows and at most 10 active users;
  - the demo accounts cannot be deactivated or have their password or role changed.
- **Limit message:** "Demo limit reached: {what}. The demo resets every night."
- **Banner text:** exactly "Demo".
- **Reset:** `POST /api/demo/reset` (and `GET` for Vercel Cron), with `Authorization: Bearer <ONERECON_DEMO_RESET_SECRET>`.
  Without the right secret it returns 401; when demo mode is off it returns 404.
- **Cron:** `30 20 * * *` UTC, which is 02:00 IST.
- **Generated data:** seed 2026, about 5,000 records per system, written to `demo/data/`.
- **No secrets in the repository.** No datasets, no PDF, no `.env`.

## Review Focus

- A visitor uploads a 4.4 MB file on Vercel. They should get a clean "limit" message, not a crash, and the row cap
  should be checked after parsing.
- Two visitors start runs at the same time on one function instance. Both should finish (they run inline, in separate
  requests).
- The reset is called while a visitor is mid-run. The reset should still finish, and the visitor's run should end
  `failed` or vanish, not wedge the app.
- The first visit after a quiet spell (cold start). The SPA loads from static files and the API answers within
  seconds.
- Splink is missing or fails on Vercel. The run should succeed and the panel should say the probabilistic pass was
  skipped.

---

### Task 1: Lookalike data generator

**Files:** create `scripts/make_demo_data.py`, `tests/test_demo_data.py`, and `demo/data/*` (generated, committed).

**Interfaces — Produces** `make_demo_data(out: Path, seed: int = 2026, n: int = 5000) -> dict`, which writes:
- `gl_report_202607.xml`, `fa_report_202607.csv`, `ma_202607.json`, `join_map_202607.txt`;
- the same four files for `202608`;
- `fa_report_202608_rekeyed.csv` and `truth_rekeyed.csv`, the re-keyed August FA with its answer key;
- `README.md`.

It returns the counts per break type and month. The file layout and columns match the provided dataset's metadata
(GL `gl_account_id`, MA `ma_customer_key`, FA `fa_key`, the join map's columns), so `auto_map` and `seed_demo` work
unchanged. MA JSON is `{"data": [...]}` with `Amount` as a string.

- [ ] **Tests:**
  - `test_deterministic` (byte-identical twice);
  - `test_break_mix`: reconcile August through the engine; every category the spec names is greater than 0, and
    `MISSING_RECORD`, `AMOUNT_MISMATCH` and `TIMING_DIFFERENCE` each fall between 1% and 10% of keys;
  - `test_rekeyed_matching_finds_work`: with the re-keyed FA, `stats.matching.sources.FA.rule > 0`;
  - `test_no_bnp_values`: no `TransactionID` overlaps the real dataset when it is present.
- [ ] Implement, generate `demo/data`, and commit.

### Task 2: Demo mode, guard rails, inline runs

**Files:** modify `app/config.py`, `app/runner.py`, `app/api/auth.py`, `app/api/workflows.py` (create workflow and
upload), `app/services/ingestion.py` (row cap). Create `app/demo.py` (guard helpers) and `tests/test_demo_mode.py`.

**Interfaces — Produces:**
- **Settings:**
  - `demo_mode: bool = False`;
  - `demo_reset_secret: str = ""`;
  - `run_inline: bool = False`. `runner.submit` runs synchronously when `run_inline` or `demo_mode` is set.
- **`app.demo`:**
  - `DEMO_USERS = {"demo-investigator": ROLE_INVESTIGATOR, "demo-approver": ROLE_APPROVER}`;
  - `check_limit(db, kind: str) -> None`, which raises HTTPException(403, message) for `workflows` and `users`;
  - `check_upload(size_bytes: int)`;
  - `check_rows(n: int)`;
  - `protect_demo_user(username: str)`.
- **`GET /api/config`** (no auth) returns `{"demo": bool, "demo_users": [...] | []}`.

- [ ] **Tests** (demo mode switched on with a fixture that overrides settings):
  - limits on workflows and users;
  - a 5 MB upload gives 403 with the limit message;
  - a 10,001-row file gives 403;
  - the demo accounts can't be deactivated or have their password changed;
  - `/api/config` reports demo;
  - with demo mode off, `/api/config` reports `demo: false` and no limits apply.
- [ ] Implement, run the full `pytest`, and commit.

### Task 3: MA mock endpoint, sample files, reset endpoint and seeder

**Files:** create `app/api/demo.py` (registered in `main.py` only when demo mode is on, except that `/api/config`
always exists), `app/services/demo_seed.py` and `tests/test_demo_reset.py`.

**Interfaces — Produces:**
- **`GET /api/demo/ma/transactions?period=202608&page=1&per_page=5000`.** Paginated like the dataset's MA server:
  `{"data": [...], "page", "per_page", "total", "pages"}`.
- **`GET /api/demo/samples/{name}`.** Serves only `demo/data` files on an allow-list.
- **`reset(db_url) -> dict`** in `demo_seed`:
  1. Truncate all tables except `alembic_version` (Postgres: `TRUNCATE ... RESTART IDENTITY CASCADE`; SQLite:
     delete).
  2. Empty the storage bucket.
  3. Bootstrap the demo users.
  4. Create the three workflows through the service layer (the same steps as `seed_demo.py`: sources, upload or
     ingest, go-ahead, auto-map, join map, outbound, run). MA uses the mock endpoint via an in-process transport.
  5. Approve July's critical and high breaks as `demo-approver`.

  It returns timings.
- **`POST|GET /api/demo/reset`** checks the bearer secret, then calls `reset`.

- [ ] **Tests:**
  - 401 without the secret, 404 when not in demo mode;
  - reset twice in a row gives identical workflow and run counts and the same August fingerprint;
  - the MA endpoint pages correctly;
  - the samples endpoint refuses `../`.
- [ ] Time a full reset on SQLite and on local Postgres, and record the times in the ledger.
- [ ] Commit.

### Task 4: Frontend demo affordances

**Files:** modify `web/src/features/auth/LoginPage.tsx`, the AppShell banner, `features/sources/AddSourceDialog.tsx`
and `lib/api.ts` (`useConfig`). Tests go next to them.

**Interfaces — Consumes:** `GET /api/config`, `GET /api/demo/samples/{name}`.

- **Login page (demo only):**
  - two buttons, "Try as investigator" and "Try as approver", which sign in directly;
  - one line saying the data is generated and resets every night.
- **AppShell:** a banner reading "Demo" (only in demo mode).
- **AddSourceDialog:** "Download sample files" links (GL XML, FA CSV, join map) in demo mode.

- [ ] **Tests:**
  - the buttons sign in;
  - the banner shows only in demo mode;
  - the sample links appear only in demo mode.
- [ ] Run typecheck and build, and commit.

### Task 5: Vercel packaging

**Files:** create `vercel.json`, `api/index.py` (`from app.main import app`), `requirements-vercel.txt` and
`scripts/check_bundle.py`. Modify `app/services/storage.py` (Parquet engine `auto`, so `fastparquet` works when
`pyarrow` is absent).

- **`vercel.json`:**
  - build command `cd web && npm ci && npm run build`;
  - output directory `web/dist`;
  - rewrites: `/api/(.*)` goes to `/api/index`, everything else to `/index.html`;
  - function `api/index.py` with `maxDuration` 300 and `excludeFiles` for tests, `web/`, `datasets`, `docs` and
    `var`;
  - crons `[{ "path": "/api/demo/reset", "schedule": "30 20 * * *" }]`.

  Vercel Cron sends `Authorization: Bearer $CRON_SECRET`, so the reset accepts `CRON_SECRET` as well.
- **`requirements-vercel.txt`:** `requirements.txt` without `pyarrow`, `Flask` and `uvicorn`, plus `fastparquet`.
- [ ] Install `requirements-vercel.txt` into a clean venv (Python 3.12) and run the backend suite there. Splink
  without `pyarrow`: if it fails, demo mode sets `probabilistic_pass` off and the panel shows the reason.
- [ ] `check_bundle.py` measures the installed size minus excluded files. Expected: under 480 MB.
- [ ] Commit.

### Task 6: Repository publishing

- [ ] Move the long `README.md` to `docs/TECHNICAL.md` and update the links. Write the short `README.md` with the
  sections the spec lists. The screenshot goes in `docs/img/`, taken from the demo-mode sandbox.
- [ ] Scan the history: no `datasets/`, `.env`, `*.pdf` or key patterns (`sb_secret_`, `eyJ`, `sk-`). Expected:
  none.
- [ ] Rewrite the authors to `Aditya Kumar <aditya2005kumar03@users.noreply.github.com>`, keeping the messages and
  trailers.
- [ ] Once Adi has created the repository: `add_repo` with push access, push `main`, and verify on GitHub.

### Task 7: Infrastructure and go-live

- [ ] **Supabase:** create the free project `onerecon-demo` in `ap-south-1`. Apply
  `migrations/sql/postgres_upgrade_head.sql`. Verify RLS and that there are no anon grants. Create the storage
  bucket.
- [ ] **Vercel:**
  - create the project from the GitHub repository;
  - set the environment variables: `ONERECON_DEMO_MODE`, `ONERECON_DATABASE_URL` (transaction pooler),
    `ONERECON_SECRET_KEY`, `ONERECON_STORAGE_BACKEND=supabase`, `ONERECON_SUPABASE_URL`,
    `ONERECON_SUPABASE_SERVICE_KEY`, `ONERECON_DEMO_RESET_SECRET`, `CRON_SECRET`;
  - deploy.
- [ ] Call the reset once. Open the URL and run the e2e check in demo mode against it: sign in through both buttons,
  open a run, see the matching panel, accept a suggestion, approve it, and start a new run. Expected: all pass.
- [ ] Update the README demo link, push, and copy the changed files to the laptop folder.
