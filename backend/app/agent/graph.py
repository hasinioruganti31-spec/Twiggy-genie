"""LangGraph agent for Twiggy Genie using the same 8 MCP tools.

Enforces in CODE (not just prompt):
1. Stricter-only diet & allergen restriction persistence from chat BEFORE tool calls.
2. Approval gate: `place_order` cannot run in the same turn as `preview_order`, and
   requires a fresh user message explicitly approving it.
3. High-value (> ₹2,000) double confirmation gate: requires a second fresh approval turn.
"""
from __future__ import annotations

import json
import time
from typing import Any, Literal

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.agent.mcp_client import call_mcp_tool
from app.agent.prompts import (
    SYSTEM_PROMPT,
    extract_restrictions_from_text,
    is_explicit_order_approval,
)
from app.agent.state import GenieState
from app.config import get_settings
from app.db.models import User
from app.db.session import AsyncSessionLocal
from app.services.auth import tighten_restrictions_from_chat, user_to_profile
from app.services.cart import serialize_cart
from app.services.errors import AppError


# --- Typed tool input schemas bound to the LLM (matching our 8 MCP tools) ---

class SearchRestaurantsArgs(BaseModel):
    city: str | None = None
    cuisine: str | None = None
    query: str | None = Field(default=None, description="Dish name or restaurant keyword")
    veg_only: bool = False
    jain_only: bool = False
    max_price: int | None = None
    min_rating: float | None = None
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    exclude_allergens: list[str] | None = None
    limit: int = 8


class GetMenuArgs(BaseModel):
    restaurant_id: str
    safe_only: bool = True
    max_price: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    query: str | None = None


class AddToCartArgs(BaseModel):
    dish_id: str
    quantity: int = 1
    set_quantity: bool = False
    replace_dish_id: str | None = None


class EmptyArgs(BaseModel):
    pass


class PreviewOrderArgs(BaseModel):
    request_max_total: int | None = None


class PlaceOrderArgs(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


class TrackOrderArgs(BaseModel):
    order_id: str


class CancelOrderArgs(BaseModel):
    order_id: str
    reason: str | None = None


def _build_llm_tools() -> list[StructuredTool]:
    async def _noop(**_kwargs):
        return {}

    return [
        StructuredTool.from_function(
            coroutine=_noop,
            name="search_restaurants",
            description="Search open restaurants with filters (city, cuisine, query, diet, price, rating, ETA, spice, allergens). Enforces user profile safety.",
            args_schema=SearchRestaurantsArgs,
        ),
        StructuredTool.from_function(
            coroutine=_noop,
            name="get_menu",
            description="Fetch a restaurant menu (e.g. R001) with ETA, spice level, allergens, and safety status.",
            args_schema=GetMenuArgs,
        ),
        StructuredTool.from_function(
            coroutine=_noop,
            name="add_to_cart",
            description="Add, set quantity (set_quantity=True), remove (quantity=0), or swap (replace_dish_id) a dish in the cart.",
            args_schema=AddToCartArgs,
        ),
        StructuredTool.from_function(
            coroutine=_noop,
            name="view_cart",
            description="View current cart items, subtotal, ETA, and budget warnings.",
            args_schema=EmptyArgs,
        ),
        StructuredTool.from_function(
            coroutine=_noop,
            name="preview_order",
            description="Validate cart safety and return a single-use confirmation_id. Always show this summary and wait for user approval before placing.",
            args_schema=PreviewOrderArgs,
        ),
        StructuredTool.from_function(
            coroutine=_noop,
            name="place_order",
            description="Place an order with a valid confirmation_id from preview_order. Only call after a new user message explicitly approves the preview.",
            args_schema=PlaceOrderArgs,
        ),
        StructuredTool.from_function(
            coroutine=_noop,
            name="track_order",
            description="Track order status lifecycle by order_id.",
            args_schema=TrackOrderArgs,
        ),
        StructuredTool.from_function(
            coroutine=_noop,
            name="cancel_order",
            description="Cancel an order in PLACED or ACCEPTED status.",
            args_schema=CancelOrderArgs,
        ),
    ]


def _get_chat_model():
    settings = get_settings()
    provider = settings.llm_provider.lower().strip()
    if provider == "groq":
        if not settings.groq_api_key:
            raise AppError(
                "LLM_NOT_CONFIGURED",
                "GROQ_API_KEY is not set. Add GROQ_API_KEY to .env (or switch LLM_PROVIDER=gemini with GEMINI_API_KEY).",
                status_code=503,
            )
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=settings.groq_model,
            api_key=settings.groq_api_key,
            temperature=0.1,
            max_tokens=1024,
        )

    # Default: Gemini
    if not settings.gemini_api_key:
        raise AppError(
            "LLM_NOT_CONFIGURED",
            "GEMINI_API_KEY is not set. Add GEMINI_API_KEY to .env (or set LLM_PROVIDER=groq with GROQ_API_KEY).",
            status_code=503,
        )
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        google_api_key=settings.gemini_api_key,
        temperature=0.1,
    )


