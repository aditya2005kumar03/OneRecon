# Phase 3: Multi-pass Matching Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Match records whose keys are broken: learned links, then a strict
rule, then Splink. Prove the accuracy on a broken-key copy of August with an
answer key.

**Architecture:** A new `app/services/matching.py` rewrites non-anchor keys to
anchor keys before `recon_engine.reconcile` builds its wide outer join, so the
rest of the engine stays unchanged. Uncertain Splink pairs become suggestions on
missing and unexpected breaks. Accepting one goes through maker-checker, and an
approved link is stored and reused as pass 1 on later runs.

**Tech Stack:** pandas, Splink 5 (DuckDB backend), FastAPI, SQLAlchemy and
Alembic, React 19 with TanStack Query and Recharts.

**Spec:** `docs/superpowers/specs/2026-11-29-phase3-matching-design.md`

## Global Constraints

- **Real August stays the same.** Its break count by category and its run
  fingerprint must equal the pre-Phase-3 values. Record them in Task 0.
- **Splink is optional at runtime:** it is imported lazily. With it absent,
  pass 3 is skipped and `stats["matching"]["probabilistic"]["skipped"]` gives
  the reason.
- **Fixed seed for Splink:** 42 for u sampling and EM. Every pair list is sorted
  by `(-probability, anchor_key, source_key)` before the greedy assignment.
- **Defaults:**
  - `rule_pass=True`
  - `probabilistic_pass=True`
  - `match_date_window_days=3`
  - `auto_match_threshold=0.99`
  - `suggest_threshold=0.80`

  The matching settings join the fingerprint inputs only when they differ from
  these defaults.
- **New resolution category:** `"Key mismatch"`, added to
  `rca.RESOLUTION_CATEGORIES`.
- **New tables:** RLS on and the lockdown revokes, through
  `migration_helpers.lock_down_for_supabase`.
- **No new break rows** for automatic or learned matches.
- **Copy:** sentence case, the existing UI voice, and no "AI" claims for Splink.
  It is "probabilistic matching".

## Review Focus

- A source with no amount group, or no date group. Pass 2 must skip (never
  crash), and Splink must drop the missing comparisons.
- Fewer than 50 exact-key pairs to train Splink. It falls back to EM, and if EM
  fails too, pass 3 is skipped with a reason. The run never fails.
- The same anchor record being the best candidate for two S records. The
  one-to-one assignment gives it to the higher probability only, and the other
  one stays unmatched or suggested.
- An approved link whose keys are no longer in the residual pools (the data was
  reloaded and fixed). It is ignored silently, and the stats count "stale
  links".
- A workflow with four or more sources. Matching runs per non-anchor source
  independently, and each source's map applies only to that source.

---

### Task 0: Baseline

- [ ] Run `pytest -q` and `cd web && npm test -- --run && npm run typecheck`.
  All must pass.
- [ ] Record the real-August baseline in
  `tests/fixtures/august_baseline.json` (break counts by category and the run
  fingerprint), using
  `python scripts/seed_demo.py` against a fresh local database. Commit it with
  `test: record August baseline before Phase 3`.

### Task 1: Broken-key scenario generator

**Files:**
- Create: `scripts/make_broken_keys.py`
- Create: `tests/test_scenario.py`

**Interfaces:**
- **Produces** `make_scenario(month_dir: Path, out_dir: Path, rate: float = 0.08, seed: int = 42, empty_rate: float = 0.01) -> dict`.
  - It writes:
    - `out_dir/fa_report_<period>.csv`;
    - copies of the GL XML, `join_map.txt` and the MA server;
    - `truth.csv` with the columns `new_key`, `original_key`, `noise`, where
      `noise` is one of `none`, `date`, `desc`, `date+desc` or `empty`;
    - a `README.md`.
  - It returns the counts by noise type.
