"""Streaming chat API (G1 SSE + visible tool-call trace + live cart updates)."""
from __future__ import annotations

import json
import uuid
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import genie_graph
from app.api.deps import get_current_user
from app.db.models import ChatMessage, ChatSession, User
from app.db.session import AsyncSessionLocal, get_db
from app.schemas import ChatRequest
from app.services.auth import user_to_profile
from app.services.cart import serialize_cart
from app.services.errors import AppError

router = APIRouter(prefix="/api/chat", tags=["chat"])


async def _get_or_create_session(db: AsyncSession, user: User, session_id: str | None) -> ChatSession:
    if session_id:
        res = await db.execute(select(ChatSession).where(ChatSession.id == session_id))
        sess = res.scalar_one_or_none()
        if sess and sess.user_id == user.id:
            return sess
        if sess and sess.user_id != user.id:
            raise AppError("FORBIDDEN", "Chat session belongs to another user.", status_code=403)

    # Return latest session for this user or create a new one
    res = await db.execute(
        select(ChatSession)
        .where(ChatSession.user_id == user.id)
        .order_by(ChatSession.updated_at.desc())
        .limit(1)
    )
    sess = res.scalar_one_or_none()
    if sess is None:
        sess = ChatSession(id=str(uuid.uuid4()), user_id=user.id)
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
    return sess


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.get("/history")
async def get_chat_history(
    session_id: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sess = await _get_or_create_session(db, user, session_id)
    msgs = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == sess.id)
            .order_by(ChatMessage.created_at.asc())
        )
    ).scalars().all()
    return {
        "session_id": sess.id,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "tool_calls": list(m.tool_calls or []),
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ],
    }


@router.post("/reset")
async def reset_chat(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sess = ChatSession(id=str(uuid.uuid4()), user_id=user.id)
    db.add(sess)
    await db.commit()
    return {"session_id": sess.id, "ok": True}


@router.post("")
async def chat_stream(
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Run Genie over MCP tools and stream progress, tool traces, reply, and cart snapshot via SSE."""
    sess = await _get_or_create_session(db, user, payload.session_id)
    history_rows = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == sess.id)
            .order_by(ChatMessage.created_at.asc())
            .limit(20)
        )
    ).scalars().all()

    lc_messages = []
    for row in history_rows:
        if row.role == "user":
            lc_messages.append(HumanMessage(content=row.content))
        else:
            lc_messages.append(AIMessage(content=row.content))
    lc_messages.append(HumanMessage(content=payload.message))

    sess.turn_count = int(sess.turn_count or 0) + 1
    current_turn = sess.turn_count
    db.add(
        ChatMessage(
            id=str(uuid.uuid4()),
            session_id=sess.id,
            role="user",
            content=payload.message,
            tool_calls=[],
        )
    )
    await db.commit()

    user_id = user.id
    session_id = sess.id
    initial_state = {
        "messages": lc_messages,
        "user_id": user_id,
        "user_profile": user_to_profile(user),
        "session_id": session_id,
        "turn_number": current_turn,
        "user_message_text": payload.message,
        "preview_shown_at_turn": int(sess.preview_shown_at_turn or 0),
        "high_value_prompted_at_turn": int(sess.high_value_prompted_at_turn or 0),
        "pending_confirmation_id": sess.pending_confirmation_id,
        "tool_trace": [],
        "tool_calls_count": 0,
    }

    async def event_gen() -> AsyncGenerator[str, None]:
        yield _sse("status", {"message": "Thinking...", "session_id": session_id})
        try:
            final_state = await genie_graph.ainvoke(initial_state)

            # Emit readable tool-call trace events (G1)
            trace = final_state.get("tool_trace", [])
            for step in trace:
                yield _sse("tool_call", step)

            # Emit any newly tightened dietary/allergen restrictions
            applied = final_state.get("newly_applied_restrictions") or {}
            if applied:
                yield _sse("profile_updated", applied)

            reply = final_state.get("final_reply") or "I couldn't complete that request. Please try rephrasing."

            # Persist assistant message & approval-gate state
            async with AsyncSessionLocal() as sdb:
                s_res = await sdb.execute(select(ChatSession).where(ChatSession.id == session_id))
                s_obj = s_res.scalar_one()
                s_obj.preview_shown_at_turn = int(final_state.get("preview_shown_at_turn", 0))
                s_obj.high_value_prompted_at_turn = int(final_state.get("high_value_prompted_at_turn", 0))
                s_obj.pending_confirmation_id = final_state.get("pending_confirmation_id")
                sdb.add(
                    ChatMessage(
                        id=str(uuid.uuid4()),
                        session_id=session_id,
                        role="assistant",
                        content=reply,
                        tool_calls=trace,
                    )
                )
                u_res = await sdb.execute(select(User).where(User.id == user_id))
                fresh_user = u_res.scalar_one()
                cart = await serialize_cart(sdb, fresh_user)
                profile = user_to_profile(fresh_user)
                await sdb.commit()

            # Stream reply in smooth chunks for responsive UX
            words = reply.split(" ")
            chunk_size = 4
            for i in range(0, len(words), chunk_size):
                piece = " ".join(words[i : i + chunk_size])
                if i + chunk_size < len(words):
                    piece += " "
                yield _sse("token", {"text": piece})

            yield _sse("cart_update", cart)
            yield _sse(
                "done",
                {
                    "session_id": session_id,
                    "reply": reply,
                    "tool_calls_count": len(trace),
                    "profile": profile,
                    "usage": final_state.get("llm_usage", {}),
                },
            )
        except AppError as exc:
            yield _sse("error", exc.to_dict())
        except Exception as exc:
            yield _sse(
                "error",
                {"error": True, "code": "AGENT_ERROR", "message": f"Agent error: {str(exc)}"},
            )

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
