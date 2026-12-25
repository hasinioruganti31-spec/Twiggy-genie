"""Tests for strict per-user isolation across carts, confirmations, and orders."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.db.models import Dish, Restaurant
from app.services.auth import create_eval_user
from app.services.cart import add_to_cart, serialize_cart
from app.services.errors import AppError
from app.services.orders import cancel_order, place_order, preview_order, track_order


@pytest.mark.asyncio
async def test_cross_user_isolation(db):
    alice, _ = await create_eval_user(db, diet="nonveg", allergens=[], city="Bengaluru", budget=2000)
    bob, _ = await create_eval_user(db, diet="nonveg", allergens=[], city="Bengaluru", budget=2000)

    dish = (
        await db.execute(select(Dish).join(Restaurant).where(Restaurant.is_open.is_(True)).limit(1))
    ).scalar_one()

    await add_to_cart(db, user=alice, dish_id=dish.id, quantity=1)
    bob_cart = await serialize_cart(db, bob)
    assert bob_cart["item_count"] == 0

    prev = await preview_order(db, user=alice)

    # Bob cannot use Alice's confirmation id
    with pytest.raises(AppError) as exc:
        await place_order(db, user=bob, confirmation_id=prev["confirmation_id"])
    assert exc.value.code == "FORBIDDEN"

    order = await place_order(db, user=alice, confirmation_id=prev["confirmation_id"])

    # Bob cannot track or cancel Alice's order
    with pytest.raises(AppError) as exc:
        await track_order(db, user=bob, order_id=order["id"])
    assert exc.value.code == "FORBIDDEN"

    with pytest.raises(AppError) as exc:
        await cancel_order(db, user=bob, order_id=order["id"])
    assert exc.value.code == "FORBIDDEN"
