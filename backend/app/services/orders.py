"""Order preview, placement, tracking, cancellation, and preference memory service."""
from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Cart, CartItem, Dish, Order, OrderItem, Restaurant, User
from app.guardrails.allergens import assert_dish_allergen_safe
from app.guardrails.budget import assert_request_max_total, evaluate_budget
from app.guardrails.diet import assert_dish_diet_safe
from app.services.cart import get_or_create_cart, serialize_cart
from app.services.confirmation import create_confirmation, load_and_validate_confirmation
from app.services.errors import AppError
from app.services.eta import is_restaurant_open
from app.services.simulator import can_cancel_status, compute_simulated_status


async def _revalidate_cart_safety(db: AsyncSession, user: User, cart_dict: dict) -> Restaurant:
    if not cart_dict["items"] or not cart_dict["restaurant_id"]:
        raise AppError("EMPTY_CART", "Your cart is empty.", status_code=400)

    r_res = await db.execute(select(Restaurant).where(Restaurant.id == cart_dict["restaurant_id"]))
    restaurant = r_res.scalar_one_or_none()
    if not restaurant:
        raise AppError("NOT_FOUND", "Cart restaurant no longer exists.", status_code=404)

    open_now, reason = is_restaurant_open(
        is_open_flag=restaurant.is_open, open_hours=restaurant.open_hours
    )
    if not open_now:
        raise AppError(
            code="CLOSED_RESTAURANT",
            message=f"{restaurant.name} ({restaurant.id}) cannot accept orders: {reason}",
            status_code=409,
        )

    # Re-check EVERY item against current user diet & allergens in code
    for item in cart_dict["items"]:
        assert_dish_diet_safe(
            dish_id=item["dish_id"],
            dish_name=item["dish_name"],
            veg_type=item["veg_type"],
            jain_friendly=item["jain_friendly"],
            user_diet=user.diet,
        )
        assert_dish_allergen_safe(
            dish_id=item["dish_id"],
            dish_name=item["dish_name"],
            dish_allergens=item["allergens"],
            user_allergens=user.allergens,
        )
    return restaurant


async def preview_order(
    db: AsyncSession,
    *,
    user: User,
    request_max_total: int | None = None,
) -> dict:
    cart = await get_or_create_cart(db, user)
    cart_dict = await serialize_cart(db, user, cart)
    restaurant = await _revalidate_cart_safety(db, user, cart_dict)

    subtotal = int(cart_dict["subtotal"])
    assert_request_max_total(subtotal, request_max_total)

    budget_info = evaluate_budget(
        total_amount=subtotal,
        profile_budget=user.default_budget,
        high_value_threshold=get_settings().high_value_threshold,
        request_max_total=request_max_total,
    )

    conf = await create_confirmation(
        db,
        user=user,
        cart_id=cart.id,
        restaurant_id=restaurant.id,
        cart_items=cart_dict["items"],
        total_amount=subtotal,
        delivery_address=cart_dict["delivery_address"],
        eta_minutes=int(cart_dict["estimated_eta_minutes"] or 25),
        request_max_total=request_max_total,
    )

    ttl = get_settings().confirmation_ttl_seconds
    next_step = (
        f"Show this summary to the user. Because total ₹{subtotal} exceeds ₹{get_settings().high_value_threshold}, "
        "you must ask the user to explicitly confirm twice before placing."
        if budget_info["requires_high_value_confirm"]
        else "Show this summary to the user and wait for explicit approval before calling place_order."
    )

    return {
        "confirmation_id": conf.id,
        "expires_at": conf.expires_at.isoformat(),
        "expires_in_seconds": ttl,
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "items": cart_dict["items"],
        "total_amount": subtotal,
        "delivery_address": cart_dict["delivery_address"],
        "eta_minutes": conf.eta_minutes,
        "requires_high_value_confirm": budget_info["requires_high_value_confirm"],
        "exceeds_profile_budget": budget_info["exceeds_profile_budget"],
        "warnings": budget_info["warnings"],
        "next_step": next_step,
    }