- **New keys:** `"M26-" + sha256(f"{seed}:{orig}").hexdigest()[:12].upper()`.
- **Noise on the re-keyed rows:**
  - 50% `none`;
  - for the rest, an equal split of `date`, `desc` and `date+desc`. A date
    shifts by ±1–6 days; a description becomes the upper-cased first 4
    letters of each word.
- **Empty keys:** the `empty` rows are drawn from rows that are not re-keyed,
  and get an empty `TransactionID`.

- [ ] **Write tests:**
  - `test_rates_and_truth`: on the real August folder, re-keyed rows are
    within ±0.5% of 8%, and every truth `original_key` exists in the original
    FA.
  - `test_deterministic`: two runs with seed 42 produce byte-identical FA
    files.
  - `test_amount_currency_account_untouched`: compared by original key, these
    are unchanged.
- [ ] Run them and see them fail. Implement. Run them and see them pass.
- [ ] Add a CLI (`--month`, `--rate`, `--seed`, `--out`, with the default out
  `datasets/scenarios/august_broken_keys`). Generate the scenario folder and
  commit it.

### Task 2: Matching passes 1 and 2

**Files:**
- Create: `app/services/matching.py`
- Create: `tests/test_matching.py`

**Interfaces:**
- **Produces:**
  - ```python
    @dataclass
    class MatchConfig:
        rule_pass: bool = True
        probabilistic_pass: bool = True
        date_window_days: int = 3
        auto_threshold: float = 0.99
        suggest_threshold: float = 0.80
        amount_abs_tol_units: float = 100
    ```
    `MatchConfig.from_workflow(cfg: dict, amount_abs_tol_units: float)`
    builds one from the workflow config.
  - ```python
    @dataclass
    class MatchFields:
        account: str | None
        amount: str | None
        date: str | None
        currency: str | None
        country: str | None
        description: str | None
    ```
    These are canonical column names in the frames. `account` is the
    `__canon` column when it exists.
  - ```python
    @dataclass
    class Match:
        source: str
        source_key: str
        anchor_key: str
        pass_: str        # "learned" | "rule" | "probabilistic"
        score: float
        explanation: list[dict]
    ```
  - ```python
    @dataclass
    class Suggestion:
        source: str
        source_key: str
        anchor_key: str
        probability: float
        fields: list[dict]
    ```
  - ```python
    @dataclass
    class ResolveResult:
        key_maps: dict[str, dict[str, str]]
        matches: list[Match]
        suggestions: list[Suggestion]
        stats: dict
    ```
  - ```python
    resolve_keys(
        anchor_id: str,
        frames: dict[str, pd.DataFrame],
        fields: MatchFields,
        cfg: MatchConfig,
        links: dict[str, dict[str, str]] | None = None,
    ) -> ResolveResult
    ```
- **Frames:** each frame has `_key` (NaN for an empty key), `_row` and the
  canonical columns. For an empty key, the `key_maps` key is
  `f"#row{_row}"`.
- **Twins:** compute content twins per S as rows whose hash of
  (amount, date, account, description) equals that of a row matched at pass
  0. Exclude them from the pools.
- **`stats` keys, per source:** `records`, `exact`, `learned`, `rule`,
  `probabilistic`, `suggested`, `unmatched_anchor`, `unmatched_source`,
  `stale_links`, `excluded_twins`.

- [ ] **Write tests** on hand-built frames:
  - `test_no_residual_no_work`: everything matches by key, so the maps are
    empty and `exact` equals `records`.
  - `test_rule_pass_matches_unique_pair`.
  - `test_rule_pass_skips_ambiguous_group`: two anchor and two S rows with the
    same account, amount and date give no matches.
  - `test_rule_pass_date_window`: 4 days apart with a window of 3 gives no
    match.
  - `test_empty_key_row_can_match`.
  - `test_learned_link_applied_and_stale_counted`.
  - `test_twin_of_matched_row_excluded`.
  - `test_missing_amount_group_skips_rule_pass`.
  - `test_four_sources_independent`.
