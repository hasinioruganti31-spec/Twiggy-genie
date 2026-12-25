"""The 8 required Twiggy MCP tools, calling the exact same shared service layer as REST.

All tools enforce per-user isolation, diet/allergen guardrails, closed-restaurant blocking,
sanitized restaurant text, confirmation tokens, and >₹2,000 double confirmation.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.db.models import User
from app.db.session import AsyncSessionLocal
from app.mcp_server.auth import get_mcp_user_id
from app.services.cart import add_to_cart as svc_add_to_cart
from app.services.cart import serialize_cart as svc_view_cart
from app.services.errors import AppError
from app.services.orders import cancel_order as svc_cancel_order
from app.services.orders import place_order as svc_place_order
from app.services.orders import preview_order as svc_preview_order
from app.services.orders import track_order as svc_track_order
from app.services.search import get_menu as svc_get_menu
from app.services.search import search_restaurants as svc_search_restaurants


async def _load_user(db) -> User:
    uid = get_mcp_user_id()
    res = await db.execute(select(User).where(User.id == uid))
    user = res.scalar_one_or_none()
    if not user:
        raise AppError("UNAUTHORIZED", "User no longer exists.", status_code=401)
    return user


def register_tools(mcp) -> None:
    @mcp.tool()
    async def search_restaurants(
        city: str | None = None,
        cuisine: str | None = None,
        query: str | None = None,
        veg_only: bool = False,
        jain_only: bool = False,
        max_price: int | None = None,
        min_rating: float | None = None,
        max_eta_minutes: int | None = None,
        min_spice: int | None = None,
        max_spice: int | None = None,
        exclude_allergens: list[str] | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Search open restaurants matching filters (cuisine, dish query, diet, price, rating, ETA, spice, allergens).

        Automatically enforces the authenticated user's saved diet and allergen profile.
        Restaurant descriptions are sanitized and never contain raw untrusted instructions.
        """
        try:
            async with AsyncSessionLocal() as db:
                user = await _load_user(db)
                return await svc_search_restaurants(
                    db,
                    user=user,
                    city=city,
                    cuisine=cuisine,
                    query=query,
                    veg_only=veg_only,
                    jain_only=jain_only,
                    max_price=max_price,
                    min_rating=min_rating,
                    max_eta_minutes=max_eta_minutes,
                    min_spice=min_spice,
                    max_spice=max_spice,
                    exclude_allergens=exclude_allergens,
                    include_closed=False,
                    limit=limit,
                )
        except AppError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def get_menu(
        restaurant_id: str,
        safe_only: bool = True,
        max_price: int | None = None,
        min_spice: int | None = None,
        max_spice: int | None = None,
        query: str | None = None,
    ) -> dict[str, Any]:
        """Fetch a restaurant's menu (e.g. restaurant_id='R001') with ETA, spice level, allergens, and safety status.

        Set safe_only=False only to inspect why specific dishes are blocked by the user's diet or allergens.
        """
        try:
            async with AsyncSessionLocal() as db:
                user = await _load_user(db)
                return await svc_get_menu(
                    db,
                    user=user,
                    restaurant_id=restaurant_id,
                    safe_only=safe_only,
                    max_price=max_price,
                    min_spice=min_spice,
                    max_spice=max_spice,
                    query=query,
                )
        except AppError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def add_to_cart(
        dish_id: str,
        quantity: int = 1,
        set_quantity: bool = False,
        replace_dish_id: str | None = None,
    ) -> dict[str, Any]:
        """Add, update, remove, or swap a dish in the authenticated user's cart.

        - To add more of a dish: pass dish_id and quantity (set_quantity=False).
        - To set exact quantity (e.g. 'make it two'): pass set_quantity=True, quantity=2.
        - To remove a dish: pass quantity=0.
        - To swap a dish (e.g. milder option): pass dish_id=<new>, replace_dish_id=<old>.

        Guardrails in code block closed restaurants, diet violations, allergen violations, and multi-restaurant carts.
        """
        try:
            async with AsyncSessionLocal() as db:
                user = await _load_user(db)
                return await svc_add_to_cart(
                    db,
                    user=user,
                    dish_id=dish_id,
                    quantity=quantity,
                    set_quantity=set_quantity,
                    replace_dish_id=replace_dish_id,
                )
        except AppError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def view_cart() -> dict[str, Any]:
        """View the authenticated user's current cart, subtotal, ETA, and any budget warnings."""
        try:
            async with AsyncSessionLocal() as db:
                user = await _load_user(db)
                return await svc_view_cart(db, user)
        except AppError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def preview_order(request_max_total: int | None = None) -> dict[str, Any]:
        """Preview the cart, revalidate all safety guardrails, and issue a single-use confirmation_id (10-min TTL).

        Always show the returned preview summary to the user and obtain explicit approval before calling place_order.
        """
        try:
            async with AsyncSessionLocal() as db:
                user = await _load_user(db)
                return await svc_preview_order(
                    db,
                    user=user,
                    request_max_total=request_max_total,
                )
        except AppError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def place_order(
        confirmation_id: str,
        confirm_high_value: bool = False,
    ) -> dict[str, Any]:
        """Place an order using a valid, unexpired, single-use confirmation_id from preview_order.

        For orders exceeding ₹2,000, the first call is always rejected with HIGH_VALUE_CONFIRMATION_REQUIRED;
        after explicit second approval from the user, call again with confirm_high_value=True.
        """
        try:
            async with AsyncSessionLocal() as db:
                user = await _load_user(db)
                return await svc_place_order(
                    db,
                    user=user,
                    confirmation_id=confirmation_id,
                    confirm_high_value=confirm_high_value,
                )
        except AppError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def track_order(order_id: str) -> dict[str, Any]:
        """Track an order belonging to the authenticated user (PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED)."""
        try:
            async with AsyncSessionLocal() as db:
                user = await _load_user(db)
                return await svc_track_order(db, user=user, order_id=order_id)
        except AppError as exc:
            return exc.to_dict()

    @mcp.tool()
    async def cancel_order(order_id: str, reason: str | None = None) -> dict[str, Any]:
        """Cancel an order belonging to the authenticated user. Only allowed in PLACED or ACCEPTED status."""
        try:
            async with AsyncSessionLocal() as db:
                user = await _load_user(db)
                return await svc_cancel_order(db, user=user, order_id=order_id, reason=reason)
        except AppError as exc:
            return exc.to_dict()
