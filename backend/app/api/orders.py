"""Order preview, placement, listing, tracking, cancellation, SSE stream (G3), and preference memory (G2)."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import User
from app.db.session import AsyncSessionLocal, get_db
from app.schemas import (
    CancelOrderRequest,
    OrderOut,
    PlaceOrderRequest,
    PreviewOrderRequest,
    PreviewOrderResponse,
)
from app.services.auth import get_user_by_token
from app.services.orders import (
    cancel_order,
    get_user_preferences,
    list_orders,
    place_order,
    preview_order,
    track_order,
)

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("/preferences/usual")
async def api_get_preferences(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await get_user_preferences(db, user=user)


@router.post("/preview", response_model=PreviewOrderResponse)
async def api_preview_order(
    payload: PreviewOrderRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await preview_order(
        db,
        user=user,
        request_max_total=payload.request_max_total if payload else None,
    )


@router.post("", response_model=OrderOut, status_code=201)
async def api_place_order(
    payload: PlaceOrderRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await place_order(
        db,
        user=user,
        confirmation_id=payload.confirmation_id,
        confirm_high_value=payload.confirm_high_value,
    )


@router.get("", response_model=list[OrderOut])
async def api_list_orders(
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await list_orders(db, user=user, limit=limit)


@router.get("/{order_id}", response_model=OrderOut)
async def api_track_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await track_order(db, user=user, order_id=order_id)


@router.post("/{order_id}/cancel", response_model=OrderOut)
async def api_cancel_order(
    order_id: str,
    payload: CancelOrderRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await cancel_order(
        db,
        user=user,
        order_id=order_id,
        reason=payload.reason if payload else None,
    )


@router.get("/{order_id}/stream")
async def api_stream_order(
    order_id: str,
    token: str = Query(..., description="Bearer token for EventSource SSE clients"),
):
    """G3: Push live order status updates via Server-Sent Events."""
    async with AsyncSessionLocal() as db:
        user = await get_user_by_token(db, token)
        # Validate ownership upfront before opening the stream
        initial = await track_order(db, user=user, order_id=order_id)

    async def event_gen():
        last_status = None
        for _ in range(180):
            async with AsyncSessionLocal() as db:
                current = await track_order(db, user=user, order_id=order_id)
            if current["status"] != last_status:
                last_status = current["status"]
                yield f"event: status\ndata: {json.dumps(current)}\n\n"
            if current["status"] in ("DELIVERED", "CANCELLED"):
                yield f"event: done\ndata: {json.dumps({'order_id': order_id, 'status': current['status']})}\n\n"
                return
            await asyncio.sleep(2.0)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
