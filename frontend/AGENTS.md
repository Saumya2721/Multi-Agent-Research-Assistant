# frontend/AGENTS.md

Rules and non-obvious invariants for `frontend/` (React + Vite SPA).

## Key Design Decisions

- **Pure JavaScript / JSX only**: Never introduce TypeScript (`.ts`/`.tsx`).
- **HttpOnly cookie auth only**: All API requests use `credentials: "include"` via `src/lib/api.js`. Never store tokens, JWTs, or API keys in `localStorage`, `sessionStorage`, or `VITE_*` env vars.
- **React 18 `<StrictMode>` auth bootstrap**: In `App.jsx`, keep `mountedRef` (not a local `active` variable) alongside `authInitRan` so single-use `?code=` / `#access_token` exchanges run once while remounts still clear `"Checking session..."`.
- **Silent refresh once**: `apiFetch` retries a `401` once via `POST /auth/refresh` for non-auth paths only. Do not add retry loops.
- **Backward-compatible old runs**: Older runs may omit `source_coverage`, `claims`, `structured_synthesis`, `code_links`, `expertise_level`, or `direction`. Always render with safe defaults (`"intermediate"`, optional chaining, plain synthesis fallback).
- **Dashboard UX contracts**:
  - Persistent left navigation rail (`.nav-rail`, collapses to top bar `< 860px`) must keep explicit `Dashboard`, `Objectives`, `Findings`, `Updates`, and `Memories` buttons.
  - Keep the calm editorial paper theme (`#f6f2ea`, `#fffdf8`, `#1b564b` forest teal, `#965a0b` amber; `Newsreader` serif headings + `Inter` sans + `IBM Plex Mono`). Avoid dark gradients, glassmorphism, or decorative blobs.
  - Entire `ResearchCard` is clickable (`stopPropagation()` on icon buttons).
  - `RunDetailPage` Back button tracks `returnView` (`Dashboard` / `Objectives` / `Updates`).
  - `max_papers` is read-only for regular users (editable only when `user?.role === "admin"`).
  - Broad topics auto-generate subtopics when the Refinement Card opens, without ever blocking `"Run broad overview anyway"`.
- **Admin privacy on Memories**: `MemoriesPage.jsx` shows an exclusion notice and skips API calls when `user?.role === "admin"`.

## What Not to Touch / Change

- Do not re-add `src/lib/supabase.js` (deleted; auth is strictly server-side cookie exchange via FastAPI).
- Do not break `FollowUpChat` default prop compatibility when rendered standalone (tests pass minimal props when `ragStatus="skipped"`).
- Do not use `act`-unsafe unawaited async clicks in tests — use `findBy*` / `waitFor`.

## Required Checks

- `cd frontend && npm test && npm run build` (must pass with zero failing tests and a clean Vite production bundle).
