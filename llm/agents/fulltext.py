"""
Full-Text Fetch Agent
Downloads and parses PDFs for papers with open-access links.
Falls back to abstract-only when PDF isn't accessible or extraction is poor.
"""

import hashlib
import io
import ipaddress
import logging
import re
import socket
from urllib.parse import urlparse

import requests
import pypdf

from llm.cache.cache import cache
from llm.core.config import settings
from llm.core.state import ResearchState

logger = logging.getLogger(__name__)

# Cache key schema version for parsed full text
_FULLTEXT_CACHE_VERSION = "v2"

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


def _content_hash(text: str | None) -> str | None:
    if not text:
        return None
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()[:16]


def _extract_text_from_pdf(pdf_bytes: bytes) -> tuple[str, int, int]:
    """Extract text from PDF bytes using pypdf, bounded by max_pdf_pages.
    Returns (text, pages_fetched, total_pages).
    """
    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    total_pages = len(reader.pages)
    pages_to_read = reader.pages[: settings.max_pdf_pages]
    pages: list[str] = []
    for page in pages_to_read:
        text = page.extract_text()
        if text:
            pages.append(text)
    return "\n\n".join(pages), len(pages_to_read), total_pages


def _make_coverage(
    status: str,
    *,
    pages_fetched: int = 0,
    total_pages: int | None = None,
    chars_extracted: int = 0,
    sections_detected: int = 0,
    truncated: bool = False,
    acquisition_error: str | None = None,
    text_for_hash: str | None = None,
) -> dict:
    return {
        "status": status,
        "pages_fetched": pages_fetched,
        "total_pages": total_pages,
        "chars_extracted": chars_extracted,
        "chars_analyzed": None,
        "sections_detected": sections_detected,
        "truncated": truncated,
        "acquisition_error": acquisition_error,
        "content_hash": _content_hash(text_for_hash),
    }


def _fetch_and_parse_pdf(
    pdf_url: str,
    paper_id: str,
    abstract: str = "",
) -> tuple[str | None, dict[str, str] | None, bool, dict]:
    """
    Download PDF and extract text.
    Returns (full_text, sections, abstract_only, source_coverage).
    """
    # Check versioned cache first
    cached = cache.get("parsed_texts", _FULLTEXT_CACHE_VERSION, paper_id)
    if cached is not None and isinstance(cached, dict) and "source_coverage" in cached:
        logger.info(f"Full-text cache hit for paper: {paper_id}")
        return (
            cached.get("full_text"),
            cached.get("sections"),
            cached.get("abstract_only", False),
            cached.get("source_coverage", {}),
        )

    try:
        current_url = pdf_url
        resp = None
        for _hop in range(4):
            if not _is_safe_public_url(current_url):
                msg = f"Blocked unsafe PDF URL: {current_url}"
                logger.warning(f"{msg} ({paper_id})")
                cov = _make_coverage(
                    "abstract_only",
                    chars_extracted=len(abstract),
                    sections_detected=1 if abstract else 0,
                    acquisition_error="unsafe_url_blocked",
                    text_for_hash=abstract,
                )
                return None, None, True, cov

            logger.info(f"Downloading PDF: {current_url}")
            resp = requests.get(
                current_url,
                timeout=settings.request_timeout,
                stream=True,
                allow_redirects=False,
            )
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("Location") or ""
                resp.close()
                if not location or _hop == 3:
                    raise ValueError("Blocked excessive or empty PDF redirect.")
                from urllib.parse import urljoin

                current_url = urljoin(current_url, location)
                continue
            break

        if resp is None:
            raise ValueError("PDF fetch failed without response.")
        resp.raise_for_status()

        # Stream-read up to settings.max_pdf_bytes
        chunks: list[bytes] = []
        downloaded = 0
        byte_truncated = False
        for chunk in resp.iter_content(chunk_size=65536):
            if not chunk:
                continue
            downloaded += len(chunk)
            if downloaded > settings.max_pdf_bytes:
                byte_truncated = True
                logger.warning(f"PDF exceeded {settings.max_pdf_bytes} bytes for {paper_id}; truncating")
                break
            chunks.append(chunk)
        content = b"".join(chunks)

        full_text, pages_fetched, total_pages = _extract_text_from_pdf(content)
        page_truncated = total_pages > pages_fetched
        truncated = byte_truncated or page_truncated

        if len(full_text) < 500 or _is_garbled(full_text):
            logger.warning(f"PDF extraction poor for {paper_id}, marking abstract-only")
            cov = _make_coverage(
                "abstract_only",
                pages_fetched=pages_fetched,
                total_pages=total_pages,
                chars_extracted=len(abstract),
                sections_detected=1 if abstract else 0,
                truncated=truncated,
                acquisition_error="poor_or_garbled_extraction",
                text_for_hash=abstract,
            )
            cache.set(
                "parsed_texts",
                {"full_text": None, "sections": None, "abstract_only": True, "source_coverage": cov},
                _FULLTEXT_CACHE_VERSION,
                paper_id,
            )
            return None, None, True, cov

        sections = _extract_sections(full_text)
        cov_status = "partial_full_text" if truncated else "full_text"
        cov = _make_coverage(
            cov_status,
            pages_fetched=pages_fetched,
            total_pages=total_pages,
            chars_extracted=len(full_text),
            sections_detected=len(sections),
            truncated=truncated,
            acquisition_error="truncated_by_size_or_page_limit" if truncated else None,
            text_for_hash=full_text,
        )

        cache.set(
            "parsed_texts",
            {"full_text": full_text, "sections": sections, "abstract_only": False, "source_coverage": cov},
            _FULLTEXT_CACHE_VERSION,
            paper_id,
        )
        logger.info(
            f"Extracted {len(full_text)} chars ({pages_fetched}/{total_pages} pages), "
            f"{len(sections)} sections [{cov_status}] for {paper_id}"
        )
        return full_text, sections, False, cov

    except Exception as e:
        logger.error(f"PDF fetch/parse failed for {paper_id}: {e}")
        cov = _make_coverage(
            "abstract_only",
            chars_extracted=len(abstract),
            sections_detected=1 if abstract else 0,
            acquisition_error=str(e)[:200],
            text_for_hash=abstract,
        )
        cache.set(
            "parsed_texts",
            {"full_text": None, "sections": None, "abstract_only": True, "source_coverage": cov},
            _FULLTEXT_CACHE_VERSION,
            paper_id,
        )
        return None, None, True, cov


