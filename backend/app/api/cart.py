"""Cart routes (/api/cart)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.schemas import AddToCartRequest, CartOut
from app.services.cart import add_to_cart, clear_cart, serialize_cart

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartOut)
async def api_view_cart(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await serialize_cart(db, user)


@router.post("/items", response_model=CartOut)
async def api_add_to_cart(
    payload: AddToCartRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await add_to_cart(
        db,
        user=user,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        set_quantity=payload.set_quantity,
        replace_dish_id=payload.replace_dish_id,
    )


@router.delete("", response_model=CartOut)
async def api_clear_cart(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await clear_cart(db, user)