- [ ] See them fail. Implement passes 0–2, with pass 3 as a no-op hook. See
  them pass. Commit.

### Task 3: Pass 3 with Splink

**Files:**
- Modify: `app/services/matching.py`
- Modify: `requirements.txt` (`splink>=5,<6`)
- Test: `tests/test_matching_splink.py`

**Interfaces:**
- **Produces:**
  ```python
  _probabilistic(
      anchor_res: pd.DataFrame,
      src_res: pd.DataFrame,
      anchor_all: pd.DataFrame,
      src_all: pd.DataFrame,
      fields: MatchFields,
      cfg: MatchConfig,
  ) -> tuple[list[tuple[str, str, float, list[dict]]], dict]
  ```
  - It returns `(pairs, training_summary)`.
  - Each pair is `(anchor_key, source_key, probability, fields)`, where each
    field is a dict with `name`, `level` (a label) and `weight` (a float).
- **Splink setup:**
  - `link_type="link_only"`;
  - the comparisons as in spec §1;
  - amount via `cl.CustomComparison` with SQL levels on abs difference in minor
    units, at `0`, `<= amount_abs_tol_units`, and `<= 1%` of the larger value;
  - date via `cl.AbsoluteDateDifferenceAtThresholds` at `[1, 3, 7]` days;
  - description via `cl.JaroWinklerAtThresholds` at `[0.9, 0.7]`.
- **Training:**
  - Build `_label = TransactionID` on the full tables (the empty-key rows get
    unique dummy labels);
  - `estimate_u_using_random_sampling(max_pairs=2e5, seed=42)`;
  - `estimate_m_from_label_column("_label")`.
  - On an exception, fall back to EM on `block_on(account)`. If that fails,
    return `[]` with `skipped`.
- **Prediction:** on the residual tables only, with `threshold_match_probability=cfg.suggest_threshold`.

- [ ] **Write tests** on a synthetic frame (200 anchor rows; 30 S rows
  re-keyed with date noise and 5 unrelated rows):
  - `test_recovers_noisy_rekeyed`: at least 27 of 30 pairs are found, and no
    unrelated row is auto-matched.
  - `test_one_to_one_assignment`.
  - `test_deterministic_twice`: identical pairs and probabilities.
  - `test_falls_back_without_labels`: fewer than 50 exact pairs still gives a
    result without crashing.
  - `test_skipped_when_splink_missing`: monkeypatch the import to fail and
    expect `stats["probabilistic"]["skipped"]`.
- [ ] See them fail. Implement, with greedy assignment and an auto/suggest
  split. See them pass. Commit.

### Task 4: Engine, pipeline, storage

**Files:**
- Modify: `app/services/recon_engine.py` (the transactional section)
- Modify: `app/services/pipeline.py`
- Modify: `app/models.py`
- Create: `migrations/versions/20261129_0002_matching.py`
- Modify: `app/api/runs.py` (`GET /runs/{rid}/matches` and the CSV report kind
  `matches`)
- Modify: `app/services/rca.py` (the category)
- Test: `tests/test_matching_integration.py`, `tests/test_dataset_integration.py`

**Interfaces:**
- **Consumes:** `resolve_keys` and `MatchConfig.from_workflow` from Tasks 2–3.
- **Engine:**
  - `ReconSettings` gains `matching: dict` (the raw workflow block) and
    `learned_links: dict[str, dict[str, str]]`.
  - `ReconResult` gains `matching: ResolveResult | None`.
- **Applying the maps:** in `reconcile`, after the per-source null-key and
  duplicate-key handling, call `resolve_keys`. Apply `key_maps` to each
  `dedup[sid]["_key"]`.
  - Null-key rows are held back from the DATA_QUALITY break until after
    resolution. Only the unmatched ones raise the break.
