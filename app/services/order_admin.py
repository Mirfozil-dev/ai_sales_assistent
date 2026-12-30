"""Сервис административной карточки заказа: проверка, цена доставки, статусы.

Права и активность администратора перепроверяются по БД на каждое действие.
Изменения выполняются под ``SELECT … FOR UPDATE`` в транзакции webhook, с
проверкой версии заказа, записью истории статусов/оплаты/заметок и аудита
``admin_audit_log``. Внешних вызовов (Telegram) здесь нет.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.admins import AdminUser
from app.db.models.common import utc_now
from app.db.models.ordering import Order, OrderItem, OrderNote
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.customers import CustomerRepository
from app.db.repositories.delivery import DeliveryRepository
from app.db.repositories.orders import OrderRepository
from app.db.repositories.settings import BusinessSettingsRepository
from app.domain.admins.permissions import Permission, permissions_for
from app.domain.common.money import ZERO
from app.domain.delivery.rules import PricingMode
from app.domain.ordering.state_machine import can_transition
from app.domain.ordering.statuses import (
    PAYMENT_TRANSITIONS,
    ActorType,
    DeliveryPricingStatus,
    FulfillmentType,
    OrderStatus,
    PaymentStatus,
)

ORDER_NOT_FOUND = "order_not_found"
ORDER_FORBIDDEN = "order_forbidden"
ORDER_STALE = "order_stale"
ORDER_EXPIRED = "order_expired"
ORDER_QUOTE_REQUIRED = "order_quote_required"
ORDER_INVALID_FEE = "order_invalid_fee"
ORDER_INVALID_REASON = "order_invalid_reason"
ORDER_INVALID_NOTE = "order_invalid_note"
ORDER_PAID_TOO_EARLY = "order_paid_too_early"
ORDER_ALREADY_PAID = "order_already_paid"
ORDER_NOT_PAID = "order_not_paid"
ORDER_DELIVERY_REQUIRES_LOCATION = "order_delivery_requires_location"
ORDER_NOTHING_TO_CHANGE = "order_nothing_to_change"
ORDER_ASSIGNEE_UNAVAILABLE = "order_assignee_unavailable"

REASON_MAX_LENGTH = 500
NOTE_MAX_LENGTH = 1000
MAX_MONEY = Decimal("9999999999.99")
DELIVERY_ZONE_CODES: tuple[str, ...] = ("nasr_city", "outside_nasr_city", "pickup")
EDITABLE_STATUSES: frozenset[OrderStatus] = frozenset(
    {OrderStatus.PENDING_ADMIN_APPROVAL, OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE}
)
TAKEOVER_STATUSES: frozenset[OrderStatus] = frozenset(
    {
        OrderStatus.PENDING_ADMIN_APPROVAL,
        OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
        OrderStatus.CONFIRMED,
        OrderStatus.IN_PREPARATION,
        OrderStatus.READY,
        OrderStatus.OUT_FOR_DELIVERY,
    }
)
MARK_PAID_ALLOWED_STATUSES: frozenset[OrderStatus] = frozenset(
    {OrderStatus.READY, OrderStatus.OUT_FOR_DELIVERY, OrderStatus.COMPLETED}
)
ADVANCE_TARGETS: frozenset[OrderStatus] = frozenset(
    {
        OrderStatus.IN_PREPARATION,
        OrderStatus.READY,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.COMPLETED,
    }
)

Clock = Callable[[], datetime]


class OrderAdminError(ValueError):
    """Ошибка действия администратора с заказом; код переводит канал."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True, slots=True)
class OrderActor:
    user: AdminUser
    role_code: str
    permissions: frozenset[Permission]


@dataclass(frozen=True, slots=True)
class OrderCardData:
    order: Order
    items: list[OrderItem]
    notes: list[OrderNote]
    assigned_admin_name: str | None
    zone_code: str | None
    zone_name: str | None
    estimate: Decimal | None
    contact_phone: str | None = None
    contact_telegram_user_id: int | None = None
    contact_telegram_username: str | None = None
    contact_telegram_first_name: str | None = None


