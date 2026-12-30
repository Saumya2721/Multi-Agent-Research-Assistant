"""Policy-bounded MCP Client runtime (supports stdio & streamable_http transports).

This module allows the research assistant to act strictly as an MCP CLIENT:
1. Connects lazily to explicitly enabled external MCP servers.
2. Strips all unrelated app secrets from stdio subprocess environments.
3. Filters discovered tools strictly through `config.tool_allowlist`.
4. Registers approved tools into `ToolPolicyRegistry` (read-only default, schema
   validation, per-user rate limits, bounded timeouts, untrusted-data wrapper).
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
import time
from typing import Any, Callable

from llm.tools.mcp_config import MCPServerConfig, build_sanitized_env, load_default_mcp_servers
from llm.tools.policy import ToolPolicyError, ToolPolicyRegistry, ToolSpec

logger = logging.getLogger(__name__)


def _extract_schema_keys(input_schema: dict[str, Any] | None) -> tuple[set[str], set[str]]:
    if not isinstance(input_schema, dict):
        return set(), set()
    props = input_schema.get("properties")
    allowed = set(props.keys()) if isinstance(props, dict) else set()
    req_raw = input_schema.get("required")
    required = {str(k) for k in req_raw if isinstance(k, str)} if isinstance(req_raw, list) else set()
    return allowed, required


def _normalize_call_result(result: Any) -> str | dict[str, Any]:
    """Convert an MCP CallToolResult (or plain mock return) into clean text/JSON."""
    if isinstance(result, (str, dict)):
        return result
    content = getattr(result, "content", None)
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            text = getattr(item, "text", None)
            if isinstance(text, str):
                parts.append(text)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        if parts:
            return "\n".join(parts)
    return str(result)


@asynccontextmanager
async def _default_open_session(config: MCPServerConfig):
    """Open an official MCP ClientSession over stdio or streamable_http."""
    from mcp import ClientSession

    if config.transport == "stdio":
        if not config.command:
            raise RuntimeError(f"MCP server '{config.name}' uses stdio but command is empty.")
        from mcp.client.stdio import StdioServerParameters, stdio_client

        params = StdioServerParameters(
            command=config.command,
            args=list(config.args),
            env=build_sanitized_env(config),
        )
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session
        return

    if config.transport == "streamable_http":
        if not config.url:
            raise RuntimeError(f"MCP server '{config.name}' uses streamable_http but url is empty.")
        from mcp.client.streamable_http import streamablehttp_client

        async with streamablehttp_client(config.url, headers=config.headers or None) as streams:
            read_stream, write_stream = streams[0], streams[1]
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session
        return

    raise RuntimeError(f"Unsupported MCP transport: {config.transport}")


def _run_coro_sync(coro):
    """Execute an async MCP coroutine safely from sync pipeline/worker code."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # If already inside an event loop, run in a dedicated worker thread
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(coro)).result()


