"""Репозиторий заказов: черновики, позиции, история, блокировки и занятость дат."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.calendar import (
    DailyCapacity,
    DailyProductCapacity,
    PreorderCalendar,
    ProductDailyStock,
)
from app.db.models.conversations import Conversation
from app.db.models.ordering import (
    Order,
    OrderItem,
    OrderNote,
    OrderStatusHistory,
    PaymentStatusHistory,
)
from app.domain.common.money import ZERO
from app.domain.common.timeutils import business_timezone
from app.domain.conversations.states import FlowState
from app.domain.ordering.statuses import (
    ORDER_CURRENCY,
    RESERVING_ORDER_STATUSES,
    ActorType,
    FulfillmentMode,
    FulfillmentType,
    OrderStatus,
    PaymentStatus,
)

ALWAYS_ACTIVE_STATUSES: tuple[OrderStatus, ...] = (
    OrderStatus.CONFIRMED,
    OrderStatus.IN_PREPARATION,
    OrderStatus.READY,
    OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.COMPLETED,
)
RESERVING_STATUSES: tuple[OrderStatus, ...] = tuple(RESERVING_ORDER_STATUSES)


@dataclass(frozen=True, slots=True)
class OrderItemInput:
    product_id: uuid.UUID
    product_name_snapshot: str
    unit_label_snapshot: str
    units: int
    pack_size_snapshot: int
    qty_pieces: int
    fulfillment_mode: FulfillmentMode
    unit_price: Decimal
    line_total: Decimal
    currency: str = ORDER_CURRENCY


def generate_public_number(now: datetime, *, timezone: str = "Africa/Cairo") -> str:
    local = now.astimezone(business_timezone(timezone))
    return f"S{local.strftime('%y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


class OrderRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ---------- Чтение заказа ----------

    async def get(self, order_id: uuid.UUID) -> Order | None:
        return await self.session.get(Order, order_id, populate_existing=True)

    async def get_for_update(self, order_id: uuid.UUID) -> Order | None:
        return (
            await self.session.execute(
                select(Order)
                .where(Order.id == order_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

    async def get_items(self, order_id: uuid.UUID) -> list[OrderItem]:
        return list(
            (
                await self.session.execute(
                    select(OrderItem)
                    .where(OrderItem.order_id == order_id)
                    .order_by(OrderItem.id)
                )
            )
            .scalars()
            .all()
        )

    async def list_for_admin(
        self,
        *,
        assigned_admin_id: uuid.UUID | None,
        limit: int = 15,
    ) -> list[Order]:
        """Последние отправленные заказы; Operator — только назначенные ему."""
        stmt = select(Order).where(
            Order.submitted_at.is_not(None),
            Order.status != OrderStatus.DRAFT,
        )
        if assigned_admin_id is not None:
            stmt = stmt.where(Order.assigned_admin_id == assigned_admin_id)
        stmt = stmt.order_by(Order.created_at.desc(), Order.id.desc()).limit(limit)
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_notes(self, order_id: uuid.UUID, *, limit: int = 3) -> list[OrderNote]:
        rows = list(
            (
                await self.session.execute(
                    select(OrderNote)
                    .where(OrderNote.order_id == order_id)
                    .order_by(OrderNote.created_at.desc(), OrderNote.id.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        rows.reverse()
        return rows

    async def add_note(
        self,
        order_id: uuid.UUID,
        *,
        author_admin_id: uuid.UUID,
        body: str,
        now: datetime,
    ) -> OrderNote:
        note = OrderNote(
            order_id=order_id,
            author_admin_id=author_admin_id,
            body=body,
            created_at=now,
        )
        self.session.add(note)
        await self.session.flush()
        return note

    async def add_payment_history(
        self,
        order_id: uuid.UUID,
        *,
        from_status: PaymentStatus | None,
        to_status: PaymentStatus,
        amount: Decimal | None,
        actor_admin_id: uuid.UUID,
        reason: str,
        now: datetime,
    ) -> None:
        self.session.add(
            PaymentStatusHistory(
                order_id=order_id,
                from_status=from_status,
                to_status=to_status,
                amount=amount,
                actor_admin_id=actor_admin_id,
                reason=reason,
                created_at=now,
            )
        )
        await self.session.flush()

    async def get_active_draft_for_conversation(
        self,
        *,
        conversation_id: uuid.UUID,
        customer_id: uuid.UUID,
        now: datetime,
    ) -> Order | None:
        return (
            await self.session.execute(
                select(Order)
                .where(
                    Order.conversation_id == conversation_id,
                    Order.customer_id == customer_id,
                    Order.status == OrderStatus.DRAFT,
                    Order.reservation_expires_at.is_not(None),
                    Order.reservation_expires_at > now,
                )
                .order_by(Order.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    # ---------- Календарь, ёмкости, остаток ----------

    async def get_calendar(self, day: date) -> PreorderCalendar | None:
        return await self.session.get(PreorderCalendar, day)

    async def get_calendars(self, start: date, end: date) -> dict[date, PreorderCalendar]:
        rows = (
            await self.session.execute(
                select(PreorderCalendar).where(
                    PreorderCalendar.date >= start,
                    PreorderCalendar.date <= end,
                )
            )
        ).scalars().all()
        return {row.date: row for row in rows}

    async def lock_daily_capacity(self, day: date) -> DailyCapacity | None:
        return (
            await self.session.execute(
                select(DailyCapacity)
                .where(DailyCapacity.date == day)
                .with_for_update()
            )
        ).scalar_one_or_none()

    async def get_daily_capacities(
        self, start: date, end: date
    ) -> dict[date, DailyCapacity]:
        rows = (
            await self.session.execute(
                select(DailyCapacity).where(
                    DailyCapacity.date >= start,
                    DailyCapacity.date <= end,
                )
            )
        ).scalars().all()
        return {row.date: row for row in rows}

    async def get_daily_product_capacities(
        self,
        day: date,
        product_ids: Sequence[uuid.UUID] | None = None,
    ) -> dict[uuid.UUID, int]:
        stmt = select(DailyProductCapacity).where(DailyProductCapacity.date == day)
        if product_ids is not None:
            if not product_ids:
                return {}
            stmt = stmt.where(DailyProductCapacity.product_id.in_(product_ids))
        rows = (await self.session.execute(stmt)).scalars().all()
        return {row.product_id: row.max_qty for row in rows}

    async def get_daily_product_capacities_range(
        self,
        start: date,
        end: date,
        product_ids: Sequence[uuid.UUID] | None = None,
    ) -> dict[tuple[date, uuid.UUID], int]:
        stmt = select(DailyProductCapacity).where(
            DailyProductCapacity.date >= start,
            DailyProductCapacity.date <= end,
        )
        if product_ids is not None:
            if not product_ids:
                return {}
            stmt = stmt.where(DailyProductCapacity.product_id.in_(product_ids))
        rows = (await self.session.execute(stmt)).scalars().all()
        return {(row.date, row.product_id): row.max_qty for row in rows}

    async def get_stocks(
        self, day: date, product_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, ProductDailyStock]:
        if not product_ids:
            return {}
        rows = (
            await self.session.execute(
                select(ProductDailyStock).where(
                    ProductDailyStock.date == day,
                    ProductDailyStock.product_id.in_(list(product_ids)),
                )
            )
        ).scalars().all()
        return {row.product_id: row for row in rows}

    async def lock_stocks(
        self, day: date, product_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, ProductDailyStock]:
        """Заблокировать строки остатка в стабильном порядке product_id."""
        if not product_ids:
            return {}
        ordered_ids = sorted(set(product_ids), key=str)
        rows = (
            await self.session.execute(
                select(ProductDailyStock)
                .where(
                    ProductDailyStock.date == day,
                    ProductDailyStock.product_id.in_(ordered_ids),
                )
                .order_by(ProductDailyStock.product_id)
                .with_for_update()
            )
        ).scalars().all()
        return {row.product_id: row for row in rows}

    # ---------- Занятость дат активными заказами ----------

    @staticmethod
    def _active_condition(now: datetime):
        return or_(
            Order.status.in_(ALWAYS_ACTIVE_STATUSES),
            and_(
                Order.status.in_(RESERVING_STATUSES),
                Order.reservation_expires_at.is_not(None),
                Order.reservation_expires_at > now,
            ),
        )

    async def count_active_orders(
        self,
        day: date,
        *,
        now: datetime,
        exclude_order_id: uuid.UUID | None = None,
    ) -> int:
        stmt = select(func.count(Order.id)).where(
            Order.scheduled_date == day,
            self._active_condition(now),
        )
        if exclude_order_id is not None:
            stmt = stmt.where(Order.id != exclude_order_id)
        value = (await self.session.execute(stmt)).scalar_one()
        return int(value)

    async def active_order_counts(
        self,
        start: date,
        end: date,
        *,
        now: datetime,
        exclude_order_id: uuid.UUID | None = None,
    ) -> dict[date, int]:
        stmt = (
            select(Order.scheduled_date, func.count(Order.id))
            .where(
                Order.scheduled_date >= start,
                Order.scheduled_date <= end,
                self._active_condition(now),
            )
            .group_by(Order.scheduled_date)
        )
        if exclude_order_id is not None:
            stmt = stmt.where(Order.id != exclude_order_id)
        rows = (await self.session.execute(stmt)).all()
        return {row[0]: int(row[1]) for row in rows}

    async def active_item_sums(
        self,
        start: date,
        end: date,
        *,
        now: datetime,
        exclude_order_id: uuid.UUID | None = None,
    ) -> dict[tuple[date, uuid.UUID, FulfillmentMode], int]:
        stmt = (
            select(
                Order.scheduled_date,
                OrderItem.product_id,
                OrderItem.fulfillment_mode,
                func.coalesce(func.sum(OrderItem.qty_pieces), 0),
            )
            .join(Order, Order.id == OrderItem.order_id)
            .where(
                Order.scheduled_date >= start,
                Order.scheduled_date <= end,
                self._active_condition(now),
            )
            .group_by(
                Order.scheduled_date,
                OrderItem.product_id,
                OrderItem.fulfillment_mode,
            )
        )
        if exclude_order_id is not None:
            stmt = stmt.where(Order.id != exclude_order_id)
        rows = (await self.session.execute(stmt)).all()
        result: dict[tuple[date, uuid.UUID, FulfillmentMode], int] = {}
        for row in rows:
            mode = row[2] if isinstance(row[2], FulfillmentMode) else FulfillmentMode(row[2])
            result[(row[0], row[1], mode)] = int(row[3])
        return result

    # ---------- Изменение заказа ----------

    async def add_history(
        self,
        order_id: uuid.UUID,
        *,
        from_status: OrderStatus | None,
        to_status: OrderStatus,
        actor_type: ActorType,
        actor_customer_id: uuid.UUID | None = None,
        actor_admin_id: uuid.UUID | None = None,
        reason: str | None = None,
        now: datetime,
    ) -> None:
        self.session.add(
            OrderStatusHistory(
                order_id=order_id,
                from_status=from_status,
                to_status=to_status,
                actor_type=actor_type,
                actor_customer_id=actor_customer_id,
                actor_admin_id=actor_admin_id,
                reason=reason,
                created_at=now,
            )
        )

    async def replace_items(
        self, order_id: uuid.UUID, items: Sequence[OrderItemInput]
    ) -> None:
        await self.session.execute(delete(OrderItem).where(OrderItem.order_id == order_id))
        for item in items:
            self.session.add(
                OrderItem(
                    order_id=order_id,
                    product_id=item.product_id,
                    product_name_snapshot=item.product_name_snapshot,
                    unit_label_snapshot=item.unit_label_snapshot,
                    units=item.units,
                    pack_size_snapshot=item.pack_size_snapshot,
                    qty_pieces=item.qty_pieces,
                    fulfillment_mode=item.fulfillment_mode,
                    unit_price=item.unit_price,
                    line_total=item.line_total,
                    currency=item.currency,
                )
            )

    async def create_draft(
        self,
        *,
        public_number: str,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        language_code: str,
        subtotal: Decimal,
        scheduled_date: date,
        reservation_expires_at: datetime,
        now: datetime,
        items: Sequence[OrderItemInput],
        actor_customer_id: uuid.UUID,
    ) -> Order:
        order = Order(
            public_number=public_number,
            customer_id=customer_id,
            conversation_id=conversation_id,
            language_code=language_code,
            channel_type="telegram_bot",
            status=OrderStatus.DRAFT,
            payment_status=PaymentStatus.UNPAID,
            currency=ORDER_CURRENCY,
            subtotal=subtotal,
            scheduled_date=scheduled_date,
            reservation_expires_at=reservation_expires_at,
            version=0,
            created_at=now,
            updated_at=now,
        )
        self.session.add(order)
        await self.session.flush()
        await self.replace_items(order.id, items)
        await self.add_history(
            order.id,
            from_status=None,
            to_status=OrderStatus.DRAFT,
            actor_type=ActorType.CUSTOMER,
            actor_customer_id=actor_customer_id,
            now=now,
        )
        await self.session.flush()
        return order

    async def update_draft(
        self,
        order: Order,
        *,
        language_code: str,
        subtotal: Decimal,
        scheduled_date: date,
        reservation_expires_at: datetime,
        now: datetime,
        items: Sequence[OrderItemInput],
        reset_fulfillment: bool,
    ) -> Order:
        order.language_code = language_code
        order.subtotal = subtotal
        order.scheduled_date = scheduled_date
        order.reservation_expires_at = reservation_expires_at
        order.updated_at = now
        order.version += 1
        if reset_fulfillment:
            order.fulfillment_type = None
            order.delivery_zone_id = None
            order.delivery_zone_name = None
            order.delivery_lat = None
            order.delivery_lng = None
            order.delivery_location_accuracy_m = None
            order.delivery_pricing_status = None
            order.delivery_fee = None
            order.total = None
        elif order.fulfillment_type is FulfillmentType.PICKUP:
            order.delivery_fee = ZERO
            order.total = subtotal
        await self.replace_items(order.id, items)
        await self.session.flush()
        return order

    async def expire_overdue(
        self,
        now: datetime,
        *,
        order_id: uuid.UUID | None = None,
        date: date | None = None,
    ) -> list[uuid.UUID]:
        """Лениво перевести просроченные удерживающие заказы в ``expired``.

        Одна атомарная UPDATE на статус; строки истории добавляются для
        фактически затронутых заказов. Освобождение ёмкости/остатка происходит
        автоматически: истёкший заказ больше не попадает в активные.
        """
        expired_ids: list[uuid.UUID] = []
        expired_conversation_ids: set[uuid.UUID] = set()
        for status in RESERVING_STATUSES:
            stmt = (
                update(Order)
                .where(
                    Order.status == status,
                    or_(
                        Order.reservation_expires_at.is_(None),
                        Order.reservation_expires_at <= now,
                    ),
                )
                .values(
                    status=OrderStatus.EXPIRED,
                    version=Order.version + 1,
                    updated_at=now,
                )
                .returning(Order.id, Order.conversation_id)
                .execution_options(synchronize_session=False)
            )
            if order_id is not None:
                stmt = stmt.where(Order.id == order_id)
            if date is not None:
                stmt = stmt.where(Order.scheduled_date == date)
            rows = (await self.session.execute(stmt)).all()
            if not rows:
                continue
            ids = [row.id for row in rows]
            expired_conversation_ids.update(row.conversation_id for row in rows)
            await self.session.execute(
                OrderStatusHistory.__table__.insert(),
                [
                    {
                        "order_id": expired_order_id,
                        "from_status": status.value,
                        "to_status": OrderStatus.EXPIRED.value,
                        "actor_type": ActorType.SYSTEM.value,
                        "reason": "reservation_expired",
                        "created_at": now,
                    }
                    for expired_order_id in ids
                ],
            )
            expired_ids.extend(ids)
        if expired_conversation_ids:
            for conversation_id in expired_conversation_ids:
                await self.reset_conversation_after_terminal(
                    conversation_id=conversation_id, now=now
                )
        return expired_ids

    async def reset_conversation_after_terminal(
        self, *, conversation_id: uuid.UUID, now: datetime
    ) -> None:
        """Вернуть диалог в IDLE после терминального исхода заказа.

        Пока заказ ждёт администратора или подтверждения клиента, свободный
        текст в диалоге не уходит в AI. Если заказ истёк/отклонён/отменён, а
        других активных заказов в диалоге нет, снимаем этот барьер.
        """
        still_active = (
            await self.session.execute(
                select(Order.id)
                .where(
                    Order.conversation_id == conversation_id,
                    Order.status.in_(RESERVING_STATUSES),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if still_active is not None:
            return
        await self.session.execute(
            update(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.flow_state.in_(
                    (
                        FlowState.AWAITING_ADMIN_APPROVAL,
                        FlowState.AWAITING_CUSTOMER_ACCEPTANCE,
                    )
                ),
            )
            .values(
                flow_state=FlowState.IDLE,
                version=Conversation.version + 1,
                updated_at=now,
            )
        )

    async def transition_status(
        self,
        order: Order,
        *,
        to_status: OrderStatus,
        actor_type: ActorType,
        now: datetime,
        actor_customer_id: uuid.UUID | None = None,
        actor_admin_id: uuid.UUID | None = None,
        reason: str | None = None,
        expected_from: OrderStatus | None = None,
    ) -> None:
        from_status = expected_from or order.status
        order.status = to_status
        order.version += 1
        order.updated_at = now
        await self.add_history(
            order.id,
            from_status=from_status,
            to_status=to_status,
            actor_type=actor_type,
            actor_customer_id=actor_customer_id,
            actor_admin_id=actor_admin_id,
            reason=reason,
            now=now,
        )
        await self.session.flush()
