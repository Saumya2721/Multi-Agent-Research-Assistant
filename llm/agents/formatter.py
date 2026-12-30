"""
Citation / Formatter Agent
Generates APA citation strings and assembles the final structured output.
"""

import logging

from llm.core.config import settings
from llm.core.state import ResearchState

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

    # Source badge & coverage disclosure
    source_badge = f"[{paper.get('source', 'unknown').upper()}]"
    coverage = paper.get("source_coverage") or {}
    cov_status = coverage.get("status") or ("abstract_only" if abstract_only else "full_text")
    coverage_labels = {
        "abstract_only": " *(abstract-only)*",
        "partial_full_text": " *(partial full text)*",
        "full_text": "",
    }
    availability = coverage_labels.get(cov_status, " *(abstract-only)*" if abstract_only else "")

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

    claims = paper.get("claims") or []
    if claims:
        lines.append("   - **Verified Claims**:")
        for c in claims:
            vstat = c.get("verification_status", "needs_review")
            rel = c.get("support_relation", "")
            scope = c.get("scope", "")
            suffix = f" [{vstat}" + (f" / {rel}" if rel else "") + (f", scope: {scope}" if scope else "") + "]"
            lines.append(f"     - {c.get('claim_text', '')}{suffix}")
            if c.get("rationale"):
                lines.append(f"       - *Rationale:* {c['rationale']}")

    lines.append(f"   - **Citation**: {citation}")
    lines.append("")

    return "\n".join(lines)


def _format_structured_synthesis(synthesis: str, structured: dict | None) -> list[str]:
    """Render structured synthesis sections with clean fallback to plain synthesis."""
    lines = ["### Synthesis", synthesis, ""]
    if not structured:
        return lines

    if structured.get("evidence_summary") and structured.get("evidence_summary") != synthesis:
        lines.extend(["#### Evidence Summary", structured["evidence_summary"], ""])
    if structured.get("interpretation"):
        lines.extend(["#### Interpretation *(model synthesis — not direct quote)*", structured["interpretation"], ""])
    if structured.get("disagreements"):
        lines.append("#### Disagreements & Contradictions")
        for item in structured["disagreements"]:
            lines.append(f"- {item}")
        lines.append("")
    if structured.get("limitations"):
        lines.append("#### Limitations")
        for item in structured["limitations"]:
            lines.append(f"- {item}")
        lines.append("")
    if structured.get("research_gaps"):
        lines.append("#### Open Questions & Scoped Research Gaps")
        for item in structured["research_gaps"]:
            lines.append(f"- {item}")
        lines.append("")
    if structured.get("learning_roadmap"):
        lines.append("#### Where to Start")
        for step in structured["learning_roadmap"]:
            lines.append(f"- {step}")
        lines.append("")
    if structured.get("glossary"):
        lines.append("#### Key Terms Glossary")
        for item in structured["glossary"]:
            if isinstance(item, dict) and item.get("term"):
                lines.append(f"- **{item['term']}**: {item.get('definition', '')}")
        lines.append("")
    if structured.get("search_scope_note"):
        lines.append(f"*Search scope:* {structured['search_scope_note']}")
        lines.append("")
    return lines


# ── LangGraph Node ────────────────────────────────────────────────────────────


def format_output(state: ResearchState) -> dict:
    """LangGraph node: assembles the final structured markdown output."""
    topic = state.get("topic", "Unknown topic")
    synthesis = state.get("synthesis", "")
    structured_synthesis = state.get("structured_synthesis")
    branch_statuses = state.get("branch_statuses") or {}
    claim_summary = state.get("claim_verification_summary") or {}
    papers = state.get("papers_completed", [])
    errors = state.get("errors", [])

    logger.info(f"Formatting output for {len(papers)} papers")

    # Generate citation strings
    for paper in papers:
        paper["citation_string"] = _generate_apa_citation(paper)

    # Source coverage counts
    cov_counts = {"full_text": 0, "partial_full_text": 0, "abstract_only": 0}
    for p in papers:
        st = (p.get("source_coverage") or {}).get("status") or (
            "abstract_only" if p.get("abstract_only", True) else "full_text"
        )
        cov_counts[st] = cov_counts.get(st, 0) + 1

    # Assemble output
    output_lines = [
        f"## Topic: {topic}",
        "",
        f"*Source coverage:* {cov_counts['full_text']} full text, "
        f"{cov_counts['partial_full_text']} partial full text, "
        f"{cov_counts['abstract_only']} abstract-only",
        "",
    ]

    output_lines.extend(_format_structured_synthesis(synthesis, structured_synthesis))

    if claim_summary.get("total", 0) > 0:
        output_lines.append(
            f"*Claims verified:* {claim_summary.get('total', 0)} total — "
            f"{claim_summary.get('supported', 0)} supported, "
            f"{claim_summary.get('partially_supported', 0)} partially supported, "
            f"{claim_summary.get('contradicted', 0)} contradicted, "
            f"{claim_summary.get('insufficient_evidence', 0)} insufficient evidence, "
            f"{claim_summary.get('needs_review', 0)} needs review"
        )
        output_lines.append("")

    output_lines.extend(["### Papers", ""])

    for i, paper in enumerate(papers, 1):
        output_lines.append(_format_paper_card(paper, i))

    # Reference list
    output_lines.append("### References")
    output_lines.append("")
    for paper in papers:
        output_lines.append(f"- {paper.get('citation_string', 'N/A')}")
    output_lines.append("")

    if branch_statuses:
        status_pairs = ", ".join(f"{k}={v}" for k, v in sorted(branch_statuses.items()))
        output_lines.append(f"*Pipeline statuses:* {status_pairs}")
        output_lines.append("")

    # Error notes (if any)
    if errors:
        output_lines.append("---")
        output_lines.append("*Notes:*")
        for err in errors:
            output_lines.append(f"- ⚠️ {err}")

    formatted = "\n".join(output_lines)
    logger.info(f"Final output: {len(formatted)} chars")

    return {
        "formatted_output": formatted,
        "papers_completed": papers,
        "status": "complete",
    }