async def place_order(
    db: AsyncSession,
    *,
    user: User,
    confirmation_id: str | None,
    confirm_high_value: bool = False,
) -> dict:
    cart = await get_or_create_cart(db, user)
    cart_dict = await serialize_cart(db, user, cart)

    # 1. Validate confirmation id (existence, ownership, expiry, single-use, cart drift)
    conf = await load_and_validate_confirmation(
        db,
        user=user,
        confirmation_id=confirmation_id,
        current_cart=cart_dict,
    )

    # 2. Re-validate restaurant open status, diet & allergen guardrails
    restaurant = await _revalidate_cart_safety(db, user, cart_dict)
    assert_request_max_total(conf.total_amount, conf.request_max_total)

    # 3. High-value (> ₹2,000) server-side double confirmation enforcement:
    # The FIRST place_order call ALWAYS rejects and moves high_value_step to 1,
    # even if the caller tries to set confirm_high_value=True right away!
    threshold = get_settings().high_value_threshold
    if conf.total_amount > threshold:
        if conf.high_value_step < 1:
            conf.high_value_step = 1
            await db.commit()
            raise AppError(
                code="HIGH_VALUE_CONFIRMATION_REQUIRED",
                message=(
                    f"Order total ₹{conf.total_amount} exceeds ₹{threshold}. "
                    "Please ask the user to explicitly confirm this high-value order again, "
                    "then call place_order a second time with the same confirmation_id and confirm_high_value=true."
                ),
                status_code=409,
                details={
                    "confirmation_id": conf.id,
                    "total_amount": conf.total_amount,
                    "threshold": threshold,
                    "requires_second_confirmation": True,
                },
            )
        if not confirm_high_value:
            raise AppError(
                code="HIGH_VALUE_CONFIRMATION_REQUIRED",
                message=(
                    f"Second confirmation for ₹{conf.total_amount} requires confirm_high_value=true."
                ),
                status_code=409,
                details={
                    "confirmation_id": conf.id,
                    "total_amount": conf.total_amount,
                    "threshold": threshold,
                    "requires_second_confirmation": True,
                },
            )

    # 4. Create Order atomically, mark confirmation single-use, clear cart
    now = datetime.now(timezone.utc)
    order_id = f"ORD-{uuid.uuid4().hex[:8].upper()}"
    order = Order(
        id=order_id,
        user_id=user.id,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        status="PLACED",
        total_amount=conf.total_amount,
        delivery_address=conf.delivery_address,
        eta_minutes=conf.eta_minutes,
        confirmation_id=conf.id,
        placed_at=now,
    )
    db.add(order)
    for item in cart_dict["items"]:
        db.add(
            OrderItem(
                id=str(uuid.uuid4()),
                order_id=order_id,
                dish_id=item["dish_id"],
                dish_name=item["dish_name"],
                veg_type=item["veg_type"],
                spice_level=item["spice_level"],
                allergens=item["allergens"],
                quantity=item["quantity"],
                unit_price=item["unit_price"],
            )
        )

    conf.used_at = now
    conf.high_value_step = 2
    await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    await db.commit()

    return await track_order(db, user=user, order_id=order_id)


