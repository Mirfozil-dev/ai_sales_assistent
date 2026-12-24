"""Сетка inline-календаря по месяцам и локализованные подписи (Babel)."""

from __future__ import annotations

import calendar as pycalendar
from datetime import date

from babel.dates import get_day_names, get_month_names

# Понедельник — первый день сетки; для арабского колонки зеркалируются.
MONDAY_FIRST_COLUMNS: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = (year * 12 + (month - 1)) + delta
    return index // 12, index % 12 + 1


def month_calendar(year: int, month: int) -> list[list[date | None]]:
    """Недели месяца (понедельник первым); дни соседних месяцев — None."""
    weeks = pycalendar.Calendar(firstweekday=0).monthdatescalendar(year, month)
    return [[day if day.month == month else None for day in week] for week in weeks]


def mirror_weeks(weeks: list[list[date | None]]) -> list[list[date | None]]:
    """Отразить колонки недели для RTL (арабский): воскресенье становится слева."""
    return [list(reversed(week)) for week in weeks]


def weekday_headers(locale: str, *, mirror: bool = False) -> list[str]:
    names = get_day_names("short", locale=locale)
    columns = tuple(reversed(MONDAY_FIRST_COLUMNS)) if mirror else MONDAY_FIRST_COLUMNS
    return [str(names[index]) for index in columns]


def month_title(year: int, month: int, locale: str) -> str:
    months = get_month_names("wide", locale=locale)
    return f"{months[month]} {year}"
