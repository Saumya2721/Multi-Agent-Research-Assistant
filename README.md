# Multi-Agent Research Assistant

A multi-user academic research platform built around a **multi-stage agentic LangGraph pipeline** (parallel summarization/verification and RAG indexing branches inside a single compiled graph), powered by **Jev API** (decisions), **Groq** (generation), **Supabase** (Auth, Postgres, `pgvector`), **Cloudflare Workers AI** embeddings (HuggingFace fallback), **Upstash/Redis**, **FastAPI**, and **React (JS/JSX)**.

## Documentation Map

| Area | Agent Rules | Architecture Guide | API / Contract |
| --- | --- | --- | --- |
| **Root** | [AGENTS.md](AGENTS.md) | `README.md` (this file) | — |
| **Backend** | [backend/AGENTS.md](backend/AGENTS.md) | [backend/README.md](backend/README.md) | [backend/api/API.md](backend/api/API.md) |
| **LLM Engine** | [llm/AGENTS.md](llm/AGENTS.md) | [llm/README.md](llm/README.md) | [llm/tools/API.md](llm/tools/API.md) |
| **Frontend** | [frontend/AGENTS.md](frontend/AGENTS.md) | [frontend/README.md](frontend/README.md) | — |
| **Database** | [supabase/AGENTS.md](supabase/AGENTS.md) | [supabase/README.md](supabase/README.md) | [supabase/API.md](supabase/API.md) |

## What It Does

- **Card-Based Research Dashboard**: Search, filter, pin, archive, tag, live status polling, and click-anywhere cards.
- **Adaptive Expertise & Topic Refinement**: `Beginner` / `Intermediate` / `Advanced` modes, Jev broad-topic detection with auto-generated LLM subtopics, one-click **Simplify** view (plain summary + analogies + glossary + reading order), and **Custom Re-run**.
- **Truthful Pipeline & Claim Verification**: Explicit branch statuses, `source_coverage` disclosures (`abstract_only` / `partial_full_text` / `full_text`), full substring quote verification, and Jev-verified atomic claims retaining contradictions.
- **Multi-Chat Threads & Memory**: Multiple named chats per run, soft-delete + undo toast, undo last turn, inline edit & regenerate, rolling summaries + token budgeting, and long-term memories with automatic background extraction (GDPR JSON export + admin privacy exclusion).
- **Persistent Research Objectives (No Celery)**: Canonical cross-run papers, versioned reusable findings (`pgvector` semantic search), Postgres-lease-locked scheduler, change detection (no-change runs never notify), and **In-App Updates Feed + optional Gmail API alerts**.
- **User PDF Upload**: Stream-validated `.pdf` upload (`413` early rejection, raw bytes never stored on disk, extracted payload isolated in `run_upload_payloads`, processed asynchronously via the worker).
- **Editorial Research Workbench UI**: Warm archival paper palette, serif/sans/mono typography, persistent left navigation rail (responsive collapse), `⌘K` command palette, live 5-stage progress stepper, interactive coverage/claim filter bars, context-budget meter, two-column auth layout, accessible focus states, and reduced-motion support.
- **Auth & RBAC**: HttpOnly cookie JWT sessions, email verification, password reset, Google OAuth (PKCE), rate limiting, and admin user/settings management.
- **Manim Code & Video Explainer (`MC3`)**: 4-agent chunk-first pipeline (**Chunk Curator** → **Storyboard Director** → **Manim Code Architect** → deterministic **AST Safety Reviewer**). Generates editable storyboards and runnable LaTeX-free Manim CE `.py` scripts immediately; optional isolated `streamable_http` Manim MCP rendering (`ENABLE_MCP_MANIM=false` default) outputs MP4s to private Supabase Storage.
- **MCP Client Only**: Safely consumes external MCP servers through an allowlist-only policy layer (read-only GitHub MCP & optional isolated Manim MCP). Never acts as an MCP server.

## System Architecture

```mermaid
flowchart LR
    UI["React SPA (frontend/)"] -->|HttpOnly Cookies + HTTPS| API["FastAPI (backend/api/)"]
    API --> Supa["Supabase (Auth, Postgres, pgvector)"]
    API --> Redis["Redis Queue (Upstash TLS)"]
    Redis --> Worker["Worker + Scheduler (backend/jobs/)"]
    Worker --> Graph["LangGraph (llm/pipeline/graph.py)"]
    Worker --> Notify["In-App + Gmail API"]
    Graph --> Jev["Jev API (Decisions)"]
    Graph --> Groq["Groq LLM (Generation)"]
    Graph --> Emb["Cloudflare Workers AI / HF"]
    Graph -. "Optional MCP Client" .-> MCP["External MCP Servers (GitHub)"]
```

## Quick Start

### 1. Environment Files (Split & Gitignored)
Copy each template and fill in values (never put backend secrets in `frontend/.env`):
- `backend/.env.example` → `backend/.env` (Supabase, Redis `rediss://`, CORS, Google OAuth, Gmail API, `INTERNAL_SERVICE_KEY`)
- `llm/.env.example` → `llm/.env` (Groq, Jev/OpenRouter, Cloudflare Workers AI / HF, optional MCP flags)
- `frontend/.env` (`VITE_API_BASE_URL=http://localhost:8000`)

### 2. Apply Migrations
```bash
supabase link --project-ref <your-project-ref>
supabase db push --remote --yes
```

### 3. Run Locally
```bash
# Terminal 1 — Background worker & objective scheduler
.venv/bin/python -m backend.jobs.worker

# Terminal 2 — FastAPI API server
.venv/bin/uvicorn backend.api.app:app --reload --port 8000

# Terminal 3 — React frontend
cd frontend && npm install && npm run dev
```

Or run via Docker Compose: `docker compose up --build`.

### 4. Tests & Benchmarks
```bash
.venv/bin/python -m unittest discover -s backend/tests -v
.venv/bin/python -m unittest discover -s llm/tests -v
.venv/bin/python -m llm.eval.benchmark
cd frontend && npm test && npm run build
```

## Repository Structure

```text
├── AGENTS.md                 # Master rules & invariants
├── README.md                 # Project overview & quick start
├── docker-compose.yml        # Container stack
├── backend/                  # FastAPI API, auth/RBAC, Redis jobs, services, tests
├── llm/                      # LangGraph engine, agents, providers, memory, RAG, tools, eval, tests
├── frontend/                 # Pure JS/JSX React + Vite SPA & tests
└── supabase/                 # Additive SQL migrations, RLS policies & RPCs
```