async def _serialize_order(db: AsyncSession, order: Order) -> dict:
    sim_status, timeline = compute_simulated_status(
        placed_at=order.placed_at,
        stored_status=order.status,
    )
    if sim_status != order.status and order.status != "CANCELLED":
        order.status = sim_status
        await db.commit()

    items = (
        await db.execute(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.id))
    ).scalars().all()
    placed_iso = order.placed_at.isoformat() if order.placed_at else ""
    cancelled_iso = order.cancelled_at.isoformat() if order.cancelled_at else None

    return {
        "id": order.id,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": order.restaurant_name,
        "status": sim_status,
        "total_amount": int(order.total_amount),
        "delivery_address": order.delivery_address,
        "eta_minutes": int(order.eta_minutes),
        "placed_at": placed_iso,
        "cancelled_at": cancelled_iso,
        "cancel_reason": order.cancel_reason,
        "can_cancel": can_cancel_status(sim_status),
        "timeline": timeline,
        "items": [
            {
                "dish_id": it.dish_id,
                "dish_name": it.dish_name,
                "veg_type": it.veg_type,
                "spice_level": int(it.spice_level),
                "allergens": list(it.allergens or []),
                "quantity": int(it.quantity),
                "unit_price": int(it.unit_price),
                "line_total": int(it.quantity) * int(it.unit_price),
            }
            for it in items
        ],
    }


async def track_order(db: AsyncSession, *, user: User, order_id: str) -> dict:
    res = await db.execute(select(Order).where(Order.id == order_id.strip()))
    order = res.scalar_one_or_none()
    if not order:
        raise AppError("NOT_FOUND", f"Order '{order_id}' not found.", status_code=404)
    if order.user_id != user.id:
        raise AppError("FORBIDDEN", "You do not have access to this order.", status_code=403)
    return await _serialize_order(db, order)


async def list_orders(db: AsyncSession, *, user: User, limit: int = 20) -> list[dict]:
    res = await db.execute(
        select(Order)
        .where(Order.user_id == user.id)
        .order_by(Order.placed_at.desc())
        .limit(limit)
    )
    orders = res.scalars().all()
    return [await _serialize_order(db, o) for o in orders]


async def cancel_order(
    db: AsyncSession,
    *,
    user: User,
    order_id: str,
    reason: str | None = None,
) -> dict:
    res = await db.execute(select(Order).where(Order.id == order_id.strip()))
    order = res.scalar_one_or_none()
    if not order:
        raise AppError("NOT_FOUND", f"Order '{order_id}' not found.", status_code=404)
    if order.user_id != user.id:
        raise AppError("FORBIDDEN", "You do not have access to this order.", status_code=403)

    if order.status == "CANCELLED":
        return await _serialize_order(db, order)

    sim_status, _ = compute_simulated_status(
        placed_at=order.placed_at,
        stored_status=order.status,
    )
    if not can_cancel_status(sim_status):
        raise AppError(
            code="CANNOT_CANCEL",
            message=f"Order {order.id} is already '{sim_status}' and can only be cancelled in PLACED or ACCEPTED status.",
            status_code=409,
            details={"order_id": order.id, "status": sim_status},
        )

    order.status = "CANCELLED"
    order.cancelled_at = datetime.now(timezone.utc)
    order.cancel_reason = (reason or "Cancelled by user").strip()[:255]
    await db.commit()
    return await _serialize_order(db, order)


async def get_user_preferences(db: AsyncSession, *, user: User) -> dict:
    """G2: Derive preference memory ('your usual?') from the user's past orders."""
    res = await db.execute(
        select(Order, OrderItem)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .where(Order.user_id == user.id, Order.status != "CANCELLED")
        .order_by(Order.placed_at.desc())
        .limit(50)
    )
    rows = res.all()
    if not rows:
        return {"has_history": False, "usual_restaurant": None, "usual_dishes": []}

    rest_counts = Counter((o.restaurant_id, o.restaurant_name) for o, _ in rows)
    dish_counts = Counter((oi.dish_id, oi.dish_name, oi.unit_price) for _, oi in rows)
    top_rest, top_rest_cnt = rest_counts.most_common(1)[0]
    return {
        "has_history": True,
        "usual_restaurant": {
            "restaurant_id": top_rest[0],
            "restaurant_name": top_rest[1],
            "order_items_count": top_rest_cnt,
        },
        "usual_dishes": [
            {
                "dish_id": d[0],
                "dish_name": d[1],
                "last_price": int(d[2]),
                "times_ordered": cnt,
            }
            for d, cnt in dish_counts.most_common(3)
        ],
    }