@dataclass(frozen=True, slots=True)
class OrderAssignee:
    """Активный администратор, которому можно назначить заказ."""

    admin_id: uuid.UUID
    display_name: str
    role_code: str


@dataclass(frozen=True, slots=True)
class OrderAssignment:
    """Результат назначения исполнителя (``changed=False`` — уже назначен)."""

    order: Order
    assignee: AdminUser
    role_code: str
    changed: bool


def parse_delivery_fee(raw: str | Decimal) -> Decimal:
    """Неотрицательный Decimal с двумя знаками после точки (EGP)."""
    if isinstance(raw, Decimal):
        value = raw
    else:
        text = str(raw).strip()
        if not text:
            raise OrderAdminError(ORDER_INVALID_FEE)
        try:
            value = Decimal(text)
        except InvalidOperation as exc:
            raise OrderAdminError(ORDER_INVALID_FEE) from exc
    if not value.is_finite() or value < 0 or value > MAX_MONEY:
        raise OrderAdminError(ORDER_INVALID_FEE)
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise OrderAdminError(ORDER_INVALID_FEE)
    try:
        return value.quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise OrderAdminError(ORDER_INVALID_FEE) from exc


def validate_reason(raw: str) -> str:
    text = (raw or "").strip()
    if not text or len(text) > REASON_MAX_LENGTH:
        raise OrderAdminError(ORDER_INVALID_REASON)
    return text


def validate_note(raw: str) -> str:
    text = (raw or "").strip()
    if not text or len(text) > NOTE_MAX_LENGTH:
        raise OrderAdminError(ORDER_INVALID_NOTE)
    return text


def _extend_until(now: datetime, duration: timedelta, deadline: datetime | None) -> datetime:
    expiry = now + duration
    if deadline is not None and deadline < expiry:
        return deadline
    return expiry


def order_snapshot(order: Order) -> dict[str, object]:
    """Снимок значимых полей заказа для ``admin_audit_log``."""
    return {
        "status": order.status.value,
        "payment_status": order.payment_status.value,
        "version": order.version,
        "subtotal": str(order.subtotal),
        "delivery_fee": str(order.delivery_fee) if order.delivery_fee is not None else None,
        "total": str(order.total) if order.total is not None else None,
        "fulfillment_type": (
            order.fulfillment_type.value if order.fulfillment_type is not None else None
        ),
        "delivery_zone_id": (
            str(order.delivery_zone_id) if order.delivery_zone_id is not None else None
        ),
        "delivery_zone_name": order.delivery_zone_name,
        "delivery_pricing_status": (
            order.delivery_pricing_status.value
            if order.delivery_pricing_status is not None
            else None
        ),
        "delivery_fee_reason": order.delivery_fee_reason,
        "delivery_lat": str(order.delivery_lat) if order.delivery_lat is not None else None,
        "delivery_lng": str(order.delivery_lng) if order.delivery_lng is not None else None,
        "assigned_admin_id": (
            str(order.assigned_admin_id) if order.assigned_admin_id is not None else None
        ),
    }


