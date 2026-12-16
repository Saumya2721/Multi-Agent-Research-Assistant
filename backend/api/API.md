# Backend HTTP API Reference (`backend/api/app.py`)

Base URL (local): `http://localhost:8000`

All `/runs*` endpoints require a valid Supabase Auth JWT in the `Authorization` header:

```http
Authorization: Bearer <supabase_access_token>
```

---

## Health & Readiness

### `GET /healthz`
Liveness probe. Returns `200 OK` with `{"status": "ok"}`.

### `GET /readyz`
Readiness probe checking database (`store.ping()`) and Redis (`queue.ping()`).
- **200 OK**: `{"status": "ready"}`
- **503 Service Unavailable**: `{"detail": {"database": bool, "redis": bool}}`

---

## Research Runs

### `POST /runs`
Create and enqueue a new research run. Returns **202 Accepted**.

**Request Body** (`CreateRunRequest`):
```json
{
  "topic": "retrieval-augmented generation",
  "max_papers": 8,
  "citation_style": "apa",
  "model": "groq/compound",
  "idempotency_key": "optional-client-uuid"
}
```
- `topic`: 2–300 chars
- `max_papers`: integer `3..15` (default `8`)
- `citation_style`: `"apa"`
- `model`: optional; must be in `ALLOWED_MODELS` (`400` otherwise)
- `idempotency_key`: optional; deduplicates repeat submissions per user

**Errors**: `400` invalid model, `401` unauthorized, `429` hourly user quota exceeded.

---

### `GET /runs`
List authenticated user's research runs ordered by newest first.
- Query params: `limit` (`1..100`, default `20`), `offset` (`>= 0`, default `0`).
- Returns `200 OK` with `list[RunSummaryResponse]`.

---

### `GET /runs/{run_id}`
Get status, stage, RAG status, and error details for a single run owned by the user.
- Returns `200 OK` (`RunDetailResponse`) or `404 Not Found`.

---

### `GET /runs/{run_id}/report`
Retrieve the synthesized report, paper cards/provenance, and references.
- Query param: `format=json` (default) or `format=markdown`
- When `format=markdown`, returns `text/markdown` attachment (`research_<id>.md`).
- Returns `200 OK` or `404 Not Found`.

---

### `POST /runs/{run_id}/retry`
Re-queue a `failed` run.
- Returns `202 Accepted` (`RunDetailResponse`), `404 Not Found`, or `409 Conflict` if not in `failed` state.

---

### `DELETE /runs/{run_id}`
Delete a run owned by the user, cascading Postgres rows and deleting its run-scoped Chroma Cloud collection.
- Returns `204 No Content` or `404 Not Found`.

---

## Follow-up RAG Q&A

### `GET /runs/{run_id}/messages`
List persisted follow-up Q&A messages for a run owned by the user.
- Returns `200 OK` (`list[ChatMessageResponse]`) or `404 Not Found`.

---

### `POST /runs/{run_id}/chat`
Ask a grounded follow-up question against the run's indexed Chroma collection.

**Request Body** (`ChatRequest`):
```json
{
  "question": "What evaluation datasets did the papers use?"
}
```

**Responses**:
- **200 OK**: Assistant `ChatMessageResponse` with `content` and `sources` (`title`, `section`, `text`, `score`).
- **404 Not Found**: Run does not exist or belongs to another user.
- **409 Conflict**: `rag_status != "indexed"` (RAG indexing was skipped or failed).
