"""Доменные ошибки клиентского сценария заказа (без привязки к i18n)."""

from __future__ import annotations


class OrderFlowError(ValueError):
    """Ошибка бизнес-правил заказа; код переводит канальный слой."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


# Коды ошибок, которые канальный слой превращает в локализованные alert/ответы.
CART_EMPTY = "cart_empty"
DATE_UNAVAILABLE = "date_unavailable"
DATE_FULL = "date_full"
JUICE_UNAVAILABLE_TODAY = "juice_unavailable_today"
INVALID_QUANTITY = "invalid_quantity"
MULTIPLE_OF_4 = "multiple_of_4"
PRODUCT_UNAVAILABLE = "product_unavailable"
ORDERS_PAUSED = "orders_paused"
ORDER_EXPIRED = "order_expired"
STALE = "stale"
FULFILLMENT_REQUIRED = "fulfillment_required"
LOCATION_REQUIRED = "location_required"
LOCATION_INVALID = "location_invalid"
PHONE_REQUIRED = "phone_required"
PHONE_INVALID = "phone_invalid"
