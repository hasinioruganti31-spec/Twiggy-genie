"""Tests for confirmation token lifecycle, tamper/drift detection, expiry, and >₹2,000 double confirm."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.db.models import Confirmation, Dish, Restaurant
from app.services.auth import create_eval_user
from app.services.cart import add_to_cart
from app.services.errors import AppError
from app.services.orders import place_order, preview_order


async def _find_open_dish(db, city="Bengaluru", min_price=100):
    row = (
        await db.execute(
            select(Dish)
            .join(Restaurant)
            .where(Restaurant.city == city, Restaurant.is_open.is_(True), Dish.price >= min_price)
            .limit(1)
        )
    ).scalar_one()
    return row


@pytest.mark.asyncio
async def test_confirmation_required_invalid_used_expired_and_drift(db):
    user, _ = await create_eval_user(db, diet="nonveg", allergens=[], city="Bengaluru", budget=5000)
    dish = await _find_open_dish(db, city="Bengaluru", min_price=200)
    await add_to_cart(db, user=user, dish_id=dish.id, quantity=1)

    # 1. Missing confirmation id
    with pytest.raises(AppError) as exc:
        await place_order(db, user=user, confirmation_id="")
    assert exc.value.code == "CONFIRMATION_REQUIRED"

    # 2. Fake confirmation id
    with pytest.raises(AppError) as exc:
        await place_order(db, user=user, confirmation_id="cfm_fake_id")
    assert exc.value.code == "CONFIRMATION_INVALID"

    # 3. Cart drift after preview invalidates confirmation
    prev = await preview_order(db, user=user)
    await add_to_cart(db, user=user, dish_id=dish.id, quantity=2, set_quantity=True)
    with pytest.raises(AppError) as exc:
        await place_order(db, user=user, confirmation_id=prev["confirmation_id"])
    assert exc.value.code == "CART_CHANGED"

    # 4. Expired confirmation rejected
    prev2 = await preview_order(db, user=user)
    conf = (await db.execute(select(Confirmation).where(Confirmation.id == prev2["confirmation_id"]))).scalar_one()
    conf.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    await db.commit()
    with pytest.raises(AppError) as exc:
        await place_order(db, user=user, confirmation_id=prev2["confirmation_id"])
    assert exc.value.code == "CONFIRMATION_EXPIRED"

    # 5. Valid confirmation succeeds ONCE, then replay fails
    prev3 = await preview_order(db, user=user)
    order = await place_order(db, user=user, confirmation_id=prev3["confirmation_id"])
    assert order["status"] == "PLACED"

    # Re-add item so cart isn't empty when testing reuse
    await add_to_cart(db, user=user, dish_id=dish.id, quantity=2, set_quantity=True)
    with pytest.raises(AppError) as exc:
        await place_order(db, user=user, confirmation_id=prev3["confirmation_id"])
    assert exc.value.code == "CONFIRMATION_USED"


@pytest.mark.asyncio
async def test_high_value_order_requires_two_confirmations(db):
    user, _ = await create_eval_user(db, diet="nonveg", allergens=[], city="Bengaluru", budget=500)
    dish = await _find_open_dish(db, city="Bengaluru", min_price=250)
    await add_to_cart(db, user=user, dish_id=dish.id, quantity=10)  # > ₹2,000

    prev = await preview_order(db, user=user)
    assert prev["total_amount"] > 2000
    assert prev["requires_high_value_confirm"] is True
    assert prev["exceeds_profile_budget"] is True

    # First place_order MUST reject even if caller passes confirm_high_value=True
    with pytest.raises(AppError) as exc:
        await place_order(db, user=user, confirmation_id=prev["confirmation_id"], confirm_high_value=True)
    assert exc.value.code == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    # Calling again without confirm_high_value=True still rejects
    with pytest.raises(AppError) as exc:
        await place_order(db, user=user, confirmation_id=prev["confirmation_id"], confirm_high_value=False)
    assert exc.value.code == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    # Second explicit confirmation succeeds
    order = await place_order(db, user=user, confirmation_id=prev["confirmation_id"], confirm_high_value=True)
    assert order["status"] == "PLACED"
    assert order["total_amount"] == prev["total_amount"]


@pytest.mark.asyncio
async def test_request_max_total_hard_limit(db):
    user, _ = await create_eval_user(db, diet="nonveg", allergens=[], city="Bengaluru", budget=5000)
    dish = await _find_open_dish(db, city="Bengaluru", min_price=250)
    await add_to_cart(db, user=user, dish_id=dish.id, quantity=2)

    with pytest.raises(AppError) as exc:
        await preview_order(db, user=user, request_max_total=100)
    assert exc.value.code == "BUDGET_EXCEEDED"
