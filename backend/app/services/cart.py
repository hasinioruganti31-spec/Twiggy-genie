"""Cart management service enforcing single-restaurant cart, closed-restaurant block,
diet guardrails, and allergen guardrails on every mutation.
"""
from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Cart, CartItem, Dish, Restaurant, User
from app.guardrails.allergens import assert_dish_allergen_safe
from app.guardrails.budget import evaluate_budget
from app.guardrails.diet import assert_dish_diet_safe
from app.services.errors import AppError
from app.services.eta import estimate_eta_minutes, is_restaurant_open


async def get_or_create_cart(db: AsyncSession, user: User) -> Cart:
    res = await db.execute(select(Cart).where(Cart.user_id == user.id))
    cart = res.scalar_one_or_none()
    if cart is None:
        cart = Cart(id=str(uuid.uuid4()), user_id=user.id, restaurant_id=None)
        db.add(cart)
        await db.commit()
        await db.refresh(cart)
    return cart


async def serialize_cart(db: AsyncSession, user: User, cart: Cart | None = None) -> dict:
    if cart is None:
        cart = await get_or_create_cart(db, user)

    rows = (
        await db.execute(
            select(CartItem, Dish)
            .join(Dish, Dish.id == CartItem.dish_id)
            .where(CartItem.cart_id == cart.id)
            .order_by(CartItem.id)
        )
    ).all()

    restaurant: Restaurant | None = None
    if cart.restaurant_id:
        r_res = await db.execute(select(Restaurant).where(Restaurant.id == cart.restaurant_id))
        restaurant = r_res.scalar_one_or_none()

    items_out: list[dict] = []
    subtotal = 0
    item_count = 0
    max_prep = 0
    for ci, dish in rows:
        line_total = int(dish.price) * int(ci.quantity)
        subtotal += line_total
        item_count += int(ci.quantity)
        max_prep = max(max_prep, int(dish.prep_minutes))
        items_out.append(
            {
                "dish_id": dish.id,
                "dish_name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": bool(dish.jain_friendly),
                "spice_level": int(dish.spice_level),
                "allergens": list(dish.allergens or []),
                "quantity": int(ci.quantity),
                "unit_price": int(dish.price),
                "line_total": line_total,
                "prep_minutes": int(dish.prep_minutes),
            }
        )

    eta_minutes = None
    rest_is_open = None
    if restaurant and items_out:
        rest_is_open, _ = is_restaurant_open(
            is_open_flag=restaurant.is_open, open_hours=restaurant.open_hours
        )
        _, eta_minutes = estimate_eta_minutes(
            prep_minutes=max_prep,
            rest_lat=restaurant.lat,
            rest_lng=restaurant.lng,
            user_lat=user.lat,
            user_lng=user.lng,
        )

    budget_info = evaluate_budget(
        total_amount=subtotal,
        profile_budget=user.default_budget,
        high_value_threshold=get_settings().high_value_threshold,
    )

    return {
        "cart_id": cart.id,
        "restaurant_id": restaurant.id if restaurant else None,
        "restaurant_name": restaurant.name if restaurant else None,
        "restaurant_is_open": rest_is_open,
        "items": items_out,
        "item_count": item_count,
        "subtotal": subtotal,
        "delivery_address": user.address_text or f"Central {user.city}",
        "estimated_eta_minutes": eta_minutes,
        "budget_warning": budget_info["warnings"][0] if budget_info["warnings"] else None,
        "requires_high_value_confirm": budget_info["requires_high_value_confirm"],
    }


async def clear_cart(db: AsyncSession, user: User) -> dict:
    cart = await get_or_create_cart(db, user)
    await db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    await db.commit()
    return await serialize_cart(db, user, cart)


