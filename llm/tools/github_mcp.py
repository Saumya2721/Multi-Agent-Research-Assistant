"""Read-only GitHub MCP integration helper (MC2) with clean fallback to direct REST."""

from __future__ import annotations

import json
import logging
from typing import Any

from llm.tools.mcp_client import MCPClientManager, create_default_mcp_manager

logger = logging.getLogger(__name__)

_MAX_README_CHARS = 6000


def _split_repo(repo: str) -> tuple[str, str] | None:
    parts = [p.strip() for p in (repo or "").strip("/").split("/") if p.strip()]
    if len(parts) < 2:
        return None
    return parts[0], parts[1]


def _parse_json_maybe(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    # Strip untrusted boundary markers if wrapped by ToolPolicyRegistry
    if "<<<UNTRUSTED_DATA" in text:
        lines = text.splitlines()
        if len(lines) >= 3:
            text = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def enrich_repo_via_github_mcp(
    repo: str,
    user_id: str = "system",
    manager: MCPClientManager | None = None,
) -> dict[str, Any] | None:
    """Fetch read-only repository metadata via the GitHub MCP server.

    Returns normalized metadata dict (`stars`, `language`, `archived`, `license`,
    `description`, `pushed_at`, `via="github_mcp"`) or None when disabled/unavailable.
    """
    parsed = _split_repo(repo)
    if not parsed:
        return None
    owner, name = parsed
    mgr = manager if manager is not None else create_default_mcp_manager()
    if not mgr.is_enabled("github"):
        return None

    try:
        res = mgr.call_tool(
            server_name="github",
            tool_name="get_repository",
            args={"owner": owner, "repo": name},
            user_id=user_id,
        )
        data = _parse_json_maybe(res.get("data"))
        if not data:
            return None
        lic = data.get("license")
        license_name = lic.get("spdx_id") if isinstance(lic, dict) else (str(lic) if lic else None)
        return {
            "stars": int(data.get("stargazers_count") or data.get("stars") or 0),
            "language": data.get("language"),
            "archived": bool(data.get("archived", False)),
            "license": license_name,
            "description": str(data.get("description") or "")[:200],
            "pushed_at": data.get("pushed_at"),
            "repo_exists": True,
            "via": "github_mcp",
        }
    except Exception as exc:
        logger.debug("GitHub MCP enrichment skipped for %s (will fall back): %s", repo, exc)
        return None


def fetch_readme_via_github_mcp(
    repo: str,
    user_id: str,
    manager: MCPClientManager | None = None,
    max_chars: int = _MAX_README_CHARS,
) -> str | None:
    """Fetch a bounded, untrusted-delimited README snippet via GitHub MCP (read-only)."""
    parsed = _split_repo(repo)
    if not parsed:
        return None
    owner, name = parsed
    mgr = manager if manager is not None else create_default_mcp_manager()
    if not mgr.is_enabled("github"):
        return None

    try:
        res = mgr.call_tool(
            server_name="github",
            tool_name="get_file_contents",
            args={"owner": owner, "repo": name, "path": "README.md"},
            user_id=user_id,
        )
        raw = str(res.get("data") or "")
        return raw[:max_chars] if raw else None
    except Exception as exc:
        logger.debug("GitHub MCP README fetch skipped for %s: %s", repo, exc)
        return None
