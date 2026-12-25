"""Server-side confirmation token lifecycle for safe order placement (M3).

Every confirmation id is:
- Generated server-side with cryptographically strong randomness
- Bound to (user_id, cart_id, restaurant_id, items_snapshot, total_amount, delivery_address)
- Expires after CONFIRMATION_TTL_SECONDS (default 10 minutes)
- Single-use (marked used_at atomically when order is placed)
- Tracks `high_value_step` for orders > ₹2,000 requiring explicit second confirmation
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Confirmation, User
from app.services.errors import AppError


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def build_items_snapshot(cart_items: list[dict]) -> list[dict]:
    """Canonical sorted snapshot so drift/tampering detection is exact."""
    return sorted(
        [
            {
                "dish_id": item["dish_id"],
                "quantity": int(item["quantity"]),
                "unit_price": int(item["unit_price"]),
            }
            for item in cart_items
        ],
        key=lambda x: x["dish_id"],
    )


async def create_confirmation(
    db: AsyncSession,
    *,
    user: User,
    cart_id: str,
    restaurant_id: str,
    cart_items: list[dict],
    total_amount: int,
    delivery_address: str,
    eta_minutes: int,
    request_max_total: int | None = None,
) -> Confirmation:
    ttl = get_settings().confirmation_ttl_seconds
    now = datetime.now(timezone.utc)
    conf = Confirmation(
        id=f"cfm_{secrets.token_urlsafe(18)}",
        user_id=user.id,
        cart_id=cart_id,
        restaurant_id=restaurant_id,
        items_snapshot=build_items_snapshot(cart_items),
        total_amount=int(total_amount),
        delivery_address=delivery_address,
        eta_minutes=int(eta_minutes),
        request_max_total=request_max_total,
        high_value_step=0,
        created_at=now,
        expires_at=now + timedelta(seconds=ttl),
        used_at=None,
    )
    db.add(conf)
    await db.commit()
    await db.refresh(conf)
    return conf


async def load_and_validate_confirmation(
    db: AsyncSession,
    *,
    user: User,
    confirmation_id: str | None,
    current_cart: dict,
) -> Confirmation:
    if not confirmation_id or not confirmation_id.strip():
        raise AppError(
            code="CONFIRMATION_REQUIRED",
            message="A valid confirmation_id from preview_order is required before placing an order.",
            status_code=400,
        )

    res = await db.execute(select(Confirmation).where(Confirmation.id == confirmation_id.strip()))
    conf = res.scalar_one_or_none()
    if conf is None:
        raise AppError(
            code="CONFIRMATION_INVALID",
            message="Confirmation ID was not found. Please call preview_order again.",
            status_code=400,
        )
    if conf.user_id != user.id:
        raise AppError(
            code="FORBIDDEN",
            message="This confirmation ID belongs to a different user.",
            status_code=403,
        )
    if conf.used_at is not None:
        raise AppError(
            code="CONFIRMATION_USED",
            message="This confirmation ID has already been used. Call preview_order for a new order.",
            status_code=409,
        )
    now = datetime.now(timezone.utc)
    if _ensure_utc(conf.expires_at) < now:
        raise AppError(
            code="CONFIRMATION_EXPIRED",
            message="Confirmation ID has expired (10 minute limit). Call preview_order again.",
            status_code=409,
        )

    # Detect any cart, price, restaurant, or delivery address drift since preview
    if not current_cart.get("items"):
        raise AppError(
            code="EMPTY_CART",
            message="Your cart is empty. Add dishes and call preview_order first.",
            status_code=400,
        )
    current_snapshot = build_items_snapshot(current_cart["items"])
    if (
        conf.restaurant_id != current_cart.get("restaurant_id")
        or conf.total_amount != int(current_cart.get("subtotal", -1))
        or conf.delivery_address != current_cart.get("delivery_address")
        or conf.items_snapshot != current_snapshot
    ):
        raise AppError(
            code="CART_CHANGED",
            message="Your cart, prices, or delivery address changed after preview_order. Please preview again.",
            status_code=409,
        )

    return conf
