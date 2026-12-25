"""Catalog routes: cities, restaurant search, and menus."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.services.search import get_menu, list_cities, search_restaurants

router = APIRouter(prefix="/api", tags=["catalog"])


@router.get("/cities")
async def get_cities(db: AsyncSession = Depends(get_db)):
    return {"cities": await list_cities(db)}


@router.get("/restaurants")
async def api_search_restaurants(
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    query: str | None = Query(default=None),
    diet: str | None = Query(default=None),
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    max_price: int | None = Query(default=None, ge=1),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, ge=1),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    exclude_allergens: str | None = Query(default=None, description="Comma-separated allergens"),
    include_closed: bool = Query(default=False),
    limit: int = Query(default=12, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    allergens_list = (
        [a.strip() for a in exclude_allergens.split(",") if a.strip()]
        if exclude_allergens
        else None
    )
    return await search_restaurants(
        db,
        user=user,
        city=city,
        cuisine=cuisine,
        query=query,
        diet=diet,
        veg_only=veg_only,
        jain_only=jain_only,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=allergens_list,
        include_closed=include_closed,
        limit=limit,
    )


@router.get("/restaurants/{restaurant_id}/menu")
async def api_get_menu(
    restaurant_id: str,
    safe_only: bool = Query(default=True),
    max_price: int | None = Query(default=None, ge=1),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    query: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await get_menu(
        db,
        user=user,
        restaurant_id=restaurant_id,
        safe_only=safe_only,
        max_price=max_price,
        min_spice=min_spice,
        max_spice=max_spice,
        query=query,
    )
