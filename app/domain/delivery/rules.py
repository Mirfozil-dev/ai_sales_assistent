"""Доставка: геолокация, ориентир Nasr City и ручная цена администратора.

Главное правило: финальную стоимость доставки для любого заказа с доставкой
вводит администратор. ``delivery_tariffs`` хранит только ориентир для Nasr City
(``pricing_mode='estimate'``), который показывается как «примерно» и никогда
не подставляется в итог автоматически.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from app.domain.common.money import ZERO, quantize_money

DEFAULT_NASR_CITY_ESTIMATE = Decimal("100.00")
_COORDINATE_PLACES = Decimal("0.000001")


class PricingMode(StrEnum):
    ESTIMATE = "estimate"  # Nasr City: показываем ориентир
    NEGOTIATED = "negotiated"  # за пределами Nasr City: без ориентира


class QuoteError(ValueError):
    """Некорректная ручная цена доставки."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class LocationError(ValueError):
    """Некорректная геолокация."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class DeliveryQuote:
    fee: Decimal
    reason: str


def _to_decimal(value: Decimal | int | float | str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise InvalidOperation
    return value if isinstance(value, Decimal) else Decimal(str(value))


def validate_quote(fee: Decimal | int | float | str | None, reason: str | None) -> DeliveryQuote:
    """Проверить цену доставки, введённую администратором, и обязательную причину."""
    if fee is None:
        raise QuoteError("fee_required", "Укажите стоимость доставки")
    if isinstance(fee, bool):
        raise QuoteError("invalid_fee", "Стоимость доставки должна быть числом")
    try:
        amount = _to_decimal(fee)
    except (InvalidOperation, ValueError) as exc:
        raise QuoteError("invalid_fee", "Стоимость доставки должна быть числом") from exc
    if not amount.is_finite() or amount < 0:
        raise QuoteError("invalid_fee", "Стоимость доставки не может быть отрицательной")
    rounded = quantize_money(amount)
    if rounded != amount:
        raise QuoteError("fee_precision", "Стоимость доставки — не более двух знаков после точки")
    cleaned_reason = (reason or "").strip()
    if not cleaned_reason:
        raise QuoteError("reason_required", "Укажите причину или комментарий к цене")
    return DeliveryQuote(fee=rounded, reason=cleaned_reason)


def validate_location(
    latitude: Decimal | int | float | str,
    longitude: Decimal | int | float | str,
) -> tuple[Decimal, Decimal]:
    """Проверить координаты геолокации: широта −90…90, долгота −180…180."""
    try:
        lat = _to_decimal(latitude)
        lng = _to_decimal(longitude)
    except (InvalidOperation, ValueError) as exc:
        raise LocationError("invalid_location", "Некорректные координаты") from exc
    if not lat.is_finite() or not lng.is_finite():
        raise LocationError("invalid_location", "Некорректные координаты")
    if not (Decimal("-90") <= lat <= Decimal("90")):
        raise LocationError("invalid_location", "Широта вне диапазона")
    if not (Decimal("-180") <= lng <= Decimal("180")):
        raise LocationError("invalid_location", "Долгота вне диапазона")
    return (
        lat.quantize(_COORDINATE_PLACES),
        lng.quantize(_COORDINATE_PLACES),
    )


def estimate_for_zone(
    pricing_mode: PricingMode,
    active_estimate: Decimal | None,
) -> Decimal | None:
    """Ориентир для подсказки клиенту; None — подсказки нет.

    Ориентир возвращается только для зоны ``estimate`` и никогда не является
    финальной ценой доставки.
    """
    if pricing_mode is PricingMode.ESTIMATE and active_estimate is not None:
        return quantize_money(active_estimate)
    return None


def delivery_total(subtotal: Decimal, fee: Decimal) -> Decimal:
    """Итог заказа с доставкой после ввода цены администратором."""
    return quantize_money(subtotal) + quantize_money(fee)


def pickup_amounts(subtotal: Decimal) -> tuple[Decimal, Decimal]:
    """Самовывоз всегда бесплатный: delivery_fee=0.00, total=subtotal."""
    normalized = quantize_money(subtotal)
    return ZERO, normalized


def coordinates_map_url(latitude: Decimal, longitude: Decimal) -> str:
    """Внешняя ссылка «открыть на карте» из координат, без API карт."""
    return (
        "https://www.google.com/maps/search/?api=1"
        f"&query={latitude:.6f},{longitude:.6f}"
    )
