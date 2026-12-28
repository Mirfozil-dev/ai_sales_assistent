from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.ai.base import AIProvider
from app.ai.disabled import DisabledProvider
from app.domain.admins.permissions import (
    ALL_PERMISSIONS,
    Permission,
    RoleCode,
    can_manage_admins,
    has_permission,
    permissions_for,
)
from app.domain.catalog.rules import (
    ProductRule,
    QuantityError,
    fulfillment_mode_for,
    is_date_allowed,
    line_total,
    qty_pieces,
    validate_units,
)
from app.domain.common.money import ZERO, quantize_money
from app.domain.common.timeutils import business_date
from app.domain.conversations.states import FLOW_STATES, HandlingMode
from app.domain.delivery.rules import (
    DEFAULT_NASR_CITY_ESTIMATE,
    LocationError,
    PricingMode,
    QuoteError,
    coordinates_map_url,
    delivery_total,
    estimate_for_zone,
    pickup_amounts,
    validate_location,
    validate_quote,
)
from app.domain.ordering.state_machine import allowed_transitions, can_transition
from app.domain.ordering.statuses import (
    PAYMENT_TRANSITIONS,
    PICKUP_DELIVERY_FEE,
    RESERVING_ORDER_STATUSES,
    DeliveryPricingStatus,
    FulfillmentMode,
    FulfillmentType,
    OrderStatus,
    PaymentStatus,
)

SAMOSA = ProductRule(
    sku="samosa_beef",
    price=Decimal("110.00"),
    pack_size=4,
    min_qty=4,
    qty_step=4,
    lead_time_days=0,
    same_day_ready_stock=False,
)
JUICE = ProductRule(
    sku="tomato_juice_1l",
    price=Decimal("85.00"),
    pack_size=1,
    min_qty=1,
    qty_step=1,
    lead_time_days=0,
    same_day_ready_stock=True,
)
TODAY = date(2026, 12, 23)


# ---------- Деньги ----------


def test_money_quantize_half_up() -> None:
    assert quantize_money(Decimal("10.005")) == Decimal("10.01")
    assert quantize_money(Decimal("110")) == Decimal("110.00")
    assert str(ZERO) == "0.00"


# ---------- Товары ----------


def test_samosa_sold_in_packs_of_four() -> None:
    validate_units(SAMOSA, 1)
    validate_units(SAMOSA, 3)
    assert qty_pieces(SAMOSA, 1) == 4
    assert qty_pieces(SAMOSA, 2) == 8
    assert line_total(SAMOSA, 1) == Decimal("110.00")
    assert line_total(SAMOSA, 2) == Decimal("220.00")
    assert line_total(SAMOSA, 3) == Decimal("330.00")


def test_zero_or_negative_units_rejected() -> None:
    for units in (0, -1):
        with pytest.raises(QuantityError) as exc_info:
            validate_units(SAMOSA, units)
        assert exc_info.value.code == "units_not_positive"


def test_min_qty_and_step_checked_on_pieces() -> None:
    # Упаковка 2 шт., но минимум 4 шт. и шаг 4 шт.:
    # 1 упаковка (2 шт.) нельзя, 2 упаковки (4 шт.) можно.
    rule = ProductRule(
        sku="test",
        price=Decimal("10.00"),
        pack_size=2,
        min_qty=4,
        qty_step=4,
    )
    with pytest.raises(QuantityError) as exc_info:
        validate_units(rule, 1)
    assert exc_info.value.code == "invalid_quantity"
    validate_units(rule, 2)
    assert line_total(rule, 2) == Decimal("20.00")


def test_juice_today_is_ready_stock_only_for_juice() -> None:
    assert fulfillment_mode_for(JUICE, TODAY, TODAY) is FulfillmentMode.READY_STOCK
    assert fulfillment_mode_for(JUICE, date(2026, 12, 24), TODAY) is FulfillmentMode.PREORDER
    assert fulfillment_mode_for(SAMOSA, TODAY, TODAY) is FulfillmentMode.PREORDER


def test_lead_time_allows_today_and_future() -> None:
    assert is_date_allowed(SAMOSA, TODAY, TODAY) is True
    assert is_date_allowed(JUICE, TODAY, TODAY) is True
    assert is_date_allowed(SAMOSA, date(2026, 12, 22), TODAY) is False
    assert is_date_allowed(SAMOSA, date(2026, 12, 25), TODAY) is True

    lead_two = ProductRule(
        sku="lead2",
        price=Decimal("10.00"),
        pack_size=1,
        min_qty=1,
        qty_step=1,
        lead_time_days=2,
    )
    assert is_date_allowed(lead_two, TODAY, TODAY) is False
    assert is_date_allowed(lead_two, date(2026, 12, 25), TODAY) is True


# ---------- Доставка ----------


def test_admin_quote_requires_fee_and_reason() -> None:
    assert validate_quote(Decimal("120.50"), "  Nasr City, дальний район ").reason == (
        "Nasr City, дальний район"
    )
    assert validate_quote("100", "ok").fee == Decimal("100.00")
    assert validate_quote(Decimal("10.000"), "trailing zeros").fee == Decimal("10.00")
    assert validate_quote(0, "free delivery as goodwill").fee == Decimal("0.00")


