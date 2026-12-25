"""Order lifecycle simulator deriving status deterministically from timestamps.

Lifecycle: PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
Cancellation allowed ONLY in PLACED or ACCEPTED.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.config import get_settings

LIFECYCLE_STAGES = [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
]

# Seconds after `placed_at` when simulator_speed = 1.0
STAGE_OFFSETS_SECONDS: dict[str, float] = {
    "PLACED": 0.0,
    "ACCEPTED": 30.0,
    "PREPARING": 90.0,
    "OUT_FOR_DELIVERY": 180.0,
    "DELIVERED": 300.0,
}

CANCELLABLE_STATUSES = frozenset({"PLACED", "ACCEPTED"})


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_simulated_status(
    *,
    placed_at: datetime,
    stored_status: str,
    now: datetime | None = None,
    speed: float | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Return (current_status, timeline_steps)."""
    if stored_status == "CANCELLED":
        return "CANCELLED", [
            {"status": "PLACED", "completed": True, "at": _ensure_utc(placed_at).isoformat()},
            {"status": "CANCELLED", "completed": True},
        ]

    sim_speed = max(0.01, speed if speed is not None else get_settings().simulator_speed)
    ref = _ensure_utc(now or datetime.now(timezone.utc))
    placed = _ensure_utc(placed_at)
    elapsed = max(0.0, (ref - placed).total_seconds()) * sim_speed

    current = "PLACED"
    timeline: list[dict[str, Any]] = []
    for stage in LIFECYCLE_STAGES:
        offset = STAGE_OFFSETS_SECONDS[stage]
        reached = elapsed >= offset
        if reached:
            current = stage
        eta_secs_left = max(0, int((offset - elapsed) / sim_speed)) if not reached else 0
        timeline.append(
            {
                "status": stage,
                "completed": reached,
                "eta_seconds_remaining": eta_secs_left,
            }
        )
    return current, timeline


def can_cancel_status(status: str) -> bool:
    return status in CANCELLABLE_STATUSES
