# 🔬 Multi-Agent Research Assistant

An end-to-end multi-agent research assistant powered by **LangGraph**, **Jev API** (decisions), **Groq** (generation), **Chroma Cloud RAG**, **FastAPI**, **Redis**, **Supabase** (Auth + Postgres), and a **React** frontend.

The assistant takes any research topic, plans academic queries, fetches papers from **arXiv**, **Semantic Scholar**, and **CrossRef**, downloads and parses open-access PDFs, synthesizes cross-paper insights, verifies verbatim quotes, indexes chunks into run-scoped Chroma Cloud collections, and supports grounded follow-up Q&A.

---

## 🏗️ Architecture

```mermaid
flowchart LR
    UI["React SPA (frontend/)"] -->|HTTPS + Bearer JWT| API["FastAPI (backend/api/)"]
    API -->|Auth + Persistence| Supa[(Supabase Auth & Postgres)]
    API -->|Enqueue run_id| Redis[(Redis Queue)]
    Redis -->|Dequeue| Worker["Worker (backend/jobs/worker.py)"]
    Worker --> Graph["LangGraph (llm/pipeline/graph.py)"]
    Graph -->|Decisions| Jev[Jev API]
    Graph -->|Generation| Groq[Groq LLM]
    Graph -->|Embeddings & Vectors| Chroma[(Chroma Cloud)]
```

---

## 🚀 Quick Start

### 1. Configure Environment Variables

Copy `.env.example` to `.env` (and `frontend/.env.example` to `frontend/.env`):

```bash
# Root .env
GROQ_API_KEY=...
TYPESAFE_API_KEY=...          # Jev API key for decisions (falls back deterministically if unset)
HF_API_KEY=...
CHROMA_API_KEY=...
SUPABASE_URL=https://<ref>.supabase.co
SUPABASE_ANON_KEY=...
SUPABASE_SERVICE_ROLE_KEY=...
SUPABASE_JWT_SECRET=...
REDIS_URL=redis://localhost:6379/0
```

Apply the Postgres migration in [supabase/migrations/20261216000001_initial_schema.sql](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/supabase/migrations/20261216000001_initial_schema.sql) to your Supabase project (see [supabase/README.md](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/supabase/README.md)).

### 2. Run with Docker Compose

```bash
docker compose up --build
```

- Frontend: `http://localhost:5173`
- Backend API: `http://localhost:8000` (see [backend/api/API.md](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/backend/api/API.md))

### 3. Local Development (Without Docker)

```bash
# Python dependencies
pip install -r requirements.txt

# 1) Start FastAPI
uvicorn backend.api.app:app --reload --port 8000

# 2) Start Redis worker
python -m backend.jobs.worker

# 3) Start React frontend
cd frontend && npm install && npm run dev
```

### 4. CLI & Evaluation

```bash
# Headless CLI research run
python main.py --topic "Retrieval Augmented Generation"

# Retrieval Recall@k & citation-judge calibration benchmark
python -m llm.eval.benchmark
```

### 5. Run Tests

```bash
# Python unit tests (backend, llm, supabase)
python -m unittest discover -s tests -v

# Frontend tests & production build
cd frontend && npm test && npm run build
```

---

## 📂 Project Structure

```
├── main.py                     # CLI launcher & dev helper
├── docker-compose.yml          # Redis, FastAPI, worker, and React Nginx stack
├── requirements.txt            # Python dependencies
├── AGENTS.md                   # Repo-wide agent & contributor conventions
├── README.md
│
├── frontend/                   # React (JS/JSX + Vite) SPA & Nginx Dockerfile
├── backend/                    # FastAPI service, auth, Redis jobs, persistence
│   ├── api/                    # HTTP routes, schemas, API.md
│   ├── core/                   # Backend config & Supabase JWT verification
│   ├── jobs/                   # Redis queue & worker loop
│   └── services/               # Supabase/InMemory store & pipeline entry points
├── llm/                        # LangGraph engine & evaluation
│   ├── core/                   # Settings & ResearchState schema
│   ├── pipeline/               # Compiled LangGraph StateGraph
│   ├── agents/                 # Orchestrator, retrieval, fulltext, summarizer, quotes, formatter
│   ├── providers/              # Jev API decision boundary with deterministic fallbacks
│   ├── rag/                    # Run-scoped Chroma Cloud indexer & follow-up query
│   ├── cache/                  # Local SQLite cache for CLI/dev
│   └── eval/                   # Recall@k & citation-support judge calibration
├── supabase/                   # Postgres schema migrations & setup guide
└── tests/                      # Unit tests per module & live smoke test
```