async def load_order_card(
    session: AsyncSession,
    order: Order,
    *,
    now: datetime,
) -> OrderCardData:
    """Загрузить позиции, заметки, исполнителя и ориентир зоны для карточки."""
    orders = OrderRepository(session)
    items = await orders.get_items(order.id)
    notes = await orders.get_notes(order.id)
    assigned_name: str | None = None
    if order.assigned_admin_id is not None:
        assigned = await AdminUserRepository(session).get_by_id(order.assigned_admin_id)
        assigned_name = assigned.display_name if assigned is not None else None
    zone_code: str | None = None
    zone_name: str | None = order.delivery_zone_name
    estimate: Decimal | None = None
    if (
        order.fulfillment_type is FulfillmentType.DELIVERY
        and order.delivery_zone_id is not None
    ):
        zone = await DeliveryRepository(session).get_zone(order.delivery_zone_id)
        if zone is not None:
            zone_code = zone.code
            if zone.pricing_mode is PricingMode.ESTIMATE:
                estimate = await DeliveryRepository(session).get_active_estimate(
                    zone.id, now=now
                )
    customer = await CustomerRepository(session).get_by_id(order.customer_id)
    contact_phone = order.contact_phone
    contact_user_id = order.contact_telegram_user_id
    contact_username = order.contact_telegram_username
    contact_first_name = order.contact_telegram_first_name
    if customer is not None:
        # Для заказов, созданных до появления снимка контакта, показываем
        # актуальный Telegram-профиль клиента из customers.
        if contact_user_id is None:
            contact_user_id = customer.telegram_user_id
        if contact_username is None:
            contact_username = customer.username
        if contact_first_name is None:
            contact_first_name = customer.first_name
    return OrderCardData(
        order=order,
        items=items,
        notes=notes,
        assigned_admin_name=assigned_name,
        zone_code=zone_code,
        zone_name=zone_name,
        estimate=estimate,
        contact_phone=contact_phone,
        contact_telegram_user_id=contact_user_id,
        contact_telegram_username=contact_username,
        contact_telegram_first_name=contact_first_name,
    )


