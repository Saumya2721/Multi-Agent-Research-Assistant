"""Declarative configuration for external MCP servers (this app acts as an MCP Client only)."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
import shlex
from typing import Literal

MCPTransport = Literal["stdio", "streamable_http"]

# Only non-secret runtime basics are inherited by stdio child processes by default
_BASE_SAFE_ENV_KEYS = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")

# Default strict read-only allowlist for GitHub MCP integration (MC2)
GITHUB_MCP_READ_ONLY_TOOLS = frozenset({
    "get_repository",
    "search_repositories",
    "get_file_contents",
})


@dataclass
class MCPServerConfig:
    """Configuration and security policy for a single external MCP server."""

    name: str
    enabled: bool = False
    transport: MCPTransport = "stdio"
    command: str = ""
    args: list[str] = field(default_factory=list)
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    env_allowlist: list[str] = field(default_factory=list)
    env_values: dict[str, str] = field(default_factory=dict)
    tool_allowlist: set[str] = field(default_factory=set)
    read_only_tools: set[str] = field(default_factory=set)
    timeout_seconds: float = 15.0
    rate_limit_per_minute: int = 30
    allowed_domains: set[str] = field(default_factory=set)
    untrusted_output: bool = True


def build_sanitized_env(
    config: MCPServerConfig,
    source_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build a minimal subprocess env dict without leaking unrelated backend secrets."""
    env_src = source_env if source_env is not None else os.environ
    sanitized: dict[str, str] = {}
    for key in _BASE_SAFE_ENV_KEYS:
        val = env_src.get(key)
        if val is not None:
            sanitized[key] = val
    for key in config.env_allowlist:
        val = env_src.get(key)
        if val:
            sanitized[key] = val
    for key, val in config.env_values.items():
        if val:
            sanitized[key] = val
    return sanitized


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "true" if default else "false").strip().lower()
    return raw in ("1", "true", "yes")


def build_github_mcp_config() -> MCPServerConfig:
    """Build GitHub MCP config supporting both stdio (local dev) and streamable_http (deploy)."""
    url = os.getenv("MCP_GITHUB_URL", "").strip()
    raw_transport = os.getenv("MCP_GITHUB_TRANSPORT", "").strip().lower()
    if raw_transport in ("stdio", "streamable_http"):
        transport: MCPTransport = raw_transport  # type: ignore[assignment]
    else:
        transport = "streamable_http" if url else "stdio"

    command = os.getenv("MCP_GITHUB_COMMAND", "npx").strip()
    raw_args = os.getenv("MCP_GITHUB_ARGS", "-y @modelcontextprotocol/server-github").strip()
    args = shlex.split(raw_args) if raw_args else []
    token = os.getenv("GITHUB_TOKEN", "").strip()

    headers: dict[str, str] = {}
    if transport == "streamable_http" and token:
        headers["Authorization"] = f"Bearer {token}"

    env_values: dict[str, str] = {}
    if transport == "stdio" and token:
        env_values["GITHUB_PERSONAL_ACCESS_TOKEN"] = token

    return MCPServerConfig(
        name="github",
        enabled=_env_bool("ENABLE_MCP_GITHUB", False),
        transport=transport,
        command=command,
        args=args,
        url=url,
        headers=headers,
        env_allowlist=["GITHUB_PERSONAL_ACCESS_TOKEN"],
        env_values=env_values,
        tool_allowlist=set(GITHUB_MCP_READ_ONLY_TOOLS),
        read_only_tools=set(GITHUB_MCP_READ_ONLY_TOOLS),
        timeout_seconds=float(os.getenv("MCP_GITHUB_TIMEOUT_SECONDS", "15")),
        rate_limit_per_minute=int(os.getenv("MCP_GITHUB_RATE_LIMIT", "30")),
        allowed_domains={"github.com", "api.github.com"},
        untrusted_output=True,
    )


MANIM_MCP_ALLOWED_TOOLS = frozenset({"render_manim_scene"})


def build_manim_mcp_config() -> MCPServerConfig:
    """Build config for an isolated external Manim MCP Server (streamable_http only)."""
    url = os.getenv("MCP_MANIM_URL", "").strip()
    return MCPServerConfig(
        name="manim",
        enabled=_env_bool("ENABLE_MCP_MANIM", False) and bool(url),
        transport="streamable_http",
        url=url,
        tool_allowlist=set(MANIM_MCP_ALLOWED_TOOLS),
        # Rendering creates a video artifact — requires explicit allow_mutating=True at call site
        read_only_tools=set(),
        timeout_seconds=float(os.getenv("MCP_MANIM_TIMEOUT_SECONDS", "120")),
        rate_limit_per_minute=int(os.getenv("MCP_MANIM_RATE_LIMIT", "6")),
        untrusted_output=True,
    )


def load_default_mcp_servers() -> list[MCPServerConfig]:
    """Return configured external MCP servers (GitHub read-only + optional isolated Manim)."""
    return [build_github_mcp_config(), build_manim_mcp_config()]
