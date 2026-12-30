# Frontend (`frontend/`)

React + Vite single-page application in pure **JavaScript / JSX** (no TypeScript). Uses **HttpOnly cookie authentication** (`credentials: "include"`) and never stores JWTs or backend secrets in the browser.

> For contributor rules & invariants see [AGENTS.md](AGENTS.md). For backend endpoints see [../backend/api/API.md](../backend/api/API.md).

## Directory Structure

```text
frontend/
├── index.html
├── vite.config.js          # Vite + Vitest config (includes tests/**/*.{test,spec}.{js,jsx})
├── Dockerfile & nginx.conf # Static production build served via Nginx
├── src/
│   ├── main.jsx            # React 18 root (<StrictMode>)
│   ├── App.jsx             # Auth bootstrap, persistent left nav rail, view routing, live polling
│   ├── index.css           # Editorial paper theme tokens, left rail, card grid, tabs, tables, focus rings
│   ├── lib/
│   │   └── api.js          # Typed-free fetch wrapper with one-shot 401 cookie refresh
│   ├── pages/
│   │   ├── DashboardPage.jsx       # Card grid, search/filter pills, level selector, refinement card, PDF upload
│   │   ├── RunDetailPage.jsx       # Report/Papers/Chat/Explainer tabs, Simplify, Custom Re-run, Back nav
│   │   ├── ObjectivesPage.jsx      # Scheduled objectives CRUD, live latest-run status, Check Status / Run Now
│   │   ├── FindingsPage.jsx        # Cross-run reusable findings search, version history, revoke
│   │   ├── UpdatesPage.jsx         # In-app Updates Feed, unread filter, mark read / mark all read
│   │   ├── MemoriesPage.jsx        # Long-term memories (auto-extracted vs manual), filters, edit/disable/export
│   │   ├── ResetPasswordPage.jsx   # Password recovery route (/auth/reset-password)
│   │   └── OAuthCallbackPage.jsx   # Google OAuth PKCE callback route (/auth/callback)
│   └── components/
│       ├── CommandPalette.jsx      # Global Cmd/Ctrl+K quick jump across views and saved runs
│       ├── EvidenceSummaryBar.jsx  # Interactive source-coverage & claim-verification breakdown bar
│       ├── PipelineStepper.jsx     # Live 5-stage progress bar & step indicator
│       ├── AuthPage.jsx            # Two-column editorial auth shell, 4-bar password meter, Google button
│       ├── ResearchCard.jsx        # Click-anywhere card with quick actions & hover elevation
│       ├── PaperCard.jsx           # Coverage badge, summary, accent-coded claims, quotes, copy APA, code links
│       ├── ExplainerPanel.jsx      # Curated chunks, editable storyboard, AST-validated Manim script & .py export
│       ├── FollowUpChat.jsx        # Multi-thread bar, token meter, undo/edit turns, thinking bubble, chips
│       └── StatusBadge.jsx         # Status, RAG, claim & branch badges with live pulsing dots
└── tests/                          # Vitest + React Testing Library suite (12 test files)
```

## How It Works

1. **Auth bootstrap & session rotation**: On load, `App.jsx` checks for `#access_token` or `?code=` callbacks, otherwise calls `GET /auth/me` using HttpOnly cookies. If an API call returns `401`, `api.js` tries `POST /auth/refresh` **once** and replays the request.
2. **Navigation**: Persistent left navigation rail (collapsing cleanly below `860px`) exposes explicit **Dashboard**, **Objectives**, **Findings**, **Updates** (with live unread count), and **Memories** items plus the pinned account/sign-out footer. Opening a run from `Dashboard`, `Objectives`, or `Updates` remembers `returnView` so the Back button returns where you started.
3. **Live polling**: Both `DashboardPage` and `ObjectivesPage` auto-poll every 3s while any visible run is `queued` or `running`; `RunDetailPage` polls with backoff until `succeeded` or `failed`.
4. **Broad-topic refinement & reading levels**: Typing a broad topic (e.g., `"transformers"`) opens a non-blocking Refinement Card that auto-generates LLM subtopics tailored to the selected level (`Beginner` / `Intermediate` / `Advanced`). Users can pick one, write a custom direction, or click **Run broad overview anyway**.
5. **Post-run controls**: Completed runs support **Simplify** (toggles a cached plain-language view with analogies, glossary & reading order) and **Custom Re-run** (override topic, direction & level while keeping `max_papers` admin-controlled).
6. **Interactive workbench features**: Global **`⌘K` / `Ctrl+K` command palette** for instant navigation and run search, clickable dashboard **stats strip**, segmented reading-level control, live **5-stage `PipelineStepper`**, interactive **`EvidenceSummaryBar`** (jumps straight to filtered papers), context-budget meter in chat, one-click **Copy Synthesis** / **Copy APA**, and shimmering `aria-busy` skeletons.

## Design Decisions
- **Pure JS/JSX**: Keeps build fast and simple for a personal project without TypeScript config overhead.
- **No `localStorage` tokens**: HttpOnly cookies protect against XSS token theft; CSRF is enforced server-side via `Origin` allowlist.
- **Read-only `max_papers` for standard users**: Fetched from `GET /config/limits`; editable slider only renders when `user.role === "admin"`.
- **Single-page state routing**: Lightweight `view` state + `?run=<id>` query param avoids pulling in a heavy router library while keeping run links bookmarkable.

## Configuration (`frontend/.env`)

```env
VITE_API_BASE_URL=http://localhost:8000
```

*(Public URL only — never add API keys or Supabase service-role secrets here.)*

## Running & Testing

```bash
cd frontend
npm install
npm run dev      # Dev server on http://localhost:5173
npm test         # Vitest unit tests (34 tests across 12 files)
npm run build    # Production bundle in dist/
```
