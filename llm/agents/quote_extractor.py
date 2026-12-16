"""
Quote Extraction Agent
Pulls 2-4 verbatim quotes per paper that best support the summary's key claims.
Validates each quote is actually a substring of the source text.
"""

import json
import logging
import re
import time

from langchain_groq import ChatGroq
from langchain_core.messages import SystemMessage, HumanMessage

from llm.core.config import settings
from llm.core.state import ResearchState

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a precise quote extraction specialist for academic papers.
Given a paper's text and its summary, extract 2-4 of the most important verbatim quotes
that directly support the summary's key claims.

CRITICAL RULES:
1. Every quote MUST be an EXACT, VERBATIM substring of the source text. Copy-paste, do not paraphrase.
2. Each quote should be 1-3 sentences long.
3. Include a section reference (e.g., "Abstract", "Introduction", "Section 3") or approximate
   position (e.g., "paragraph 2", "early in text") for each quote.
4. If you cannot find strong verbatim quotes, return an empty array — NEVER fabricate a quote.
5. Prefer quotes that contain key claims, novel findings, or methodological descriptions.

Return ONLY a JSON array of objects:
[
  {"quote": "exact verbatim text...", "section": "Section name or position", "page_or_position": "p.X or paragraph Y"},
  ...
]

If no good quotes can be found, return:
[{"note": "No strong verbatim quotes could be identified from the available text."}]
"""


def _get_llm() -> ChatGroq:
    return ChatGroq(
        model=settings.model,
        api_key=settings.groq_api_key,
        temperature=0.1,  # Low temp for precision
    )


def _verify_quote(quote: str, source_text: str) -> bool:
    """Check that a quote is actually a substring of the source text."""
    if not quote or not source_text:
        return False

    # Normalize whitespace for comparison
    norm_quote = " ".join(quote.split())
    norm_source = " ".join(source_text.split())

    # Try exact match first
    if norm_quote in norm_source:
        return True

    # Try with some tolerance (first 60 chars)
    if len(norm_quote) > 60:
        prefix = norm_quote[:60]
        if prefix in norm_source:
            return True

    return False


def _extract_quotes_for_paper(paper: dict) -> list[dict]:
    """Extract verbatim quotes for a single paper."""
    title = paper.get("title", "Unknown")
    full_text = paper.get("full_text", paper.get("abstract", ""))
    abstract_only = paper.get("abstract_only", True)
    summary = paper.get("summary", {})

    if not full_text:
        return [{"note": "No text available for quote extraction."}]

    # Truncate for LLM context to avoid payload & TPM limits
    text_for_llm = full_text[:3500]

    source_note = "[ABSTRACT ONLY]" if abstract_only else "[FULL TEXT]"

    human_msg = f"""Paper: {title}
Source: {source_note}

Summary:
- TL;DR: {summary.get('tldr', 'N/A')}
- Key findings: {summary.get('findings', 'N/A')}
- Method: {summary.get('method', 'N/A')}

Full text to extract quotes from:
---
{text_for_llm}
---
"""

    llm = _get_llm()

    try:
        max_retries = 2
        response = None
        for attempt in range(max_retries):
            try:
                # Rate limit throttling
                time.sleep(2.0)
                
                response = llm.invoke([
                    SystemMessage(content=SYSTEM_PROMPT),
                    HumanMessage(content=human_msg),
                ])
                break
            except Exception as e:
                if "429" in str(e) and attempt < max_retries - 1:
                    logger.warning(f"Rate limited (429). Retrying in {2 ** attempt + 2}s...")
                    time.sleep(2 ** attempt + 2)
                else:
                    raise e

        raw = str(response.content).strip()
        # Strip reasoning tags (e.g. <think>...</think>)
        raw = re.sub(r"<[Tt]hink>.*?</[Tt]hink>", "", raw, flags=re.DOTALL).strip()

        # Extract JSON array or markdown codeblock
        if "```" in raw:
            match = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", raw, re.DOTALL)
            if match:
                raw = match.group(1).strip()
            else:
                raw = re.sub(r"```[a-zA-Z]*", "", raw).replace("```", "").strip()

        # Find first [ and last ]
        start = raw.find("[")
        end = raw.rfind("]")
        if start != -1 and end != -1 and end > start:
            raw = raw[start:end + 1]

        quotes = json.loads(raw)

        if not isinstance(quotes, list):
            quotes = [quotes]

        # Validate each quote
        verified_quotes: list[dict] = []
        for q in quotes:
            if "note" in q:
                verified_quotes.append(q)
                continue

            quote_text = q.get("quote", "")
            if _verify_quote(quote_text, full_text):
                verified_quotes.append(q)
                logger.info(f"Verified quote from '{title[:40]}': {quote_text[:50]}...")
            else:
                logger.warning(
                    f"Quote verification FAILED for '{title[:40]}': {quote_text[:50]}... — dropped"
                )

        if not verified_quotes:
            verified_quotes = [
                {"note": "No verifiable verbatim quotes found. Quotes could not be confirmed against source text."}
            ]

        return verified_quotes

    except Exception as e:
        logger.error(f"Quote extraction failed for '{title}': {e}")
        return [{"note": f"Quote extraction error: {e}"}]


# ── LangGraph Node ────────────────────────────────────────────────────────────


def extract_quotes(state: ResearchState) -> dict:
    """LangGraph node: papers_completed → papers with quotes attached."""
    papers = state.get("papers_completed", [])
    logger.info(f"Extracting quotes for {len(papers)} papers")

    errors: list[str] = []

    for paper in papers:
        quotes = _extract_quotes_for_paper(paper)
        paper["quotes"] = quotes

    return {
        "papers_completed": papers,
        "errors": errors,
        "status": "quotes_extracted",
    }
