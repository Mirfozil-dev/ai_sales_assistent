"""Допустимые переходы статусов заказа.

Проверки бизнес-условий (бронь, цена доставки, версия заказа) выполняются
сервисами в транзакции; здесь — только кто и когда имеет право на переход.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.domain.admins.permissions import RoleCode
from app.domain.ordering.statuses import FulfillmentType, OrderStatus


@dataclass(frozen=True, slots=True)
class Transition:
    to: OrderStatus
    # "customer", "system" или роли администраторов.
    actors: frozenset[str]
    fulfillment: FulfillmentType | None = None


_CUSTOMER = frozenset({"customer"})
_SYSTEM = frozenset({"system"})
_OWNER_ADMIN = frozenset({RoleCode.OWNER.value, RoleCode.ADMIN.value})
_STAFF = frozenset({RoleCode.OWNER.value, RoleCode.ADMIN.value, RoleCode.OPERATOR.value})

ORDER_TRANSITIONS: Mapping[OrderStatus, tuple[Transition, ...]] = {
    OrderStatus.DRAFT: (
        Transition(OrderStatus.PENDING_ADMIN_APPROVAL, _CUSTOMER),
        Transition(OrderStatus.EXPIRED, _SYSTEM),
    ),
    OrderStatus.PENDING_ADMIN_APPROVAL: (
        Transition(OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE, _OWNER_ADMIN),
        Transition(OrderStatus.REJECTED, _OWNER_ADMIN),
        Transition(OrderStatus.CANCELLED, _OWNER_ADMIN),
        Transition(OrderStatus.EXPIRED, _SYSTEM),
    ),
    OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE: (
        Transition(OrderStatus.CONFIRMED, _CUSTOMER),
        Transition(OrderStatus.DECLINED_BY_CUSTOMER, _CUSTOMER),
        Transition(OrderStatus.PENDING_ADMIN_APPROVAL, _OWNER_ADMIN),
        Transition(OrderStatus.CANCELLED, _OWNER_ADMIN),
        Transition(OrderStatus.EXPIRED, _SYSTEM),
    ),
    OrderStatus.CONFIRMED: (
        Transition(OrderStatus.IN_PREPARATION, _STAFF),
        Transition(OrderStatus.CANCELLED, _OWNER_ADMIN),
    ),
    OrderStatus.IN_PREPARATION: (
        Transition(OrderStatus.READY, _STAFF),
        Transition(OrderStatus.CANCELLED, _OWNER_ADMIN),
    ),
    OrderStatus.READY: (
        Transition(
            OrderStatus.OUT_FOR_DELIVERY,
            _STAFF,
            fulfillment=FulfillmentType.DELIVERY,
        ),
        Transition(OrderStatus.COMPLETED, _STAFF, fulfillment=FulfillmentType.PICKUP),
        Transition(OrderStatus.CANCELLED, _OWNER_ADMIN),
    ),
    OrderStatus.OUT_FOR_DELIVERY: (
        Transition(OrderStatus.COMPLETED, _STAFF, fulfillment=FulfillmentType.DELIVERY),
    ),
    # Финальные статусы: исходящих переходов нет.
    OrderStatus.COMPLETED: (),
    OrderStatus.REJECTED: (),
    OrderStatus.DECLINED_BY_CUSTOMER: (),
    OrderStatus.CANCELLED: (),
    OrderStatus.EXPIRED: (),
}


def can_transition(
    current: OrderStatus,
    target: OrderStatus,
    *,
    actor: str,
    fulfillment_type: FulfillmentType | None = None,
) -> bool:
    """Разрешён ли переход ``current → target`` для актора и способа получения.

    ``actor`` — "customer", "system", "owner", "admin" или "operator".
    Для переходов, зависящих от способа получения (ready → out_for_delivery /
    completed), ``fulfillment_type`` обязателен.
    """
    for transition in ORDER_TRANSITIONS.get(current, ()):
        if transition.to is not target:
            continue
        if actor not in transition.actors:
            continue
        if transition.fulfillment is not None and transition.fulfillment is not fulfillment_type:
            continue
        return True
    return False


def allowed_transitions(
    current: OrderStatus,
    *,
    actor: str,
    fulfillment_type: FulfillmentType | None = None,
) -> tuple[OrderStatus, ...]:
    return tuple(
        transition.to
        for transition in ORDER_TRANSITIONS.get(current, ())
        if can_transition(current, transition.to, actor=actor, fulfillment_type=fulfillment_type)
    )
