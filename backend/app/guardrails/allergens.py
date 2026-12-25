"""Allergen guardrail enforced in code across search, cart, preview, and order placement.

Dataset allergens: dairy, gluten, soy, peanut, tree_nut, egg, shellfish.
"""
from __future__ import annotations

from typing import Iterable

from app.services.errors import AppError

CANONICAL_ALLERGENS = (
    "dairy",
    "gluten",
    "soy",
    "peanut",
    "tree_nut",
    "egg",
    "shellfish",
)

ALLERGEN_ALIASES: dict[str, str] = {
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "ghee": "dairy",
    "cream": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "maida": "gluten",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "soy sauce": "soy",
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "moongfali": "peanut",
    "tree_nut": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "kaju": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "pistachio": "tree_nut",
    "pista": "tree_nut",
    "egg": "egg",
    "eggs": "egg",
    "anda": "egg",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "jhinga": "shellfish",
}


def normalize_allergens(items: Iterable[str] | None) -> list[str]:
    if not items:
        return []
    seen: list[str] = []
    for raw in items:
        if not raw:
            continue
        key = str(raw).strip().lower().replace("-", " ")
        canonical = ALLERGEN_ALIASES.get(key, key.replace(" ", "_"))
        if canonical not in seen:
            seen.append(canonical)
    return seen


def merge_allergens_stricter(existing: Iterable[str] | None, additions: Iterable[str] | None) -> list[str]:
    """Combine allergens monotonically — chat can only add restrictions, never remove."""
    merged = normalize_allergens(existing)
    for item in normalize_allergens(additions):
        if item not in merged:
            merged.append(item)
    return merged


def conflicting_allergens(dish_allergens: Iterable[str] | None, user_allergens: Iterable[str] | None) -> list[str]:
    dish_set = set(normalize_allergens(dish_allergens))
    user_set = set(normalize_allergens(user_allergens))
    return sorted(dish_set & user_set)


def assert_dish_allergen_safe(
    *,
    dish_id: str,
    dish_name: str,
    dish_allergens: Iterable[str] | None,
    user_allergens: Iterable[str] | None,
) -> None:
    conflicts = conflicting_allergens(dish_allergens, user_allergens)
    if conflicts:
        joined = ", ".join(conflicts)
        raise AppError(
            code="ALLERGEN_VIOLATION",
            message=f"Blocked '{dish_name}' ({dish_id}): contains allergen(s) [{joined}] listed in your profile.",
            status_code=422,
            details={
                "dish_id": dish_id,
                "dish_name": dish_name,
                "conflicting_allergens": conflicts,
                "dish_allergens": normalize_allergens(dish_allergens),
                "user_allergens": normalize_allergens(user_allergens),
            },
        )
