# OneRecon web app

The React single-page app for OneRecon. In production FastAPI serves its build (`web/dist`) from the same origin as the
API, and any path that isn't an API route returns the app, so deep links and refresh work.

## Commands

```bash
npm install          # once
npm run dev          # live-reloading app on http://localhost:5173, forwarding /api to the backend on :8000
npm test             # unit and component tests (Vitest + Testing Library)
npm run typecheck    # TypeScript only
npm run build        # type-check, then write web/dist (served by uvicorn on :8000)
```

Start the backend first (`uvicorn app.main:app --port 8000` from the repository root). See the
[main README](../README.md#run-it-locally).

## Structure

```
src/
  lib/          API client (api.ts), shared types, money and date formatting
  hooks/        TanStack Query hooks for every endpoint (queries.ts), theme
  components/   layout (app shell, navigation), charts and shared UI primitives
  features/     one folder per screen
    auth          sign-in and session
    dashboard     workflow list, headline numbers, new workflow
    workflows     workflow steps: details, rules, matching settings, outbound, run, history
    sources       add and configure sources, uploads, validation review
    mapping       React Flow canvas, group table, mapping model with undo
    runs          run summary and the matching panel
    breaks        workbench: break table, bulk actions, break sheet, suggested matches
    lineage       lineage graph and transaction flow
    rules         business rules
    users         users and roles
    audit         audit log and integrity check
    copilot       questions about a run
    demo          demo banner, one-click sign-in, sample files
e2e/            Playwright scripts that drive headless Chrome against a running server
```

## Choices

| Concern | Choice |
|---|---|
| Server state | TanStack Query: caching, polling while runs and loads are in progress, refetch after every action |
| Tables | TanStack Table: row selection and bulk actions over server-side filtering and paging |
| Mapping canvas | React Flow: drag from a field's edge to link, coloured arrows per match status |
| Reordering | dnd-kit: keyboard-accessible drag and drop for mapped groups |
| Mapping logic | Pure functions in `features/mapping/model.ts`; undo is a stack of snapshots, tested without a browser |
| Money | Decimal strings formatted as text, never passed through floating point |
| Styling | Tailwind CSS 4 with CSS-variable tokens, light and dark themes, WCAG AA contrast |

## End-to-end check

With seeded data and both servers running, `python web/e2e/check.py` drives headless Chrome through sign-in and deep
links, maker-checker in both roles, building a workflow with uploads, validation, mapping, rules, users, audit
verification, the copilot, the dark theme and the matching panel. It fails on any browser error and saves screenshots
to `web/e2e/shots/` (git-ignored).

## Hosting the UI separately

Every request goes through `src/lib/api.ts`, whose base URL is `VITE_API_BASE` (same origin by default). Serving the UI
from another host only needs that variable plus CORS on the backend.
