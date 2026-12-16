"""
Summarizer Agent
Produces structured per-paper summaries and a cross-paper synthesis
using the Groq LLM.
"""

import asyncio
import json
import logging
import re
import time

from langchain_groq import ChatGroq
from langchain_core.messages import SystemMessage, HumanMessage

from llm.core.config import settings
from llm.core.state import ResearchState

logger = logging.getLogger(__name__)

PER_PAPER_SYSTEM = """You are an expert academic paper summarizer.
Given a paper's title, abstract, and full text (or abstract only if marked),
produce a structured summary JSON with EXACTLY these keys:
{
    "tldr": "One sentence summary of the paper's core contribution",
    "problem": "What problem does this paper address?",
    "method": "What methodology, approach, or architecture was used?",
    "findings": "What were the key results, findings, or performance metrics?",
    "limitations": "What limitations, weaknesses, or future work did authors note?"
}

Rules:
- Base your summary ONLY on the provided text. Do not add outside knowledge.
- Be concise but informative (2-3 sentences per field).
- If the paper is marked as 'abstract-only', note this limitation.
- Return ONLY the JSON object, no markdown or explanation.
"""

SYNTHESIS_SYSTEM = """You are an expert research synthesizer.
Given summaries of multiple academic papers on a topic, write a cohesive
2-4 sentence synthesis paragraph that:
- Identifies the common theme or research direction
- Notes points of agreement or complementary findings
- Highlights any divergent approaches or contradictions
- Provides a high-level takeaway for the reader

Return ONLY the synthesis paragraph, no preamble or formatting.
"""


def _get_llm() -> ChatGroq:
    return ChatGroq(
        model=settings.model,
        api_key=settings.groq_api_key,
        temperature=0.3,
    )


def _summarize_single_paper(paper: dict) -> dict:
    """Summarize a single paper using the LLM."""
    title = paper.get("title", "Unknown")
    abstract = paper.get("abstract", "")
    full_text = paper.get("full_text", abstract)
    abstract_only = paper.get("abstract_only", True)

    # Truncate to ~3500 chars to respect payload & TPM rate limits
    text_for_llm = full_text[:3500] if full_text else abstract

    source_note = "[ABSTRACT ONLY]" if abstract_only else "[FULL TEXT AVAILABLE]"

    human_msg = f"""Paper: {title}
Source: {source_note}

Text:
{text_for_llm}
"""

    llm = _get_llm()

    try:
        max_retries = 2
        response = None
        for attempt in range(max_retries):
            try:
                # Throttling to prevent 429 Too Many Requests on free tier
                time.sleep(2.0)
                
                response = llm.invoke([
                    SystemMessage(content=PER_PAPER_SYSTEM),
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

        # Extract JSON object or markdown codeblock
        if "```" in raw:
            match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
            if match:
                raw = match.group(1).strip()
            else:
                raw = re.sub(r"```[a-zA-Z]*", "", raw).replace("```", "").strip()

        # Find first { and last }
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1 and end > start:
            raw = raw[start:end + 1]

        summary = json.loads(raw)
        logger.info(f"Summarized: {title[:60]}")
        return summary

    except Exception as e:
        logger.error(f"Summary failed for '{title}': {e}")
        return {
            "tldr": "Summary generation failed.",
            "problem": "Error during summarization.",
            "method": "N/A",
            "findings": "N/A",
            "limitations": "N/A",
        }


def _generate_synthesis(papers: list[dict], topic: str) -> str:
    """Generate a cross-paper synthesis paragraph."""
    summaries_text = ""
    for i, p in enumerate(papers, 1):
        s = p.get("summary", {})
        summaries_text += f"""
Paper {i}: {p.get('title', 'Unknown')}
- TL;DR: {s.get('tldr', 'N/A')}
- Findings: {s.get('findings', 'N/A')}
"""

    human_msg = f"""Topic: {topic}

Paper summaries:
{summaries_text}
"""

    llm = _get_llm()

    try:
        response = llm.invoke([
            SystemMessage(content=SYNTHESIS_SYSTEM),
            HumanMessage(content=human_msg),
        ])
        synthesis = response.content.strip()
        logger.info(f"Generated synthesis ({len(synthesis)} chars)")
        return synthesis
    except Exception as e:
        logger.error(f"Synthesis generation failed: {e}")
        return "Cross-paper synthesis could not be generated due to an error."


# ── LangGraph Node ────────────────────────────────────────────────────────────


def summarize_papers(state: ResearchState) -> dict:
    """LangGraph node: papers_with_text → papers with summaries + synthesis."""
    papers = state.get("papers_with_text", [])
    topic = state.get("topic", "")
    logger.info(f"Summarizing {len(papers)} papers")

    errors: list[str] = []

    # Summarize each paper
    for paper in papers:
        summary = _summarize_single_paper(paper)
        paper["summary"] = summary

    # Generate cross-paper synthesis
    synthesis = _generate_synthesis(papers, topic)

    return {
        "papers_completed": papers,
        "synthesis": synthesis,
        "errors": errors,
        "status": "summarized",
    }
