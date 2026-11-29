# Phase 3 design: background workers, multi-pass matching, probabilistic linkage

Status: draft for Adi's approval, 2026-11-29.

## Why

OneRecon is Adi's solo full-scope rebuild of the BNP Paribas OneRecon problem
statement. It is for learning and for placement interviews, and it is the
groundwork for putting the app online next. Phase 3 adds three things an
interviewer at a bank or a product company will recognise:

1. Reconciliation runs execute in a separate worker process fed by a job queue
   (Celery with Redis), not inside the web server.
2. Records are matched in passes: exact key, then a strict rule, then
   probabilistic record linkage (Splink) for what is left.
3. Claims are measured, not asserted: matching accuracy against a known answer
   key, and run time and memory at increasing volume.

What we found before designing (see the conversation of 2026-11-29):

- August (about 66,000 records across GL, MA and FA) reconciles in about 5
  seconds in-process. Workers are justified by hosting limits, crash recovery and
  the problem statement's volumes (100+ million records a quarter), not by
  today's speed.
- All three systems share `TransactionID`. August has 0 key mismatches and only
  5 records with no counterpart, so smarter matching has nothing to find on the
  real data. Adi chose option A: a broken-key copy of August with an answer key.
- Redis has no official Windows build and Celery does not officially support
  Windows. Adi chose Docker Desktop for Redis. The worker runs natively on
  Windows with Celery's threads pool.

## Goals

- G1. Runs go through a queue to a worker when `RUN_QUEUE=celery`. They survive
  a worker restart (redelivered and retried cleanly) and report live progress.
- G2. The current in-process runner remains as `RUN_QUEUE=thread` (the default),
  so OneRecon works without Docker. Tests need no Redis.
- G3. Multi-pass matching with per-pass counts. Each matched record carries the
  pass that matched it, its score and a short explanation.
