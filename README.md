# OneRecon

[![CI](https://github.com/aditya2005kumar03/OneRecon/actions/workflows/ci.yml/badge.svg)](https://github.com/aditya2005kumar03/OneRecon/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/website?url=https%3A%2F%2Fonerecon-tau.vercel.app%2Fapi%2Fhealth&label=live%20demo&up_message=online&down_message=down)](https://onerecon-tau.vercel.app)
![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB)
![React 19](https://img.shields.io/badge/react-19-149ECA)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**Reconciliation across a bank's General Ledger, Management Accounting and Financial Accounting systems.**
OneRecon loads the three systems, maps their fields, matches every transaction (including records whose key has
changed), explains each break with its likely root cause, and routes every explanation through maker-checker
approval with a tamper-evident audit trail.

**Live demo: [onerecon-tau.vercel.app](https://onerecon-tau.vercel.app)**

Sign in with one click as an **investigator** or an **approver**. The demo runs on generated data, is shared by all
visitors and resets every night.

![A tour of the demo: sign in, dashboard, a run, the investigation queue and a break with its suggested root cause](docs/img/demo.gif)

## Contents

- [The problem](#the-problem)
- [Results](#results)
- [Try the demo](#try-the-demo)
- [Features](#features)
- [How it works](#how-it-works)
- [Tech stack](#tech-stack)
- [Project layout](#project-layout)
- [Run it locally](#run-it-locally)
- [Tests](#tests)
- [Deployment](#deployment)
- [Configuration](#configuration)
- [Further reading](#further-reading)
- [About the data](#about-the-data)

## The problem

A bank books the same transaction in several systems. The General Ledger (GL) is the book of record, while
Management Accounting (MA) and Financial Accounting (FA) each keep their own copy, in their own format, with their own
account codes. Every month someone has to prove the three agree, and explain every case where they don't: a missing
posting, a duplicate, an amount keyed with the decimal point in the wrong place, a booking that landed in the next
month, an account that maps differently in one system.

Done by hand, this is spreadsheets and VLOOKUPs over tens of thousands of rows. OneRecon automates the matching and the
first explanation, and keeps people in charge of every decision.

## Results

- **Multi-pass matching recovers records whose key is broken.** Exact key first, then links people approved in
  earlier runs, then a strict rule, then probabilistic record linkage with
  [Splink](https://github.com/moj-analytical-services/splink). On a copy of the hackathon's August data with 8% of FA
  records re-keyed and 1% without a key, it **recovered 98.8% of 1,976 records, and its 1,937 automatic matches were
  99.9% correct**, measured against a held-out answer key ([full report](docs/matching-results.md)).
- **About 66,000 records across three systems reconcile in about 5 seconds.** August came out 90.58% fully
  reconciled, and every break type in the data was found: 304 missing records, 148 duplicate postings, 1,043 amount
  mismatches, 262 timing differences, 196 currency mismatches and 194 accounts absent from the join map. Both
  systems' total variances against GL (68.0 M and 87.2 M) are fully explained by transaction-level breaks. The counts
  are checked against an independent pandas computation in the test suite.
- **Every run is reproducible.** Inputs are hashed with SHA-256, breaks get stable IDs, and each run gets a
  fingerprint, so the same data always gives the same result. Money is exact decimal arithmetic throughout, never
  floating point.

| Run summary | Field mapping |
|---|---|
| ![Run](docs/img/run.png) | ![Mapping](docs/img/mapping.png) |

## Try the demo

The demo opens with three workflows already built and run:

| Workflow | What to look at |
|---|---|
| **Demo July 2026** | History: its critical and high breaks were explained and approved, so later runs can learn from them. |
| **Demo August 2026** | The current month: open a run, filter breaks by priority, open one to see its root cause, evidence and lineage. |
| **Demo August 2026 (FA re-keyed)** | 8% of FA records have new keys and 1% have none. The **Matching** panel shows how each pass recovered them, and the suggested matches wait for a person to accept. |

A short tour:

1. Sign in as the **investigator**. Open *Demo August 2026 (FA re-keyed)*, then the latest run.
2. In the matching panel, accept a suggested match, or submit a root cause for a break.
3. Sign out and sign in as the **approver**. Approve what the investigator submitted. The approver can never approve
   their own submission.
4. Open the audit log to see every step, chained by hash.

To build a workflow of your own, the *Add source* dialog links to the sample files, and the MA system is available as
a paginated REST API at `/api/demo/ma/transactions?period=202608` (JSON path `data`).

The demo has guard rails so one visitor can't spoil it for the others: uploads up to 4 MB and 10,000 rows, at most 15
workflows and 10 users, the two demo accounts can't be changed, and the server makes no outbound connections (no
external databases, APIs or webhooks).

## Features

**Ingestion**
- Files (CSV, TXT, XLS, XLSX, JSON, XML), paginated REST APIs, SQL databases and a message queue.
- Every load is profiled (types, nulls, top values) and validated by rules and anomaly detection (Isolation Forest,
  drift against the previous load, duplicates, out-of-period dates). A load with problems waits for an investigator's
  go-ahead or correction.

**Field mapping**
- Automatic mapping across systems from column names (synonyms and character n-gram TF-IDF) and from the data itself
  (value overlap), solved as an assignment problem.
- A drag-and-link canvas to correct it, undo and reset, data-type warnings and a preview.
- Join maps for accounts that are coded differently in each system, with effective dates.
- Mappings learn from confirmations and rejections, and heal themselves when a source renames a column.

**Reconciliation**
- Transaction level: missing records, duplicates, unexpected records, amount errors (decimal shifts, sign reversals,
  zeroed amounts, rounding), timing and cut-off differences, currency, country and description differences, and
  mapping gaps.
- Roll-ups per account and per entity, and grand totals per system, each variance traced back to the transactions
  that cause it.
- Configurable tolerances per workflow.

**Matching beyond the key**
- Four passes, each only looking at what the previous ones left: exact key, learned links, a strict rule (amount,
  account, currency and date within a window, unique on both sides), and Splink probabilistic linkage trained on the
  run's own exact-key pairs.
- Each match is one-to-one, carries its score and an explanation of which fields agreed, and contested pairs go to a
  person. High-confidence matches apply automatically; the rest are suggestions to accept or reject.
- Accepted matches go through maker-checker and become learned links for the next run.

**Explanation and priority**
- A root cause for each break with its evidence, from explainable signatures plus a nearest-neighbour learner over
  previously approved justifications.
- A priority from materiality, risk and history, with the breakdown shown.
- Lineage from source row through mapping to report, and an AI copilot that answers questions about a run.

**Control and audit**
- Investigators submit causes (accept, keep or override the AI's), approvers authorise them, singly, in bulk or by
  file upload, and never their own.
- Every action lands in an append-only, hash-chained audit log with an integrity check and CSV export.
- Account keys are masked in the UI and reports, and unmasking is audited.

**Outputs**
- PDF, Excel and CSV reports (also for failed runs), a pull API, email, a database table and file drops.
- Email alerts for critical breaks, Jira and ServiceNow tickets, and forecasts that flag accounts likely to break
  next month.

## How it works

```mermaid
flowchart LR
  subgraph Sources
    GL[GL<br/>XML file]
    MA[MA<br/>REST API]
    FA[FA<br/>CSV file]
  end
  GL & MA & FA --> I[Ingestion]
  I --> V{Profiling and<br/>validation}
  V -- problems --> H[Investigator<br/>go-ahead]
  V -- clean --> M
  H --> M[Field mapping<br/>+ join maps]
  M --> X[Matching<br/>exact, learned,<br/>rule, Splink]
  X --> R[Reconciliation<br/>transactions,<br/>roll-ups, totals]
  R --> C[Root cause<br/>and priority]
  C --> MC[Maker-checker]
  C --> O[Reports, API,<br/>email, database]
  MC --> AU[(Hash-chained<br/>audit log)]
  MC -. approved links .-> X
```

1. **Ingest.** Each source is loaded by its connector, stored as Parquet, profiled and validated. Problems pause the
   workflow until a person decides.
2. **Map.** OneRecon proposes which fields correspond across systems. Accounts with different codes per system are
   translated through a join map. The investigator confirms or corrects the mapping.
3. **Match.** GL is the anchor. Every other system's records are matched to GL records, by key first and then by the
   fallback passes for records whose key changed or is missing.
4. **Reconcile.** Matched pairs are compared field by field in exact integer minor units; unmatched records become
   missing or unexpected; roll-ups and totals are checked and linked to the transaction breaks that explain them.
5. **Explain and prioritise.** Each break gets a likely cause, evidence, a recommended action and a priority.
6. **Decide.** Investigators submit, approvers authorise, and the audit log records everything. Approved matches
   feed back into step 3 for the next month.
7. **Deliver.** Reports and outbound deliveries go out, and critical breaks raise alerts.

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.13, FastAPI, Pydantic, JWT auth with role checks |
| Data | pandas, NumPy, PyArrow (Parquet), DuckDB |
| Machine learning | scikit-learn (Isolation Forest, TF-IDF, nearest neighbours), SciPy (assignment), Splink 5 (probabilistic record linkage) |
| Database | PostgreSQL on Supabase (SQLite for local development), SQLAlchemy 2, Alembic migrations |
| Files | Supabase Storage (private bucket) mirrored from local disk |
| Reports | ReportLab (PDF), openpyxl (Excel) |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, TanStack Query and Table, React Router, React Flow, Recharts |
| Testing | pytest (on SQLite and PostgreSQL), Vitest and Testing Library, Playwright end-to-end checks |
| Hosting | Vercel (FastAPI function serving the API and the built UI), Supabase |

## Project layout

```
app/
  main.py              FastAPI app: startup, routers, serves the built UI
  api/                 REST endpoints: auth, workflows and sources, mapping, runs and breaks, admin, demo
  services/            ingestion, profiling, validation, rules engine, mapping engine, matching,
                       reconciliation engine, root cause, scoring, forecasts, lineage, reporting,
                       outbound, notifications, ticketing, copilot, storage, demo seeding
  demo.py              guard rails for the public demo
  models.py db.py      database models and connection handling
web/                   React app (src/features/* per screen), Vitest tests, Playwright checks in e2e/
migrations/            Alembic migrations, plus an offline SQL script for Supabase
scripts/               demo data generator, broken-key scenario, matching evaluation, seeding, user tools
demo/data/             generated demo data (GL XML, MA JSON, FA CSV, join maps)
sample_data/           default business rules, FX rates, client type mapping
tests/                 pytest suite
docs/                  technical guide, matching report, screenshots, design notes
frontend/              the original vanilla-JS UI, kept at /classic
vercel.json            Vercel build and function settings, nightly reset schedule
```

## Run it locally

You need Python 3.12 or later and Node.js 22 or later.

```bash
git clone https://github.com/aditya2005kumar03/OneRecon.git
cd OneRecon
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                      # set ONERECON_SECRET_KEY and the two bootstrap accounts
cd web && npm install && npm run build && cd ..
uvicorn app.main:app --port 8000                          # open http://127.0.0.1:8000
```

This uses SQLite and local files, so no other services are needed. Sign in with the bootstrap accounts you set in
`.env`.

**With the demo data.** Add these to `.env`, restart, then build the three demo workflows:

```bash
ONERECON_DEMO_MODE=true
ONERECON_DEMO_RESET_SECRET=any-long-random-string
```

```bash
curl -X POST http://127.0.0.1:8000/api/demo/reset -H "Authorization: Bearer any-long-random-string"
```

The sign-in page then shows the two one-click demo accounts.

**With PostgreSQL or Supabase**, the hackathon dataset, or the development server with hot reload, see
[docs/TECHNICAL.md](docs/TECHNICAL.md).

## Tests

```bash
pip install -r requirements-dev.txt
pytest                                   # backend: 110 tests
cd web && npx vitest run                 # frontend: 46 tests
```

The backend suite runs on SQLite by default and on PostgreSQL when `ONERECON_TEST_DATABASE_URL` points at one. It covers the
connectors, validation, mapping, matching, reconciliation, root cause and scoring (including fairness checks), the API
flows, maker-checker rules, audit tampering, the demo's guard rails and a full demo reset. Tests that need the
hackathon dataset skip when it isn't present.

Every push runs [GitHub Actions](.github/workflows/ci.yml): the backend suite on SQLite and on PostgreSQL 17, and the
frontend typecheck, tests and production build.

## Deployment

The live demo runs on **Vercel** and a free **Supabase** project.

- Vercel builds the React app (`buildCommand` in `vercel.json`) and deploys `app/main.py` as a single Python function
  that serves both the API and the built UI. The function runs in Mumbai (`bom1`), next to the database. With
  pandas, scikit-learn, DuckDB, PyArrow and Splink it is about 535 MB, so it uses Vercel's large-function support
  (`VERCEL_SUPPORT_LARGE_FUNCTIONS=1`).
- Supabase holds the PostgreSQL database (reached through its transaction pooler) and a private storage bucket. Every
  table has Row Level Security on and no grants to Supabase's public API roles, so the data is only reachable through
  OneRecon.
- On a serverless host there is no background worker, so runs execute inside the request (`ONERECON_RUN_INLINE`, on by
  default in demo mode).
- A Vercel cron job calls `/api/demo/reset` every night at 02:00 IST. The reset wipes the database and storage, then
  rebuilds the three demo workflows through OneRecon's own API, in about 30 seconds. A second reset that arrives while
  one is running is refused (a Postgres advisory lock), so a double-clicked Run can't wipe a reset half-way.

## Configuration

Settings come from environment variables or a `.env` file; `.env.example` lists them all. The main ones:

| Variable | Purpose |
|---|---|
| `ONERECON_SECRET_KEY` | Signs login tokens. Required. |
| `ONERECON_DATABASE_URL` | Database connection. Defaults to SQLite in `var/`. |
| `ONERECON_BOOTSTRAP_APPROVER`, `..._PASSWORD` (and `INVESTIGATOR`) | Accounts created on first start. |
| `ONERECON_STORAGE_BACKEND` | `local`, or `supabase` to mirror files to a private bucket (`ONERECON_SUPABASE_URL`, `ONERECON_SUPABASE_SERVICE_KEY`). |
| `ONERECON_DEMO_MODE` | Turns on the public demo: one-click accounts, guard rails, inline runs. |
| `ONERECON_DEMO_RESET_SECRET`, `CRON_SECRET` | Bearer secrets accepted by the reset endpoint. |
| `ONERECON_LLM_PROVIDER`, `ONERECON_LLM_API_KEY` | Optional language model for the copilot. Everything else works offline. |
| `ONERECON_SMTP_*`, `ONERECON_JIRA_*`, `ONERECON_SERVICENOW_*` | Optional email and ticketing. Without them, emails go to a local outbox and tickets are kept locally. |

Source settings can reference secrets as `${ENV_VAR}` instead of storing them, and credentials in URLs are redacted in
the UI and logs. (The public demo disables `${...}` references.)

## Further reading

- [docs/TECHNICAL.md](docs/TECHNICAL.md): the full guide. Setup with PostgreSQL and Supabase, a five-minute tour,
  architecture, how the dataset is reconciled, requirements traceability, assumptions and design decisions.
- [docs/matching-results.md](docs/matching-results.md): the matching evaluation, by pass and by kind of damage, with
  known limits.
- [demo/data/README.md](demo/data/README.md): how the demo data is generated and which breaks it contains.

## About the data

OneRecon was first built for a BNP Paribas hackathon problem statement and then rebuilt on my own, end to end. The
hackathon's dataset and problem statement are not part of this repository. The public demo uses lookalike data
generated by `scripts/make_demo_data.py`. Every ID, account and amount in it is invented.

Built by [Aditya Kumar](https://github.com/aditya2005kumar03). Released under the [MIT License](LICENSE).
