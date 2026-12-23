"""Правила каталога: продажные единицы, кратность, лид-тайм, режим позиции.

Клиент выбирает число продажных единиц ``units`` (упаковок/литров).
Backend считает ``qty_pieces = units * pack_size`` и проверяет кратность.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.domain.common.money import quantize_money
from app.domain.ordering.statuses import FulfillmentMode


class QuantityError(ValueError):
    """Количество не соответствует упаковке/кратности."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class ProductRule:
    sku: str
    price: Decimal
    pack_size: int
    min_qty: int
    qty_step: int
    lead_time_days: int = 0
    same_day_ready_stock: bool = False
    is_active: bool = True


def qty_pieces(rule: ProductRule, units: int) -> int:
    return units * rule.pack_size


def validate_units(rule: ProductRule, units: int) -> None:
    """Проверить число продажных единиц по правилам товара.

    Пример самсы: pack_size=4, min_qty=4, qty_step=4 → units=1 (4 шт.) и
    units=2 (8 шт.) можно, units=0 или отрицательное — нельзя.
    """
    if units <= 0:
        raise QuantityError("units_not_positive", "Количество должно быть больше нуля")
    pieces = qty_pieces(rule, units)
    if pieces < rule.min_qty or pieces % rule.qty_step != 0:
        raise QuantityError(
            "invalid_quantity",
            "Количество не соответствует минимальному объёму и кратности",
        )


def line_total(rule: ProductRule, units: int) -> Decimal:
    """Сумма позиции: units * цена за продажную единицу."""
    validate_units(rule, units)
    return quantize_money(rule.price * units)


def fulfillment_mode_for(
    rule: ProductRule,
    scheduled_date: date,
    business_date: date,
) -> FulfillmentMode:
    """Режим позиции определяет backend, а не клиент.

    Сок на сегодня (same_day_ready_stock=true и дата = сегодня) → ready_stock.
    Самса и любой заказ на будущую дату → preorder.
    """
    if rule.same_day_ready_stock and scheduled_date == business_date:
        return FulfillmentMode.READY_STOCK
    return FulfillmentMode.PREORDER


def is_date_allowed(rule: ProductRule, scheduled_date: date, business_date: date) -> bool:
    """Дата не в прошлом и не раньше бизнес-даты + lead_time_days."""
    earliest = business_date + timedelta(days=rule.lead_time_days)
    return scheduled_date >= earliest
