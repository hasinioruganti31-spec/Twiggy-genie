"""Per-user Bearer token authentication context for the MCP server.

Uses a ContextVar so every MCP tool call executes strictly in the context of
the authenticated HTTP caller — never shared across users.
"""
from __future__ import annotations

import json
from contextvars import ContextVar

from app.api.deps import extract_bearer_token
from app.db.session import AsyncSessionLocal
from app.services.auth import get_user_by_token
from app.services.errors import AppError

_current_user_id: ContextVar[str | None] = ContextVar("mcp_current_user_id", default=None)
_current_bearer_token: ContextVar[str | None] = ContextVar("mcp_current_bearer_token", default=None)


def get_mcp_user_id() -> str:
    uid = _current_user_id.get()
    if not uid:
        raise AppError("UNAUTHORIZED", "Missing authenticated MCP user context.", status_code=401)
    return uid


def set_mcp_user_context(user_id: str | None, token: str | None = None):
    t1 = _current_user_id.set(user_id)
    t2 = _current_bearer_token.set(token)
    return t1, t2


def reset_mcp_user_context(tokens) -> None:
    t1, t2 = tokens
    _current_user_id.reset(t1)
    _current_bearer_token.reset(t2)


class MCPBearerAuthMiddleware:
    """Pure ASGI middleware that authenticates every /mcp request with a bearer token."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        token = extract_bearer_token(headers.get("authorization"))

        if not token:
            await self._send_json(
                send,
                401,
                {"error": True, "code": "UNAUTHORIZED", "message": "Missing Authorization: Bearer <token> header."},
            )
            return

        try:
            async with AsyncSessionLocal() as db:
                user = await get_user_by_token(db, token)
        except AppError as exc:
            await self._send_json(send, exc.status_code, exc.to_dict())
            return

        ctx_tokens = set_mcp_user_context(user.id, token)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_mcp_user_context(ctx_tokens)

    @staticmethod
    async def _send_json(send, status: int, body: dict) -> None:
        raw = json.dumps(body).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(raw)).encode("ascii")),
                    (b"www-authenticate", b"Bearer"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": raw})
