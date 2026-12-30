"""Extract and optionally enrich linked code repositories from paper text/abstracts.

IMPORTANT: Repo existence is NEVER treated as proof of reproducibility. Every link is
labeled explicitly as `author_linked` (stated near code-availability wording) or `inferred`.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import requests

from llm.core.config import settings

logger = logging.getLogger(__name__)

_REPO_URL_RE = re.compile(
    r"https?://(?:www\.)?(github\.com|gitlab\.com|huggingface\.co)/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)

_AUTHOR_CUE_RE = re.compile(
    r"(our code|code is available|implementation|repository|source code|official repo|available at|released at)",
    re.IGNORECASE,
)

_IGNORE_PATHS = {"topics", "explore", "features", "pricing", "about", "orgs", "users", "settings"}


def _clean_repo_path(raw: str) -> str | None:
    path = raw.rstrip(".,;:!?)\"'").removesuffix(".git")
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2:
        return None
    if parts[0].lower() in _IGNORE_PATHS:
        return None
    return f"{parts[0]}/{parts[1]}"


def extract_code_links(paper: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract deduplicated code repository links from a paper's abstract and full text."""
    text = f"{paper.get('abstract') or ''}\n{(paper.get('full_text') or '')[:12000]}"
    if not text.strip():
        return []

    seen: set[str] = set()
    links: list[dict[str, Any]] = []
    for match in _REPO_URL_RE.finditer(text):
        host = match.group(1).lower()
        repo_path = _clean_repo_path(match.group(2))
        if not repo_path:
            continue
        norm_url = f"https://{host}/{repo_path}"
        key = norm_url.lower()
        if key in seen:
            continue
        seen.add(key)

        # Check only the local clause/sentence immediately preceding the URL
        sent_start = max(
            text.rfind(".", 0, match.start()) + 1,
            text.rfind("\n", 0, match.start()) + 1,
            max(0, match.start() - 80),
        )
        sent_end = min(len(text), match.end() + 25)
        window = text[sent_start:sent_end]
        link_type = "author_linked" if _AUTHOR_CUE_RE.search(window) else "inferred"

        links.append(
            {
                "url": norm_url,
                "host": host,
                "repo": repo_path,
                "label": link_type,
                "verified_reproducible": False,
            }
        )
    return links[:5]


def _lookup_github_meta(repo: str) -> dict[str, Any] | None:
    headers = {"Accept": "application/vnd.github+json"}
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    try:
        resp = requests.get(
            f"https://api.github.com/repos/{repo}",
            headers=headers,
            timeout=min(10, settings.request_timeout),
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        return {
            "stars": int(data.get("stargazers_count") or 0),
            "language": data.get("language"),
            "archived": bool(data.get("archived", False)),
            "description": (data.get("description") or "")[:200],
        }
    except Exception as exc:
        logger.debug("GitHub metadata lookup skipped for %s: %s", repo, exc)
        return None


def enrich_papers_with_code_links(
    papers: list[dict[str, Any]],
    verify_remote: bool | None = None,
    user_id: str = "system",
) -> list[dict[str, Any]]:
    """Attach `code_links` to each paper dict in place.

    Prefers the read-only GitHub MCP client when `ENABLE_MCP_GITHUB=true`, and
    falls back cleanly to direct GitHub REST metadata lookup when configured.
    """
    from llm.tools.github_mcp import enrich_repo_via_github_mcp

    do_remote = settings.enable_github_lookup if verify_remote is None else verify_remote
    for paper in papers:
        links = extract_code_links(paper)
        for link in links:
            if link["host"] != "github.com":
                continue
            meta = enrich_repo_via_github_mcp(link["repo"], user_id=user_id)
            if meta:
                link.update(meta)
                continue
            if do_remote:
                rest_meta = _lookup_github_meta(link["repo"])
                if rest_meta:
                    link.update(rest_meta)
                    link["repo_exists"] = True
                    link["via"] = "github_rest"
        paper["code_links"] = links
    return papers