- **Suggestions:** after the presence breaks, for every suggestion, set
  `evidence["suggested_match"] = {"candidate_key", "probability", "fields", "source"}`
  on both the MISSING break (key = anchor key) and the UNEXPECTED or
  DUPLICATE break (key = the source key).
- **Models:**
  - ```python
    Match(id, run_id FK, source str64, source_key str128, anchor_key str128,
          pass_ str16 (column name "pass"), score float, explanation JSON)
    ```
    with an index on `run_id`.
  - ```python
    MatchLink(id, workflow_id FK, source_id FK, source_key, anchor_key,
              approved_by, approved_at, run_id)
    ```
    with a unique constraint on `(workflow_id, source_id, source_key)`.
- **Pipeline:**
  - It loads the links for the workflow.
  - It persists `Match` rows (`bulk_insert_mappings`).
  - It puts `res.matching.stats` into `stats["matching"]`.
  - It adds the matching config to `result_settings` only when it is not the
    default.
- **API:**
  - `GET /runs/{rid}/matches?pass=&limit=` returns
    `{"stats":…, "items":[…]}`.
  - `/runs/{rid}/report/matches` streams a CSV.

- [ ] **Write integration tests:**
  - `test_scenario_run_matches_and_suggests`: through the API on
    `datasets/scenarios/august_broken_keys`, `stats.matching.FA.rule > 0`,
    `probabilistic + suggested > 0`, and the breaks have no MISSING break for
    an auto-matched anchor key.
  - `test_rerun_same_fingerprint`.
- [ ] Extend `test_dataset_integration.py` with
  `test_august_matches_baseline`, which compares with the Task 0 JSON.
- [ ] Write the migration (autogenerate, then add
  `lock_down_for_supabase(["matches","match_links"])`). Run
  `tests/test_foundations.py` for up/down with no drift.
- [ ] See the tests fail, implement, and see them pass. Run the full `pytest`.
  Commit.

### Task 5: Accepting a suggestion (maker-checker)

**Files:**
- Modify: `app/api/runs.py`
- Test: `tests/test_matching_integration.py`

**Interfaces:**
- **Produces** `POST /breaks/{bid}/accept-match` with the body
  `{"comment": str}`.
  - **Who:** an investigator.
  - **When:** only on an actionable break that has
    `ai_evidence.suggested_match`.
  - **What it does:**
    - Sets `resolution_category="Key mismatch"`.
    - Sets `resolution_cause = f"Same transaction as {candidate_key} in {source} (probabilistic match, p={probability:.3f})"`.
    - Sets `cause_source="match_suggestion"`.
    - Sets `ai_evidence["proposed_link"] = {source, source_key, anchor_key}`.
    - Submits the break, then writes an audit record `break_submitted` with
      `via="accept_match"`.
- **On approval:** `_decide` with approve and a `proposed_link` upserts a
  `MatchLink` and sets the paired break in the same run to `LINKED`. The paired
  break is the one whose key is the other side of the link, and the update is
  audited as `break_linked`.
- **On rejection:** no link.

- [ ] **Write tests:**
  - `test_accept_match_requires_suggestion` (409 without one).
  - `test_accept_then_approve_creates_link_and_next_run_uses_it`: rerun, and
    the pair shows up as `learned` in the matches.
  - `test_accept_then_reject_no_link`.
  - `test_maker_cannot_approve_own_match`.
- [ ] See them fail, implement, and see them pass. Commit.

### Task 6: Seeding, evaluation and results

**Files:**
- Modify: `scripts/seed_demo.py` (`--scenario broken-keys`)
- Create: `scripts/evaluate_matching.py`
- Create: `docs/matching-results.md` (generated)

**Interfaces:**
- **`evaluate(matches: list[dict], suggestions: list[dict], truth: pd.DataFrame) -> dict`**
  returns, per pass and overall:
  - `tp`, `fp`, `precision`, `recall`;
  - recall by noise type;
  - suggestion counts and suggestion precision.
