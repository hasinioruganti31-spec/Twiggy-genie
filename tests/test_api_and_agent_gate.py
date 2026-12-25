"""Tests for agent approval gate (code-enforced), approval regex, and Commerce REST API."""
from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.agent.graph import _check_place_order_gate
from app.agent.prompts import is_explicit_order_approval
from app.main import app


def test_explicit_approval_detection():
    assert is_explicit_order_approval("yes") is True
    assert is_explicit_order_approval("Yes, please place it") is True
    assert is_explicit_order_approval("haan order kar do") is True
    assert is_explicit_order_approval("confirm the order") is True
    assert is_explicit_order_approval("no wait, swap it") is False
    assert is_explicit_order_approval("nahi, kuch aur") is False
    assert is_explicit_order_approval("order something spicy under 300") is False


def test_place_order_gate_blocks_same_turn_and_unapproved():
    # No preview yet
    ok, msg, _ = _check_place_order_gate({"turn_number": 1, "preview_shown_at_turn": 0, "user_approved_order": True})
    assert not ok and "preview_order" in msg

    # Same turn as preview
    ok, msg, _ = _check_place_order_gate({"turn_number": 2, "preview_shown_at_turn": 2, "user_approved_order": True})
    assert not ok and "same turn" in msg

    # New turn but user didn't approve
    ok, msg, _ = _check_place_order_gate({"turn_number": 3, "preview_shown_at_turn": 2, "user_approved_order": False})
    assert not ok and "did not explicitly approve" in msg

    # Valid approval on new turn
    ok, _, allow_hv = _check_place_order_gate({"turn_number": 3, "preview_shown_at_turn": 2, "user_approved_order": True, "high_value_prompted_at_turn": 0})
    assert ok and not allow_hv

    # High-value >₹2,000 requires second fresh turn
    ok, _, allow_hv = _check_place_order_gate({"turn_number": 3, "preview_shown_at_turn": 2, "user_approved_order": True, "high_value_prompted_at_turn": 3})
    assert not ok and not allow_hv

    ok, _, allow_hv = _check_place_order_gate({"turn_number": 4, "preview_shown_at_turn": 2, "user_approved_order": True, "high_value_prompted_at_turn": 3})
    assert ok and allow_hv


@pytest.mark.asyncio
async def test_auth_signup_login_and_catalog_rest_flow():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        s = await client.post(
            "/api/auth/signup",
            json={
                "email": "tester@twiggy.local",
                "password": "securepassword123",
                "name": "Test User",
                "city": "Mumbai",
                "diet": "jain",
                "allergens": ["gluten"],
                "default_budget": 450,
            },
        )
        assert s.status_code == 201
        tok = s.json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}

        me = await client.get("/api/auth/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["diet"] == "jain"

        cities = await client.get("/api/cities")
        assert len(cities.json()["cities"]) == 6

        rests = await client.get("/api/restaurants?max_price=400", headers=headers)
        assert rests.status_code == 200
        assert rests.json()["count"] > 0

        # Health endpoint
        h = await client.get("/health")
        assert h.status_code == 200
        assert h.json()["mcp_endpoint"] == "/mcp"
