# Core Research Engine (`llm/`)

LangGraph multi-agent pipeline, Jev API decision boundary, Groq generation, Chroma Cloud RAG, and evaluation suite.

## Subpackages

| Package | Responsibility |
| --- | --- |
| `llm/core/` | Centralized `Settings` ([config.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/llm/core/config.py)) and `ResearchState` TypedDict ([state.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/llm/core/state.py)) |
| `llm/pipeline/` | Compiled LangGraph `StateGraph` ([graph.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/llm/pipeline/graph.py)) |
| `llm/agents/` | Autonomous pipeline nodes (see [llm/agents/README.md](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/llm/agents/README.md)) |
| `llm/providers/` | `JevDecisionClient` ([jev.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/llm/providers/jev.py)) for query planning, reranking, broadening, and intent routing |
| `llm/rag/` | Run-scoped Chroma Cloud indexer ([indexer.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/llm/rag/indexer.py)) and Q&A retriever ([query.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/llm/rag/query.py)) |
| `llm/cache/` | SQLite TTL cache ([cache.py](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/llm/cache/cache.py)) for local CLI usage |
| `llm/eval/` | `Recall@k` retrieval evaluation & citation-support judge calibration (see [llm/eval/README.md](file:///c:/Users/LENOVO/Documents/Multi-Agent%20Research%20Assistant/llm/eval/README.md)) |