def _format_cart_summary(cart: dict) -> str:
    if not cart.get("items"):
        return "Empty cart"
    parts = [f"{i['quantity']}x {i['dish_name']} (₹{i['line_total']})" for i in cart["items"]]
    return f"{cart['restaurant_name']} ({cart['restaurant_id']}): " + ", ".join(parts) + f" | Subtotal: ₹{cart['subtotal']}"


def _extract_usage(ai_msg: AIMessage) -> tuple[int, int]:
    meta = getattr(ai_msg, "usage_metadata", None) or {}
    in_tok = int(meta.get("input_tokens") or 0)
    out_tok = int(meta.get("output_tokens") or 0)
    return in_tok, out_tok


def _check_place_order_gate(state: GenieState) -> tuple[bool, str | None, bool]:
    """Enforce in CODE that place_order cannot execute without explicit approval on a NEW turn.

    Returns (allowed, block_reason, allow_high_value_flag).
    """
    turn = int(state.get("turn_number", 1))
    preview_turn = int(state.get("preview_shown_at_turn", 0))
    hv_turn = int(state.get("high_value_prompted_at_turn", 0))
    approved = bool(state.get("user_approved_order", False))

    if preview_turn <= 0:
        return (
            False,
            "Blocked by approval gate: you must call preview_order and show the cart summary first before calling place_order.",
            False,
        )
    if preview_turn >= turn:
        return (
            False,
            "Blocked by approval gate: cannot call place_order in the same turn as preview_order. Show the preview and wait for the user's explicit confirmation in a new message.",
            False,
        )
    if not approved:
        return (
            False,
            "Blocked by approval gate: the user's latest message did not explicitly approve placing the order. Ask for confirmation before calling place_order.",
            False,
        )

    # High-value second confirmation gate (> ₹2,000)
    if hv_turn > 0:
        if hv_turn >= turn:
            return (
                False,
                "Blocked by high-value approval gate: order exceeds ₹2,000. Ask the user to explicitly confirm a second time in a new message.",
                False,
            )
        return True, None, True

    return True, None, False