- **Recall:** the denominator is the re-keyed and empty truth rows whose
  original key exists in GL.
- **CLI:** `python scripts/evaluate_matching.py --run <id> --truth <csv> [--url] [--out docs/matching-results.md]`.
  It reads `/api/runs/{id}/matches` and the suggestions from
  `/api/runs/{id}/breaks`.

- [ ] Write `tests/test_evaluate.py`: a hand-built truth with 2 true positives,
  1 false positive and 1 miss gives exact precision and recall.
- [ ] Implement the seeding (it creates the workflow "GL-MA-FA August 2026 (FA
  re-keyed)", which reuses August's mapping and join map and points FA at the
  scenario file) and the evaluator.
- [ ] Tune the thresholds only on `--seed 7`, then report seed 42. If the
  targets in spec §2 are missed, record the honest numbers and the reason.
  Commit the code and the doc.

### Task 7: UI

**Files:**
- Modify: `web/src/lib/types.ts`, `web/src/hooks/queries.ts` (`useMatches(runId)`)
- Create: `web/src/features/runs/MatchingPanel.tsx` (+ `MatchingPanel.test.tsx`)
- Modify: `web/src/features/runs/RunPage.tsx`
- Create: `web/src/features/breaks/SuggestedMatch.tsx` (+ test)
- Modify: `web/src/features/breaks/BreakSheet.tsx`, `BreakActions.tsx`
- Modify: `web/src/features/workflows/RulesStep.tsx` (the Matching section)
- Modify: `web/e2e/check.py`

**Interfaces:**
- **Consumes:** `GET /runs/{rid}/matches`, `POST /breaks/{bid}/accept-match`,
  and the workflow config `matching` block (saved through the existing workflow
  update used by RulesStep).
- **MatchingPanel:**
  - A horizontal bar per non-anchor source, built from
    `stats.matching[source]`, in the order exact → learned → rule →
    probabilistic → suggested → unmatched.
  - It follows the dataviz skill: the categorical order is fixed, and
    `unmatched` uses the neutral color.
  - It has a table view toggle and a "Download matches (CSV)" link.
  - It renders nothing when learned, rule, probabilistic and suggested are all
    0.
- **SuggestedMatch:**
  - A side-by-side record table (this break's values and the candidate's).
  - The probability as a percentage.
  - The field evidence as plain words: weight ≥ 2 is "strong evidence for",
    0–2 is "weak evidence for", and below 0 is "evidence against".
  - The "Accept suggested match and submit" button.
- **Approval queue:** on a submitted break with `proposed_link`, BreakActions
  shows "Links <source_key> in <source> to <anchor_key>" above the
  approve/reject buttons.

- [ ] **Write tests:**
  - The panel hides when there are no fallback matches.
  - The bar order and the labels.
  - The suggestion words map from the weights.
  - The accept button calls the endpoint and toasts "Submitted for approval".
  - The RulesStep threshold validation: suggest < auto, both between 0.5 and
    1.
- [ ] Implement, run `npm test -- --run`, `npm run typecheck` and
  `npm run build`, and take screenshots with `web/e2e/shoot.py` for a visual
  check.
- [ ] Extend `check.py`:
  - open the scenario run and see the matching panel;
  - accept a suggestion as the investigator;
  - approve it as the approver.
- [ ] Run the e2e check twice and expect a pass both times. Commit.

### Task 8: Docs, Supabase, delivery

- [ ] **README section 10:** how the passes work, how to run the scenario and
  the evaluation, and the measured numbers (linked to
  `docs/matching-results.md`).
- [ ] Run the full verification: `pytest -q`, the web tests, the typecheck, the
  build, and the e2e check.
- [ ] Apply migration 0002 to Supabase through the session pooler path, the
  same way as Phase 1. Check RLS on both tables and that anon has no grants.
- [ ] Copy the changed files to `C:\Users\adity\Projects\onerecon` with mtime
  guards. Commit.
