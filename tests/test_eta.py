"""Tests for Haversine ETA, midnight-crossing IST hours, and order simulator cancellation rules."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.services.eta import IST, estimate_eta_minutes, haversine_km, is_restaurant_open, is_within_open_hours_ist
from app.services.simulator import can_cancel_status, compute_simulated_status


def test_haversine_and_eta():
    dist = haversine_km(12.9716, 77.5946, 12.9716, 77.5946)
    assert dist == 0.0
    d_km, eta = estimate_eta_minutes(
        prep_minutes=15,
        rest_lat=12.9716,
        rest_lng=77.5946,
        user_lat=12.9816,
        user_lng=77.5946,
        km_travel_minutes=3.0,
    )
    assert 1.0 <= d_km <= 1.2
    assert eta == 15 + 4  # ceil(1.11 * 3) = 4


def test_midnight_crossing_ist_hours():
    late_night = datetime(2026, 12, 24, 1, 15, tzinfo=IST)
    evening = datetime(2026, 12, 24, 20, 0, tzinfo=IST)
    afternoon = datetime(2026, 12, 24, 14, 0, tzinfo=IST)

    assert is_within_open_hours_ist("18:00-02:00", now=late_night) is True
    assert is_within_open_hours_ist("18:00-02:00", now=evening) is True
    assert is_within_open_hours_ist("18:00-02:00", now=afternoon) is False

    # Flag is_open=False always blocks regardless of ENFORCE_OPEN_HOURS
    open_now, _ = is_restaurant_open(is_open_flag=False, open_hours="10:00-23:00", enforce_open_hours=False)
    assert open_now is False


def test_order_simulator_lifecycle_and_cancel_window():
    placed = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    s0, _ = compute_simulated_status(placed_at=placed, stored_status="PLACED", now=placed, speed=1.0)
    s1, _ = compute_simulated_status(placed_at=placed, stored_status="PLACED", now=placed + timedelta(seconds=35), speed=1.0)
    s2, _ = compute_simulated_status(placed_at=placed, stored_status="PLACED", now=placed + timedelta(seconds=95), speed=1.0)
    s3, _ = compute_simulated_status(placed_at=placed, stored_status="PLACED", now=placed + timedelta(seconds=190), speed=1.0)
    s4, _ = compute_simulated_status(placed_at=placed, stored_status="PLACED", now=placed + timedelta(seconds=320), speed=1.0)

    assert (s0, s1, s2, s3, s4) == ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
    assert can_cancel_status(s0) is True
    assert can_cancel_status(s1) is True
    assert can_cancel_status(s2) is False
    assert can_cancel_status(s3) is False
    assert can_cancel_status(s4) is False