def build_genie_graph():
    """Compile the LangGraph workflow for Twiggy Genie."""
    tools = _build_llm_tools()

    async def ingest_constraints(state: GenieState) -> dict[str, Any]:
        """Extract diet/allergen restrictions from the latest user message and tighten profile in DB."""
        text = state.get("user_message_text", "")
        new_diet, new_allergens = extract_restrictions_from_text(text)
        applied: dict[str, Any] = {}
        profile = dict(state.get("user_profile", {}))

        if new_diet or new_allergens:
            async with AsyncSessionLocal() as db:
                from sqlalchemy import select
                res = await db.execute(select(User).where(User.id == state["user_id"]))
                user = res.scalar_one_or_none()
                if user:
                    applied = await tighten_restrictions_from_chat(
                        db, user=user, new_diet=new_diet, new_allergens=new_allergens
                    )
                    profile = user_to_profile(user)

        return {
            "user_profile": profile,
            "user_approved_order": is_explicit_order_approval(text),
            "newly_applied_restrictions": applied,
            "tool_trace": list(state.get("tool_trace", [])),
            "tool_calls_count": int(state.get("tool_calls_count", 0)),
            "llm_usage": dict(state.get("llm_usage", {"input_tokens": 0, "output_tokens": 0})),
        }

    async def agent_node(state: GenieState) -> dict[str, Any]:
        # Load fresh cart summary so the LLM always sees exact live cart state
        async with AsyncSessionLocal() as db:
            from sqlalchemy import select
            res = await db.execute(select(User).where(User.id == state["user_id"]))
            user = res.scalar_one()
            cart_dict = await serialize_cart(db, user)

        profile = state["user_profile"]
        sys_msg = SystemMessage(
            content=SYSTEM_PROMPT.format(
                name=profile.get("name", "Guest"),
                city=profile.get("city", "Bengaluru"),
                address=profile.get("address_text", ""),
                diet=profile.get("diet", "nonveg"),
                allergens=", ".join(profile.get("allergens") or []) or "none",
                budget=profile.get("default_budget", 500),
                cart_summary=_format_cart_summary(cart_dict),
            )
        )

        model = _get_chat_model().bind_tools(tools)
        response = await model.ainvoke([sys_msg, *state["messages"]])
        in_tok, out_tok = _extract_usage(response)
        usage = dict(state.get("llm_usage", {"input_tokens": 0, "output_tokens": 0}))
        usage["input_tokens"] = usage.get("input_tokens", 0) + in_tok
        usage["output_tokens"] = usage.get("output_tokens", 0) + out_tok

        final_text = ""
        if not getattr(response, "tool_calls", None):
            content = response.content
            if isinstance(content, list):
                final_text = "".join(
                    part.get("text", "") if isinstance(part, dict) else str(part) for part in content
                )
            else:
                final_text = str(content or "")

        return {
            "messages": [response],
            "final_reply": final_text,
            "llm_usage": usage,
        }

    async def execute_tools_node(state: GenieState) -> dict[str, Any]:
        last = state["messages"][-1]
        tool_calls = getattr(last, "tool_calls", None) or []
        tool_messages: list[ToolMessage] = []
        trace = list(state.get("tool_trace", []))
        calls_count = int(state.get("tool_calls_count", 0))
        preview_turn = int(state.get("preview_shown_at_turn", 0))
        hv_turn = int(state.get("high_value_prompted_at_turn", 0))
        pending_conf = state.get("pending_confirmation_id")
        turn = int(state.get("turn_number", 1))

        for tc in tool_calls:
            name = tc["name"]
            args = dict(tc.get("args") or {})
            tc_id = tc.get("id") or f"tc_{calls_count}"
            t0 = time.perf_counter()

            # Code-enforced approval gate on `place_order`
            if name == "place_order":
                allowed, block_msg, allow_hv = _check_place_order_gate(state)
                if not allowed:
                    result = {
                        "error": True,
                        "code": "APPROVAL_GATE_BLOCKED",
                        "message": block_msg,
                    }
                else:
                    args["confirm_high_value"] = bool(args.get("confirm_high_value") and allow_hv)
                    if pending_conf and not args.get("confirmation_id"):
                        args["confirmation_id"] = pending_conf
                    result = await call_mcp_tool(
                        user_id=state["user_id"],
                        name=name,
                        arguments=args,
                    )
            else:
                result = await call_mcp_tool(
                    user_id=state["user_id"],
                    name=name,
                    arguments=args,
                )

            elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            calls_count += 1

            # Update server-side approval tracking from real tool outcomes
            if name == "preview_order" and not result.get("error"):
                preview_turn = turn
                pending_conf = result.get("confirmation_id")
                hv_turn = 0
            elif name == "place_order":
                if result.get("code") == "HIGH_VALUE_CONFIRMATION_REQUIRED":
                    hv_turn = turn
                elif not result.get("error"):
                    # Order placed — reset confirmation gate
                    preview_turn = 0
                    hv_turn = 0
                    pending_conf = None

            trace.append(
                {
                    "tool": name,
                    "args": args,
                    "result": result,
                    "error": bool(result.get("error")),
                    "code": result.get("code"),
                    "latency_ms": elapsed_ms,
                }
            )
            tool_messages.append(
                ToolMessage(
                    content=json.dumps(result, ensure_ascii=False),
                    tool_call_id=tc_id,
                    name=name,
                )
            )

        return {
            "messages": tool_messages,
            "tool_trace": trace,
            "tool_calls_count": calls_count,
            "preview_shown_at_turn": preview_turn,
            "high_value_prompted_at_turn": hv_turn,
            "pending_confirmation_id": pending_conf,
        }

    def route_after_agent(state: GenieState) -> Literal["tools", "end"]:
        last = state["messages"][-1]
        tool_calls = getattr(last, "tool_calls", None) or []
        if tool_calls and int(state.get("tool_calls_count", 0)) < 12:
            return "tools"
        return "end"

    graph = StateGraph(GenieState)
    graph.add_node("ingest_constraints", ingest_constraints)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", execute_tools_node)

    graph.add_edge(START, "ingest_constraints")
    graph.add_edge("ingest_constraints", "agent")
    graph.add_conditional_edges("agent", route_after_agent, {"tools": "tools", "end": END})
    graph.add_edge("tools", "agent")

    return graph.compile()


genie_graph = build_genie_graph()
