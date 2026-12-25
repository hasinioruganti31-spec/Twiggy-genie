"""LangGraph state schema for the Twiggy Genie agent."""
from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class GenieState(TypedDict, total=False):
    messages: Annotated[list[BaseMessage], add_messages]
    user_id: str
    user_profile: dict[str, Any]
    session_id: str
    turn_number: int
    user_message_text: str
    user_approved_order: bool
    preview_shown_at_turn: int
    high_value_prompted_at_turn: int
    pending_confirmation_id: str | None
    newly_applied_restrictions: dict[str, Any]
    tool_trace: list[dict[str, Any]]
    tool_calls_count: int
    final_reply: str
    llm_usage: dict[str, int]
