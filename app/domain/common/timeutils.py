"""Время: хранение в UTC, бизнес-дата — в часовом поясе бизнеса (Africa/Cairo)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo


def utc_now() -> datetime:
    return datetime.now(UTC)


def business_timezone(tz: str | ZoneInfo = "Africa/Cairo") -> ZoneInfo:
    return tz if isinstance(tz, ZoneInfo) else ZoneInfo(tz)


def business_date(moment: datetime, tz: str | ZoneInfo = "Africa/Cairo") -> date:
    """Локальная бизнес-дата для момент времени (moment обязан быть с tzinfo)."""
    if moment.tzinfo is None:
        raise ValueError("moment должен быть timezone-aware")
    return moment.astimezone(business_timezone(tz)).date()
