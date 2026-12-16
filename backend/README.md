# Backend (`backend/`)

FastAPI API server, Supabase JWT authentication, Redis job queue/worker, and persistence layer.

## Subpackages

| Package | Responsibility |
| --- | --- |
| `backend/api/` | FastAPI app ([app.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/backend/api/app.py)), Pydantic schemas ([schemas.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/backend/api/schemas.py)), and [API.md](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/backend/api/API.md) |
| `backend/core/` | Environment settings ([config.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/backend/core/config.py)) and Supabase JWT verification ([auth.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/backend/core/auth.py)) |
| `backend/jobs/` | Redis list queue ([queue.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/backend/jobs/queue.py)) and lease/heartbeat worker ([worker.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/backend/jobs/worker.py)) |
| `backend/services/` | `SupabaseStore` / `InMemoryStore` ([store.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/backend/services/store.py)) and LangGraph entry points ([research.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/backend/services/research.py)) |

## Running Locally

```bash
# API server
uvicorn backend.api.app:app --reload --port 8000

# Background worker
python -m backend.jobs.worker
```

See [backend/api/API.md](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/backend/api/API.md) for endpoint contracts.
