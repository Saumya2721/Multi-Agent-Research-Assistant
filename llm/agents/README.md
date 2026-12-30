# Research Agents (`llm/agents/`)

| Module | Function / Node | Responsibility |
| --- | --- | --- |
| `orchestrator.py` | `generate_queries` | Jev/Groq query planning tuned by `expertise_level` and optional `direction` |
| `retrieval.py` | `retrieve_papers` | Searches standardized scholarly adapters (`arXiv`, `Semantic Scholar`, `CrossRef`, optional `OpenAlex`), deduplicates, level-aware ranking, Jev rerank, and `code_links` extraction |
| `fulltext.py` | `fetch_fulltext` | SSRF-guarded PDF fetch (byte/page bounds), section extraction, and honest `source_coverage` metadata |
| `summarizer.py` | `summarize_papers` | Single combined Groq call per paper (`summary` + atomic `claims`, summary-only fallback), updates `chars_analyzed`, generates structured synthesis (with `glossary` + `learning_roadmap` for beginners) |
| `quote_extractor.py` | `extract_quotes` | Full normalized substring verification (`_locate_quote_in_source`) producing `evidence_spans` |
| `claim_verifier.py` | `verify_claims` | Verifies atomic claims via Jev + deterministic `citation_judge` fallback and abstract-only scope guard; retains contradictions |
| `formatter.py` | `format_output` | Renders APA citations, coverage summary, structured synthesis, claims, branch statuses, and Markdown report |
| `topic_refiner.py` | `analyze_topic_scope`, `suggest_subtopics`, `simplify_report` | Broad-topic check, Groq subtopic suggestions, and grounded beginner-friendly report rewrite (no re-search) |
| `knowledge_updater.py` | `resolve_paper_identity`, `extract_findings_from_paper`, `classify_finding_change` | Layered canonical paper identity (DOI → arXiv → title/author/year) and finding version classification |
| `change_detector.py` | `detect_objective_changes` | Diffs objective runs against prior papers/findings; suppresses notifications on no-change runs |
