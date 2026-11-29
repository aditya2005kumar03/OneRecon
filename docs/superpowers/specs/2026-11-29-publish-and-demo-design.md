# Publishing OneRecon: public repository and live demo

Status: approved by Adi, 2026-11-29.

## Why

OneRecon is finished as a learning project. Adi wants to put it on his resume, so that recruiters can open a link,
use the app the way he does, and look at the code. The hackathon's problem statement and dataset belong to BNP
Paribas, and Adi is not sure whether the rules allow publishing them. So nothing from them goes online.

## Decided by Adi

- A **public** GitHub repository, `aditya2005kumar03/OneRecon`, with the full history and a short README.
- A **live demo that visitors can fully use**, running on **lookalike data** and **reset every night**.
- Hosting on **Vercel**, with a **second free Supabase project** for the demo (option A). Adi's real Supabase project
  and his laptop setup stay as they are.

## Goals

- **G1. Repository.**
  - Push all commits.
  - Show Adi as the author, keeping the `Co-Authored-By: Claude` trailers so the history is honest.
  - The README fits on one screen and covers:
    - what OneRecon is;
    - a screenshot;
    - the demo link;
    - the headline results (98.8% recovered, 99.9% precision, measured on the full hackathon data);
    - the tech stack;
    - how to run it locally;
    - a link to the long technical README, moved to `docs/`.
- **G2. Lookalike data.**
  - `scripts/make_demo_data.py --seed 2026` generates, with no BNP data involved:
    - GL as XML;
    - MA as JSON;
    - FA as CSV;
    - a join map.
  - About 5,000 records per system.
  - Every break type appears at roughly August's rates: missing and duplicate records, amount (including decimal-shift
    and sign errors), timing, attribute, mapping and roll-up breaks.
  - The data covers two months (July as history, August as current), plus an August FA file with broken keys for the
    matching panel.
  - The generated files are committed under `demo/data/`. They are synthetic, so they are Adi's to publish.
- **G3. Demo mode** (`ONERECON_DEMO_MODE=true`, off by default):
  - The sign-in page offers **"Try as investigator"** and **"Try as approver"**. Both credentials are public, and
    they are only for the demo.
  - A thin banner on every page reading "Demo" (Adi's wording). The sign-in page says the data is generated and resets nightly.
  - **MA is served by the app itself** at `/api/demo/ma/transactions`, so the REST-API ingestion path works without
    separate MA servers.
  - **Sample files** (GL, FA and the join map) can be downloaded from the "Add data source" dialog, so a visitor can
    build a workflow from scratch.
  - **Runs execute inside the request**, which Vercel needs.
  - **Guard rails:**
    - uploads of at most 4 MB and 10,000 rows;
    - at most 15 workflows and 10 users at a time, with a clear message beyond that ("Demo limit reached; it resets
      tonight");
    - the two demo accounts cannot be deactivated or have their passwords changed;
    - email, external LLM calls and ticketing integrations are off;
    - outbound "database" delivery writes to temporary storage.
- **G4. Nightly reset.**
  - Vercel Cron calls `/api/demo/reset` once a day at 02:00 IST. The call is protected by a secret that only Vercel
    knows.
  - The reset:
    - empties every demo table and the demo storage bucket;
    - recreates the two demo users;
    - seeds "Demo July 2026" (with approved decisions, so learning shows), "Demo August 2026" and "Demo August 2026
      (FA re-keyed)", all through the same code paths as `seed_demo.py`, and runs them.
  - It must finish well within Vercel's 300-second limit. Because it touches the database daily, Supabase never pauses
    the demo project.
- **G5. Deployment.**
  - One Vercel project, linked to the GitHub repository, so every push to `main` redeploys.
  - The React build is served as static files, and `/api/*` goes to the FastAPI app.
  - Secrets live only in Vercel environment variables, never in the repository or this chat:
    - the database URL;
    - the Supabase key;
    - `SECRET_KEY`;
    - the reset secret.

## Non-goals

- A separate sandbox per visitor. Everyone shares one demo, which resets nightly.
- A custom domain. The `*.vercel.app` address is fine.
- The background queue. Runs are small enough to finish inside the request.
- Publishing the BNP dataset, the problem statement PDF, or results computed on them, other than the summary numbers
  in the README.
- Changes to how OneRecon behaves on the laptop.

## Anti-goals (failure even if it "works")

- Any BNP data, a secret, or Adi's `.env` ending up in the repository or online.
- The demo writing to Adi's real Supabase project.
- A visitor being able to lock other visitors out: deactivating the demo accounts, changing their passwords, or
  filling the demo with so much data that it stops working before the nightly reset.
- A first visit that shows an error or a blank page, for example because a cold start or a run exceeds a limit.

## Constraints (measured or verified 2026-11-29)

- **Vercel Hobby:**
  - Personal, non-commercial use only; a portfolio qualifies.
  - Python function bundles are capped at 500 MB uncompressed. Measured: OneRecon's dependencies come to 543 MB, and
    `pyarrow` alone is 128 MB. Fix: in the deployed bundle, write Parquet with `fastparquet` instead of `pyarrow`
    (about 420 MB), and exclude package test folders. Verify the bundle size before the first deploy.
  - Requests are capped at 300 seconds.
  - Request bodies are capped at 4.5 MB.
  - Cron jobs can run at most once a day.
- **Supabase free:** two active projects. Adi has one, so the demo is the second.
- **Splink on Vercel** must work without `pyarrow`. Verify this; if it doesn't, the demo turns the probabilistic pass
  off and says so.

## Actions in Adi's accounts

- **GitHub:** Adi creates the empty public repository. I push.
- **Supabase:** I create the free project `onerecon-demo` (Mumbai region) through the connector, apply the migrations
  and lock it down like the real one.
- **Vercel:** I create the project and set its environment variables through the connector. If Vercel needs a
  one-time permission for the GitHub repository, Adi clicks it.

## Testing

- **Unit tests:**
  - the demo data generator: deterministic, and the break mix is within the expected ranges;
  - the demo guard rails;
  - the reset endpoint: rejects calls without the secret, and is idempotent;
  - the MA mock endpoint: paginated like the dataset's server.
- **Reset timing:** a full reset in the sandbox, timed against the 300-second budget with a margin.
- **Browser check:** the e2e check, extended with a demo-mode run against the deployed URL:
  - both "Try as" buttons work;
  - a run works;
  - accepting a suggested match works.
- **Repository scan before pushing:** no datasets, no `.env`, no BNP PDF, nothing that looks like a key.

## Calls made by Claude (open to correction)

- About 5,000 records per system.
- Seed 2026.
- Reset at 02:00 IST.
- The guard-rail limits (4 MB, 10,000 rows, 15 workflows, 10 users).
- The long README moves to `docs/`.
- Mumbai region for the demo database.
- `fastparquet` in the deployed bundle.

## Left to the builder

- File names and code structure within the above.
- The exact wording of the banner and of the limit messages, in the existing UI voice.