class MCPClientManager:
    """Manages external MCP server discovery, policy registration, invocation, and health."""

    def __init__(
        self,
        servers: list[MCPServerConfig] | None = None,
        policy: ToolPolicyRegistry | None = None,
        session_opener: Callable[[MCPServerConfig], Any] | None = None,
    ) -> None:
        configs = servers if servers is not None else load_default_mcp_servers()
        self.configs: dict[str, MCPServerConfig] = {cfg.name: cfg for cfg in configs}
        self.policy = policy or ToolPolicyRegistry()
        self._session_opener = session_opener or _default_open_session
        self._registered: dict[str, list[str]] = {}
        self._last_error: dict[str, str | None] = {}
        self._last_latency_ms: dict[str, int | None] = {}

    def get_config(self, server_name: str) -> MCPServerConfig | None:
        return self.configs.get(server_name)

    def is_enabled(self, server_name: str) -> bool:
        cfg = self.configs.get(server_name)
        return bool(cfg and cfg.enabled)

    def _make_remote_handler(self, cfg: MCPServerConfig, raw_tool_name: str):
        def _handler(args: dict[str, Any]) -> str | dict[str, Any]:
            t0 = time.monotonic()

            async def _invoke():
                async with self._session_opener(cfg) as session:
                    return await asyncio.wait_for(
                        session.call_tool(raw_tool_name, args),
                        timeout=cfg.timeout_seconds,
                    )

            try:
                raw_res = _run_coro_sync(_invoke())
                self._last_error[cfg.name] = None
                self._last_latency_ms[cfg.name] = int((time.monotonic() - t0) * 1000)
                return _normalize_call_result(raw_res)
            except Exception as exc:
                self._last_error[cfg.name] = str(exc)[:300]
                self._last_latency_ms[cfg.name] = int((time.monotonic() - t0) * 1000)
                raise RuntimeError(f"MCP call '{cfg.name}.{raw_tool_name}' failed: {exc}") from exc

        return _handler

    def discover_and_register(self, server_name: str) -> list[str]:
        """Connect to one enabled server, filter tools by allowlist, register in ToolPolicyRegistry."""
        cfg = self.configs.get(server_name)
        if cfg is None or not cfg.enabled:
            self._registered[server_name] = []
            return []

        t0 = time.monotonic()

        async def _list():
            async with self._session_opener(cfg) as session:
                return await asyncio.wait_for(
                    session.list_tools(),
                    timeout=cfg.timeout_seconds,
                )

        try:
            listed = _run_coro_sync(_list())
            tools = getattr(listed, "tools", None) or listed or []
            registered_names: list[str] = []
            for tool in tools:
                raw_name = getattr(tool, "name", None) or (tool.get("name") if isinstance(tool, dict) else None)
                if not raw_name or raw_name not in cfg.tool_allowlist:
                    continue
                schema = getattr(tool, "inputSchema", None) or (
                    tool.get("inputSchema") if isinstance(tool, dict) else None
                )
                allowed_keys, required_keys = _extract_schema_keys(schema)
                qualified = f"{cfg.name}.{raw_name}"
                self.policy.register(
                    ToolSpec(
                        name=qualified,
                        handler=self._make_remote_handler(cfg, raw_name),
                        allowed_keys=allowed_keys,
                        required_keys=required_keys,
                        read_only=(raw_name in cfg.read_only_tools),
                        timeout_seconds=cfg.timeout_seconds,
                        rate_limit_per_minute=cfg.rate_limit_per_minute,
                        allowed_domains=set(cfg.allowed_domains),
                        untrusted_output=cfg.untrusted_output,
                    )
                )
                registered_names.append(qualified)

            self._registered[cfg.name] = sorted(registered_names)
            self._last_error[cfg.name] = None
            self._last_latency_ms[cfg.name] = int((time.monotonic() - t0) * 1000)
            logger.info("MCP server '%s' registered %s tool(s): %s", cfg.name, len(registered_names), registered_names)
            return sorted(registered_names)
        except Exception as exc:
            self._registered[cfg.name] = []
            self._last_error[cfg.name] = str(exc)[:300]
            self._last_latency_ms[cfg.name] = int((time.monotonic() - t0) * 1000)
            logger.warning("MCP discovery failed for '%s': %s", cfg.name, exc)
            return []

    def call_tool(
        self,
        server_name: str,
        tool_name: str,
        args: dict[str, Any],
        user_id: str,
        allow_mutating: bool = False,
    ) -> dict[str, Any]:
        """Invoke an allowlisted MCP tool through ToolPolicyRegistry (auto-discovers lazily)."""
        cfg = self.configs.get(server_name)
        if cfg is None or not cfg.enabled:
            raise ToolPolicyError(f"MCP server '{server_name}' is not enabled.")
        qualified = f"{server_name}.{tool_name}"
        if qualified not in self.policy.list_tools():
            self.discover_and_register(server_name)
        if qualified not in self.policy.list_tools():
            raise ToolPolicyError(f"MCP tool '{qualified}' is not available or not allowlisted.")
        return self.policy.invoke(qualified, args=args, user_id=user_id, allow_mutating=allow_mutating)

    def status(self) -> list[dict[str, Any]]:
        """Return non-secret diagnostics for every configured MCP server."""
        rows: list[dict[str, Any]] = []
        for name, cfg in sorted(self.configs.items()):
            rows.append({
                "name": name,
                "enabled": cfg.enabled,
                "transport": cfg.transport,
                "configured": bool(cfg.url if cfg.transport == "streamable_http" else cfg.command),
                "allowed_tools": sorted(cfg.tool_allowlist),
                "registered_tools": list(self._registered.get(name, [])),
                "last_error": self._last_error.get(name),
                "last_latency_ms": self._last_latency_ms.get(name),
            })
        return rows


def create_default_mcp_manager() -> MCPClientManager:
    """Create a default MCPClientManager from current environment configuration."""
    return MCPClientManager()
