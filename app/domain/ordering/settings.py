"""Настройки сценария заказа из ``business_settings`` (с безопасными дефолтами)."""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_TIMEZONE = "Africa/Cairo"
DEFAULT_HOLD_MINUTES = 30
DEFAULT_ADMIN_REVIEW_HOURS = 24
DEFAULT_ACCEPT_HOURS = 2
DEFAULT_PREORDER_HORIZON_DAYS = 60

SETTING_KEYS: tuple[str, ...] = (
    "orders_paused",
    "reservation_hold_minutes",
    "admin_review_hours",
    "accept_hours",
    "pickup_address",
    "pickup_hours",
    "timezone",
    "preorder_horizon_days",
)


@dataclass(frozen=True, slots=True)
class FlowSettings:
    orders_paused: bool = False
    reservation_hold_minutes: int = DEFAULT_HOLD_MINUTES
    admin_review_hours: int = DEFAULT_ADMIN_REVIEW_HOURS
    accept_hours: int = DEFAULT_ACCEPT_HOURS
    pickup_address: str | None = None
    pickup_hours: str | None = None
    timezone: str = DEFAULT_TIMEZONE
    preorder_horizon_days: int = DEFAULT_PREORDER_HORIZON_DAYS