# ── LangGraph Node ────────────────────────────────────────────────────────────


def fetch_fulltext(state: ResearchState) -> dict:
    """LangGraph node: papers → papers_with_text (full text or abstract-only + coverage)."""
    papers = state.get("papers", [])
    logger.info(f"Fetching full text for {len(papers)} papers")

    papers_with_text: list[dict] = []
    errors: list[str] = []

    if not papers:
        return {
            "papers_with_text": [],
            "branch_statuses": {"fulltext": "not_applicable"},
            "errors": errors,
            "status": "fulltext_fetched",
        }

    full_count = 0
    partial_count = 0
    for paper in papers:
        p = dict(paper)  # copy
        pdf_url = p.get("pdf_url")
        abstract = p.get("abstract", "") or ""
        paper_id = p.get("paper_id", p.get("title", "unknown"))

        if pdf_url:
            full_text, sections, abstract_only, coverage = _fetch_and_parse_pdf(
                pdf_url, paper_id, abstract=abstract
            )
            if abstract_only:
                p["full_text"] = abstract
                p["sections"] = {"Abstract": abstract}
                p["abstract_only"] = True
                p["source_coverage"] = coverage
                errors.append(
                    f"Full text unavailable for '{p.get('title', 'Unknown')}' — using abstract only."
                )
            else:
                p["full_text"] = full_text
                p["sections"] = sections
                p["abstract_only"] = False
                p["source_coverage"] = coverage
                if coverage.get("status") == "full_text":
                    full_count += 1
                else:
                    partial_count += 1
        else:
            p["full_text"] = abstract
            p["sections"] = {"Abstract": abstract}
            p["abstract_only"] = True
            p["source_coverage"] = _make_coverage(
                "abstract_only",
                chars_extracted=len(abstract),
                sections_detected=1 if abstract else 0,
                acquisition_error="no_pdf_url",
                text_for_hash=abstract,
            )
            errors.append(f"No PDF link for '{p.get('title', 'Unknown')}' — using abstract only.")

        papers_with_text.append(p)

    if full_count == len(papers):
        branch_status = "completed"
    elif full_count == 0 and partial_count == 0:
        branch_status = "partial"
    else:
        branch_status = "partial" if (full_count + partial_count) < len(papers) or partial_count > 0 else "completed"

    return {
        "papers_with_text": papers_with_text,
        "branch_statuses": {"fulltext": branch_status},
        "errors": errors,
        "status": "fulltext_fetched",
    }