@pytest.mark.parametrize(
    ("fee", "reason", "code"),
    [
        (None, "причина", "fee_required"),
        ("abc", "причина", "invalid_fee"),
        (-1, "причина", "invalid_fee"),
        (True, "причина", "invalid_fee"),
        ("10.555", "причина", "fee_precision"),
        (Decimal("50.00"), "", "reason_required"),
        (Decimal("50.00"), "   ", "reason_required"),
        (Decimal("50.00"), None, "reason_required"),
    ],
)
def test_invalid_admin_quote_rejected(fee: object, reason: object, code: str) -> None:
    with pytest.raises(QuoteError) as exc_info:
        validate_quote(fee, reason)  # type: ignore[arg-type]
    assert exc_info.value.code == code


def test_location_validation() -> None:
    lat, lng = validate_location(30.0444196, 31.2357116)
    assert lat == Decimal("30.044420")
    assert lng == Decimal("31.235712")
    for bad_lat, bad_lng in ((91, 31), (-91, 31), (30, 181), (30, -181), ("nan", 31)):
        with pytest.raises(LocationError) as exc_info:
            validate_location(bad_lat, bad_lng)
        assert exc_info.value.code == "invalid_location"


def test_nasr_city_estimate_is_hint_only() -> None:
    assert DEFAULT_NASR_CITY_ESTIMATE == Decimal("100.00")
    assert estimate_for_zone(PricingMode.ESTIMATE, DEFAULT_NASR_CITY_ESTIMATE) == Decimal("100.00")
    assert estimate_for_zone(PricingMode.NEGOTIATED, DEFAULT_NASR_CITY_ESTIMATE) is None
    assert estimate_for_zone(PricingMode.ESTIMATE, None) is None


def test_totals_for_delivery_and_pickup() -> None:
    assert delivery_total(Decimal("220.00"), Decimal("35.50")) == Decimal("255.50")
    assert pickup_amounts(Decimal("220.00")) == (Decimal("0.00"), Decimal("220.00"))
    assert PICKUP_DELIVERY_FEE == Decimal("0.00")


def test_map_url_has_no_api_key() -> None:
    url = coordinates_map_url(Decimal("30.044420"), Decimal("31.235712"))
    assert url == "https://www.google.com/maps/search/?api=1&query=30.044420,31.235712"
    assert "key=" not in url


# ---------- Статусы заказа и оплаты ----------


def test_order_status_flow_happy_path() -> None:
    assert can_transition(OrderStatus.DRAFT, OrderStatus.PENDING_ADMIN_APPROVAL, actor="customer")
    assert can_transition(
        OrderStatus.PENDING_ADMIN_APPROVAL,
        OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
        actor=RoleCode.ADMIN.value,
    )
    assert can_transition(
        OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
        OrderStatus.CONFIRMED,
        actor="customer",
    )
    assert can_transition(
        OrderStatus.CONFIRMED, OrderStatus.IN_PREPARATION, actor=RoleCode.OPERATOR.value
    )
    assert can_transition(
        OrderStatus.IN_PREPARATION, OrderStatus.READY, actor=RoleCode.OPERATOR.value
    )
    assert can_transition(
        OrderStatus.READY,
        OrderStatus.OUT_FOR_DELIVERY,
        actor=RoleCode.OPERATOR.value,
        fulfillment_type=FulfillmentType.DELIVERY,
    )
    assert can_transition(
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.COMPLETED,
        actor=RoleCode.OPERATOR.value,
        fulfillment_type=FulfillmentType.DELIVERY,
    )
    assert can_transition(
        OrderStatus.READY,
        OrderStatus.COMPLETED,
        actor=RoleCode.OPERATOR.value,
        fulfillment_type=FulfillmentType.PICKUP,
    )


def test_order_status_forbidden_transitions() -> None:
    # Нельзя перепрыгивать статусы и подтверждать до одобрения/принятия.
    assert not can_transition(OrderStatus.DRAFT, OrderStatus.CONFIRMED, actor="customer")
    assert not can_transition(
        OrderStatus.PENDING_ADMIN_APPROVAL,
        OrderStatus.CONFIRMED,
        actor=RoleCode.OWNER.value,
    )
    # Клиент не может одобрять/отклонять заказ.
    assert not can_transition(
        OrderStatus.PENDING_ADMIN_APPROVAL,
        OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
        actor="customer",
    )
    # Operator не проверяет новые заказы.
    assert not can_transition(
        OrderStatus.PENDING_ADMIN_APPROVAL,
        OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
        actor=RoleCode.OPERATOR.value,
    )
    # Самовывоз нельзя отправить в out_for_delivery; доставку нельзя завершить из ready.
    assert not can_transition(
        OrderStatus.READY,
        OrderStatus.OUT_FOR_DELIVERY,
        actor=RoleCode.ADMIN.value,
        fulfillment_type=FulfillmentType.PICKUP,
    )
    assert not can_transition(
        OrderStatus.READY,
        OrderStatus.COMPLETED,
        actor=RoleCode.ADMIN.value,
        fulfillment_type=FulfillmentType.DELIVERY,
    )
    # Без способа получения переходы из ready запрещены.
    assert not can_transition(OrderStatus.READY, OrderStatus.COMPLETED, actor=RoleCode.ADMIN.value)
    # Отмена после ready — только Owner/Admin, не Operator.
    assert can_transition(
        OrderStatus.READY, OrderStatus.CANCELLED, actor=RoleCode.ADMIN.value
    )
    assert not can_transition(
        OrderStatus.READY, OrderStatus.CANCELLED, actor=RoleCode.OPERATOR.value
    )
    # Финальные статусы закрыты.
    for terminal in (
        OrderStatus.COMPLETED,
        OrderStatus.REJECTED,
        OrderStatus.DECLINED_BY_CUSTOMER,
        OrderStatus.CANCELLED,
        OrderStatus.EXPIRED,
    ):
        assert allowed_transitions(terminal, actor=RoleCode.OWNER.value) == ()


