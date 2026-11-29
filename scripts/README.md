# Scripts

Run them from the repository root, for example `python scripts/make_demo_data.py`. Each script's `--help` lists its
options.

| Script | What it does |
|---|---|
| `make_demo_data.py` | Generates the lookalike GL, MA and FA data in `demo/data/` used by the public demo, with known injected breaks and a re-keyed FA copy. No hackathon data is involved. |
| `make_broken_keys.py` | Builds a broken-key copy of a month from the hackathon dataset: FA re-keyed as if it had migrated systems, some keys emptied, plus an answer key. |
| `evaluate_matching.py` | Runs the matching passes on a scenario and measures them against its answer key. Writes [docs/matching-results.md](../docs/matching-results.md). |
| `run_ma_servers.py` | Starts the hackathon dataset's MA REST API servers (one port per month). |
| `seed_demo.py` | Seeds a running OneRecon server with the three monthly workflows from the hackathon dataset. |
| `create_user.py` | Creates a user directly in the database, as an alternative to the Users screen. |
| `sync_demo_users.py` | Makes the two starting accounts match the passwords in `.env`, then optionally runs the seed. |
| `check_bundle.py` | Estimates the size of the Vercel Python bundle against the 500 MB limit. |

The public demo itself is rebuilt by `POST /api/demo/reset` (see `app/services/demo_seed.py`), not by these scripts.
