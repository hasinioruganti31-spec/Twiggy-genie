"""ETA calculation (Haversine + prep time) and IST open-hours checks."""
from __future__ import annotations

import math
from datetime import datetime, time, timezone, timedelta

from app.config import get_settings

IST = timezone(timedelta(hours=5, minutes=30))


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance between two lat/lng points in kilometres."""
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, max(0.0, a))))


def travel_minutes(distance_km: float, km_travel_minutes: float | None = None) -> int:
    rate = km_travel_minutes if km_travel_minutes is not None else get_settings().km_travel_minutes
    return max(1, math.ceil(distance_km * rate))


def estimate_eta_minutes(
    *,
    prep_minutes: int,
    rest_lat: float,
    rest_lng: float,
    user_lat: float,
    user_lng: float,
    km_travel_minutes: float | None = None,
) -> tuple[float, int]:
    """Return (distance_km rounded to 2dp, eta_minutes = prep + travel)."""
    dist = haversine_km(rest_lat, rest_lng, user_lat, user_lng)
    t_min = travel_minutes(dist, km_travel_minutes)
    return round(dist, 2), int(prep_minutes) + t_min


def _parse_hhmm(value: str) -> time:
    hh, mm = value.strip().split(":")
    return time(int(hh), int(mm))


def is_within_open_hours_ist(open_hours: str, now: datetime | None = None) -> bool:
    """Check whether `now` (in IST) falls inside `open_hours` like '10:00-23:00' or '18:00-02:00'."""
    if not open_hours or "-" not in open_hours:
        return True
    start_str, end_str = open_hours.split("-", 1)
    start_t = _parse_hhmm(start_str)
    end_t = _parse_hhmm(end_str)
    ref = (now or datetime.now(IST)).astimezone(IST).time()

    if start_t <= end_t:
        return start_t <= ref < end_t
    # Crosses midnight (e.g., 18:00-02:00)
    return ref >= start_t or ref < end_t


def is_restaurant_open(
    *,
    is_open_flag: bool,
    open_hours: str,
    enforce_open_hours: bool | None = None,
    now: datetime | None = None,
) -> tuple[bool, str | None]:
    """Return (is_open_now, reason_if_closed)."""
    if not is_open_flag:
        return False, "Restaurant is currently closed."
    should_enforce = (
        get_settings().enforce_open_hours
        if enforce_open_hours is None
        else enforce_open_hours
    )
    if should_enforce and not is_within_open_hours_ist(open_hours, now=now):
        return False, f"Restaurant is outside operating hours ({open_hours} IST)."
    return True, None
