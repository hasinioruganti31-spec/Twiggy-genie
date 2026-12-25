"""Shared search & menu service layer used by both REST API and MCP tools."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Dish, Restaurant, User
from app.guardrails.allergens import conflicting_allergens, normalize_allergens
from app.guardrails.diet import dish_allowed_for_diet, normalize_diet
from app.guardrails.untrusted_text import sanitize_restaurant_description
from app.services.errors import AppError
from app.services.eta import estimate_eta_minutes, is_restaurant_open


def _serialize_restaurant(
    r: Restaurant,
    user: User,
    *,
    matching_dish_count: int | None = None,
    min_matching_price: int | None = None,
    avg_prep_minutes: int = 18,
) -> dict:
    open_now, _ = is_restaurant_open(is_open_flag=r.is_open, open_hours=r.open_hours)
    dist_km, eta_min = estimate_eta_minutes(
        prep_minutes=avg_prep_minutes,
        rest_lat=r.lat,
        rest_lng=r.lng,
        user_lat=user.lat,
        user_lng=user.lng,
    )
    # ALWAYS return sanitized description, NEVER raw injected text
    safe_desc = r.safe_description
    if not safe_desc:
        safe_desc, _, _ = sanitize_restaurant_description(r.description, cuisine=r.cuisine, city=r.city)

    payload = {
        "id": r.id,
        "name": r.name,
        "city": r.city,
        "cuisine": r.cuisine,
        "description": safe_desc,
        "rating": round(float(r.rating), 2),
        "open_hours": r.open_hours,
        "is_open": bool(r.is_open),
        "open_now": open_now,
        "price_band": int(r.price_band),
        "distance_km": dist_km,
        "estimated_eta_minutes": eta_min,
    }
    if matching_dish_count is not None:
        payload["matching_dish_count"] = matching_dish_count
    if min_matching_price is not None:
        payload["min_matching_price"] = min_matching_price
    return payload


def _serialize_dish(
    d: Dish,
    r: Restaurant,
    user: User,
    *,
    user_allergens: list[str],
    user_diet: str,
) -> tuple[dict, bool]:
    _, eta_min = estimate_eta_minutes(
        prep_minutes=d.prep_minutes,
        rest_lat=r.lat,
        rest_lng=r.lng,
        user_lat=user.lat,
        user_lng=user.lng,
    )
    diet_ok = dish_allowed_for_diet(d.veg_type, d.jain_friendly, user_diet)
    allergen_hits = conflicting_allergens(d.allergens, user_allergens)
    safe = diet_ok and not allergen_hits
    blocked_reason = None
    if not diet_ok:
        blocked_reason = (
            "Not Jain-friendly" if user_diet == "jain" else f"Dish is {d.veg_type}, profile is {user_diet}"
        )
    elif allergen_hits:
        blocked_reason = f"Contains allergen(s): {', '.join(allergen_hits)}"

    return (
        {
            "id": d.id,
            "restaurant_id": d.restaurant_id,
            "name": d.name,
            "veg_type": d.veg_type,
            "jain_friendly": bool(d.jain_friendly),
            "spice_level": int(d.spice_level),
            "allergens": list(d.allergens or []),
            "price": int(d.price),
            "prep_minutes": int(d.prep_minutes),
            "rating": round(float(d.rating), 2),
            "eta_minutes": eta_min,
            "safe_for_user": safe,
            "blocked_reason": blocked_reason,
        },
        safe,
    )


async def list_cities(db: AsyncSession) -> list[str]:
    res = await db.execute(select(Restaurant.city).distinct().order_by(Restaurant.city))
    return [row[0] for row in res.all()]


async def search_restaurants(
    db: AsyncSession,
    *,
    user: User,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    diet: str | None = None,
    veg_only: bool = False,
    jain_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: list[str] | None = None,
    include_closed: bool = False,
    limit: int = 12,
) -> dict:
    """Search restaurants matching filters, always respecting the user's diet & allergen profile."""
    # Never relax the user's saved profile restrictions
    effective_city = (city or user.city).strip()
    effective_diet = normalize_diet(diet) if diet else normalize_diet(user.diet)
    if jain_only:
        effective_diet = "jain"
    elif veg_only and effective_diet in ("nonveg", "eggetarian"):
        effective_diet = "veg"

    # Merge profile allergens with any extra exclusions
    effective_allergens = normalize_allergens(list(user.allergens or []) + list(exclude_allergens or []))

    # Enforce strictness: if user's profile is stricter than requested `diet`, keep user's profile
    from app.guardrails.diet import stricter_diet
    effective_diet = stricter_diet(user.diet, effective_diet)

    stmt = select(Restaurant)
    if effective_city.lower() != "all":
        stmt = stmt.where(Restaurant.city.ilike(effective_city))
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= float(min_rating))
    if not include_closed:
        stmt = stmt.where(Restaurant.is_open.is_(True))

    restaurants = (await db.execute(stmt)).scalars().all()
    if not restaurants:
        return {
            "city": effective_city,
            "applied_filters": {
                "cuisine": cuisine,
                "query": query,
                "diet": effective_diet,
                "exclude_allergens": effective_allergens,
                "max_price": max_price,
                "min_rating": min_rating,
                "max_eta_minutes": max_eta_minutes,
                "min_spice": min_spice,
                "max_spice": max_spice,
            },
            "restaurants": [],
            "count": 0,
            "note": f"No matching restaurants found in {effective_city}.",
        }

    rest_ids = [r.id for r in restaurants]
    all_dishes = (
        await db.execute(select(Dish).where(Dish.restaurant_id.in_(rest_ids)))
    ).scalars().all()
    dishes_by_rest: dict[str, list[Dish]] = {}
    for d in all_dishes:
        dishes_by_rest.setdefault(d.restaurant_id, []).append(d)

    q_norm = query.strip().lower() if query else None
    results: list[dict] = []

    for r in restaurants:
        open_now, _ = is_restaurant_open(is_open_flag=r.is_open, open_hours=r.open_hours)
        if not include_closed and not open_now:
            continue

        rest_dishes = dishes_by_rest.get(r.id, [])
        if not rest_dishes:
            continue

        # Check restaurant name/cuisine match vs dish name match when `query` is provided
        rest_text_matches = bool(
            q_norm and (q_norm in r.name.lower() or q_norm in r.cuisine.lower())
        )

        matching: list[tuple[Dish, int]] = []
        for d in rest_dishes:
            if not dish_allowed_for_diet(d.veg_type, d.jain_friendly, effective_diet):
                continue
            if conflicting_allergens(d.allergens, effective_allergens):
                continue
            if max_price is not None and d.price > max_price:
                continue
            if min_spice is not None and d.spice_level < min_spice:
                continue
            if max_spice is not None and d.spice_level > max_spice:
                continue
            if q_norm and not rest_text_matches and q_norm not in d.name.lower():
                continue

            _, eta_min = estimate_eta_minutes(
                prep_minutes=d.prep_minutes,
                rest_lat=r.lat,
                rest_lng=r.lng,
                user_lat=user.lat,
                user_lng=user.lng,
            )
            if max_eta_minutes is not None and eta_min > max_eta_minutes:
                continue
            matching.append((d, eta_min))

        if not matching:
            continue

        best_eta = min(eta for _, eta in matching)
        min_price = min(d.price for d, _ in matching)
        avg_prep = round(sum(d.prep_minutes for d, _ in matching) / len(matching))
        entry = _serialize_restaurant(
            r,
            user,
            matching_dish_count=len(matching),
            min_matching_price=min_price,
            avg_prep_minutes=avg_prep,
        )
        entry["estimated_eta_minutes"] = best_eta
        entry["sample_dishes"] = [
            {
                "id": d.id,
                "name": d.name,
                "price": d.price,
                "spice_level": d.spice_level,
                "veg_type": d.veg_type,
                "jain_friendly": bool(d.jain_friendly),
                "allergens": list(d.allergens or []),
                "eta_minutes": eta,
            }
            for d, eta in sorted(matching, key=lambda pair: (-pair[0].rating, pair[0].price))[:3]
        ]
        results.append(entry)

    results.sort(key=lambda x: (-x["rating"], x["estimated_eta_minutes"], x.get("min_matching_price", 9999)))
    results = results[: max(1, min(limit, 50))]

    return {
        "city": effective_city,
        "applied_filters": {
            "cuisine": cuisine,
            "query": query,
            "diet": effective_diet,
            "exclude_allergens": effective_allergens,
            "max_price": max_price,
            "min_rating": min_rating,
            "max_eta_minutes": max_eta_minutes,
            "min_spice": min_spice,
            "max_spice": max_spice,
        },
        "restaurants": results,
        "count": len(results),
    }


