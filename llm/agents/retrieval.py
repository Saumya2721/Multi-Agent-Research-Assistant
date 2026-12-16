"""
Retrieval Agent
Fetches candidate papers from arXiv, Semantic Scholar, and CrossRef.
Deduplicates across sources and ranks by relevance + recency.
"""

import logging
import math
import re
import time
from difflib import SequenceMatcher
from typing import Any

import arxiv
import requests

from llm.cache.cache import cache
from llm.core.config import settings
from llm.providers.jev import get_jev_client
from llm.core.state import ResearchState

logger = logging.getLogger(__name__)

# ── Fetchers ──────────────────────────────────────────────────────────────────


def _fetch_arxiv(query: str, max_results: int) -> list[dict]:
    """Fetch papers from arXiv using the arxiv Python library."""
    cached = cache.get("api_responses", "arxiv", query)
    if cached is not None:
        logger.info(f"arXiv cache hit for query: {query!r}")
        return cached

    papers = []
    try:
        client = arxiv.Client(
            page_size=max_results,
            delay_seconds=1.0,
            num_retries=1,
        )
        search = arxiv.Search(
            query=query,
            max_results=max_results,
            sort_by=arxiv.SortCriterion.Relevance,
        )
        for result in client.results(search):
            authors = [a.name for a in result.authors]
            papers.append({
                "paper_id": result.entry_id.split("/abs/")[-1],
                "title": result.title.strip(),
                "authors": authors,
                "year": result.published.year if result.published else None,
                "abstract": result.summary.strip() if result.summary else "",
                "venue": "arXiv",
                "url": result.entry_id,
                "pdf_url": result.pdf_url,
                "doi": result.doi,
                "source": "arxiv",
                "citation_count": 0,  # arXiv doesn't provide this
            })
        cache.set("api_responses", papers, "arxiv", query)
        logger.info(f"arXiv returned {len(papers)} papers for: {query!r}")
    except Exception as e:
        logger.error(f"arXiv fetch failed for {query!r}: {e}")

    return papers


