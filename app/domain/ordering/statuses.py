"""Статусы заказа, оплаты и цены доставки.

``orders.status`` — единственный источник истины о жизненном цикле заказа.
Оплата — отдельная сущность: доставка/выдача не переводят её в ``paid``.
"""

from __future__ import annotations

from enum import StrEnum

from app.domain.common.money import CURRENCY, ZERO


class OrderStatus(StrEnum):
    DRAFT = "draft"
    PENDING_ADMIN_APPROVAL = "pending_admin_approval"
    AWAITING_CUSTOMER_ACCEPTANCE = "awaiting_customer_acceptance"
    CONFIRMED = "confirmed"
    IN_PREPARATION = "in_preparation"
    READY = "ready"
    OUT_FOR_DELIVERY = "out_for_delivery"
    COMPLETED = "completed"
    REJECTED = "rejected"
    DECLINED_BY_CUSTOMER = "declined_by_customer"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class PaymentStatus(StrEnum):
    UNPAID = "unpaid"
    PAID = "paid"
    REFUNDED = "refunded"


class DeliveryPricingStatus(StrEnum):
    PENDING_ADMIN_QUOTE = "pending_admin_quote"
    ADMIN_QUOTE = "admin_quote"
    PICKUP_FREE = "pickup_free"


class FulfillmentType(StrEnum):
    DELIVERY = "delivery"
    PICKUP = "pickup"


class FulfillmentMode(StrEnum):
    PREORDER = "preorder"
    READY_STOCK = "ready_stock"


class ActorType(StrEnum):
    CUSTOMER = "customer"
    ADMIN = "admin"
    SYSTEM = "system"


ORDER_STATUSES: tuple[str, ...] = tuple(status.value for status in OrderStatus)
PAYMENT_STATUSES: tuple[str, ...] = tuple(status.value for status in PaymentStatus)
DELIVERY_PRICING_STATUSES: tuple[str, ...] = tuple(
    status.value for status in DeliveryPricingStatus
)

# Заказы в этих статусах занимают ёмкость/остаток, пока активна бронь
# (reservation_expires_at > now()).
RESERVING_ORDER_STATUSES: frozenset[OrderStatus] = frozenset(
    {
        OrderStatus.DRAFT,
        OrderStatus.PENDING_ADMIN_APPROVAL,
        OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
    }
)

# Оплата: только наличные; refunded возможен только после paid.
PAYMENT_TRANSITIONS: dict[PaymentStatus, frozenset[PaymentStatus]] = {
    PaymentStatus.UNPAID: frozenset({PaymentStatus.PAID}),
    PaymentStatus.PAID: frozenset({PaymentStatus.REFUNDED}),
    PaymentStatus.REFUNDED: frozenset(),
}

ORDER_CURRENCY = CURRENCY
PICKUP_DELIVERY_FEE = ZERO
