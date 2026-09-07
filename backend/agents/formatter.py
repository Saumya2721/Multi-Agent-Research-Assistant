"""
Citation / Formatter Agent
Generates APA citation strings and assembles the final structured output.
"""

import logging

from backend.config import settings
from backend.state import ResearchState

logger = logging.getLogger(__name__)


def _format_authors_apa(authors: list[str]) -> str:
    """Format author list in APA style."""
    if not authors:
        return "Unknown Author"

    if len(authors) == 1:
        return _last_first(authors[0])

    if len(authors) == 2:
        return f"{_last_first(authors[0])}, & {_last_first(authors[1])}"

    if len(authors) <= 7:
        formatted = ", ".join(_last_first(a) for a in authors[:-1])
        return f"{formatted}, & {_last_first(authors[-1])}"

    # 8+ authors: first 6 ... last
    formatted = ", ".join(_last_first(a) for a in authors[:6])
    return f"{formatted}, ... {_last_first(authors[-1])}"


def _last_first(name: str) -> str:
    """Convert 'First Last' to 'Last, F.' format."""
    parts = name.strip().split()
    if len(parts) < 2:
        return name.strip()
    last = parts[-1]
    initials = " ".join(f"{p[0]}." for p in parts[:-1] if p)
    return f"{last}, {initials}"


def _generate_apa_citation(paper: dict) -> str:
    """Generate an APA-style citation string for a paper."""
    authors_str = _format_authors_apa(paper.get("authors", []))
    year = paper.get("year", "n.d.")
    title = paper.get("title", "Untitled")
    venue = paper.get("venue", "")
    url = paper.get("url", "")
    doi = paper.get("doi")

    citation = f"{authors_str} ({year}). {title}."
    if venue:
        citation += f" *{venue}*."
    if doi:
        citation += f" https://doi.org/{doi}"
    elif url:
        citation += f" {url}"

    return citation


def _format_paper_card(paper: dict, index: int) -> str:
    """Format a single paper as a markdown card."""
    title = paper.get("title", "Untitled")
    authors = ", ".join(paper.get("authors", ["Unknown"])[:3])
    if len(paper.get("authors", [])) > 3:
        authors += " et al."
    year = paper.get("year", "n.d.")
    url = paper.get("url", "#")
    abstract_only = paper.get("abstract_only", True)
    summary = paper.get("summary", {})
    quotes = paper.get("quotes", [])
    citation = paper.get("citation_string", "")

    # Source badge
    source_badge = f"[{paper.get('source', 'unknown').upper()}]"
    availability = " *(abstract-only)*" if abstract_only else ""

    lines = [
        f"{index}. **{title}** ({authors}, {year}) — [link]({url}) {source_badge}{availability}",
        f"   - **TL;DR**: {summary.get('tldr', 'N/A')}",
        f"   - **Problem**: {summary.get('problem', 'N/A')}",
        f"   - **Method**: {summary.get('method', 'N/A')}",
        f"   - **Findings**: {summary.get('findings', 'N/A')}",
        f"   - **Limitations**: {summary.get('limitations', 'N/A')}",
        f"   - **Quotes**:",
    ]

    for q in quotes:
        if "note" in q:
            lines.append(f'     - *{q["note"]}*')
        else:
            section = q.get("section", "Unknown section")
            position = q.get("page_or_position", "")
            loc = f"{section}"
            if position:
                loc += f" / {position}"
            lines.append(f'     - "{q.get("quote", "")}" ({loc})')

    lines.append(f"   - **Citation**: {citation}")
    lines.append("")

    return "\n".join(lines)


# ── LangGraph Node ────────────────────────────────────────────────────────────


def format_output(state: ResearchState) -> dict:
    """LangGraph node: assembles the final structured markdown output."""
    topic = state.get("topic", "Unknown topic")
    synthesis = state.get("synthesis", "")
    papers = state.get("papers_completed", [])
    errors = state.get("errors", [])

    logger.info(f"Formatting output for {len(papers)} papers")

    # Generate citation strings
    for paper in papers:
        paper["citation_string"] = _generate_apa_citation(paper)

    # Assemble output
    output_lines = [
        f"## Topic: {topic}",
        "",
        "### Synthesis",
        synthesis,
        "",
        "### Papers",
        "",
    ]

    for i, paper in enumerate(papers, 1):
        output_lines.append(_format_paper_card(paper, i))

    # Reference list
    output_lines.append("### References")
    output_lines.append("")
    for paper in papers:
        output_lines.append(f"- {paper.get('citation_string', 'N/A')}")
    output_lines.append("")

    # Error notes (if any)
    if errors:
        output_lines.append("---")
        output_lines.append("*Notes:*")
        for err in errors:
            output_lines.append(f"- ⚠️ {err}")

    formatted = "\n".join(output_lines)
    logger.info(f"Final output: {len(formatted)} chars")

    # Cache the fully processed result
    from backend.cache.cache import cache
    cache.set("papers", papers, topic)

    return {
        "formatted_output": formatted,
        "papers_completed": papers,
        "status": "complete",
    }
