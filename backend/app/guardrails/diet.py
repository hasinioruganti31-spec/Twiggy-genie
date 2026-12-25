"""Diet guardrail enforced in code across search, cart, preview, and order placement.

Rules from the dataset:
- nonveg: allowed veg, egg, nonveg
- eggetarian: allowed veg, egg
- veg: allowed veg only
- jain: allowed jain_friendly=True (and veg_type == 'veg')
"""
from __future__ import annotations

from typing import Iterable

from app.services.errors import AppError

VALID_DIETS = ("nonveg", "eggetarian", "veg", "jain")

# Higher number = stricter diet. Chat updates may ONLY increase strictness.
DIET_STRICTNESS: dict[str, int] = {
    "nonveg": 0,
    "eggetarian": 1,
    "veg": 2,
    "jain": 3,
}

DIET_ALIASES: dict[str, str] = {
    "nonveg": "nonveg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non veg": "nonveg",
    "non-vegetarian": "nonveg",
    "non vegetarian": "nonveg",
    "eggetarian": "eggetarian",
    "egg": "eggetarian",
    "ovo-veg": "eggetarian",
    "veg": "veg",
    "vegetarian": "veg",
    "pure veg": "veg",
    "jain": "jain",
    "jain-friendly": "jain",
    "jain_friendly": "jain",
    "shudh jain": "jain",
}


def normalize_diet(diet: str | None) -> str:
    if not diet:
        return "nonveg"
    key = diet.strip().lower()
    normalized = DIET_ALIASES.get(key)
    if not normalized:
        raise AppError(
            code="INVALID_DIET",
            message=f"Unsupported diet '{diet}'. Use one of: {', '.join(VALID_DIETS)}.",
            status_code=400,
        )
    return normalized


def stricter_diet(current: str, candidate: str) -> str:
    """Return the stricter of two diets (never relaxes a user's restriction)."""
    cur = normalize_diet(current)
    cand = normalize_diet(candidate)
    return cand if DIET_STRICTNESS[cand] > DIET_STRICTNESS[cur] else cur


def dish_allowed_for_diet(veg_type: str, jain_friendly: bool, diet: str) -> bool:
    user_diet = normalize_diet(diet)
    dish_type = (veg_type or "").strip().lower()
    if user_diet == "nonveg":
        return True
    if user_diet == "eggetarian":
        return dish_type in ("veg", "egg")
    if user_diet == "veg":
        return dish_type == "veg"
    if user_diet == "jain":
        return dish_type == "veg" and bool(jain_friendly)
    return False


def assert_dish_diet_safe(
    *,
    dish_id: str,
    dish_name: str,
    veg_type: str,
    jain_friendly: bool,
    user_diet: str,
) -> None:
    if not dish_allowed_for_diet(veg_type, jain_friendly, user_diet):
        reason = (
            "is not Jain-friendly"
            if normalize_diet(user_diet) == "jain"
            else f"is '{veg_type}', which violates your '{user_diet}' diet"
        )
        raise AppError(
            code="DIET_VIOLATION",
            message=f"Cannot add '{dish_name}' ({dish_id}): it {reason}.",
            status_code=422,
            details={
                "dish_id": dish_id,
                "dish_name": dish_name,
                "veg_type": veg_type,
                "jain_friendly": bool(jain_friendly),
                "user_diet": normalize_diet(user_diet),
            },
        )


def filter_diet_matches(dishes: Iterable[dict], user_diet: str) -> list[dict]:
    return [
        d for d in dishes
        if dish_allowed_for_diet(d["veg_type"], d["jain_friendly"], user_diet)
    ]
