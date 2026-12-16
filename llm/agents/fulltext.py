"""
Full-Text Fetch Agent
Downloads and parses PDFs for papers with open-access links.
Falls back to abstract-only when PDF isn't accessible or extraction is poor.
"""

import io
import ipaddress
import logging
import re
import socket
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import requests
import pypdf

from llm.cache.cache import cache
from llm.core.config import settings
from llm.core.state import ResearchState

logger = logging.getLogger(__name__)

# ── Section detection ─────────────────────────────────────────────────────────

# Common section headers in academic papers
SECTION_PATTERNS = [
    r"(?:^|\n)\s*(Abstract)\s*[\n:]",
    r"(?:^|\n)\s*(\d+\.?\s*Introduction)\s*\n",
    r"(?:^|\n)\s*(\d+\.?\s*Related\s+Work)\s*\n",
    r"(?:^|\n)\s*(\d+\.?\s*Background)\s*\n",
    r"(?:^|\n)\s*(\d+\.?\s*Method(?:ology|s)?)\s*\n",
    r"(?:^|\n)\s*(\d+\.?\s*(?:Proposed\s+)?(?:Approach|Framework|Model|System))\s*\n",
    r"(?:^|\n)\s*(\d+\.?\s*Experiment(?:s|al)?(?:\s+(?:Setup|Results))?)\s*\n",
    r"(?:^|\n)\s*(\d+\.?\s*Results?\s*(?:and\s+)?(?:Discussion)?)\s*\n",
    r"(?:^|\n)\s*(\d+\.?\s*Discussion)\s*\n",
    r"(?:^|\n)\s*(\d+\.?\s*Conclusion(?:s)?)\s*\n",
    r"(?:^|\n)\s*(\d+\.?\s*Limitations?)\s*\n",
    r"(?:^|\n)\s*(References|Bibliography)\s*\n",
]


def _extract_sections(text: str) -> dict[str, str]:
    """Attempt to split full text into sections by detecting headers."""
    sections: dict[str, str] = {}
    boundaries: list[tuple[int, str]] = []

    for pattern in SECTION_PATTERNS:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            header = m.group(1).strip()
            boundaries.append((m.start(), header))

    if not boundaries:
        # No sections detected — return entire text as "Full Text"
        return {"Full Text": text}

    # Sort by position
    boundaries.sort(key=lambda x: x[0])

    for i, (pos, header) in enumerate(boundaries):
        if i + 1 < len(boundaries):
            end = boundaries[i + 1][0]
        else:
            end = len(text)
        section_text = text[pos:end].strip()
        # Remove the header line itself
        lines = section_text.split("\n", 1)
        content = lines[1].strip() if len(lines) > 1 else section_text
        sections[header] = content

    return sections


def _is_garbled(text: str) -> bool:
    """Check if extracted text looks garbled (high non-printable ratio)."""
    if not text:
        return True
    printable = sum(1 for c in text if c.isprintable() or c in "\n\r\t ")
    return (printable / len(text)) < 0.85


def _is_safe_public_url(url: str) -> bool:
    """Block non-HTTP(S) schemes and private/loopback/link-local IPs (SSRF guard)."""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("https", "http") or not parsed.hostname:
            return False
        infos = socket.getaddrinfo(parsed.hostname, None)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True
    except Exception:
        return False


def _extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """Extract text from PDF bytes using pypdf, bounded by max_pdf_pages."""
    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    pages: list[str] = []
    for page in reader.pages[: settings.max_pdf_pages]:
        text = page.extract_text()
        if text:
            pages.append(text)
    return "\n\n".join(pages)


def _fetch_and_parse_pdf(pdf_url: str, paper_id: str) -> tuple[str | None, dict[str, str] | None, bool]:
    """
    Download PDF and extract text.
    Returns (full_text, sections, abstract_only).
    """
    # Check cache first
    cached = cache.get("parsed_texts", paper_id)
    if cached is not None:
        logger.info(f"Full-text cache hit for paper: {paper_id}")
        return cached.get("full_text"), cached.get("sections"), cached.get("abstract_only", False)

    try:
        if not _is_safe_public_url(pdf_url):
            logger.warning(f"Blocked unsafe PDF URL for {paper_id}: {pdf_url}")
            return None, None, True

        logger.info(f"Downloading PDF: {pdf_url}")
        resp = requests.get(pdf_url, timeout=settings.request_timeout, stream=True)
        resp.raise_for_status()

        # Stream-read up to settings.max_pdf_bytes
        chunks: list[bytes] = []
        downloaded = 0
        for chunk in resp.iter_content(chunk_size=65536):
            if not chunk:
                continue
            downloaded += len(chunk)
            if downloaded > settings.max_pdf_bytes:
                logger.warning(f"PDF exceeded {settings.max_pdf_bytes} bytes for {paper_id}; truncating")
                break
            chunks.append(chunk)
        content = b"".join(chunks)

        full_text = _extract_text_from_pdf(content)

        if len(full_text) < 500 or _is_garbled(full_text):
            logger.warning(f"PDF extraction poor for {paper_id}, marking abstract-only")
            cache.set("parsed_texts", {"full_text": None, "sections": None, "abstract_only": True}, paper_id)
            return None, None, True

        sections = _extract_sections(full_text)

        cache.set("parsed_texts", {"full_text": full_text, "sections": sections, "abstract_only": False}, paper_id)
        logger.info(f"Extracted {len(full_text)} chars, {len(sections)} sections for {paper_id}")
        return full_text, sections, False

    except Exception as e:
        logger.error(f"PDF fetch/parse failed for {paper_id}: {e}")
        cache.set("parsed_texts", {"full_text": None, "sections": None, "abstract_only": True}, paper_id)
        return None, None, True


# ── LangGraph Node ────────────────────────────────────────────────────────────


def fetch_fulltext(state: ResearchState) -> dict:
    """LangGraph node: papers → papers_with_text (full text or abstract-only)."""
    papers = state.get("papers", [])
    logger.info(f"Fetching full text for {len(papers)} papers")

    papers_with_text: list[dict] = []
    errors: list[str] = []

    for paper in papers:
        p = dict(paper)  # copy
        pdf_url = p.get("pdf_url")
        paper_id = p.get("paper_id", p.get("title", "unknown"))

        if pdf_url:
            full_text, sections, abstract_only = _fetch_and_parse_pdf(pdf_url, paper_id)
            if abstract_only:
                p["full_text"] = p.get("abstract", "")
                p["sections"] = {"Abstract": p.get("abstract", "")}
                p["abstract_only"] = True
                errors.append(f"Full text unavailable for '{p.get('title', 'Unknown')}' — using abstract only.")
            else:
                p["full_text"] = full_text
                p["sections"] = sections
                p["abstract_only"] = False
        else:
            p["full_text"] = p.get("abstract", "")
            p["sections"] = {"Abstract": p.get("abstract", "")}
            p["abstract_only"] = True
            errors.append(f"No PDF link for '{p.get('title', 'Unknown')}' — using abstract only.")

        papers_with_text.append(p)

    return {
        "papers_with_text": papers_with_text,
        "errors": errors,
        "status": "fulltext_fetched",
    }
