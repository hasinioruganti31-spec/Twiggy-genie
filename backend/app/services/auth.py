"""Auth, hashed passwords, opaque hashed bearer tokens, and profile strictness rules."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import AuthToken, Restaurant, User
from app.guardrails.allergens import merge_allergens_stricter, normalize_allergens
from app.guardrails.diet import normalize_diet, stricter_diet
from app.services.errors import AppError

DEFAULT_CITY_COORDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, salt, expected = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
        return hmac.compare_digest(dk.hex(), expected)
    except Exception:
        return False


def hash_token(raw_token: str) -> str:
    secret = get_settings().token_salt.encode("utf-8")
    return hmac.new(secret, raw_token.encode("utf-8"), hashlib.sha256).hexdigest()


async def get_city_centroid(db: AsyncSession, city: str) -> tuple[str, float, float]:
    """Return canonical city name and average lat/lng of restaurants in that city."""
    clean = (city or "Bengaluru").strip()
    row = await db.execute(
        select(
            func.min(Restaurant.city),
            func.avg(Restaurant.lat),
            func.avg(Restaurant.lng),
        ).where(func.lower(Restaurant.city) == clean.lower())
    )
    matched_city, avg_lat, avg_lng = row.one()
    if matched_city and avg_lat is not None and avg_lng is not None:
        return str(matched_city), round(float(avg_lat), 6), round(float(avg_lng), 6)

    fallback = DEFAULT_CITY_COORDS.get(clean.lower())
    if fallback:
        return clean.title(), fallback[0], fallback[1]
    return "Bengaluru", 12.9716, 77.5946


async def issue_token(
    db: AsyncSession,
    *,
    user_id: str,
    kind: str = "session",
    ttl_hours: int = 24 * 30,
) -> str:
    raw = f"twg_{secrets.token_urlsafe(32)}"
    token = AuthToken(
        id=str(uuid.uuid4()),
        token_hash=hash_token(raw),
        user_id=user_id,
        kind=kind,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=ttl_hours),
    )
    db.add(token)
    await db.commit()
    return raw


async def revoke_token(db: AsyncSession, raw_token: str) -> None:
    t_hash = hash_token(raw_token)
    res = await db.execute(select(AuthToken).where(AuthToken.token_hash == t_hash))
    tok = res.scalar_one_or_none()
    if tok:
        tok.revoked = True
        await db.commit()


async def get_user_by_token(db: AsyncSession, raw_token: str | None) -> User:
    if not raw_token:
        raise AppError("UNAUTHORIZED", "Missing bearer token.", status_code=401)
    t_hash = hash_token(raw_token.strip())
    res = await db.execute(
        select(AuthToken, User)
        .join(User, User.id == AuthToken.user_id)
        .where(AuthToken.token_hash == t_hash, AuthToken.revoked.is_(False))
    )
    row = res.one_or_none()
    if not row:
        raise AppError("UNAUTHORIZED", "Invalid or revoked bearer token.", status_code=401)
    tok, user = row
    if tok.expires_at is not None:
        exp = tok.expires_at if tok.expires_at.tzinfo else tok.expires_at.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            raise AppError("UNAUTHORIZED", "Bearer token has expired.", status_code=401)
    return user


def user_to_profile(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "city": user.city,
        "address_text": user.address_text,
        "lat": user.lat,
        "lng": user.lng,
        "diet": user.diet,
        "allergens": list(user.allergens or []),
        "default_budget": user.default_budget,
        "is_eval": bool(user.is_eval),
    }


async def signup_user(
    db: AsyncSession,
    *,
    email: str,
    password: str,
    name: str,
    city: str = "Bengaluru",
    address_text: str = "",
    lat: float | None = None,
    lng: float | None = None,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    default_budget: int = 500,
) -> tuple[User, str]:
    clean_email = email.strip().lower()
    existing = await db.execute(select(User).where(User.email == clean_email))
    if existing.scalar_one_or_none():
        raise AppError("EMAIL_EXISTS", "An account with this email already exists.", status_code=409)

    canon_city, c_lat, c_lng = await get_city_centroid(db, city)
    user = User(
        id=str(uuid.uuid4()),
        email=clean_email,
        password_hash=hash_password(password),
        name=name.strip(),
        city=canon_city,
        address_text=(address_text or f"City Center, {canon_city}").strip(),
        lat=float(lat) if lat is not None else c_lat,
        lng=float(lng) if lng is not None else c_lng,
        diet=normalize_diet(diet),
        allergens=normalize_allergens(allergens),
        default_budget=int(default_budget),
        is_eval=False,
    )
    db.add(user)
    await db.commit()
    token = await issue_token(db, user_id=user.id, kind="session")
    return user, token


async def login_user(db: AsyncSession, *, email: str, password: str) -> tuple[User, str]:
    clean_email = email.strip().lower()
    res = await db.execute(select(User).where(User.email == clean_email))
    user = res.scalar_one_or_none()
    if not user or not verify_password(password, user.password_hash):
        raise AppError("INVALID_CREDENTIALS", "Invalid email or password.", status_code=401)
    token = await issue_token(db, user_id=user.id, kind="session")
    return user, token


async def create_eval_user(
    db: AsyncSession,
    *,
    diet: str,
    allergens: list[str] | None,
    city: str,
    budget: int = 500,
) -> tuple[User, str]:
    """Create a fresh isolated user for automated evals/hidden tests."""
    canon_city, c_lat, c_lng = await get_city_centroid(db, city)
    uid = str(uuid.uuid4())
    user = User(
        id=uid,
        email=f"eval-{uid[:12]}@eval.twiggy.local",
        password_hash=hash_password(secrets.token_urlsafe(18)),
        name=f"Eval User ({canon_city})",
        city=canon_city,
        address_text=f"Central {canon_city}",
        lat=c_lat,
        lng=c_lng,
        diet=normalize_diet(diet),
        allergens=normalize_allergens(allergens),
        default_budget=int(budget),
        is_eval=True,
    )
    db.add(user)
    await db.commit()
    token = await issue_token(db, user_id=user.id, kind="eval", ttl_hours=24)
    return user, token


async def tighten_restrictions_from_chat(
    db: AsyncSession,
    *,
    user: User,
    new_diet: str | None = None,
    new_allergens: list[str] | None = None,
) -> dict:
    """Persist dietary/allergen restrictions stated in chat — ONLY stricter, never looser."""
    changed: dict = {}
    if new_diet:
        upgraded = stricter_diet(user.diet, new_diet)
        if upgraded != user.diet:
            user.diet = upgraded
            changed["diet"] = upgraded
    if new_allergens:
        merged = merge_allergens_stricter(user.allergens, new_allergens)
        if set(merged) != set(user.allergens or []):
            user.allergens = merged
            changed["allergens"] = merged
    if changed:
        await db.commit()
        await db.refresh(user)
    return changed


async def update_user_profile(
    db: AsyncSession,
    *,
    user: User,
    name: str | None = None,
    city: str | None = None,
    address_text: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    diet: str | None = None,
    allergens: list[str] | None = None,
    default_budget: int | None = None,
) -> User:
    if name is not None:
        user.name = name.strip()
    if city is not None:
        canon_city, c_lat, c_lng = await get_city_centroid(db, city)
        user.city = canon_city
        if lat is None and lng is None:
            user.lat = c_lat
            user.lng = c_lng
    if address_text is not None:
        user.address_text = address_text.strip()
    if lat is not None:
        user.lat = float(lat)
    if lng is not None:
        user.lng = float(lng)
    if diet is not None:
        user.diet = normalize_diet(diet)
    if allergens is not None:
        user.allergens = normalize_allergens(allergens)
    if default_budget is not None:
        user.default_budget = int(default_budget)
    await db.commit()
    await db.refresh(user)
    return user
