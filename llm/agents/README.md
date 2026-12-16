# Research Agents (`llm/agents/`)

| Agent | Node / Function | Responsibility |
| --- | --- | --- |
| `orchestrator.py` | `generate_queries` | Uses Jev API (`generate_queries`) with Groq/topic fallback to produce 2–4 focused academic search queries |
| `retrieval.py` | `retrieve_papers` | Searches arXiv, Semantic Scholar, and CrossRef, deduplicates by DOI/title, ranks deterministically, and reranks via Jev API |
| `fulltext.py` | `fetch_fulltext` | Validates public URLs (SSRF guard), streams PDFs up to `max_pdf_bytes`, extracts sections via `pypdf`, or falls back to abstract-only |
| `summarizer.py` | `summarize_papers` | Generates per-paper structured summaries (`tldr`, `problem`, `method`, `findings`, `limitations`) and cross-paper synthesis via Groq |
| `quote_extractor.py` | `extract_quotes` | Extracts verbatim quotes and enforces deterministic substring verification (`_verify_quote`) |
| `formatter.py` | `format_output` | Formats APA citations and assembles the final Markdown report |
