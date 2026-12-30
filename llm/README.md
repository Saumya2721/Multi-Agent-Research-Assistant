# LLM Research Engine (`llm/`)

LangGraph multi-agent research engine, Jev decision client, Groq generation, scholarly provider adapters, token-budgeted multi-turn memory, `pgvector`/Chroma RAG, policy-bounded MCP Client runtime, caching, and offline/live evaluation benchmarks.

> For contributor rules & invariants see [AGENTS.md](AGENTS.md). For MCP client & policy tool contracts see [tools/API.md](tools/API.md).

## Directory Structure

```text
llm/
├── core/
│   ├── config.py          # Settings loaded from llm/.env
│   ├── state.py           # ResearchState, SourceCoverage, EvidenceSpan, ResearchClaim, StructuredSynthesis
│   └── telemetry.py       # Per-node RunTelemetry collector
├── pipeline/
│   └── graph.py           # Compiled LangGraph StateGraph
├── agents/                # Pipeline, refinement, knowledge & change-detection nodes (see agents/README.md)
├── providers/
│   ├── jev.py             # JevDecisionClient (Decisions API + legacy + fallbacks)
│   └── scholarly/         # ScholarlyProvider protocol, arXiv/S2/CrossRef adapters, optional OpenAlex, GitHub links
├── memory/
│   ├── schemas.py         # TokenBudget, MemoryMessage, RollingSummary, MemoryContext
│   ├── token_budget.py    # Token estimation & oldest-first trimming
│   ├── summarizer.py      # RollingSummarizer (triggers at 10 msgs, extractive fallback)
│   ├── context_assembler.py # Per-slot budget caps & prompt formatting
│   └── extractor.py       # Strict Groq memory classifier + secret filter + Jev importance gate
├── rag/
│   ├── embeddings.py      # Cloudflare Workers AI (preferred) + HF fallback (384-dim, raises on error)
│   ├── indexer.py         # Section-aware chunking + run-scoped pgvector/Chroma indexing
│   ├── query.py           # Jev intent routing + MemoryContextAssembler + grounded Q&A
│   └── findings_index.py  # User-scoped pgvector findings search + keyword fallback
├── explainer/             # 4-agent Manim CE pipeline: curator, storyboard, codegen, AST validator, pipeline
├── tools/
│   ├── policy.py          # ToolPolicyRegistry (allowlist, read-only, rate limit, timeout, untrusted wrapper)
│   ├── mcp_config.py      # MCPServerConfig & build_sanitized_env
│   ├── mcp_client.py      # MCPClientManager (stdio & streamable_http)
│   ├── github_mcp.py      # Read-only GitHub MCP helpers (fallback to REST)
│   ├── manim_mcp.py       # Optional isolated Manim MCP render hook (streamable_http)
│   └── API.md             # Tool policy & MCP client contract
├── cache/
│   └── cache.py           # Versioned Supabase cache_entries backend (SQLite dev fallback)
├── eval/                  # Retrieval Recall@k, citation judge calibration, objective change eval
└── tests/                 # Offline deterministic unit tests
```

## LangGraph Pipeline

```mermaid
flowchart LR
    Q["generate_queries"] --> R["retrieve_papers"]
    R --> Check{"Enough papers?"}
    Check -- "broaden (<= max_retries)" --> Q
    Check -- "proceed" --> FT["fetch_fulltext"]
    FT --> Sum["summarize_papers<br/>(summary + atomic claims)"]
    Sum --> QE["extract_quotes<br/>(full substring match)"]
    QE --> VC["verify_claims<br/>(Jev + citation_judge)"]
    QE --> RAG["index_papers_rag<br/>(pgvector run_<id>)"]
    VC --> Join["merge_parallel"]
    RAG --> Join
    Join --> Fmt["format_output"]
```

## How Major Subsystems Work

1. **Provider split (Jev vs Groq)**:
   - **Jev** handles typed decisions: paper reranking, search broadening, claim verification, follow-up intent routing, memory importance gating (`>= 0.7`), and broad-topic detection. All calls have bounded retries/timeouts and deterministic fallbacks.
   - **Groq** handles text generation: query planning, combined per-paper summary + claims, structured synthesis, subtopic suggestions, report simplification, rolling summaries, memory classification, and Q&A answers.
2. **Adaptive expertise (`beginner` / `intermediate` / `advanced`)**:
   - **Beginner** prioritizes surveys, tutorials, and high-citation seminal papers; writes plain-language explanations with `glossary` and `learning_roadmap`.
   - **Intermediate** (default) balances foundational and recent empirical work.
   - **Advanced** prioritizes recent SOTA, ablations, metrics, trade-offs, and contradictions.
   - Deterministic quote and claim verification runs identically at every level.
3. **Truthful coverage & verification**:
   - Every paper tracks `source_coverage` (`abstract_only` / `partial_full_text` / `full_text`, `chars_extracted`, `chars_analyzed`, `truncated`, `content_hash`).
   - Quotes must match full normalized source text; claims record `verification_status` and preserve contradictions instead of smoothing them over.
4. **Short-term & long-term memory**:
   - Multi-turn chat uses `MemoryContextAssembler` (`max_total_tokens=6000`, `reserved_for_response=900`, per-slot caps for RAG, summary, memories, and history). Threads summarize automatically at 10+ messages.
   - Auto-extracted long-term memories pass a strict Groq prompt, secret regex filter, and Jev importance gate (`>= 0.7`).
5. **MCP Client & Outbound Safety (`tools/`, `agents/fulltext.py`)**:
   - Connects lazily to enabled external MCP servers over `stdio` (sanitized env) or `streamable_http` with `asyncio.wait_for` transport timeouts. Discovers tools and registers **only** explicitly allowlisted read-only tools into `ToolPolicyRegistry` (bounded shared pool + non-blocking semaphore admission + thread-safe rate limits). Falls back cleanly to direct adapters when disabled or down.
   - `fulltext.py` disables automatic redirects and revalidates every redirect hop (up to 3) via `_is_safe_public_url`.

## Configuration (`llm/.env`)

| Group | Variables |
| --- | --- |
| Core LLM | `GROQ_API_KEY`, `MODEL`, `WORKFLOW_VERSION`, `MAX_PAPERS`, `MAX_QUERIES` |
| Jev Decisions | `TYPESAFE_API_KEY` (or `JEV_API_KEY`), `JEV_API_BASE_URL` (or `TYPESAFE_API_BASE`), `JEV_MODEL`, `JEV_TIMEOUT_SECONDS` |
| Embeddings & RAG | `CLOUDFLARE_ACCOUNT_ID`, `EMBEDDING_API_KEY`, `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION=384`, `HF_API_KEY`, `VECTOR_STORE=auto`, `CHROMA_*` |
| Optional Adapters | `ENABLE_OPENALEX=false`, `ENABLE_GITHUB_LOOKUP=false` |
| MCP Client | `ENABLE_MCP_GITHUB=false`, `MCP_GITHUB_*`, `GITHUB_TOKEN`, `ENABLE_MCP_MANIM=false`, `MCP_MANIM_URL`, `MCP_MANIM_TIMEOUT_SECONDS=120` |
| Limits & Cache | `MAX_PDF_BYTES`, `MAX_PDF_PAGES`, `REQUEST_TIMEOUT`, `CACHE_TTL_HOURS`, `CACHE_DB_PATH` |

## Testing & Evaluation

```bash
.venv/bin/python -m unittest discover -s llm/tests -v
.venv/bin/python -m llm.eval.benchmark
.venv/bin/python -m llm.eval.benchmark --live-llm
```
