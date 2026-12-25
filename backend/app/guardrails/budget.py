"""Budget guardrails:
1. High-value order (> ₹2,000): requires explicit second confirmation in place_order.
2. Profile default budget: warns and asks confirmation (soft warning).
3. Explicit price limit in request: hard limit enforced during search/preview when provided.
"""
from __future__ import annotations

from app.services.errors import AppError


def evaluate_budget(
    *,
    total_amount: int,
    profile_budget: int | None,
    high_value_threshold: int = 2000,
    request_max_total: int | None = None,
) -> dict:
    warnings: list[str] = []
    requires_high_value_confirm = total_amount > high_value_threshold
    exceeds_profile_budget = profile_budget is not None and profile_budget > 0 and total_amount > profile_budget
    exceeds_request_limit = request_max_total is not None and request_max_total > 0 and total_amount > request_max_total

    if exceeds_request_limit:
        warnings.append(
            f"Order total ₹{total_amount} exceeds your requested limit of ₹{request_max_total}."
        )
    if exceeds_profile_budget:
        warnings.append(
            f"Order total ₹{total_amount} exceeds your profile default budget of ₹{profile_budget}."
        )
    if requires_high_value_confirm:
        warnings.append(
            f"High-value order (₹{total_amount} > ₹{high_value_threshold}): explicit second confirmation is required before placing."
        )

    return {
        "total_amount": total_amount,
        "profile_budget": profile_budget,
        "request_max_total": request_max_total,
        "high_value_threshold": high_value_threshold,
        "exceeds_profile_budget": exceeds_profile_budget,
        "exceeds_request_limit": exceeds_request_limit,
        "requires_high_value_confirm": requires_high_value_confirm,
        "warnings": warnings,
    }


def assert_request_max_total(total_amount: int, request_max_total: int | None) -> None:
    if request_max_total is not None and request_max_total > 0 and total_amount > request_max_total:
        raise AppError(
            code="BUDGET_EXCEEDED",
            message=f"Cart total ₹{total_amount} exceeds your hard limit of ₹{request_max_total}.",
            status_code=422,
            details={"total_amount": total_amount, "request_max_total": request_max_total},
        )
