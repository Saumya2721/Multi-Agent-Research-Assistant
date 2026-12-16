# Tests (`tests/`)

Unit and integration tests organized by repository layer:

| File | Covers |
| --- | --- |
| `test_api_and_security.py` | FastAPI endpoints, idempotency, multi-user isolation, worker persistence, RAG-gated chat, SSRF guard, Jev fallback |
| `test_llm_providers.py` | `JevDecisionClient` JSON parsing, query/rerank mocks, error fallbacks |
| `test_llm_agents.py` | Orchestrator, retrieval dedup/ranking, fulltext SSRF/section extraction, quote verification, APA formatter |
| `test_llm_rag_and_cache.py` | `run_id` collection scoping, section chunking, missing-key handling, SQLite TTL cache |
| `test_llm_eval.py` | `Recall@k`, dataset evaluation, Cohen's kappa, calibration metrics, bundled benchmark |
| `test_supabase_migration.py` | Supabase migration tables, RLS enablement, and ownership policies |
| `test_pipeline.py` | Live end-to-end pipeline smoke script (requires `GROQ_API_KEY` in `.env`) |

## Running

```bash
python -m unittest discover -s tests -v
```
