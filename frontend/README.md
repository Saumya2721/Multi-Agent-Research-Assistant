# Frontend (`frontend/`)

React + Vite single-page application written in **JavaScript / JSX** (no TypeScript).

## Structure

- `src/App.jsx` — Auth gate, sidebar run history, topic submission, live polling with backoff, report display, Markdown export, and retry/delete controls
- `src/components/StatusBadge.jsx` — Status & RAG state badges
- `src/components/PaperCard.jsx` — Paper summary, source & `Abstract Only` badges, verified verbatim quotes, and APA citation
- `src/components/FollowUpChat.jsx` — Grounded RAG Q&A chat and source snippet viewer
- `src/lib/supabase.js` — Supabase Auth client (`VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`)
- `src/lib/api.js` — Authenticated FastAPI client (`VITE_API_BASE_URL`)
- `Dockerfile` & `nginx.conf` — Multi-stage static production build served via Nginx

## Commands

```bash
npm install
npm run dev      # Local dev server on http://localhost:5173
npm test         # Vitest + React Testing Library
npm run build    # Production bundle in dist/
```