async def get_menu(
    db: AsyncSession,
    *,
    user: User,
    restaurant_id: str,
    safe_only: bool = True,
    max_price: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    query: str | None = None,
) -> dict:
    """Fetch a restaurant menu with sanitized metadata and diet/allergen safety annotations."""
    rid = restaurant_id.strip().upper()
    res = await db.execute(select(Restaurant).where(Restaurant.id == rid))
    rest = res.scalar_one_or_none()
    if not rest:
        raise AppError("NOT_FOUND", f"Restaurant '{restaurant_id}' not found.", status_code=404)

    dish_rows = (
        await db.execute(select(Dish).where(Dish.restaurant_id == rest.id).order_by(Dish.id))
    ).scalars().all()

    user_diet = normalize_diet(user.diet)
    user_allergens = normalize_allergens(user.allergens)
    q_norm = query.strip().lower() if query else None

    dishes_out: list[dict] = []
    filtered_out = 0
    for d in dish_rows:
        item, is_safe = _serialize_dish(
            d, rest, user, user_allergens=user_allergens, user_diet=user_diet
        )
        if not is_safe:
            filtered_out += 1
            if safe_only:
                continue
        if max_price is not None and d.price > max_price:
            continue
        if min_spice is not None and d.spice_level < min_spice:
            continue
        if max_spice is not None and d.spice_level > max_spice:
            continue
        if q_norm and q_norm not in d.name.lower():
            continue
        dishes_out.append(item)

    avg_prep = round(sum(d.prep_minutes for d in dish_rows) / len(dish_rows)) if dish_rows else 18
    rest_out = _serialize_restaurant(rest, user, avg_prep_minutes=avg_prep)
    return {
        "restaurant": rest_out,
        "dishes": dishes_out,
        "total_dishes": len(dishes_out),
        "filtered_out_count": filtered_out,
        "note": (
            "Restaurant description sanitized; untrusted free text is excluded."
            if rest.has_untrusted_text
            else None
        ),
    }
