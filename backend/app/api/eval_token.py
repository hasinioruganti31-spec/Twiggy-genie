"""Required automated test contract: POST /api/eval/token.

Creates a fresh isolated user with the requested profile (address defaults to the
average lat/lng of that city's restaurants) and returns {"token": "..."} usable
as the MCP bearer token on /mcp.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas import EvalTokenRequest, EvalTokenResponse
from app.services.auth import create_eval_user

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token", response_model=EvalTokenResponse)
async def issue_eval_token(payload: EvalTokenRequest, db: AsyncSession = Depends(get_db)):
    user, token = await create_eval_user(
        db,
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        budget=payload.budget,
    )
    return {
        "token": token,
        "user_id": user.id,
        "city": user.city,
        "diet": user.diet,
        "allergens": list(user.allergens or []),
        "budget": user.default_budget,
    }
