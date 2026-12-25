"""Auth and user profile routes (/api/auth/*)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import extract_bearer_token, get_current_user
from app.db.models import User
from app.db.session import get_db
from app.schemas import AuthResponse, LoginRequest, ProfileUpdateRequest, SignupRequest, UserProfile
from app.services.auth import (
    login_user,
    revoke_token,
    signup_user,
    update_user_profile,
    user_to_profile,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/signup", response_model=AuthResponse, status_code=201)
async def signup(payload: SignupRequest, db: AsyncSession = Depends(get_db)):
    user, token = await signup_user(
        db,
        email=payload.email,
        password=payload.password,
        name=payload.name,
        city=payload.city,
        address_text=payload.address_text,
        lat=payload.lat,
        lng=payload.lng,
        diet=payload.diet,
        allergens=payload.allergens,
        default_budget=payload.default_budget,
    )
    return {"token": token, "user": user_to_profile(user)}


@router.post("/login", response_model=AuthResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    user, token = await login_user(db, email=payload.email, password=payload.password)
    return {"token": token, "user": user_to_profile(user)}


@router.post("/logout")
async def logout(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    token = extract_bearer_token(authorization)
    if token:
        await revoke_token(db, token)
    return {"ok": True}


@router.get("/me", response_model=UserProfile)
async def me(user: User = Depends(get_current_user)):
    return user_to_profile(user)


@router.patch("/profile", response_model=UserProfile)
async def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    updated = await update_user_profile(
        db,
        user=user,
        name=payload.name,
        city=payload.city,
        address_text=payload.address_text,
        lat=payload.lat,
        lng=payload.lng,
        diet=payload.diet,
        allergens=payload.allergens,
        default_budget=payload.default_budget,
    )
    return user_to_profile(updated)
