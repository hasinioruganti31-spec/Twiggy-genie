"""End-to-end tests for the MCP tools, bearer auth, and POST /api/eval/token contract."""
from __future__ import annotations

import json
import pytest
from httpx import ASGITransport, AsyncClient

from app.agent.mcp_client import REQUIRED_TOOL_NAMES, call_mcp_tool, list_mcp_tool_definitions
from app.main import app


@pytest.mark.asyncio
async def test_mcp_exposes_all_eight_tools():
    defs = await list_mcp_tool_definitions()
    names = {d["name"] for d in defs}
    for req in REQUIRED_TOOL_NAMES:
        assert req in names, f"Missing required MCP tool: {req}"


@pytest.mark.asyncio
async def test_eval_token_and_mcp_http_auth_contract():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Exact required contract: POST /api/eval/token
        resp = await client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "token" in data and data["token"].startswith("twg_")
        token = data["token"]
        user_id = data["user_id"]

        # 2. /mcp rejects unauthenticated request with 401
        unauth = await client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )
        assert unauth.status_code == 401

        # 3. /mcp rejects invalid token with 401
        bad = await client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Authorization": "Bearer invalid_token", "Accept": "application/json, text/event-stream"},
        )
        assert bad.status_code == 401

        # 4. Full tool flow via MCP tool handlers using dataset IDs (R001, D0001)
        menu = await call_mcp_tool(user_id=user_id, name="get_menu", arguments={"restaurant_id": "R001"})
        assert menu["restaurant"]["id"] == "R001"
        assert any(d["id"] == "D0001" for d in menu["dishes"])

        added = await call_mcp_tool(user_id=user_id, name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1})
        assert added["item_count"] == 1

        # Set quantity to 2 ("make it two")
        doubled = await call_mcp_tool(
            user_id=user_id, name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 2, "set_quantity": True}
        )
        assert doubled["item_count"] == 2

        # Preview & Place & Track & Cancel lifecycle
        preview = await call_mcp_tool(user_id=user_id, name="preview_order", arguments={})
        assert preview["confirmation_id"].startswith("cfm_")

        # Calling place_order with wrong id fails
        bad_place = await call_mcp_tool(user_id=user_id, name="place_order", arguments={"confirmation_id": "cfm_nope"})
        assert bad_place["error"] is True

        order = await call_mcp_tool(
            user_id=user_id, name="place_order", arguments={"confirmation_id": preview["confirmation_id"]}
        )
        assert order["status"] == "PLACED"

        tracked = await call_mcp_tool(user_id=user_id, name="track_order", arguments={"order_id": order["id"]})
        assert tracked["id"] == order["id"]

        cancelled = await call_mcp_tool(
            user_id=user_id, name="cancel_order", arguments={"order_id": order["id"], "reason": "test cancel"}
        )
        assert cancelled["status"] == "CANCELLED"
