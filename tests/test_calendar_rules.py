"""Чистые тесты доступности дат и сетки inline-календаря."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

from app.domain.calendar.availability import (
    CartRequirement,
    DateAvailabilityInput,
    DateState,
    StockSnapshot,
    evaluate_date,
    missing_today_stock,
)
from app.domain.calendar.month import (
    mirror_weeks,
    month_calendar,
    month_title,
    shift_month,
    weekday_headers,
)
from app.domain.ordering.statuses import FulfillmentMode

TODAY = date(2026, 12, 24)
NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
PRODUCT_ID = uuid.uuid4()
OTHER_ID = uuid.uuid4()


def _req(
    *,
    mode: FulfillmentMode = FulfillmentMode.PREORDER,
    qty_pieces: int = 4,
    lead_time_days: int = 0,
    product_id: uuid.UUID = PRODUCT_ID,
) -> CartRequirement:
    return CartRequirement(
        product_id=product_id,
        mode=mode,
        qty_pieces=qty_pieces,
        lead_time_days=lead_time_days,
    )


def _input(**overrides: object) -> DateAvailabilityInput:
    values: dict[str, object] = {
        "date": TODAY,
        "today": TODAY,
        "now": NOW,
        "calendar_exists": True,
        "calendar_enabled": True,
        "capacity_exists": True,
        "max_orders": 10,
    }
    values.update(overrides)
    return DateAvailabilityInput(**values)  # type: ignore[arg-type]


def test_date_unavailable_without_open_calendar_and_capacity() -> None:
    req = _req()
    assert evaluate_date([req], _input(calendar_exists=False)) is DateState.UNAVAILABLE
    assert evaluate_date([req], _input(calendar_enabled=False)) is DateState.UNAVAILABLE
    assert evaluate_date([req], _input(capacity_exists=False)) is DateState.UNAVAILABLE
    assert evaluate_date([req], _input(max_orders=None)) is DateState.UNAVAILABLE
    assert evaluate_date([req], _input(capacity_closed=True)) is DateState.UNAVAILABLE
    assert evaluate_date([req], _input(orders_paused=True)) is DateState.UNAVAILABLE


def test_past_deadline_and_horizon_dates_are_unavailable() -> None:
    req = _req()
    assert evaluate_date([req], _input(date=TODAY - timedelta(days=1))) is DateState.UNAVAILABLE
    expired = NOW - timedelta(seconds=1)
    assert (
        evaluate_date([req], _input(deadline_at=expired)) is DateState.UNAVAILABLE
    )
    assert (
        evaluate_date(
            [req], _input(deadline_at=NOW + timedelta(minutes=1))
        )
        is DateState.AVAILABLE
    )
    future = TODAY + timedelta(days=5)
    assert (
        evaluate_date([req], _input(date=future, horizon_days=4)) is DateState.UNAVAILABLE
    )
    assert evaluate_date([req], _input(date=future, horizon_days=5)) is DateState.AVAILABLE
    # Без горизонта ограничение не применяется.
    assert evaluate_date([req], _input(date=future)) is DateState.AVAILABLE


def test_preorder_lead_time_and_product_limit_separately_from_stock() -> None:
    req = _req(lead_time_days=2)
    assert (
        evaluate_date([req], _input(date=TODAY + timedelta(days=1))) is DateState.UNAVAILABLE
    )
    assert (
        evaluate_date([req], _input(date=TODAY + timedelta(days=2))) is DateState.AVAILABLE
    )

    limited = _req(qty_pieces=8)
    assert (
        evaluate_date(
            [limited],
            _input(
                date=TODAY + timedelta(days=1),
                product_limits={PRODUCT_ID: 8},
                used_preorder={PRODUCT_ID: 0},
            ),
        )
        is DateState.AVAILABLE
    )
    assert (
        evaluate_date(
            [limited],
            _input(
                date=TODAY + timedelta(days=1),
                product_limits={PRODUCT_ID: 8},
                used_preorder={PRODUCT_ID: 4},
            ),
        )
        is DateState.FULL
    )
    # Лимит другого товара/режима ready_stock не влияет на preorder-позицию.
    assert (
        evaluate_date(
            [limited],
            _input(
                date=TODAY + timedelta(days=1),
                product_limits={OTHER_ID: 0},
                used_preorder={OTHER_ID: 999},
            ),
        )
        is DateState.AVAILABLE
    )


def test_ready_stock_only_today_and_requires_open_stock() -> None:
    req = _req(mode=FulfillmentMode.READY_STOCK, qty_pieces=2)
    # Завтра сок — уже preorder; ready_stock-позиция на будущую дату недоступна.
    assert (
        evaluate_date([req], _input(date=TODAY + timedelta(days=1))) is DateState.UNAVAILABLE
    )
    assert evaluate_date([req], _input()) is DateState.UNAVAILABLE
    assert (
        evaluate_date(
            [req],
            _input(stock={PRODUCT_ID: StockSnapshot(available_qty=2, is_available=False)}),
        )
        is DateState.UNAVAILABLE
    )
    assert (
        evaluate_date(
            [req],
            _input(stock={PRODUCT_ID: StockSnapshot(available_qty=0, is_available=True)}),
        )
        is DateState.UNAVAILABLE
    )
    assert (
        evaluate_date(
            [req],
            _input(stock={PRODUCT_ID: StockSnapshot(available_qty=2, is_available=True)}),
        )
        is DateState.AVAILABLE
    )
    assert (
        evaluate_date(
            [req],
            _input(
                stock={PRODUCT_ID: StockSnapshot(available_qty=2, is_available=True)},
                used_ready_stock={PRODUCT_ID: 1},
            ),
        )
        is DateState.FULL
    )
    # Лимит товара на дату (preorder) не смешивается с остатком ready_stock.
    assert (
        evaluate_date(
            [req],
            _input(
                stock={PRODUCT_ID: StockSnapshot(available_qty=2, is_available=True)},
                product_limits={PRODUCT_ID: 0},
                used_preorder={PRODUCT_ID: 0},
            ),
        )
        is DateState.AVAILABLE
    )


def test_active_orders_limit_marks_full() -> None:
    req = _req()
    assert (
        evaluate_date([req], _input(max_orders=2, active_orders=1)) is DateState.AVAILABLE
    )
    assert evaluate_date([req], _input(max_orders=2, active_orders=2)) is DateState.FULL


def test_missing_today_stock_detects_only_open_ready_stock_absence() -> None:
    ready = _req(mode=FulfillmentMode.READY_STOCK, qty_pieces=1)
    preorder = _req(mode=FulfillmentMode.PREORDER)

    missing = _input()
    assert missing_today_stock([ready], missing) is True
    assert missing_today_stock([preorder], missing) is False
    assert (
        missing_today_stock(
            [ready],
            _input(
                date=TODAY + timedelta(days=1),
                stock={PRODUCT_ID: StockSnapshot(1, True)},
            ),
        )
        is False
    )
    assert (
        missing_today_stock(
            [ready],
            _input(stock={PRODUCT_ID: StockSnapshot(0, True)}),
        )
        is True
    )
    assert (
        missing_today_stock(
            [ready],
            _input(stock={PRODUCT_ID: StockSnapshot(1, True)}),
        )
        is False
    )
    assert (
        missing_today_stock(
            [ready],
            _input(
                stock={
                    PRODUCT_ID: StockSnapshot(1, True),
                    OTHER_ID: StockSnapshot(0, False),
                }
            ),
        )
        is False
    )


def test_month_grid_and_shift_month() -> None:
    weeks = month_calendar(2026, 12)
    assert len(weeks) == 5
    # 1 декабря 2026 — вторник; понедельник первой недели пустой.
    assert weeks[0][0] is None
    assert weeks[0][1] == date(2026, 12, 1)
    flat = [day for week in weeks for day in week if day is not None]
    assert flat[0] == date(2026, 12, 1) and flat[-1] == date(2026, 12, 31)
    assert all(day is None or day.month == 12 for week in weeks for day in week)

    mirrored = mirror_weeks(weeks)
    assert mirrored[0] == list(reversed(weeks[0]))
    assert mirrored[-1] == list(reversed(weeks[-1]))

    assert shift_month(2026, 12, 1) == (2027, 1)
    assert shift_month(2026, 1, -1) == (2025, 12)
    assert shift_month(2026, 12, -12) == (2025, 12)


def test_month_headers_and_rtl_mirroring() -> None:
    for locale in ("uz", "ru", "en", "ar"):
        headers = weekday_headers(locale)
        assert len(headers) == 7
        assert all(isinstance(label, str) and label for label in headers)
        assert weekday_headers(locale, mirror=True) == list(reversed(headers))
        title = month_title(2026, 12, locale)
        assert "2026" in title and title.strip()

    ru = month_title(2026, 12, "ru")
    assert "декабр" in ru.lower()
    ar = month_title(2026, 12, "ar")
    assert "2026" in ar and ar != ru
