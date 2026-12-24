"""Чтение ``business_settings`` с дефолтами для сценария заказа."""

from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.admins import BusinessSetting
from app.domain.ordering.settings import (
    DEFAULT_ACCEPT_HOURS,
    DEFAULT_ADMIN_REVIEW_HOURS,
    DEFAULT_HOLD_MINUTES,
    DEFAULT_PREORDER_HORIZON_DAYS,
    DEFAULT_TIMEZONE,
    SETTING_KEYS,
    FlowSettings,
)


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes", "on"}:
            return True
        if lowered in {"false", "0", "no", "off"}:
            return False
    return default


def _as_positive_int(value: Any, default: int) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number > 0 else default


def _as_non_negative_int(value: Any, default: int) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number >= 0 else default


def _as_optional_text(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    return None


def _as_timezone(value: Any) -> str:
    if isinstance(value, str) and value.strip():
        candidate = value.strip()
        try:
            ZoneInfo(candidate)
        except (ZoneInfoNotFoundError, ValueError):
            return DEFAULT_TIMEZONE
        return candidate
    return DEFAULT_TIMEZONE


class BusinessSettingsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_raw(self, keys: tuple[str, ...] = SETTING_KEYS) -> dict[str, Any]:
        rows = (
            await self.session.execute(
                select(BusinessSetting.key, BusinessSetting.value).where(
                    BusinessSetting.key.in_(keys)
                )
            )
        ).all()
        return {key: value for key, value in rows}

    async def get_flow_settings(self) -> FlowSettings:
        values = await self.get_raw()
        return FlowSettings(
            orders_paused=_as_bool(values.get("orders_paused"), False),
            reservation_hold_minutes=_as_positive_int(
                values.get("reservation_hold_minutes"), DEFAULT_HOLD_MINUTES
            ),
            admin_review_hours=_as_positive_int(
                values.get("admin_review_hours"), DEFAULT_ADMIN_REVIEW_HOURS
            ),
            accept_hours=_as_positive_int(
                values.get("accept_hours"), DEFAULT_ACCEPT_HOURS
            ),
            pickup_address=_as_optional_text(values.get("pickup_address")),
            pickup_hours=_as_optional_text(values.get("pickup_hours")),
            timezone=_as_timezone(values.get("timezone")),
            preorder_horizon_days=_as_non_negative_int(
                values.get("preorder_horizon_days"), DEFAULT_PREORDER_HORIZON_DAYS
            ),
        )
