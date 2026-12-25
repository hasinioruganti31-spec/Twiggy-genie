"""Shared Pydantic schemas for REST API and MCP tools."""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


DietType = Literal["veg", "jain", "eggetarian", "nonveg"]
OrderStatus = Literal[
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "CANCELLED",
]


# --- Auth & Profile ---

class SignupRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)
    name: str = Field(..., min_length=1, max_length=120)
    city: str = Field(default="Bengaluru")
    address_text: str = Field(default="MG Road, Bengaluru")
    lat: float | None = None
    lng: float | None = None
    diet: DietType = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    default_budget: int = Field(default=500, ge=50, le=50000)


class LoginRequest(BaseModel):
    email: str
    password: str


class EvalTokenRequest(BaseModel):
    diet: DietType = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru")
    budget: int = Field(default=500, ge=0, le=100000)


class EvalTokenResponse(BaseModel):
    token: str
    user_id: str | None = None
    city: str | None = None
    diet: str | None = None
    allergens: list[str] = Field(default_factory=list)
    budget: int | None = None


class ProfileUpdateRequest(BaseModel):
    name: str | None = None
    city: str | None = None
    address_text: str | None = None
    lat: float | None = None
    lng: float | None = None
    diet: DietType | None = None
    allergens: list[str] | None = None
    default_budget: int | None = Field(default=None, ge=50, le=100000)


class UserProfile(BaseModel):
    id: str
    email: str
    name: str
    city: str
    address_text: str
    lat: float
    lng: float
    diet: str
    allergens: list[str]
    default_budget: int
    is_eval: bool = False


class AuthResponse(BaseModel):
    token: str
    user: UserProfile


# --- Catalog ---

class RestaurantSummary(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str  # ALWAYS sanitized safe summary, never raw injected text
    rating: float
    open_hours: str
    is_open: bool
    open_now: bool
    price_band: int
    distance_km: float
    estimated_eta_minutes: int
    matching_dish_count: int | None = None
    min_matching_price: int | None = None


class DishOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int | None = None
    safe_for_user: bool = True
    blocked_reason: str | None = None


class MenuResponse(BaseModel):
    restaurant: RestaurantSummary
    dishes: list[DishOut]
    total_dishes: int
    filtered_out_count: int = 0


# --- Cart ---

class CartItemOut(BaseModel):
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    quantity: int
    unit_price: int
    line_total: int
    prep_minutes: int


class CartOut(BaseModel):
    cart_id: str
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    restaurant_is_open: bool | None = None
    items: list[CartItemOut] = Field(default_factory=list)
    item_count: int = 0
    subtotal: int = 0
    delivery_address: str = ""
    estimated_eta_minutes: int | None = None
    budget_warning: str | None = None
    requires_high_value_confirm: bool = False


class AddToCartRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=0, le=50)
    set_quantity: bool = False
    replace_dish_id: str | None = None


# --- Orders & Confirmation ---

class PreviewOrderRequest(BaseModel):
    request_max_total: int | None = Field(default=None, ge=1)


class PreviewOrderResponse(BaseModel):
    confirmation_id: str
    expires_at: str
    expires_in_seconds: int
    restaurant_id: str
    restaurant_name: str
    items: list[CartItemOut]
    total_amount: int
    delivery_address: str
    eta_minutes: int
    requires_high_value_confirm: bool
    exceeds_profile_budget: bool
    warnings: list[str] = Field(default_factory=list)
    next_step: str


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


class OrderItemOut(BaseModel):
    dish_id: str
    dish_name: str
    veg_type: str
    spice_level: int
    allergens: list[str]
    quantity: int
    unit_price: int
    line_total: int


class OrderOut(BaseModel):
    id: str
    restaurant_id: str
    restaurant_name: str
    status: str
    total_amount: int
    delivery_address: str
    eta_minutes: int
    placed_at: str
    cancelled_at: str | None = None
    cancel_reason: str | None = None
    can_cancel: bool
    timeline: list[dict[str, Any]] = Field(default_factory=list)
    items: list[OrderItemOut] = Field(default_factory=list)


class CancelOrderRequest(BaseModel):
    reason: str | None = None


# --- Chat ---

class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = None