def _fetch_semantic_scholar(query: str, max_results: int) -> list[dict]:
    """Fetch papers from Semantic Scholar Graph API (no auth needed)."""
    cached = cache.get("api_responses", "s2", query)
    if cached is not None:
        logger.info(f"S2 cache hit for query: {query!r}")
        return cached

    papers = []
    url = "https://api.semanticscholar.org/graph/v1/paper/search"
    fields = "title,year,authors,abstract,externalIds,openAccessPdf,venue,citationCount"
    params = {"query": query, "limit": min(max_results, 20), "fields": fields}

    for attempt in range(3):
        try:
            resp = requests.get(url, params=params, timeout=settings.request_timeout)
            if resp.status_code == 429:
                wait = 2 ** attempt
                logger.warning(f"S2 rate-limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            data = resp.json()

            for item in data.get("data", []):
                authors = [a.get("name", "") for a in (item.get("authors") or [])]
                ext_ids = item.get("externalIds") or {}
                oa_pdf = item.get("openAccessPdf") or {}
                papers.append({
                    "paper_id": item.get("paperId", ""),
                    "title": (item.get("title") or "").strip(),
                    "authors": authors,
                    "year": item.get("year"),
                    "abstract": (item.get("abstract") or "").strip(),
                    "venue": (item.get("venue") or "").strip(),
                    "url": f"https://www.semanticscholar.org/paper/{item.get('paperId', '')}",
                    "pdf_url": oa_pdf.get("url"),
                    "doi": ext_ids.get("DOI"),
                    "source": "semantic_scholar",
                    "citation_count": item.get("citationCount", 0) or 0,
                })
            cache.set("api_responses", papers, "s2", query)
            logger.info(f"S2 returned {len(papers)} papers for: {query!r}")
            break
        except Exception as e:
            logger.error(f"S2 fetch attempt {attempt + 1} failed for {query!r}: {e}")
            if attempt < 2:
                time.sleep(2 ** attempt)

    return papers


def _fetch_crossref(query: str, max_results: int) -> list[dict]:
    """Fetch papers from CrossRef (fallback for metadata/DOIs)."""
    cached = cache.get("api_responses", "crossref", query)
    if cached is not None:
        logger.info(f"CrossRef cache hit for query: {query!r}")
        return cached

    papers = []
    url = "https://api.crossref.org/works"
    params = {
        "query": query,
        "rows": min(max_results, 20),
        "mailto": "research-assistant@example.com",
    }

    for attempt in range(3):
        try:
            resp = requests.get(url, params=params, timeout=settings.request_timeout)
            if resp.status_code in (429, 503):
                wait = 2 ** attempt
                logger.warning(f"CrossRef rate-limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            data = resp.json()

            for item in data.get("message", {}).get("items", []):
                titles = item.get("title", [])
                title = titles[0] if titles else ""
                authors_raw = item.get("author", [])
                authors = [
                    f"{a.get('given', '')} {a.get('family', '')}".strip()
                    for a in authors_raw
                ]
                date_parts = (item.get("published-print") or item.get("published-online") or {}).get(
                    "date-parts", [[None]]
                )
                year = date_parts[0][0] if date_parts and date_parts[0] else None

                papers.append({
                    "paper_id": item.get("DOI", ""),
                    "title": title.strip(),
                    "authors": authors,
                    "year": year,
                    "abstract": (item.get("abstract") or "").strip(),
                    "venue": (item.get("container-title", [""])[0] if item.get("container-title") else ""),
                    "url": item.get("URL", ""),
                    "pdf_url": None,  # CrossRef rarely has direct PDF links
                    "doi": item.get("DOI"),
                    "source": "crossref",
                    "citation_count": item.get("is-referenced-by-count", 0) or 0,
                })
            cache.set("api_responses", papers, "crossref", query)
            logger.info(f"CrossRef returned {len(papers)} papers for: {query!r}")
            break
        except Exception as e:
            logger.error(f"CrossRef fetch attempt {attempt + 1} failed for {query!r}: {e}")
            if attempt < 2:
                time.sleep(2 ** attempt)

    return papers


# ── Deduplication & Ranking ───────────────────────────────────────────────────


def _normalize_title(title: str) -> str:
    """Lowercase, strip whitespace and special chars for matching."""
    return re.sub(r"[^a-z0-9 ]", "", title.lower()).strip()


def _deduplicate(papers: list[dict]) -> list[dict]:
    """Remove duplicate papers by DOI or fuzzy title match."""
    seen_dois: set[str] = set()
    seen_titles: list[str] = []
    unique: list[dict] = []

    for p in papers:
        doi = (p.get("doi") or "").lower().strip()
        if doi:
            if doi in seen_dois:
                continue
            seen_dois.add(doi)

        norm_title = _normalize_title(p.get("title", ""))
        if not norm_title:
            continue

        is_dup = False
        for existing in seen_titles:
            if SequenceMatcher(None, norm_title, existing).ratio() > 0.85:
                is_dup = True
                break

        if not is_dup:
            seen_titles.append(norm_title)
            unique.append(p)

    return unique


def _rank_papers(papers: list[dict], query: str, max_papers: int) -> list[dict]:
    """Score and sort papers by relevance, recency, and citations."""
    current_year = 2026
    query_norm = _normalize_title(query)

    scored: list[tuple[float, dict]] = []
    for p in papers:
        title_norm = _normalize_title(p.get("title", ""))
        abstract_norm = _normalize_title(p.get("abstract", ""))

        # Relevance: title + abstract match
        title_sim = SequenceMatcher(None, query_norm, title_norm).ratio()
        abstract_sim = SequenceMatcher(None, query_norm, abstract_norm[:200]).ratio()
        relevance = 0.6 * title_sim + 0.4 * abstract_sim

        # Recency
        year = p.get("year") or 2020
        recency = max(0, 1 - (current_year - year) / 20)

        # Citations (log-scaled)
        cites = p.get("citation_count", 0) or 0
        cite_score = math.log(cites + 1) / 10  # normalize

        score = 0.5 * relevance + 0.3 * recency + 0.2 * cite_score
        p["relevance_score"] = round(score, 4)
        scored.append((score, p))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [p for _, p in scored[:max_papers]]


# ── LangGraph Node ────────────────────────────────────────────────────────────


def retrieve_papers(state: ResearchState) -> dict:
    """LangGraph node: search_queries → deduplicated, ranked papers."""
    queries = state.get("search_queries", [])
    max_papers = state.get("max_papers") or settings.max_papers
    max_per_query = max_papers  # fetch more, then trim after dedup

    logger.info(f"Retrieving papers for {len(queries)} queries")

    all_papers: list[dict] = []
    errors: list[str] = []

    for query in queries:
        # Fetch from all three sources
        arxiv_papers = _fetch_arxiv(query, max_per_query)
        s2_papers = _fetch_semantic_scholar(query, max_per_query)
        crossref_papers = _fetch_crossref(query, max_per_query)

        all_papers.extend(arxiv_papers)
        all_papers.extend(s2_papers)
        all_papers.extend(crossref_papers)

        if not arxiv_papers:
            errors.append(f"arXiv returned 0 results for: {query!r}")
        if not s2_papers:
            errors.append(f"Semantic Scholar returned 0 results for: {query!r}")
        if not crossref_papers:
            errors.append(f"CrossRef returned 0 results for: {query!r}")

    # Deduplicate across all sources
    unique_papers = _deduplicate(all_papers)
    logger.info(f"After dedup: {len(unique_papers)} unique papers from {len(all_papers)} total")

    # Rank deterministically first, then rerank top candidates via Jev API (with fallback)
    primary_query = queries[0] if queries else state.get("topic", "")
    ranked = _rank_papers(unique_papers, primary_query, max(max_papers * 2, max_papers))
    ranked = get_jev_client().rerank_papers(state.get("topic", primary_query), ranked, max_papers)
    logger.info(f"Top {len(ranked)} papers selected after ranking")

    return {
        "raw_papers": all_papers,
        "papers": ranked,
        "errors": errors,
        "status": "papers_retrieved",
    }