- G4. Probabilistic matches above a high threshold are automatic. Middling ones
  are suggested matches that an investigator accepts or rejects through the
  existing maker-checker flow. Approved links are remembered and reused on later
  runs of the same workflow (the problem statement's "learn off the matching
  keys from the previous load").
- G5. A reproducible broken-key scenario of August with an answer key, plus a
  script that reports precision and recall per pass.
- G6. A synthetic volume generator and a benchmark that report time and peak
  memory per stage at 100k, 500k and 1M rows per system, with the main
  bottleneck it finds fixed.
- G7. The UI shows queue and worker state, the matching waterfall, suggested
  matches with field-by-field evidence, and the matching settings.

## Non-goals

- Partitioning one run across many workers (for example by account). The
  benchmark report explains where the single-node ceiling is and how
  partitioning would work; building it is later.
- Celery beat schedules, priorities and multiple queues.
- Training Splink on labels from many months. It trains per run (see below).
- Matching between two non-anchor sources when neither has the anchor record.
  Matching stays anchor-centric (GL is the source of truth), as today.
- A keyless bank-statement source (option B), and one-to-many matches.
- Hosting. That is the next step after this phase.

## Anti-goals (failure even if it "works")

- A wrong automatic match that silently hides a real break. Automatic matches
  must be rare when uncertain: precision matters more than recall, and anything
  uncertain goes to a person.
- Results that change between identical runs. The run fingerprint must stay
  reproducible with Splink in the loop (fixed seeds, deterministic ordering).
- A setup that only works with Docker running. Thread mode must keep working.
- Flooding the break queue: about 1,700 re-keyed records must not become
  1,700 new breaks.

## Approaches considered

**Running Redis on Windows**

- Docker Desktop (chosen by Adi): industry standard, and the same compose file
  will hold Phase 4's RabbitMQ and single sign-on server. It costs a one-time
  install of about 2 GB and needs virtualization.
- Memurai: easiest, but niche, and Docker is still needed in Phase 4.
- Hosted Upstash: nothing to install, but Celery's constant polling eats the
  free tier, and every message makes a network round trip.

**Where smarter matching runs**

- Waterfall on the leftovers (chosen): each pass sees only what earlier passes
  left unmatched. Exact keys stay authoritative, it is fast, and every match is
  explainable by its pass.
- Splink on everything: slower, harder to explain, and throws away the certainty
  of exact keys. Rejected.

## Design

### 1. Job queue

- **`docker-compose.yml`** (new, project root): one `redis` service. Image
  `redis:7-alpine`, port `6379` bound to `127.0.0.1` only, a named volume,
  AOF persistence and a `redis-cli ping` healthcheck.
- **Settings** (in `app/config.py` and `.env.example`):
  - `RUN_QUEUE` = `thread` | `celery`, default `thread`.
  - `REDIS_URL`, default `redis://localhost:6379/0`.
- **`app/worker.py`** (new): the Celery app.
  - Broker and result backend: `REDIS_URL`.
  - `task_acks_late=True` and `task_reject_on_worker_lost=True`, so a task whose
    worker dies is redelivered.
  - `worker_prefetch_multiplier=1`.
  - The broker visibility timeout is above the longest expected run (2 hours).
- **The task `onerecon.execute_run(run_id)`**:
  - It wraps `pipeline.execute_run`.
  - It retries transient database or broker errors up to 3 times with
    exponential backoff. A business error (`ValueError`) fails the run without
    retrying, as now.
- **`app/runner.submit(run_id)`** dispatches on `RUN_QUEUE`, and stores the
  Celery task id on the run.
- **Idempotent execution.**
  - `execute_run` returns immediately if the run is already `success` or
    `failed`.
  - If the run is `running` (a redelivery after a crash), it first deletes that
    run's breaks and matches, then starts again.
- **Liveness.** New run columns (one Alembic migration):
  - `task_id`
  - `attempts`
  - `heartbeat_at`, updated at each progress step
  - `worker`, the hostname

  A run that is `running` with no heartbeat for 30 minutes is shown as
  "Worker lost". An admin can re-queue it.
- **Health.** `/api/health` reports:
  - the queue mode;
  - whether the broker is reachable;
  - the number of workers online (`celery inspect ping`, cached for 10 seconds).
- **Windows worker command** (documented in the README):
  `celery -A app.worker worker --pool=threads --concurrency=2 --loglevel=info`.
  Flower (`celery -A app.worker flower`, port 5555) is an optional dashboard
  for watching tasks.

### 2. Multi-pass matching

- **Where.** A new key-resolution step inside the transactional section of
  `recon_engine.reconcile`. It runs after each source's keys are built, and
  before the wide outer join. It does not touch the rest of the engine.
- **What it returns.** For each non-anchor source, a map from its own key to the
  anchor key, plus a list of match records. The source's `_key` values are
  rewritten through the map. From then on the existing comparison, roll-up and
  explanation logic runs unchanged. A re-keyed FA record is compared with its GL
  partner like any other matched record, so a real amount or date difference
  still becomes a break.
- **The pool for each non-anchor source S.**
  - Anchor-side residual: anchor records with no S record on the same key.
  - S-side residual: S records with no anchor record on the same key, plus S
    records with an empty key. Empty-key records that get matched no longer
    raise a "null match key" data-quality break; their match record says how
    they were matched.
  - S records that are content twins of a record already matched in S (today's
    duplicate-posting detection) are kept out of passes 1 to 3. Otherwise a
    duplicate posting could be "matched" and hidden.
- **Pass 0, exact key.** As today.
- **Pass 1, learned links.** These are approved links from earlier runs of this
  workflow, stored in a new `match_links` table with these columns:
  - `workflow_id`
  - `source_id`
  - `source_key`
  - `anchor_key`
  - `approved_by`
  - `approved_at`
  - `run_id`

  A link is applied only if both keys are still in the residual pools.
- **Pass 2, strict rule.**
  - Candidates are blocked on account, exact amount and currency. Account is
    canonicalised through the join map, as today.
  - The dates must be within `match_date_window_days` (default 3).
  - A pair is matched only when it is mutually unique: each side has exactly one
    candidate. Ambiguous groups go on to pass 3.
- **Pass 3, Splink** (`link_only`, DuckDB backend), on what remains.
  - Comparisons:
    - account: exact;
    - amount: exact, within the amount tolerance, within 1%, otherwise;
    - date: 0, 1, 3 or 7 days apart, otherwise;
    - currency: exact;
    - country: exact;
    - description: string similarity at two levels.
  - Blocking rules: same account, or same amount, or same date.
  - Training:
    - u-probabilities by random sampling with a fixed seed;
    - m-probabilities from the pass 0 matched pairs used as labels, because
      exact-key matches are known true pairs. This needs no guesswork and is
      deterministic.
    - If the installed Splink cannot train from labels, it falls back to
      expectation-maximisation with fixed seeds.
  - Thresholds are workflow settings:
    - `auto_match_threshold`, default 0.99;
    - `suggest_threshold`, default 0.80.
  - Assignment is one-to-one: greedy by descending probability, ties broken by
    key order, and each record is used once.
  - Pairs at or above the auto threshold are matched. Pairs between the two
    thresholds are suggestions. The records stay unmatched, and their
    missing-record and unexpected-record breaks carry a `suggested_match` in
    the evidence: the candidate key, the probability, and a per-field
    comparison level and match weight.
- **Match records** (new table `matches`) have these columns:
  - `run_id`
  - `source`
  - `source_key`
  - `anchor_key`
  - `pass` (one of `learned`, `rule` or `probabilistic`)
  - `score`
  - `explanation`, a JSON field list

  Pass 0 matches are not stored row by row; they are counted only.
- **Stats.** `stats["matching"]` holds:
  - per source and per pass: the number matched;
  - the number of suggestions;
  - the number left unmatched;
  - the Splink training summary (pairs used, seed, the m and u values for each
    comparison).

  These numbers feed the UI waterfall and the reports.
- **Settings.** The workflow config gains a `matching` block:
  - `rule_pass` on or off;
  - `probabilistic_pass` on or off;
  - `match_date_window_days`;
  - the two thresholds.

  The defaults are on, 3, 0.99 and 0.80. These settings join the run
  fingerprint inputs. If Splink is not installed, pass 3 is skipped and the run
  stats say so.
- **Accepting a suggestion.**
  - The investigator chooses "Accept suggested match and submit" on the missing
    or unexpected break. This submits the break with the resolution category
    "Key mismatch" and records the proposed link.
  - When the approver approves, the link is written to `match_links`, and the
    paired break on the other side is closed as linked.
  - When the approver rejects, nothing is stored and the reason is audited.
  - The change takes effect on the next run, when pass 1 uses the link. Runs
    are never edited after the fact.
- **Keeping the break queue clean.** Automatically matched pairs and learned
  links produce no breaks of their own. They are visible in the run's matching
  panel and in a matches CSV in the run's downloads.

### 3. Broken-key scenario and accuracy

- **`scripts/make_broken_keys.py --month august --rate 0.08 --seed 42`**
  writes `datasets/scenarios/august_broken_keys/`. It contains:
  - a copy of GL, the join map and the MA server;
  - an FA file in which 8% of rows get new keys in a different format, as if FA
    had migrated systems;
  - `truth.csv`, which maps each new key to its original key.
- **Noise on the re-keyed rows**, so that each pass has work to do:
  - about half are left exactly as they were (pass 2 should catch these);
  - about half get realistic noise: the date shifted by 1 to 6 days, the
    description abbreviated or upper-cased, or both (pass 3 should catch these).
  - About 1% of other rows get an empty key.

  The mix is fixed by the seed and written into a README in the scenario
  folder.
- **The demo workflow.** `seed_demo.py --scenario broken-keys` adds a workflow
  named "GL-MA-FA August 2026 (FA re-keyed)".
- **`scripts/evaluate_matching.py <run_id> <truth.csv>`** prints precision and
  recall for each pass, and overall, and the suggestion counts. It writes
  `docs/matching-results.md`. Accuracy is computed outside the engine; the
  engine never sees the answer key.
- **Acceptance targets.** On the default scenario:
  - pass 2 plus pass 3 automatic matches have precision ≥ 99.5%;
  - automatic and suggested together have recall ≥ 95%.

  If these are not met, the report says so honestly, and thresholds are tuned
  only on a different seed from the one reported.

### 4. Volume benchmark

- **`scripts/make_scale_data.py --rows N --seed 1`** generates GL, MA and FA as
  CSV, plus a join map. It uses the August data's shape and injects breaks at
  August's rates.
- **`scripts/bench.py`** runs the generated data through a worker. It records
  wall time per stage (from the progress steps) and peak memory.
- **Sizes:** 100k, 500k and 1M rows per system. Results and the machine used go
  in `docs/benchmarks.md`.
- **Database.** The benchmark uses the local SQLite or Postgres database, not
  Supabase. The free tier's 500 MB limit and network latency would measure the
  network, not the engine.
- **Fixes.** The worst hot spot the benchmark finds (likely per-row `iloc`
  loops) is fixed, and before/after numbers are reported. The output must stay
  byte-identical, so the August run fingerprint is unchanged.

### 5. UI (React, in the existing design system)

- **Run page.**
  - A queue state: "Queued, waiting for a worker", then the live progress step,
    the attempt count, and the worker's name.
  - When the worker is lost, a re-queue action for admins.
- **Run page, matching panel.** A waterfall from records to exact key, then
  learned, rule, probabilistic, then suggested, then unmatched, for each
  non-anchor source. It has a table view and a matches CSV download. The dataviz
  skill applies when building it.
- **Break sheet.** For a missing or unexpected break with a suggestion:
  - the candidate record side by side with this one;
  - the probability;
  - per-field agreement as plain words, for example "Date 2 days apart, weak
    evidence for" or "Description similar, strong evidence for";
  - the "Accept suggested match and submit" action.
- **Approval queue.** Shows the proposed link on submitted key-mismatch breaks.
- **Workflow builder.** A Matching section in the Rules step with the pass
  toggles, the date window and the two thresholds, with help text.
- **App shell.** A small worker-status indicator that shows only when
  `RUN_QUEUE=celery`. When no worker is online, the Run button warns and shows
  the command that starts one.

### 6. Dependencies, data and docs

- **Requirements:**
  - `celery[redis]` 5.7;
  - `redis` client;
  - `splink` 5.x (pinned after checking its current API, because it is newer
    than 4.x);
  - `flower`, optional, in `requirements-dev.txt`.
- **Database.** One Alembic migration adds:
  - the run columns;
  - the `matches` and `match_links` tables, with RLS on and the lockdown
    revokes, as for the other tables.

  It is applied to Supabase through the same path as Phase 1.
- **Docs.** README section 10 covers Docker, the worker, Flower and the
  matching passes, plus the two result documents.

### 7. Testing

- **Unit tests for key resolution:**
  - each pass on small hand-built frames;
  - mutual uniqueness;
  - one-to-one greedy assignment;
  - empty keys;
  - learned links.
- **Determinism.** The same inputs give the same matches and the same run
  fingerprint, with Splink on.
- **Regression.** Real August gives the same results and fingerprint as before
  Phase 3, because the new passes find nothing there.
- **Queue tests.** Celery runs in eager mode in the test suite. One integration
  test, marked and skipped when Redis is absent, runs a real worker. It also
  covers redelivery after a killed worker, and checks that the run ends with no
  duplicated breaks.
- **Maker-checker tests:** accepting a suggestion, then approving it (the link
  is stored and used on the next run), and rejecting it (nothing is stored).
- **Web.** Tests for the waterfall, the suggestion section and the matching
  settings. The e2e check gains steps for the matching panel and for accepting a
  suggestion.

## Decided by Adi

- Broken-key scenario (option A) for the smarter matching.
- Docker Desktop for Redis.
- Celery with Redis as the queue (from the original roadmap).

## Calls made by Claude (open to correction)

- `thread` stays the default queue mode.
- The waterfall order: exact, learned, rule, probabilistic.
- The default thresholds: 0.99 automatic, 0.80 suggested.
- Splink trains on pass 0 pairs used as labels.
- Automatic matches produce no breaks.
- A rescue for runs with no heartbeat for 30 minutes.
- The scenario: 8% re-keyed (half clean, half noisy) plus 1% empty keys.
- Benchmark sizes up to 1M rows per system.
- The acceptance targets.

## Left to the builder

- Internal function names and file splits within the structure above.
- Exact Splink comparison levels, within the list above.
- The wording of help text, in the existing UI voice.
