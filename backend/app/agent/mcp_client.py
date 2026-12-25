"""Bridge allowing the Genie LangGraph agent to invoke the exact 8 registered MCP tools.

All tool executions run through the official MCPServer instance with the caller's
user_id set in the per-request ContextVar — enforcing identical schemas and guardrails
as external MCP clients connecting over /mcp.
"""
from __future__ import annotations

import json
from typing import Any

from app.mcp_server.auth import reset_mcp_user_context, set_mcp_user_context
from app.mcp_server.server import mcp

REQUIRED_TOOL_NAMES = (
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
)


async def list_mcp_tool_definitions() -> list[dict[str, Any]]:
    """Return tool schemas directly from the registered MCP server."""
    tools = await mcp.list_tools()
    defs: list[dict[str, Any]] = []
    for t in tools:
        schema = getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or getattr(t, "parameters", {})
        defs.append(
            {
                "name": t.name,
                "description": t.description or "",
                "input_schema": schema,
            }
        )
    return defs


async def call_mcp_tool(*, user_id: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Execute one registered MCP tool strictly scoped to `user_id`."""
    ctx = set_mcp_user_context(user_id, None)
    try:
        result = await mcp.call_tool(name, arguments or {})
    finally:
        reset_mcp_user_context(ctx)

    # Handle MCP v1 tuple / v2 CallToolResult / plain dict / content list
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], dict):
        return result[1]
    if isinstance(result, dict):
        return result
    structured = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        return structured
    content = getattr(result, "content", None)
    if isinstance(content, list) and content:
        first = content[0]
        text = getattr(first, "text", None)
        if isinstance(text, str):
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"text": text}
    if isinstance(result, list) and result:
        first = result[0]
        text = getattr(first, "text", None)
        if isinstance(text, str):
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"text": text}
    return {"raw": str(result)}
