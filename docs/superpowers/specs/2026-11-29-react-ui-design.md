# OneRecon Phase 2: React UI design

Status: approved by Adi on 2026-11-29 (approach, palette, local-only).

## Intent

OneRecon is Adi's solo, full-scope rebuild of the BNP Paribas OneRecon hackathon problem, done as a learning
project. Phase 2 replaces the plain-JavaScript UI with a React app built the way industry teams build
React front ends on a Python API, so the code is worth learning from and showing in interviews. The
users inside the product are reconciliation investigators (makers) and approvers (checkers) working
through thousands of breaks across GL, MA and FA.

## Goals

- Every capability of the current 12 screens exists in the React app (parity is the bar for retiring
  the old UI): login; dashboard; workflow builder (details, sources with ingestion review and data
  viewer, field mapping, rules and tolerances, outbound, review and run, run history); run results;
  break workbench and break detail (maker-checker, RCA, scoring, lineage, history, audit); visual
  lineage; AI copilot; business rules; audit trail; users and integrations.
- Better tools where they matter: React Flow for the mapping canvas and lineage graphs, dnd-kit for
  drag-and-drop, TanStack Table for the break lists, Recharts for charts.
- A finance-appropriate visual identity (palette below), light and dark themes, WCAG AA contrast.
- Runs locally: FastAPI serves the built app at http://127.0.0.1:8000. No Node needed to run it; Node
  is needed to develop it.

## Non-goals

- Public hosting (Vercel), CORS for other origins, a job queue: a later phase. The backend address is
  one setting (`VITE_API_BASE`, default same origin) so that phase is mostly configuration.
- Backend feature changes. Only the static-file serving in `app/main.py` changes.
- Server-side rendering.

## Anti-goals (failure even if it "works")

- Money shown through float arithmetic. Amounts arrive as exact decimal strings and are only
  formatted for display, never summed in the browser.
- Losing a maker-checker safeguard the old UI had (e.g. reject without a comment, approver submitting).
- A templated SaaS look: identical cards everywhere, decoration over data.

## Constraints

- Backend: FastAPI with 62 endpoints, JWT bearer auth, responses are untyped dicts. Downloads accept
  `?token=`. Roles: `investigator`, `approver`.
- Adi's laptop: Windows, Python venv, Node LTS being installed; I can write files to his project folder
  but cannot run commands there.

## Approaches considered

1. **Separate Vite + React + TypeScript SPA in `web/`, built to static files served by FastAPI (chosen).**
   Standard architecture for React on a Python API; a dev server with hot reload proxies `/api` to
   :8000; the build is plain files; going public later is configuration.
2. Next.js: strengths (SSR, SEO) unused by a logged-in internal tool; adds a second server. Rejected.
3. Convert screens one by one inside the vanilla UI: two paradigms side by side for weeks. Rejected.

## Decisions made with Adi

- Approach 1, local only.
- Palette (below), light theme default, dark theme toggle.
- Libraries: TypeScript, TanStack Query, TanStack Table, React Router, Tailwind + shadcn/ui-style
  components, Recharts, React Flow (`@xyflow/react`), dnd-kit.
- Old UI kept at `/classic` until parity is verified, then removed.

## Visual system

Palette (contrast checked, every text pair at least 4.5:1):

| Token | Light | Dark | Use |
|---|---|---|---|
| bg | #F6F8FB | #0B1220 | page (60% neutral) |
| surface | #FFFFFF | #111A2C | panels, tables |
| border | #E2E8F0 | #24314D | hairlines |
| text | #0F1B2D | #E7ECF4 | body |
| muted | #526079 | #94A3BC | secondary text |
| navy | #14284B | #0E1A33 | sidebar, structure (30%) |
| teal | #0E7468 | #2BC4AE | primary actions, reconciled (10%) |
| crimson | #B42335 | #F2737F | critical, errors, destructive (sparing) |
| amber | #9A5A06 | #E8A33D | high priority, warnings (sparing) |
| indigo | #3B54C9 | #8EA2FF | links, medium priority, info |
| gold | #8A6A12 / fill #C9A227 | #D9B44A | learned / carried forward / approved (accent only) |

Typography: IBM Plex Sans (self-hosted via @fontsource, so it works offline), tabular numerals for every
amount and count. One family; weight and size carry hierarchy.

Signature element: the **reconciliation strip** on a run: one horizontal bar where the teal segment is
fully reconciled keys and the remaining segments are breaks by category, so the state of a run reads at a
glance. Everything else stays quiet: hairline borders, no gradients or decorative shadows.

Layout: navy left sidebar (navigation, role), top bar (breadcrumbs, theme toggle, user), content area
left-aligned with a max width for forms and full width for tables. Break detail opens as a right-side
sheet so the list keeps its place.

## Architecture

```
web/
  index.html, vite.config.ts (proxy /api -> :8000, build to web/dist)
  src/
    main.tsx, App.tsx (router, providers)
    lib/ api.ts (fetch client, auth token, ApiError, download), format.ts (money from decimal strings),
         types.ts (domain types written from the backend dict builders), cn.ts
    hooks/ queries per resource (TanStack Query), useAuth, useTheme
    components/ui/ button, input, select, dialog, sheet, tabs, badge, card, table, tooltip, toast...
    components/ layout (shell, sidebar), charts, data-table, priority-badge, status-badge, kpi
    features/ auth, dashboard, workflows (builder steps), sources, mapping, runs, breaks, lineage,
              copilot, rules, audit, users
```

- Routing (BrowserRouter): `/`, `/workflows/:id/:step?`, `/workflows/:id/lineage`, `/runs/:id`,
  `/breaks`, `/copilot`, `/rules`, `/audit`, `/users`, `/login`. FastAPI serves `index.html` for any
  non-`/api`, non-asset path so deep links and refresh work.
- Auth: token in sessionStorage (as today); 401 anywhere clears it and returns to login.
- Server state only in TanStack Query; polling while runs or ingestions are in progress (same cadence
  as today: 2.5 s run, 3 s ingestion, 4 s dashboard).
- FastAPI: if `web/dist` exists, serve it at `/` with SPA fallback; old UI at `/classic` (assets stay at
  `/static`).
- Mapping canvas: one React Flow canvas, a column of field nodes per source, edges per mapped group
  coloured by status (common / potential / uncommon / reconcile), drag from a field handle to another
  source's field to link; dnd-kit sortable lists for reordering fields within a source; group table,
  mapping files, validation and preview below, undo stack as today.

## Testing and verification

- Vitest + Testing Library for formatting (money from strings), API client (401 handling, errors),
  and key components (maker-checker actions by role).
- Type check (`tsc --noEmit`) and production build must pass.
- End-to-end check against the seeded PostgreSQL database with headless Chrome: log in as each role,
  visit every screen, exercise submit, approve and reject, upload and download, mapping save, and
  screenshot each screen in light and dark for review.
- Backend test suite stays green (static serving change).

## Left to the builder

Component internals, exact spacing scale, icon choice (lucide), copy wording within the voice rules
(sentence case, verbs first, no filler), chart details.
