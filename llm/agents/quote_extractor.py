"""
Quote Extraction Agent
Pulls 2-4 verbatim quotes per paper that best support the summary's key claims.
Validates each quote is actually a substring of the source text.
"""

import hashlib
import json
import logging
import re
import time

from langchain_groq import ChatGroq
from langchain_core.messages import SystemMessage, HumanMessage

from llm.core.config import settings
from llm.core.state import ResearchState

logger = logging.getLogger(__name__)

_LIGATURE_MAP = str.maketrans({
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
})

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


def _get_llm(model: str | None = None) -> ChatGroq:
    return ChatGroq(
        model=model or settings.model,
        api_key=settings.groq_api_key,
        temperature=0.1,  # Low temp for precision
    )


def _normalize_with_offsets(text: str) -> tuple[str, list[int]]:
    """Collapse whitespace and normalize ligatures/smart quotes while keeping original char offsets."""
    chars: list[str] = []
    offsets: list[int] = []
    in_space = False
    for idx, raw_ch in enumerate(text.translate(_LIGATURE_MAP)):
        if raw_ch.isspace():
            if chars and not in_space:
                chars.append(" ")
                offsets.append(idx)
                in_space = True
        else:
            chars.append(raw_ch)
            offsets.append(idx)
            in_space = False
    if chars and chars[-1] == " ":
        chars.pop()
        offsets.pop()
    return "".join(chars), offsets


def _locate_quote_in_source(quote: str, source_text: str) -> dict | None:
    """Locate the full normalized quote inside source_text and return stable locator metadata."""
    if not quote or not source_text:
        return None

    norm_quote, _ = _normalize_with_offsets(quote)
    if not norm_quote:
        return None

    norm_source, offsets = _normalize_with_offsets(source_text)
    pos = norm_source.find(norm_quote)
    if pos == -1:
        return None

    char_start = offsets[pos]
    end_idx = pos + len(norm_quote) - 1
    char_end = offsets[end_idx] + 1 if end_idx < len(offsets) else len(source_text)
    text_hash = hashlib.sha256(norm_quote.encode("utf-8")).hexdigest()[:16]
    return {
        "char_start": char_start,
        "char_end": char_end,
        "text_hash": text_hash,
        "match_type": "exact",
    }


def _verify_quote(quote: str, source_text: str) -> bool:
    """Check that the FULL normalized quote is a verbatim substring of source_text."""
    return _locate_quote_in_source(quote, source_text) is not None


def _extract_quotes_for_paper(paper: dict, model: str | None = None) -> tuple[list[dict], bool]:
    """Extract verbatim quotes for a single paper. Returns (quotes, succeeded)."""
    title = paper.get("title", "Unknown")
    full_text = paper.get("full_text", paper.get("abstract", ""))
    abstract_only = paper.get("abstract_only", True)
    summary = paper.get("summary", {})

    if not full_text:
        return [{"note": "No text available for quote extraction."}], False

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

    llm = _get_llm(model)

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

        # Validate each quote strictly against full normalized source text and attach locators
        paper_id = str(paper.get("paper_id") or title)
        coverage = paper.get("source_coverage") or {}
        cov_status = coverage.get("status") or ("abstract_only" if abstract_only else "full_text")

        verified_quotes: list[dict] = []
        evidence_spans: list[dict] = []
        dropped_count = 0
        for q in quotes:
            if not isinstance(q, dict):
                continue
            if "note" in q:
                verified_quotes.append(q)
                continue

            quote_text = q.get("quote", "")
            locator = _locate_quote_in_source(quote_text, full_text)
            if locator is not None:
                text_hash = locator["text_hash"]
                span_id = f"ev_{hashlib.sha256(f'{paper_id}:{text_hash}'.encode()).hexdigest()[:10]}"
                enriched = dict(q)
                enriched.update(locator)
                enriched["span_id"] = span_id
                verified_quotes.append(enriched)
                evidence_spans.append({
                    "span_id": span_id,
                    "paper_id": paper_id,
                    "section": q.get("section", "Unknown"),
                    "page_or_position": q.get("page_or_position", ""),
                    "text": quote_text,
                    "char_start": locator["char_start"],
                    "char_end": locator["char_end"],
                    "text_hash": locator["text_hash"],
                    "match_type": locator["match_type"],
                    "source_coverage_status": cov_status,
                })
                logger.info(f"Verified quote from '{title[:40]}': {quote_text[:50]}...")
            else:
                dropped_count += 1
                logger.warning(
                    f"Quote verification FAILED for '{title[:40]}': {quote_text[:50]}... — dropped"
                )

        if dropped_count:
            logger.info(f"Dropped {dropped_count} unverified quote(s) for '{title[:40]}'")

        if not verified_quotes:
            verified_quotes = [
                {"note": "No verifiable verbatim quotes found. Quotes could not be confirmed against source text."}
            ]

        paper["evidence_spans"] = evidence_spans
        return verified_quotes, True

    except Exception as e:
        logger.error(f"Quote extraction failed for '{title}': {e}")
        return [{"note": f"Quote extraction error: {e}"}], False


# ── LangGraph Node ────────────────────────────────────────────────────────────


def extract_quotes(state: ResearchState) -> dict:
    """LangGraph node: papers_completed → papers with quotes attached."""
    papers = state.get("papers_completed", [])
    model_name = state.get("model") or settings.model
    logger.info(f"Extracting quotes for {len(papers)} papers (model={model_name})")

    errors: list[str] = []
    if not papers:
        return {
            "papers_completed": [],
            "branch_statuses": {"quote_extractor": "not_applicable"},
            "errors": errors,
            "status": "quotes_extracted",
        }

    ok_count = 0
    for paper in papers:
        quotes, ok = _extract_quotes_for_paper(paper, model=model_name)
        paper["quotes"] = quotes
        if ok:
            ok_count += 1
        else:
            errors.append(f"Quote extraction failed for '{paper.get('title', 'Unknown')}'.")

    if ok_count == len(papers):
        branch_status = "completed"
    elif ok_count == 0:
        branch_status = "failed"
    else:
        branch_status = "partial"

    return {
        "papers_completed": papers,
        "branch_statuses": {"quote_extractor": branch_status},
        "errors": errors,
        "status": "quotes_extracted",
    }