async def add_to_cart(
    db: AsyncSession,
    *,
    user: User,
    dish_id: str,
    quantity: int = 1,
    set_quantity: bool = False,
    replace_dish_id: str | None = None,
) -> dict:
    """Add, update quantity, remove (quantity=0), or swap a dish in the user's cart.

    Guardrails enforced here:
    - Closed restaurants blocked
    - Diet violations blocked
    - Allergen violations blocked
    - Single restaurant per cart
    """
    did = dish_id.strip().upper()
    cart = await get_or_create_cart(db, user)

    # Removal mode (quantity == 0)
    if quantity == 0:
        existing_res = await db.execute(
            select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == did)
        )
        item = existing_res.scalar_one_or_none()
        if item is None:
            raise AppError("NOT_FOUND", f"Dish '{did}' is not in your cart.", status_code=404)
        await db.delete(item)
        await db.flush()
        remaining = (
            await db.execute(select(CartItem).where(CartItem.cart_id == cart.id))
        ).scalars().all()
        if not remaining:
            cart.restaurant_id = None
        await db.commit()
        return await serialize_cart(db, user, cart)

    if quantity < 0 or quantity > 50:
        raise AppError("INVALID_QUANTITY", "Quantity must be between 0 and 50.", status_code=400)

    # Load dish + restaurant
    row = (
        await db.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(Dish.id == did)
        )
    ).one_or_none()
    if not row:
        raise AppError("NOT_FOUND", f"Dish '{did}' not found.", status_code=404)
    dish, restaurant = row

    # 1. Closed restaurant guardrail
    open_now, reason = is_restaurant_open(
        is_open_flag=restaurant.is_open, open_hours=restaurant.open_hours
    )
    if not open_now:
        raise AppError(
            code="CLOSED_RESTAURANT",
            message=f"Cannot add '{dish.name}': {restaurant.name} ({restaurant.id}) — {reason}",
            status_code=409,
            details={"restaurant_id": restaurant.id, "restaurant_name": restaurant.name},
        )

    # 2. Diet guardrail (hard block in code)
    assert_dish_diet_safe(
        dish_id=dish.id,
        dish_name=dish.name,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        user_diet=user.diet,
    )

    # 3. Allergen guardrail (hard block in code)
    assert_dish_allergen_safe(
        dish_id=dish.id,
        dish_name=dish.name,
        dish_allergens=dish.allergens,
        user_allergens=user.allergens,
    )

    # 4. Handle swap (`replace_dish_id`) cleanly before restaurant conflict check
    replace_item: CartItem | None = None
    if replace_dish_id:
        old_id = replace_dish_id.strip().upper()
        r_res = await db.execute(
            select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == old_id)
        )
        replace_item = r_res.scalar_one_or_none()
        if replace_item is None:
            raise AppError(
                "NOT_FOUND",
                f"Cannot swap: dish '{old_id}' is not currently in your cart.",
                status_code=404,
            )

    current_items = (
        await db.execute(select(CartItem).where(CartItem.cart_id == cart.id))
    ).scalars().all()
    if replace_item is not None:
        other_items = [ci for ci in current_items if ci.id != replace_item.id]
    else:
        other_items = current_items

    # 5. Single restaurant per cart
    if other_items and cart.restaurant_id and cart.restaurant_id != restaurant.id:
        raise AppError(
            code="CROSS_RESTAURANT_CART",
            message=(
                f"Your cart already has items from restaurant {cart.restaurant_id}. "
                f"Clear your cart or pick a dish from {cart.restaurant_id} before adding from {restaurant.id}."
            ),
            status_code=409,
            details={
                "cart_restaurant_id": cart.restaurant_id,
                "dish_restaurant_id": restaurant.id,
            },
        )

    if replace_item is not None:
        # Remove the replaced item; keep its quantity if caller passed default=1 and didn't force set_quantity
        await db.delete(replace_item)
        await db.flush()

    cart.restaurant_id = restaurant.id

    existing_res = await db.execute(
        select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish.id)
    )
    existing_item = existing_res.scalar_one_or_none()
    if existing_item:
        existing_item.quantity = quantity if set_quantity else min(50, existing_item.quantity + quantity)
        existing_item.unit_price = dish.price
    else:
        db.add(
            CartItem(
                id=str(uuid.uuid4()),
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=quantity,
                unit_price=dish.price,
            )
        )

    await db.commit()
    return await serialize_cart(db, user, cart)
