"""Чистый расчёт доступности даты по календарю, ёмкости, остатку и корзине.

Состояние не хранится в БД: оно каждый раз вычисляется из снимка данных,
чтобы не расходиться с фактом. Блокировки и повторная проверка под
``SELECT ... FOR UPDATE`` — в сервисе бронирования.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum

from app.domain.ordering.statuses import FulfillmentMode


class DateState(StrEnum):
    AVAILABLE = "available"
    FULL = "full"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class CartRequirement:
    """Позиция корзины, приведённая к дате: режим уже вычислен backend-ом."""

    product_id: uuid.UUID
    mode: FulfillmentMode
    qty_pieces: int
    lead_time_days: int = 0


@dataclass(frozen=True, slots=True)
class StockSnapshot:
    available_qty: int
    is_available: bool


@dataclass(frozen=True, slots=True)
class DateAvailabilityInput:
    date: date
    today: date
    now: datetime
    calendar_exists: bool = False
    calendar_enabled: bool = False
    deadline_at: datetime | None = None
    capacity_exists: bool = False
    capacity_closed: bool = False
    max_orders: int | None = None
    active_orders: int = 0
    product_limits: Mapping[uuid.UUID, int] = field(default_factory=dict)
    used_preorder: Mapping[uuid.UUID, int] = field(default_factory=dict)
    used_ready_stock: Mapping[uuid.UUID, int] = field(default_factory=dict)
    stock: Mapping[uuid.UUID, StockSnapshot] = field(default_factory=dict)
    orders_paused: bool = False
    horizon_days: int | None = None


def evaluate_date(
    requirements: Sequence[CartRequirement],
    data: DateAvailabilityInput,
) -> DateState:
    """Вернуть состояние даты для текущей корзины (пустая корзина — общая доступность)."""
    if data.orders_paused:
        return DateState.UNAVAILABLE
    if not data.calendar_exists or not data.calendar_enabled:
        return DateState.UNAVAILABLE
    if not data.capacity_exists or data.max_orders is None:
        return DateState.UNAVAILABLE
    if data.capacity_closed:
        return DateState.UNAVAILABLE
    if data.date < data.today:
        return DateState.UNAVAILABLE
    if (
        data.horizon_days is not None
        and data.date > data.today + timedelta(days=data.horizon_days)
    ):
        return DateState.UNAVAILABLE
    if data.deadline_at is not None and data.deadline_at <= data.now:
        return DateState.UNAVAILABLE

    for req in requirements:
        if req.mode is FulfillmentMode.PREORDER:
            earliest = data.today + timedelta(days=req.lead_time_days)
            if data.date < earliest:
                return DateState.UNAVAILABLE
            limit = data.product_limits.get(req.product_id)
            if limit is not None:
                used = data.used_preorder.get(req.product_id, 0)
                if used + req.qty_pieces > limit:
                    return DateState.FULL
        else:  # READY_STOCK — сок на сегодня
            if data.date != data.today:
                return DateState.UNAVAILABLE
            stock = data.stock.get(req.product_id)
            if stock is None or not stock.is_available or stock.available_qty <= 0:
                return DateState.UNAVAILABLE
            used = data.used_ready_stock.get(req.product_id, 0)
            if used + req.qty_pieces > stock.available_qty:
                return DateState.FULL

    if data.active_orders >= data.max_orders:
        return DateState.FULL
    return DateState.AVAILABLE


def missing_today_stock(
    requirements: Sequence[CartRequirement],
    data: DateAvailabilityInput,
) -> bool:
    """True, если недоступность даты вызвана отсутствием открытого остатка сока на сегодня."""
    if data.date != data.today:
        return False
    for req in requirements:
        if req.mode is not FulfillmentMode.READY_STOCK:
            continue
        stock = data.stock.get(req.product_id)
        if stock is None or not stock.is_available or stock.available_qty <= 0:
            return True
    return False
