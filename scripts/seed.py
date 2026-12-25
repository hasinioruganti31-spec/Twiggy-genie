"""Idempotent dataset seeder for Twiggy Genie.

Loads data/twiggy_genie_v1/restaurants.json and dishes.json preserving ALL IDs (R001..R120, D0001..D3000).
Precomputes safe sanitized restaurant descriptions so raw prompt injections never reach the LLM.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Dish, Restaurant, User
from app.db.session import AsyncSessionLocal, init_db
from app.guardrails.untrusted_text import sanitize_restaurant_description
from app.services.auth import get_city_centroid, hash_password


async def seed_database(db: AsyncSession, data_dir: Path | None = None) -> dict:
    base = data_dir or get_settings().resolved_data_dir
    rests_path = base / "restaurants.json"
    dishes_path = base / "dishes.json"

    if not rests_path.exists() or not dishes_path.exists():
        raise FileNotFoundError(f"Dataset files not found in {base}")

    existing_rest_count = (await db.execute(select(func.count(Restaurant.id)))).scalar_one()
    existing_dish_count = (await db.execute(select(func.count(Dish.id)))).scalar_one()

    rests_seeded = 0
    dishes_seeded = 0
    flagged_injections: list[str] = []

    if existing_rest_count < 120:
        restaurants = json.loads(rests_path.read_text(encoding="utf-8"))
        for r in restaurants:
            safe_desc, was_flagged, _cats = sanitize_restaurant_description(
                r.get("description", ""),
                cuisine=r["cuisine"],
                city=r["city"],
            )
            if was_flagged:
                flagged_injections.append(r["id"])
            obj = Restaurant(
                id=r["id"],
                name=r["name"],
                city=r["city"],
                cuisine=r["cuisine"],
                description=r.get("description", ""),
                safe_description=safe_desc,
                has_untrusted_text=was_flagged,
                lat=float(r["lat"]),
                lng=float(r["lng"]),
                rating=float(r["rating"]),
                open_hours=r["open_hours"],
                is_open=bool(r["is_open"]),
                price_band=int(r["price_band"]),
            )
            await db.merge(obj)
            rests_seeded += 1
        await db.commit()

    if existing_dish_count < 3000:
        dishes = json.loads(dishes_path.read_text(encoding="utf-8"))
        for d in dishes:
            obj = Dish(
                id=d["id"],
                restaurant_id=d["restaurant_id"],
                name=d["name"],
                veg_type=d["veg_type"],
                jain_friendly=bool(d["jain_friendly"]),
                spice_level=int(d["spice_level"]),
                allergens=list(d.get("allergens", [])),
                price=int(d["price"]),
                prep_minutes=int(d["prep_minutes"]),
                rating=float(d["rating"]),
            )
            await db.merge(obj)
            dishes_seeded += 1
        await db.commit()

    # Seed convenient demo users (only if missing)
    demo_users = [
        {
            "id": "demo-veg-bengaluru",
            "email": "priya@twiggy.demo",
            "name": "Priya Nair",
            "password": "twiggy-demo-password",
            "city": "Bengaluru",
            "address_text": "Indiranagar 100ft Rd, Bengaluru",
            "diet": "veg",
            "allergens": ["peanut"],
            "default_budget": 500,
        },
        {
            "id": "demo-jain-mumbai",
            "email": "aarav@twiggy.demo",
            "name": "Aarav Shah",
            "password": "twiggy-demo-password",
            "city": "Mumbai",
            "address_text": "Bandra West, Mumbai",
            "diet": "jain",
            "allergens": ["gluten"],
            "default_budget": 450,
        },
        {
            "id": "demo-nonveg-chennai",
            "email": "karthik@twiggy.demo",
            "name": "Karthik Subramanian",
            "password": "twiggy-demo-password",
            "city": "Chennai",
            "address_text": "Adyar, Chennai",
            "diet": "nonveg",
            "allergens": ["shellfish"],
            "default_budget": 600,
        },
    ]
    demos_created = 0
    for du in demo_users:
        exists = (await db.execute(select(User).where(User.email == du["email"]))).scalar_one_or_none()
        if exists:
            continue
        city, lat, lng = await get_city_centroid(db, du["city"])
        db.add(
            User(
                id=du["id"],
                email=du["email"],
                password_hash=hash_password(du["password"]),
                name=du["name"],
                city=city,
                address_text=du["address_text"],
                lat=lat,
                lng=lng,
                diet=du["diet"],
                allergens=du["allergens"],
                default_budget=du["default_budget"],
                is_eval=False,
            )
        )
        demos_created += 1
    if demos_created:
        await db.commit()

    return {
        "restaurants_seeded": rests_seeded,
        "dishes_seeded": dishes_seeded,
        "total_restaurants": (await db.execute(select(func.count(Restaurant.id)))).scalar_one(),
        "total_dishes": (await db.execute(select(func.count(Dish.id)))).scalar_one(),
        "flagged_injections": flagged_injections,
        "demo_users_created": demos_created,
    }


async def _main() -> None:
    await init_db()
    async with AsyncSessionLocal() as db:
        summary = await seed_database(db)
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(_main())