def test_payment_transitions_and_separation() -> None:
    assert PAYMENT_TRANSITIONS[PaymentStatus.UNPAID] == frozenset({PaymentStatus.PAID})
    assert PAYMENT_TRANSITIONS[PaymentStatus.PAID] == frozenset({PaymentStatus.REFUNDED})
    assert PaymentStatus.REFUNDED not in PAYMENT_TRANSITIONS[PaymentStatus.UNPAID]
    assert PAYMENT_TRANSITIONS[PaymentStatus.REFUNDED] == frozenset()
    # Статусы заказа и оплаты — разные перечисления.
    assert not hasattr(OrderStatus, "PAID")
    assert DeliveryPricingStatus.PENDING_ADMIN_QUOTE.value == "pending_admin_quote"
    assert DeliveryPricingStatus.ADMIN_QUOTE.value == "admin_quote"
    assert DeliveryPricingStatus.PICKUP_FREE.value == "pickup_free"


def test_reserving_statuses() -> None:
    assert RESERVING_ORDER_STATUSES == {
        OrderStatus.DRAFT,
        OrderStatus.PENDING_ADMIN_APPROVAL,
        OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
    }


# ---------- Роли и права ----------


def test_rbac_matrix() -> None:
    assert permissions_for(RoleCode.OWNER) == ALL_PERMISSIONS
    assert Permission.ADMINS_MANAGE not in permissions_for(RoleCode.ADMIN)
    assert Permission.SETTINGS_MANAGE in permissions_for(RoleCode.ADMIN)
    assert Permission.ORDERS_REFUND in permissions_for(RoleCode.ADMIN)

    operator = permissions_for(RoleCode.OPERATOR)
    assert operator == {
        Permission.ORDERS_VIEW_ASSIGNED,
        Permission.ORDERS_UPDATE_STATUS,
        Permission.SUPPORT_HANDLE,
    }
    assert not has_permission(RoleCode.OPERATOR, Permission.ORDERS_VIEW_ALL)
    assert not has_permission(RoleCode.OPERATOR, Permission.ORDERS_REVIEW)
    assert not has_permission(RoleCode.OPERATOR, Permission.ORDERS_MARK_PAID)
    assert not has_permission(RoleCode.OPERATOR, Permission.CATALOG_MANAGE)
    assert not has_permission(RoleCode.OPERATOR, Permission.AUDIT_VIEW)

    assert permissions_for("unknown") == frozenset()
    assert not has_permission("unknown", Permission.ORDERS_VIEW_ASSIGNED)
    assert not has_permission(RoleCode.ADMIN, "made.up.permission")
    assert can_manage_admins(RoleCode.OWNER)
    assert not can_manage_admins(RoleCode.ADMIN)
    assert not can_manage_admins(RoleCode.OPERATOR)


# ---------- Диалог и время ----------


def test_flow_states_match_documentation() -> None:
    assert FLOW_STATES == (
        "language",
        "idle",
        "browsing",
        "cart",
        "choosing_date",
        "choosing_fulfillment",
        "entering_location",
        "entering_phone",
        "reviewing_draft",
        "awaiting_admin_approval",
        "awaiting_customer_acceptance",
        "support",
    )
    assert HandlingMode.BOT.value == "bot"
    assert HandlingMode.HUMAN.value == "human"


def test_business_date_uses_cairo_timezone() -> None:
    # 22:30 UTC 23 декабря = 00:30 24 декабря в Каире.
    moment = datetime(2026, 12, 23, 22, 30, tzinfo=UTC)
    assert business_date(moment) == date(2026, 12, 24)
    with pytest.raises(ValueError):
        business_date(datetime(2026, 12, 23, 22, 30))


# ---------- AI-заглушка ----------


async def test_disabled_provider_returns_none() -> None:
    provider = DisabledProvider()
    assert isinstance(provider, AIProvider)
    assert await provider.extract("2 самсы", "ru", ["order"], []) is None
    assert await provider.match_faq("вопрос", "ru", []) is None
