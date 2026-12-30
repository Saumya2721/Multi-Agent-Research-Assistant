"""Optional isolated Manim MCP client hook (MC3) for sandboxed MP4 rendering.

Never executes Manim code inside FastAPI or the Redis worker. Requires an external
resource-limited Manim MCP server over streamable_http (`ENABLE_MCP_MANIM=true`).
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Any

from llm.tools.mcp_client import MCPClientManager, create_default_mcp_manager

logger = logging.getLogger(__name__)


def is_manim_mcp_enabled(manager: MCPClientManager | None = None) -> bool:
    mgr = manager if manager is not None else create_default_mcp_manager()
    return mgr.is_enabled("manim")


def render_via_manim_mcp(
    *,
    code: str,
    scene_class: str,
    user_id: str,
    quality: str = "low",
    manager: MCPClientManager | None = None,
) -> dict[str, Any]:
    """Dispatch an AST-validated Manim script to the external isolated Manim MCP server.

    Returns:
        {"status": "ready", "video_bytes": bytes | None, "video_url": str | None}
        or {"status": "unavailable" | "failed", "error": str}
    """
    mgr = manager if manager is not None else create_default_mcp_manager()
    if not mgr.is_enabled("manim"):
        return {
            "status": "unavailable",
            "error": "Manim MCP rendering is disabled. Set ENABLE_MCP_MANIM=true and MCP_MANIM_URL to enable server-side video rendering.",
        }

    try:
        res = mgr.call_tool(
            server_name="manim",
            tool_name="render_manim_scene",
            args={
                "code": code,
                "scene_class": scene_class,
                "quality": quality if quality in ("low", "medium", "high") else "low",
            },
            user_id=user_id,
            allow_mutating=True,
        )
        raw = res.get("data")
        if isinstance(raw, str):
            text = raw.strip()
            if "<<<UNTRUSTED_DATA" in text:
                lines = text.splitlines()
                if len(lines) >= 3:
                    text = "\n".join(lines[1:-1]).strip()
            try:
                raw = json.loads(text)
            except Exception:
                return {"status": "failed", "error": "Unexpected non-JSON response from Manim MCP server."}
        if not isinstance(raw, dict):
            return {"status": "failed", "error": "Invalid response payload from Manim MCP server."}

        video_b64 = raw.get("video_base64")
        video_bytes = base64.b64decode(video_b64) if isinstance(video_b64, str) and video_b64 else None
        video_url = str(raw.get("video_url")) if raw.get("video_url") else None
        if not video_bytes and not video_url:
            return {"status": "failed", "error": str(raw.get("error") or "Manim MCP returned no video output.")}
        return {"status": "ready", "video_bytes": video_bytes, "video_url": video_url}
    except Exception as exc:
        logger.warning("Manim MCP render failed: %s", exc)
        return {"status": "failed", "error": str(exc)[:300]}