class OrderAdminService:
    def __init__(self, session: AsyncSession, *, clock: Clock = utc_now) -> None:
        self.session = session
        self._clock = clock

    def _now(self) -> datetime:
        return self._clock()

    # ---------- Права и блокировки ----------

    async def _require_actor(self, actor_admin_id: uuid.UUID) -> OrderActor:
        row = await AdminUserRepository(self.session).get_with_role(actor_admin_id)
        if row is None or not row[0].is_active:
            raise OrderAdminError(ORDER_FORBIDDEN)
        return OrderActor(
            user=row[0],
            role_code=row[1].code,
            permissions=permissions_for(row[1].code),
        )

    @staticmethod
    def _require_perm(actor: OrderActor, *permissions: Permission) -> None:
        if not any(permission in actor.permissions for permission in permissions):
            raise OrderAdminError(ORDER_FORBIDDEN)

    @staticmethod
    def _require_view(actor: OrderActor, order: Order) -> None:
        if Permission.ORDERS_VIEW_ALL in actor.permissions:
            return
        if (
            Permission.ORDERS_VIEW_ASSIGNED in actor.permissions
            and order.assigned_admin_id == actor.user.id
        ):
            return
        raise OrderAdminError(ORDER_FORBIDDEN)

    @staticmethod
    def _check_version(order: Order, expected_version: int | None) -> None:
        if expected_version is not None and order.version != expected_version:
            raise OrderAdminError(ORDER_STALE)

    async def _lock_order(self, order_id: uuid.UUID, now: datetime) -> Order:
        orders = OrderRepository(self.session)
        await orders.expire_overdue(now, order_id=order_id)
        order = await orders.get_for_update(order_id)
        if order is None or order.status is OrderStatus.DRAFT:
            raise OrderAdminError(ORDER_NOT_FOUND)
        return order

    async def _audit(
        self,
        actor: OrderActor,
        action: str,
        order: Order,
        before: dict[str, object] | None,
        *,
        reason: str | None = None,
        request_id: str | None = None,
        now: datetime,
        after_extra: dict[str, object] | None = None,
    ) -> None:
        after = order_snapshot(order)
        if reason is not None:
            after["reason"] = reason
        if after_extra:
            after.update(after_extra)
        await AdminUserRepository(self.session).add_audit(
            admin_user_id=actor.user.id,
            action=action,
            entity_type="order",
            entity_id=str(order.id),
            before=before,
            after=after,
            request_id=request_id,
            now=now,
        )

    async def _move_to_review(
        self, order: Order, actor: OrderActor, now: datetime
    ) -> None:
        """«Пересмотреть»: из ожидания клиента вернуть заказ на проверку админу."""
        if order.status is not OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE:
            return
        orders = OrderRepository(self.session)
        await orders.transition_status(
            order,
            to_status=OrderStatus.PENDING_ADMIN_APPROVAL,
            actor_type=ActorType.ADMIN,
            actor_admin_id=actor.user.id,
            reason="terms_revised",
            now=now,
        )
        settings = await BusinessSettingsRepository(self.session).get_flow_settings()
        calendar = await orders.get_calendar(order.scheduled_date)
        deadline = calendar.order_deadline_at if calendar is not None else None
        order.reservation_expires_at = _extend_until(
            now, timedelta(hours=settings.admin_review_hours), deadline
        )
        await self.session.flush()

    # ---------- Чтение ----------

    async def list_orders(
        self, *, actor_admin_id: uuid.UUID, limit: int = 15
    ) -> list[Order]:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(
            actor, Permission.ORDERS_VIEW_ALL, Permission.ORDERS_VIEW_ASSIGNED
        )
        orders = OrderRepository(self.session)
        now = self._now()
        await orders.expire_overdue(now)
        assigned_filter = (
            None
            if Permission.ORDERS_VIEW_ALL in actor.permissions
            else actor.user.id
        )
        return await orders.list_for_admin(
            assigned_admin_id=assigned_filter, limit=limit
        )

    async def get_card(
        self, *, actor_admin_id: uuid.UUID, order_id: uuid.UUID
    ) -> OrderCardData:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(
            actor, Permission.ORDERS_VIEW_ALL, Permission.ORDERS_VIEW_ASSIGNED
        )
        now = self._now()
        orders = OrderRepository(self.session)
        await orders.expire_overdue(now, order_id=order_id)
        order = await orders.get(order_id)
        if order is None or order.status is OrderStatus.DRAFT:
            raise OrderAdminError(ORDER_NOT_FOUND)
        self._require_view(actor, order)
        return await load_order_card(self.session, order, now=now)

    # ---------- Изменение условий ----------

    async def set_delivery_quote(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        fee: Decimal | str,
        reason: str,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> Order:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_OVERRIDE_DELIVERY)
        parsed_fee = parse_delivery_fee(fee)
        clean_reason = validate_reason(reason)
        now = self._now()
        order = await self._lock_order(order_id, now)
        self._check_version(order, expected_version)
        if order.status is OrderStatus.EXPIRED:
            raise OrderAdminError(ORDER_EXPIRED)
        if order.status not in EDITABLE_STATUSES:
            raise OrderAdminError(ORDER_STALE)
        if order.fulfillment_type is not FulfillmentType.DELIVERY:
            raise OrderAdminError(ORDER_STALE)
        before = order_snapshot(order)
        await self._move_to_review(order, actor, now)
        order.delivery_pricing_status = DeliveryPricingStatus.ADMIN_QUOTE
        order.delivery_fee = parsed_fee
        order.total = order.subtotal + parsed_fee
        order.delivery_fee_set_by_admin_id = actor.user.id
        order.delivery_quoted_at = now
        order.delivery_fee_reason = clean_reason
        order.version += 1
        order.updated_at = now
        await self.session.flush()
        await self._audit(
            actor,
            "order.set_delivery_quote",
            order,
            before,
            reason=clean_reason,
            request_id=request_id,
            now=now,
        )
        return order

    async def change_delivery(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        target: str,
        reason: str,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> Order:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_OVERRIDE_DELIVERY)
        if target not in DELIVERY_ZONE_CODES:
            raise OrderAdminError(ORDER_STALE)
        clean_reason = validate_reason(reason)
        now = self._now()
        order = await self._lock_order(order_id, now)
        self._check_version(order, expected_version)
        if order.status is OrderStatus.EXPIRED:
            raise OrderAdminError(ORDER_EXPIRED)
        if order.status not in EDITABLE_STATUSES:
            raise OrderAdminError(ORDER_STALE)

        zone = None
        if target == "pickup":
            if order.fulfillment_type is FulfillmentType.PICKUP:
                raise OrderAdminError(ORDER_NOTHING_TO_CHANGE)
        else:
            if order.fulfillment_type is FulfillmentType.PICKUP:
                raise OrderAdminError(ORDER_DELIVERY_REQUIRES_LOCATION)
            zone = await DeliveryRepository(self.session).get_active_zone(target)
            if zone is None:
                raise OrderAdminError(ORDER_STALE)
            if (
                order.fulfillment_type is FulfillmentType.DELIVERY
                and order.delivery_zone_id == zone.id
            ):
                raise OrderAdminError(ORDER_NOTHING_TO_CHANGE)

        before = order_snapshot(order)
        await self._move_to_review(order, actor, now)
        if target == "pickup":
            order.fulfillment_type = FulfillmentType.PICKUP
            order.delivery_zone_id = None
            order.delivery_zone_name = None
            order.delivery_lat = None
            order.delivery_lng = None
            order.delivery_location_accuracy_m = None
            order.delivery_pricing_status = DeliveryPricingStatus.PICKUP_FREE
            order.delivery_fee = ZERO
            order.total = order.subtotal
            order.delivery_fee_reason = None
            order.delivery_fee_set_by_admin_id = None
            order.delivery_quoted_at = None
        else:
            assert zone is not None  # noqa: S101 - проверено выше
            order.fulfillment_type = FulfillmentType.DELIVERY
            order.delivery_zone_id = zone.id
            order.delivery_zone_name = zone.name
            order.delivery_pricing_status = DeliveryPricingStatus.PENDING_ADMIN_QUOTE
            order.delivery_fee = None
            order.total = None
            order.delivery_fee_reason = None
            order.delivery_fee_set_by_admin_id = None
            order.delivery_quoted_at = None
        order.version += 1
        order.updated_at = now
        await self.session.flush()
        await self._audit(
            actor,
            "order.change_delivery",
            order,
            before,
            reason=clean_reason,
            request_id=request_id,
            now=now,
        )
        return order

    # ---------- Решение администратора ----------

    async def approve(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> Order:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_REVIEW)
        now = self._now()
        order = await self._lock_order(order_id, now)
        self._check_version(order, expected_version)
        if order.status is OrderStatus.EXPIRED:
            raise OrderAdminError(ORDER_EXPIRED)
        if order.status is not OrderStatus.PENDING_ADMIN_APPROVAL:
            raise OrderAdminError(ORDER_STALE)
        if order.fulfillment_type is FulfillmentType.DELIVERY:
            if (
                order.delivery_pricing_status is not DeliveryPricingStatus.ADMIN_QUOTE
                or order.delivery_fee is None
                or order.total is None
                or order.delivery_zone_id is None
                or order.delivery_lat is None
                or order.delivery_lng is None
            ):
                raise OrderAdminError(ORDER_QUOTE_REQUIRED)
        elif order.fulfillment_type is FulfillmentType.PICKUP:
            if (
                order.delivery_pricing_status is not DeliveryPricingStatus.PICKUP_FREE
                or order.total is None
            ):
                raise OrderAdminError(ORDER_STALE)
        else:
            raise OrderAdminError(ORDER_STALE)
        if not can_transition(
            order.status,
            OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
            actor=actor.role_code,
            fulfillment_type=order.fulfillment_type,
        ):
            raise OrderAdminError(ORDER_STALE)
        settings = await BusinessSettingsRepository(self.session).get_flow_settings()
        orders = OrderRepository(self.session)
        calendar = await orders.get_calendar(order.scheduled_date)
        deadline = calendar.order_deadline_at if calendar is not None else None
        expiry = _extend_until(now, timedelta(hours=settings.accept_hours), deadline)
        if expiry <= now:
            raise OrderAdminError(ORDER_EXPIRED)
        before = order_snapshot(order)
        order.approved_by_admin_id = actor.user.id
        order.approved_at = now
        order.reservation_expires_at = expiry
        await orders.transition_status(
            order,
            to_status=OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
            actor_type=ActorType.ADMIN,
            actor_admin_id=actor.user.id,
            now=now,
        )
        await self.session.flush()
        await self._audit(
            actor, "order.approve", order, before, request_id=request_id, now=now
        )
        return order

    async def revise(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> Order:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_REVIEW)
        now = self._now()
        order = await self._lock_order(order_id, now)
        self._check_version(order, expected_version)
        if order.status is OrderStatus.EXPIRED:
            raise OrderAdminError(ORDER_EXPIRED)
        if order.status is not OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE:
            raise OrderAdminError(ORDER_STALE)
        if not can_transition(
            order.status,
            OrderStatus.PENDING_ADMIN_APPROVAL,
            actor=actor.role_code,
            fulfillment_type=order.fulfillment_type,
        ):
            raise OrderAdminError(ORDER_STALE)
        before = order_snapshot(order)
        await self._move_to_review(order, actor, now)
        await self._audit(
            actor,
            "order.revise",
            order,
            before,
            reason="terms_revised",
            request_id=request_id,
            now=now,
        )
        return order

    async def reject(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        reason: str,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> Order:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_REVIEW)
        clean_reason = validate_reason(reason)
        now = self._now()
        order = await self._lock_order(order_id, now)
        self._check_version(order, expected_version)
        if order.status is OrderStatus.EXPIRED:
            raise OrderAdminError(ORDER_EXPIRED)
        if not can_transition(
            order.status,
            OrderStatus.REJECTED,
            actor=actor.role_code,
            fulfillment_type=order.fulfillment_type,
        ):
            raise OrderAdminError(ORDER_STALE)
        before = order_snapshot(order)
        orders = OrderRepository(self.session)
        await orders.transition_status(
            order,
            to_status=OrderStatus.REJECTED,
            actor_type=ActorType.ADMIN,
            actor_admin_id=actor.user.id,
            reason=clean_reason,
            now=now,
        )
        await self.session.flush()
        await orders.reset_conversation_after_terminal(
            conversation_id=order.conversation_id, now=now
        )
        await self._audit(
            actor,
            "order.reject",
            order,
            before,
            reason=clean_reason,
            request_id=request_id,
            now=now,
        )
        return order

    async def cancel(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        reason: str,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> Order:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_CANCEL)
        clean_reason = validate_reason(reason)
        now = self._now()
        order = await self._lock_order(order_id, now)
        self._check_version(order, expected_version)
        if order.status is OrderStatus.EXPIRED:
            raise OrderAdminError(ORDER_EXPIRED)
        if not can_transition(
            order.status,
            OrderStatus.CANCELLED,
            actor=actor.role_code,
            fulfillment_type=order.fulfillment_type,
        ):
            raise OrderAdminError(ORDER_STALE)
        before = order_snapshot(order)
        orders = OrderRepository(self.session)
        await orders.transition_status(
            order,
            to_status=OrderStatus.CANCELLED,
            actor_type=ActorType.ADMIN,
            actor_admin_id=actor.user.id,
            reason=clean_reason,
            now=now,
        )
        await self.session.flush()
        await orders.reset_conversation_after_terminal(
            conversation_id=order.conversation_id, now=now
        )
        await self._audit(
            actor,
            "order.cancel",
            order,
            before,
            reason=clean_reason,
            request_id=request_id,
            now=now,
        )
        return order

    # ---------- Статусы подготовки/выдачи ----------

    async def advance_status(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        target: OrderStatus | str,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> Order:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_UPDATE_STATUS)
        try:
            target_status = OrderStatus(target)
        except ValueError as exc:
            raise OrderAdminError(ORDER_STALE) from exc
        if target_status not in ADVANCE_TARGETS:
            raise OrderAdminError(ORDER_STALE)
        now = self._now()
        order = await self._lock_order(order_id, now)
        self._check_version(order, expected_version)
        if Permission.ORDERS_VIEW_ALL not in actor.permissions:
            if order.assigned_admin_id != actor.user.id:
                raise OrderAdminError(ORDER_FORBIDDEN)
        if order.status is OrderStatus.EXPIRED:
            raise OrderAdminError(ORDER_EXPIRED)
        if not can_transition(
            order.status,
            target_status,
            actor=actor.role_code,
            fulfillment_type=order.fulfillment_type,
        ):
            raise OrderAdminError(ORDER_STALE)
        before = order_snapshot(order)
        await OrderRepository(self.session).transition_status(
            order,
            to_status=target_status,
            actor_type=ActorType.ADMIN,
            actor_admin_id=actor.user.id,
            now=now,
        )
        await self.session.flush()
        await self._audit(
            actor,
            "order.advance_status",
            order,
            before,
            request_id=request_id,
            now=now,
            after_extra={"target": target_status.value},
        )
        return order

    async def take_order(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> Order:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_ASSIGN)
        now = self._now()
        order = await self._lock_order(order_id, now)
        self._check_version(order, expected_version)
        if order.status not in TAKEOVER_STATUSES:
            raise OrderAdminError(ORDER_STALE)
        if order.assigned_admin_id == actor.user.id:
            return order
        before = order_snapshot(order)
        order.assigned_admin_id = actor.user.id
        order.claimed_at = now
        order.version += 1
        order.updated_at = now
        await self.session.flush()
        await self._audit(
            actor, "order.take", order, before, request_id=request_id, now=now
        )
        return order

    async def list_assignees(
        self, *, actor_admin_id: uuid.UUID
    ) -> list[OrderAssignee]:
        """Кандидаты в исполнители: активные администраторы с доступом к заказам."""
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_ASSIGN)
        rows = await AdminUserRepository(self.session).list_with_roles()
        assignees: list[OrderAssignee] = []
        for user, role in rows:
            if not user.is_active:
                continue
            perms = permissions_for(role.code)
            if not (
                perms
                & {Permission.ORDERS_VIEW_ALL, Permission.ORDERS_VIEW_ASSIGNED}
            ):
                continue
            assignees.append(
                OrderAssignee(
                    admin_id=user.id,
                    display_name=user.display_name,
                    role_code=role.code,
                )
            )
        return assignees

    async def assign_order(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        assignee_admin_id: uuid.UUID,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> OrderAssignment:
        """Назначить заказ другому (или тому же) активному администратору."""
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_ASSIGN)
        row = await AdminUserRepository(self.session).get_with_role(
            assignee_admin_id
        )
        if row is None or not row[0].is_active:
            raise OrderAdminError(ORDER_ASSIGNEE_UNAVAILABLE)
        assignee, role = row
        assignee_perms = permissions_for(role.code)
        if not (
            assignee_perms
            & {Permission.ORDERS_VIEW_ALL, Permission.ORDERS_VIEW_ASSIGNED}
        ):
            raise OrderAdminError(ORDER_ASSIGNEE_UNAVAILABLE)
        now = self._now()
        order = await self._lock_order(order_id, now)
        self._check_version(order, expected_version)
        if order.status not in TAKEOVER_STATUSES:
            raise OrderAdminError(ORDER_STALE)
        if order.assigned_admin_id == assignee.id:
            return OrderAssignment(
                order=order,
                assignee=assignee,
                role_code=role.code,
                changed=False,
            )
        before = order_snapshot(order)
        order.assigned_admin_id = assignee.id
        order.claimed_at = now
        order.version += 1
        order.updated_at = now
        await self.session.flush()
        await self._audit(
            actor,
            "order.assign",
            order,
            before,
            request_id=request_id,
            now=now,
            after_extra={
                "assignee_admin_id": str(assignee.id),
                "assignee_name": assignee.display_name,
            },
        )
        return OrderAssignment(
            order=order,
            assignee=assignee,
            role_code=role.code,
            changed=True,
        )

    # ---------- Оплата ----------

    async def mark_paid(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        expected_version: int | None = None,
        request_id: str | None = None,
        reason: str = "cash_received",
    ) -> Order:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_MARK_PAID)
        now = self._now()
        order = await self._lock_order(order_id, now)
        self._check_version(order, expected_version)
        if order.status is OrderStatus.EXPIRED:
            raise OrderAdminError(ORDER_EXPIRED)
        if order.status not in MARK_PAID_ALLOWED_STATUSES:
            raise OrderAdminError(ORDER_PAID_TOO_EARLY)
        previous = order.payment_status
        if previous is PaymentStatus.PAID:
            raise OrderAdminError(ORDER_ALREADY_PAID)
        if PaymentStatus.PAID not in PAYMENT_TRANSITIONS[previous]:
            raise OrderAdminError(ORDER_STALE)
        before = order_snapshot(order)
        order.payment_status = PaymentStatus.PAID
        order.version += 1
        order.updated_at = now
        await OrderRepository(self.session).add_payment_history(
            order.id,
            from_status=previous,
            to_status=PaymentStatus.PAID,
            amount=order.total,
            actor_admin_id=actor.user.id,
            reason=reason,
            now=now,
        )
        await self.session.flush()
        await self._audit(
            actor,
            "order.mark_paid",
            order,
            before,
            reason=reason,
            request_id=request_id,
            now=now,
        )
        return order

    async def refund(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        reason: str,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> Order:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(actor, Permission.ORDERS_REFUND)
        clean_reason = validate_reason(reason)
        now = self._now()
        order = await self._lock_order(order_id, now)
        self._check_version(order, expected_version)
        previous = order.payment_status
        if previous is PaymentStatus.UNPAID:
            raise OrderAdminError(ORDER_NOT_PAID)
        if previous is not PaymentStatus.PAID:
            raise OrderAdminError(ORDER_STALE)
        before = order_snapshot(order)
        order.payment_status = PaymentStatus.REFUNDED
        order.version += 1
        order.updated_at = now
        await OrderRepository(self.session).add_payment_history(
            order.id,
            from_status=PaymentStatus.PAID,
            to_status=PaymentStatus.REFUNDED,
            amount=order.total,
            actor_admin_id=actor.user.id,
            reason=clean_reason,
            now=now,
        )
        await self.session.flush()
        await self._audit(
            actor,
            "order.refund",
            order,
            before,
            reason=clean_reason,
            request_id=request_id,
            now=now,
        )
        return order

    # ---------- Заметки ----------

    async def add_note(
        self,
        *,
        actor_admin_id: uuid.UUID,
        order_id: uuid.UUID,
        body: str,
        request_id: str | None = None,
    ) -> OrderNote:
        actor = await self._require_actor(actor_admin_id)
        self._require_perm(
            actor, Permission.ORDERS_VIEW_ALL, Permission.ORDERS_VIEW_ASSIGNED
        )
        clean_body = validate_note(body)
        now = self._now()
        orders = OrderRepository(self.session)
        await orders.expire_overdue(now, order_id=order_id)
        order = await orders.get(order_id)
        if order is None or order.status is OrderStatus.DRAFT:
            raise OrderAdminError(ORDER_NOT_FOUND)
        self._require_view(actor, order)
        note = await orders.add_note(
            order.id, author_admin_id=actor.user.id, body=clean_body, now=now
        )
        await self._audit(
            actor,
            "order.add_note",
            order,
            order_snapshot(order),
            request_id=request_id,
            now=now,
            after_extra={"note": clean_body, "note_id": str(note.id)},
        )
        return note
