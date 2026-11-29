# Phase 3 design: multi-pass matching and probabilistic linkage

Status: approved by Adi, 2026-11-29 (trimmed scope).

## Why

OneRecon is Adi's solo full-scope rebuild of the BNP Paribas OneRecon problem
statement. It is for learning and for placement interviews (SDE, data science,
ML, quant), and Adi has finite prep time before the 2027 OAs. Phase 3 therefore
adds one thing that gives a measured, defensible result: matching records whose
keys are broken, in passes, ending with probabilistic record linkage (Splink).
The target resume line is of the form "recovered N% of re-keyed transactions
at P% precision using multi-pass and probabilistic record linkage", with N and
P measured against an answer key.

What we found before designing (see the conversation of 2026-11-29):

- All three systems share `TransactionID`. August has 0 key mismatches and only
  5 records with no counterpart, so smarter matching has nothing to find on the
  real data. Adi chose option A: a broken-key copy of August with an answer key.
- August (about 66,000 records) reconciles in about 5 seconds in-process. Adi
  dropped Celery, Redis, Docker and the volume benchmark from this phase. Runs
  stay on the existing in-process runner.

## Goals

- G1. Multi-pass matching, with per-pass counts. Each matched record carries the
  pass that matched it, its score and a short explanation.
- G2. Probabilistic matches above a high threshold are automatic. Middling ones
  are suggested matches that an investigator accepts or rejects through the
  existing maker-checker flow. Approved links are remembered and reused on later
  runs of the same workflow (the problem statement's "learn off the matching
  keys from the previous load").
- G3. A reproducible broken-key scenario of August with an answer key, plus a
  script that reports precision and recall per pass.
- G4. The UI shows the matching waterfall, suggested matches with field-by-field
  evidence, and the matching settings.

## Non-goals

- Celery, Redis, Docker and the volume benchmark (dropped by Adi).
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
- Changing real August's results. The new passes must find nothing there, and
  the August run fingerprint must stay the same.
- Flooding the break queue: about 1,700 re-keyed records must not become
  1,700 new breaks.

## Approaches considered

- Waterfall on the leftovers (chosen): each pass sees only what earlier passes
  left unmatched. Exact keys stay authoritative, it is fast, and every match is
  explainable by its pass.
- Splink on everything: slower, harder to explain, and throws away the certainty
  of exact keys. Rejected.
- Earlier options for the queue (Docker Desktop, Memurai, hosted Upstash) are
  moot now that the queue is out of scope.

## Design

### 1. Multi-pass matching

- **Where.** A new key-resolution step inside the transactional section of
  `recon_engine.reconcile`, in its own module `app/services/matching.py`. It
  runs after each source's keys are built (null-key and duplicate-key handling
  included), and before the wide outer join. It does not touch the rest of the
  engine.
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
- **Pass 3, Splink 5** (`link_only`, DuckDB backend), on what remains.
  - Comparisons:
    - account: exact;
    - amount: a custom comparison with levels for exact, within the amount
      tolerance, within 1%, and otherwise;
    - date: 0, 1, 3 or 7 days apart, otherwise;
    - currency: exact;
    - country: exact;
    - description: string similarity at two levels.
  - Blocking rules: same account, or same amount, or same date.
  - Training:
    - u-probabilities by random sampling with a fixed seed;
    - m-probabilities from the pass 0 matched pairs used as labels, because
      exact-key matches are known true pairs. This needs no guesswork and is
      deterministic. The labelled training set is the whole anchor and S
      tables, with the original key as the label column.
    - If labelled training fails (for example, too few pairs), it falls back to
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
  fingerprint inputs only when they differ from the defaults, so existing
  fingerprints stay the same. If Splink is not installed, pass 3 is skipped and
  the run stats say so.
- **When passes run.** The fallback passes run only when a source has residual
  records on both sides. That is why real August finds nothing.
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

### 2. Broken-key scenario and accuracy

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

### 3. UI (React, in the existing design system)

- **Run page, matching panel.** A waterfall from records to exact key, then
  learned, rule, probabilistic, then suggested, then unmatched, for each
  non-anchor source. It has a table view and a matches CSV download. The dataviz
  skill applies when building it. The panel is shown only when a fallback pass
  matched or suggested something.
- **Break sheet.** For a missing or unexpected break with a suggestion:
  - the candidate record side by side with this one;
  - the probability;
  - per-field agreement as plain words, for example "Date 2 days apart, weak
    evidence for" or "Description similar, strong evidence for";
  - the "Accept suggested match and submit" action.
- **Approval queue.** Shows the proposed link on submitted key-mismatch breaks.
- **Workflow builder.** A Matching section in the Rules step with the pass
  toggles, the date window and the two thresholds, with help text.

### 4. Dependencies, data and docs

- **Requirements:** `splink>=5,<6`. It brings DuckDB, which also works on
  Windows. The code imports it lazily, so OneRecon still runs without it.
- **Database.** One Alembic migration adds the `matches` and `match_links`
  tables, with RLS on and the lockdown revokes, as for the other tables. It is
  applied to Supabase through the same path as Phase 1.
- **Docs.** README section 10 explains the matching passes and how to run the
  scenario and the evaluation. `docs/matching-results.md` holds the measured
  numbers.

### 5. Testing

- **Unit tests for key resolution:**
  - each pass on small hand-built frames;
  - mutual uniqueness;
  - one-to-one greedy assignment;
  - empty keys;
  - learned links;
  - duplicate postings kept out.
- **Determinism.** The same inputs give the same matches and the same run
  fingerprint, with Splink on.
- **Regression.** Real August gives the same break count and fingerprint as
  before Phase 3.
- **Maker-checker tests:** accepting a suggestion, then approving it (the link
  is stored and used on the next run), and rejecting it (nothing is stored).
- **Web.** Tests for the waterfall, the suggestion section and the matching
  settings. The e2e check gains steps for the matching panel and for accepting a
  suggestion.

## Decided by Adi

- Broken-key scenario (option A).
- The trimmed scope: matching only, without Celery, Redis, Docker or the
  benchmark.

## Calls made by Claude (open to correction)

- The waterfall order: exact, learned, rule, probabilistic.
- The default thresholds: 0.99 automatic, 0.80 suggested.
- Splink trains on pass 0 pairs used as labels.
- Automatic matches produce no breaks.
- The scenario: 8% re-keyed (half clean, half noisy) plus 1% empty keys.
- The acceptance targets.
- Matching settings join the fingerprint only when they are not the defaults.

## Left to the builder

- Internal function names and file splits within the structure above.
- Exact Splink comparison levels, within the list above.
- The wording of help text, in the existing UI voice.
