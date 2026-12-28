"""Сервис заказа: корзина, доступность дат, безопасное бронирование и отправка.

Все методы работают в переданной ``AsyncSession`` и не делают commit — это
делает webhook после успешного сценария. Внешних вызовов (Telegram, AI)
внутри транзакции нет. Порядок блокировок: сначала строка
``daily_capacity`` на дату, затем строки ``product_daily_stock``.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.calendar import DailyCapacity, PreorderCalendar, ProductDailyStock
from app.db.models.ordering import Order
from app.db.repositories.catalog import ProductRepository, ProductView
from app.db.repositories.delivery import DeliveryRepository
from app.db.repositories.orders import (
    OrderItemInput,
    OrderRepository,
    generate_public_number,
)
from app.db.repositories.settings import BusinessSettingsRepository
from app.domain.calendar.availability import (
    CartRequirement,
    DateAvailabilityInput,
    DateState,
    StockSnapshot,
    evaluate_date,
    missing_today_stock,
)
from app.domain.catalog.rules import (
    ProductRule,
    QuantityError,
    fulfillment_mode_for,
    validate_units,
)
from app.domain.catalog.rules import line_total as compute_line_total
from app.domain.catalog.rules import qty_pieces as compute_qty_pieces
from app.domain.common.money import ZERO, quantize_money
from app.domain.common.timeutils import business_date, utc_now
from app.domain.delivery.rules import LocationError, validate_location
from app.domain.ordering.contact import (
    normalize_first_name,
    normalize_phone,
    normalize_telegram_username,
)
from app.domain.ordering.errors import (
    CART_EMPTY,
    DATE_FULL,
    DATE_UNAVAILABLE,
    FULFILLMENT_REQUIRED,
    INVALID_QUANTITY,
    JUICE_UNAVAILABLE_TODAY,
    LOCATION_INVALID,
    LOCATION_REQUIRED,
    MULTIPLE_OF_4,
    ORDER_EXPIRED,
    ORDERS_PAUSED,
    PHONE_INVALID,
    PHONE_REQUIRED,
    PRODUCT_UNAVAILABLE,
    STALE,
    OrderFlowError,
)
from app.domain.ordering.settings import FlowSettings
from app.domain.ordering.statuses import (
    ActorType,
    DeliveryPricingStatus,
    FulfillmentMode,
    FulfillmentType,
    OrderStatus,
)

Clock = Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class CartItem:
    product_id: uuid.UUID
    sku: str
    name: str
    unit_label: str
    rule: ProductRule
    units: int

    @property
    def qty_pieces(self) -> int:
        return compute_qty_pieces(self.rule, self.units)

    @property
    def line_total(self) -> Decimal:
        return compute_line_total(self.rule, self.units)

    def mode_for(self, scheduled_date: date, today: date) -> FulfillmentMode:
        return fulfillment_mode_for(self.rule, scheduled_date, today)

    def requirement_for(self, scheduled_date: date, today: date) -> CartRequirement:
        return CartRequirement(
            product_id=self.product_id,
            mode=self.mode_for(scheduled_date, today),
            qty_pieces=self.qty_pieces,
            lead_time_days=self.rule.lead_time_days,
        )


@dataclass(frozen=True, slots=True)
class CartLine:
    item: CartItem
    mode: FulfillmentMode
    qty_pieces: int
    line_total: Decimal

    @property
    def unit_price(self) -> Decimal:
        return self.item.rule.price


@dataclass(frozen=True, slots=True)
class BookingResult:
    order: Order
    items: list[CartItem]
    lines: list[CartLine]
    subtotal: Decimal


def _extend_until(now: datetime, duration: timedelta, deadline: datetime | None) -> datetime:
    expiry = now + duration
    if deadline is not None and deadline < expiry:
        return deadline
    return expiry


class BookingService:
    def __init__(self, session: AsyncSession, *, clock: Clock = utc_now) -> None:
        self.session = session
        self._clock = clock

    def _now(self) -> datetime:
        return self._clock()

    # ---------- Корзина ----------

    async def resolve_cart(self, locale: str, raw_items: Sequence[dict]) -> list[CartItem]:
        """Проверить активность товаров, переводы и кратность; вернуть позиции."""
        if not raw_items:
            return []
        units_by_product: dict[uuid.UUID, int] = {}
        order_of_ids: list[uuid.UUID] = []
        for raw in raw_items:
            try:
                product_id = uuid.UUID(str(raw["product_id"]))
                units = int(raw["units"])
            except (KeyError, TypeError, ValueError) as exc:
                raise OrderFlowError(INVALID_QUANTITY) from exc
            if product_id not in units_by_product:
                units_by_product[product_id] = 0
                order_of_ids.append(product_id)
            units_by_product[product_id] += units

        views = await ProductRepository(self.session).list_by_ids(order_of_ids, locale)
        ordered: list[tuple[int, str, CartItem]] = []
        for product_id in order_of_ids:
            view: ProductView | None = views.get(product_id)
            units = units_by_product[product_id]
            if view is None or not view.is_active or not view.has_all_translations:
                raise OrderFlowError(PRODUCT_UNAVAILABLE)
            rule = view.rule
            if units <= 0:
                raise OrderFlowError(
                    MULTIPLE_OF_4 if rule.pack_size == 4 else INVALID_QUANTITY
                )
            try:
                validate_units(rule, units)
            except QuantityError as exc:
                code = MULTIPLE_OF_4 if rule.pack_size == 4 else INVALID_QUANTITY
                raise OrderFlowError(code) from exc
            ordered.append(
                (
                    view.sort_order,
                    view.sku,
                    CartItem(
                        product_id=view.id,
                        sku=view.sku,
                        name=view.name,
                        unit_label=view.unit_label,
                        rule=rule,
                        units=units,
                    ),
                )
            )
        ordered.sort(key=lambda row: (row[0], row[1]))
        return [row[2] for row in ordered]

    def _requirements(
        self, items: Sequence[CartItem], scheduled_date: date, today: date
    ) -> list[CartRequirement]:
        return [item.requirement_for(scheduled_date, today) for item in items]

    def _lines_for(
        self, items: Sequence[CartItem], scheduled_date: date, today: date
    ) -> list[CartLine]:
        lines: list[CartLine] = []
        for item in items:
            mode = fulfillment_mode_for(item.rule, scheduled_date, today)
            lines.append(
                CartLine(
                    item=item,
                    mode=mode,
                    qty_pieces=item.qty_pieces,
                    line_total=item.line_total,
                )
            )
        return lines

    @staticmethod
    def _item_inputs(lines: Sequence[CartLine]) -> list[OrderItemInput]:
        return [
            OrderItemInput(
                product_id=line.item.product_id,
                product_name_snapshot=line.item.name,
                unit_label_snapshot=line.item.unit_label,
                units=line.item.units,
                pack_size_snapshot=line.item.rule.pack_size,
                qty_pieces=line.qty_pieces,
                fulfillment_mode=line.mode,
                unit_price=line.unit_price,
                line_total=line.line_total,
            )
            for line in lines
        ]

    # ---------- Доступность дат (для календаря) ----------

    async def date_states(
        self,
        items: Sequence[CartItem],
        dates: Iterable[date],
        *,
        exclude_order_id: uuid.UUID | None = None,
        settings: FlowSettings | None = None,
        now: datetime | None = None,
    ) -> dict[date, DateState]:
        moment = now or self._now()
        resolved_settings = settings or await BusinessSettingsRepository(
            self.session
        ).get_flow_settings()
        today = business_date(moment, resolved_settings.timezone)
        days = sorted(set(dates))
        if not days:
            return {}
        start, end = days[0], days[-1]
        orders = OrderRepository(self.session)
        calendars = await orders.get_calendars(start, end)
        capacities = await orders.get_daily_capacities(start, end)
        active_counts = await orders.active_order_counts(
            start, end, now=moment, exclude_order_id=exclude_order_id
        )
        item_sums = await orders.active_item_sums(
            start, end, now=moment, exclude_order_id=exclude_order_id
        )
        product_ids = [item.product_id for item in items]
        product_caps = await orders.get_daily_product_capacities_range(
            start, end, product_ids or None
        )
        stock_rows: dict[uuid.UUID, ProductDailyStock] = {}
        if today in days and product_ids:
            stock_rows = await orders.get_stocks(today, product_ids)

        states: dict[date, DateState] = {}
        for day in days:
            requirements = self._requirements(items, day, today)
            calendar_row = calendars.get(day)
            capacity = capacities.get(day)
            used_preorder: dict[uuid.UUID, int] = {}
            used_ready: dict[uuid.UUID, int] = {}
            for (sum_date, product_id, mode), qty in item_sums.items():
                if sum_date != day:
                    continue
                if mode is FulfillmentMode.PREORDER:
                    used_preorder[product_id] = used_preorder.get(product_id, 0) + qty
                else:
                    used_ready[product_id] = used_ready.get(product_id, 0) + qty
            product_limits = {
                product_id: qty
                for (cap_date, product_id), qty in product_caps.items()
                if cap_date == day
            }
            stock_map: dict[uuid.UUID, StockSnapshot] = {}
            if day == today:
                stock_map = {
                    product_id: StockSnapshot(
                        available_qty=row.available_qty,
                        is_available=row.is_available,
                    )
                    for product_id, row in stock_rows.items()
                }
            data = DateAvailabilityInput(
                date=day,
                today=today,
                now=moment,
                calendar_exists=calendar_row is not None,
                calendar_enabled=bool(calendar_row and calendar_row.is_enabled),
                deadline_at=calendar_row.order_deadline_at if calendar_row else None,
                capacity_exists=capacity is not None,
                capacity_closed=bool(capacity and capacity.is_closed),
                max_orders=capacity.max_orders if capacity else None,
                active_orders=active_counts.get(day, 0),
                product_limits=product_limits,
                used_preorder=used_preorder,
                used_ready_stock=used_ready,
                stock=stock_map,
                orders_paused=resolved_settings.orders_paused,
                horizon_days=resolved_settings.preorder_horizon_days,
            )
            states[day] = evaluate_date(requirements, data)
        return states

    # ---------- Безопасное бронирование ----------

    async def _locked_validate(
        self,
        *,
        target_date: date,
        items: Sequence[CartItem],
        now: datetime,
        settings: FlowSettings,
        exclude_order_id: uuid.UUID | None,
    ) -> tuple[DailyCapacity, PreorderCalendar, list[CartLine], Decimal]:
        orders = OrderRepository(self.session)
        today = business_date(now, settings.timezone)

        capacity = await orders.lock_daily_capacity(target_date)
        if capacity is None:
            raise OrderFlowError(DATE_UNAVAILABLE)
        calendar_row = await orders.get_calendar(target_date)
        if calendar_row is None:
            raise OrderFlowError(DATE_UNAVAILABLE)

        lines = self._lines_for(items, target_date, today)
        requirements = [
            CartRequirement(
                product_id=line.item.product_id,
                mode=line.mode,
                qty_pieces=line.qty_pieces,
                lead_time_days=line.item.rule.lead_time_days,
            )
            for line in lines
        ]
        ready_ids = sorted(
            {line.item.product_id for line in lines if line.mode is FulfillmentMode.READY_STOCK},
            key=str,
        )
        stocks = await orders.lock_stocks(target_date, ready_ids) if ready_ids else {}

        active_count = await orders.count_active_orders(
            target_date, now=now, exclude_order_id=exclude_order_id
        )
        sums = await orders.active_item_sums(
            target_date, target_date, now=now, exclude_order_id=exclude_order_id
        )
        used_preorder: dict[uuid.UUID, int] = {}
        used_ready: dict[uuid.UUID, int] = {}
        for (_sum_date, product_id, mode), qty in sums.items():
            if mode is FulfillmentMode.PREORDER:
                used_preorder[product_id] = used_preorder.get(product_id, 0) + qty
            else:
                used_ready[product_id] = used_ready.get(product_id, 0) + qty
        product_limits = await orders.get_daily_product_capacities(
            target_date, [item.product_id for item in items]
        )
        stock_map = {
            product_id: StockSnapshot(
                available_qty=row.available_qty,
                is_available=row.is_available,
            )
            for product_id, row in stocks.items()
        }
        data = DateAvailabilityInput(
            date=target_date,
            today=today,
            now=now,
            calendar_exists=True,
            calendar_enabled=calendar_row.is_enabled,
            deadline_at=calendar_row.order_deadline_at,
            capacity_exists=True,
            capacity_closed=capacity.is_closed,
            max_orders=capacity.max_orders,
            active_orders=active_count,
            product_limits=product_limits,
            used_preorder=used_preorder,
            used_ready_stock=used_ready,
            stock=stock_map,
            orders_paused=settings.orders_paused,
            horizon_days=settings.preorder_horizon_days,
        )
        state = evaluate_date(requirements, data)
        if state is DateState.UNAVAILABLE:
            if settings.orders_paused:
                raise OrderFlowError(ORDERS_PAUSED)
            if (
                not calendar_row.is_enabled
                or capacity.is_closed
                or target_date < today
                or (
                    calendar_row.order_deadline_at is not None
                    and calendar_row.order_deadline_at <= now
                )
            ):
                raise OrderFlowError(DATE_UNAVAILABLE)
            if missing_today_stock(requirements, data):
                raise OrderFlowError(JUICE_UNAVAILABLE_TODAY)
            raise OrderFlowError(DATE_UNAVAILABLE)
        if state is DateState.FULL:
            raise OrderFlowError(DATE_FULL)

        subtotal = quantize_money(
            sum((line.line_total for line in lines), start=ZERO)
        )
        return capacity, calendar_row, lines, subtotal

    async def select_date(
        self,
        *,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        locale: str,
        raw_cart_items: Sequence[dict],
        target_date: date,
        existing_draft_id: uuid.UUID | None = None,
        reset_fulfillment: bool = True,
    ) -> BookingResult:
        now = self._now()
        settings = await BusinessSettingsRepository(self.session).get_flow_settings()
        if not raw_cart_items:
            raise OrderFlowError(CART_EMPTY)
        items = await self.resolve_cart(locale, raw_cart_items)
        orders = OrderRepository(self.session)
        await orders.expire_overdue(now, date=target_date)
        if existing_draft_id is not None:
            await orders.expire_overdue(now, order_id=existing_draft_id)

        candidate_id: uuid.UUID | None = None
        if existing_draft_id is not None:
            existing = await orders.get(existing_draft_id)
            if (
                existing is not None
                and existing.customer_id == customer_id
                and existing.conversation_id == conversation_id
                and existing.status is OrderStatus.DRAFT
                and existing.reservation_expires_at is not None
                and existing.reservation_expires_at > now
            ):
                candidate_id = existing.id

        _capacity, calendar_row, lines, subtotal = await self._locked_validate(
            target_date=target_date,
            items=items,
            now=now,
            settings=settings,
            exclude_order_id=candidate_id,
        )
        expiry = _extend_until(
            now,
            timedelta(minutes=settings.reservation_hold_minutes),
            calendar_row.order_deadline_at,
        )
        item_inputs = self._item_inputs(lines)
        order: Order | None = None
        if candidate_id is not None:
            order = await orders.get_for_update(candidate_id)
            if order is not None and (
                order.status is not OrderStatus.DRAFT
                or order.customer_id != customer_id
                or order.conversation_id != conversation_id
            ):
                order = None
        if order is None:
            order = await orders.create_draft(
                public_number=generate_public_number(now, timezone=settings.timezone),
                customer_id=customer_id,
                conversation_id=conversation_id,
                language_code=locale,
                subtotal=subtotal,
                scheduled_date=target_date,
                reservation_expires_at=expiry,
                now=now,
                items=item_inputs,
                actor_customer_id=customer_id,
            )
        else:
            order = await orders.update_draft(
                order,
                language_code=locale,
                subtotal=subtotal,
                scheduled_date=target_date,
                reservation_expires_at=expiry,
                now=now,
                items=item_inputs,
                reset_fulfillment=reset_fulfillment,
            )
        return BookingResult(order=order, items=items, lines=lines, subtotal=subtotal)

    async def change_cart(
        self,
        *,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        locale: str,
        raw_cart_items: Sequence[dict],
        existing_draft_id: uuid.UUID | None,
    ) -> BookingResult | None:
        """Пересчитать активный черновик на его дате после изменения корзины.

        Пустая корзина отменяет черновик. Просроченный/чужой черновик не
        трогается и не пересоздаётся: возвращается ``None``. Доменная ошибка
        пересчёта пробрасывается вызывающему без изменения заказа.
        """
        if existing_draft_id is None:
            return None
        now = self._now()
        orders = OrderRepository(self.session)
        await orders.expire_overdue(now, order_id=existing_draft_id)
        draft = await orders.get(existing_draft_id)
        if (
            draft is None
            or draft.customer_id != customer_id
            or draft.conversation_id != conversation_id
            or draft.status is not OrderStatus.DRAFT
        ):
            return None
        if draft.reservation_expires_at is None or draft.reservation_expires_at <= now:
            return None
        if not raw_cart_items:
            await self.cancel_draft(
                order_id=existing_draft_id,
                customer_id=customer_id,
                conversation_id=conversation_id,
                reason="cart_cleared",
            )
            return None
        return await self.select_date(
            customer_id=customer_id,
            conversation_id=conversation_id,
            locale=locale,
            raw_cart_items=raw_cart_items,
            target_date=draft.scheduled_date,
            existing_draft_id=draft.id,
            reset_fulfillment=False,
        )

    async def get_valid_draft(
        self,
        *,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        draft_id: uuid.UUID | None,
    ) -> Order | None:
        """Вернуть живой черновик этого клиента/диалога или ``None`` (лениво истёк)."""
        if draft_id is None:
            return None
        now = self._now()
        orders = OrderRepository(self.session)
        await orders.expire_overdue(now, order_id=draft_id)
        draft = await orders.get(draft_id)
        if (
            draft is None
            or draft.customer_id != customer_id
            or draft.conversation_id != conversation_id
            or draft.status is not OrderStatus.DRAFT
        ):
            return None
        if draft.reservation_expires_at is None or draft.reservation_expires_at <= now:
            return None
        return draft

    async def expire_order_if_overdue(self, order_id: uuid.UUID) -> None:
        """Зафиксировать ленивое истечение конкретного заказа (после доменной ошибки)."""
        await OrderRepository(self.session).expire_overdue(
            self._now(), order_id=order_id
        )

    async def today_juice_stock(
        self,
        items: Sequence[CartItem],
        *,
        exclude_order_id: uuid.UUID | None = None,
        settings: FlowSettings | None = None,
        now: datetime | None = None,
    ) -> tuple[bool, int]:
        """Свободный остаток сока на сегодня: ``(доступен, свободно литров)``."""
        moment = now or self._now()
        resolved_settings = settings or await BusinessSettingsRepository(
            self.session
        ).get_flow_settings()
        today = business_date(moment, resolved_settings.timezone)
        ready_ids = sorted(
            {
                item.product_id
                for item in items
                if item.rule.same_day_ready_stock
            },
            key=str,
        )
        if not ready_ids:
            return False, 0
        orders = OrderRepository(self.session)
        stocks = await orders.get_stocks(today, ready_ids)
        sums = await orders.active_item_sums(
            today, today, now=moment, exclude_order_id=exclude_order_id
        )
        any_available = False
        total_free = 0
        for product_id in ready_ids:
            row = stocks.get(product_id)
            used = sum(
                qty
                for (sum_date, sum_product_id, mode), qty in sums.items()
                if sum_date == today
                and sum_product_id == product_id
                and mode is FulfillmentMode.READY_STOCK
            )
            if row is None or not row.is_available or row.available_qty <= 0:
                continue
            free = max(0, row.available_qty - used)
            if free > 0:
                any_available = True
                total_free += free
        return any_available, total_free

    # ---------- Способ получения, локация, отправка ----------

    async def _lock_draft(
        self,
        *,
        order_id: uuid.UUID,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> Order:
        now = self._now()
        orders = OrderRepository(self.session)
        await orders.expire_overdue(now, order_id=order_id)
        order = await orders.get_for_update(order_id)
        if (
            order is None
            or order.customer_id != customer_id
            or order.conversation_id != conversation_id
        ):
            raise OrderFlowError(STALE)
        if order.status is OrderStatus.EXPIRED:
            raise OrderFlowError(ORDER_EXPIRED)
        if order.status is not OrderStatus.DRAFT:
            raise OrderFlowError(STALE)
        if order.reservation_expires_at is None or order.reservation_expires_at <= now:
            raise OrderFlowError(ORDER_EXPIRED)
        return order

    async def set_fulfillment(
        self,
        *,
        order_id: uuid.UUID,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        zone_code: str | None = None,
        pickup: bool = False,
    ) -> Order:
        now = self._now()
        order = await self._lock_draft(
            order_id=order_id,
            customer_id=customer_id,
            conversation_id=conversation_id,
        )
        if pickup:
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
            if not zone_code:
                raise OrderFlowError(FULFILLMENT_REQUIRED)
            zone = await DeliveryRepository(self.session).get_active_zone(zone_code)
            if zone is None:
                raise OrderFlowError(FULFILLMENT_REQUIRED)
            order.fulfillment_type = FulfillmentType.DELIVERY
            order.delivery_zone_id = zone.id
            order.delivery_zone_name = zone.name
            order.delivery_lat = None
            order.delivery_lng = None
            order.delivery_location_accuracy_m = None
            order.delivery_pricing_status = DeliveryPricingStatus.PENDING_ADMIN_QUOTE
            order.delivery_fee = None
            order.total = None
            order.delivery_fee_reason = None
            order.delivery_fee_set_by_admin_id = None
            order.delivery_quoted_at = None
        order.version += 1
        order.updated_at = now
        await self.session.flush()
        return order

    async def set_location(
        self,
        *,
        order_id: uuid.UUID,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        latitude: float | Decimal | str,
        longitude: float | Decimal | str,
        accuracy: float | Decimal | None = None,
    ) -> Order:
        now = self._now()
        try:
            lat, lng = validate_location(latitude, longitude)
        except LocationError as exc:
            raise OrderFlowError(LOCATION_INVALID) from exc
        accuracy_value: Decimal | None = None
        if accuracy is not None:
            try:
                raw_accuracy = Decimal(str(accuracy))
            except Exception as exc:  # noqa: BLE001 - некорректная точность не критична
                raise OrderFlowError(LOCATION_INVALID) from exc
            if not raw_accuracy.is_finite() or raw_accuracy < 0:
                raise OrderFlowError(LOCATION_INVALID)
            accuracy_value = raw_accuracy.quantize(Decimal("0.01"))
        order = await self._lock_draft(
            order_id=order_id,
            customer_id=customer_id,
            conversation_id=conversation_id,
        )
        if order.fulfillment_type is not FulfillmentType.DELIVERY:
            raise OrderFlowError(FULFILLMENT_REQUIRED)
        order.delivery_lat = lat
        order.delivery_lng = lng
        order.delivery_location_accuracy_m = accuracy_value
        order.version += 1
        order.updated_at = now
        await self.session.flush()
        return order

    async def set_contact(
        self,
        *,
        order_id: uuid.UUID,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        phone: str,
        telegram_user_id: int | None = None,
        telegram_username: str | None = None,
        telegram_first_name: str | None = None,
    ) -> Order:
        """Сохранить в черновике телефон для связи и снимок Telegram-профиля."""
        now = self._now()
        normalized_phone = normalize_phone(phone)
        if normalized_phone is None:
            raise OrderFlowError(PHONE_INVALID)
        order = await self._lock_draft(
            order_id=order_id,
            customer_id=customer_id,
            conversation_id=conversation_id,
        )
        order.contact_phone = normalized_phone
        order.contact_telegram_user_id = telegram_user_id
        order.contact_telegram_username = normalize_telegram_username(
            telegram_username
        )
        order.contact_telegram_first_name = normalize_first_name(telegram_first_name)
        order.version += 1
        order.updated_at = now
        await self.session.flush()
        return order

    async def submit_order(
        self,
        *,
        order_id: uuid.UUID,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        locale: str,
    ) -> Order:
        now = self._now()
        settings = await BusinessSettingsRepository(self.session).get_flow_settings()
        orders = OrderRepository(self.session)
        await orders.expire_overdue(now, order_id=order_id)
        peek = await orders.get(order_id)
        if (
            peek is None
            or peek.customer_id != customer_id
            or peek.conversation_id != conversation_id
        ):
            raise OrderFlowError(STALE)
        if peek.status is OrderStatus.EXPIRED:
            raise OrderFlowError(ORDER_EXPIRED)
        if peek.status is not OrderStatus.DRAFT:
            raise OrderFlowError(STALE)
        existing_items = await orders.get_items(order_id)
        if not existing_items:
            raise OrderFlowError(CART_EMPTY)
        raw_items = [
            {"product_id": str(item.product_id), "units": item.units}
            for item in existing_items
        ]
        items = await self.resolve_cart(locale, raw_items)
        _capacity, calendar_row, lines, subtotal = await self._locked_validate(
            target_date=peek.scheduled_date,
            items=items,
            now=now,
            settings=settings,
            exclude_order_id=order_id,
        )
        order = await orders.get_for_update(order_id)
        if (
            order is None
            or order.customer_id != customer_id
            or order.conversation_id != conversation_id
        ):
            raise OrderFlowError(STALE)
        if order.status is OrderStatus.EXPIRED:
            raise OrderFlowError(ORDER_EXPIRED)
        if order.status is not OrderStatus.DRAFT:
            raise OrderFlowError(STALE)
        if order.reservation_expires_at is None or order.reservation_expires_at <= now:
            await orders.transition_status(
                order,
                to_status=OrderStatus.EXPIRED,
                actor_type=ActorType.SYSTEM,
                now=now,
                reason="reservation_expired",
                expected_from=OrderStatus.DRAFT,
            )
            raise OrderFlowError(ORDER_EXPIRED)

        if order.fulfillment_type is None:
            raise OrderFlowError(FULFILLMENT_REQUIRED)
        if not order.contact_phone:
            raise OrderFlowError(PHONE_REQUIRED)
        if order.fulfillment_type is FulfillmentType.PICKUP:
            order.delivery_zone_id = None
            order.delivery_zone_name = None
            order.delivery_lat = None
            order.delivery_lng = None
            order.delivery_location_accuracy_m = None
            order.delivery_pricing_status = DeliveryPricingStatus.PICKUP_FREE
            order.delivery_fee = ZERO
            order.total = subtotal
        elif order.fulfillment_type is FulfillmentType.DELIVERY:
            if order.delivery_zone_id is None or not order.delivery_zone_name:
                raise OrderFlowError(FULFILLMENT_REQUIRED)
            if order.delivery_lat is None or order.delivery_lng is None:
                raise OrderFlowError(LOCATION_REQUIRED)
            if order.delivery_pricing_status is not DeliveryPricingStatus.PENDING_ADMIN_QUOTE:
                raise OrderFlowError(STALE)
            order.delivery_fee = None
            order.total = None
        else:  # pragma: no cover - enum закрыт
            raise OrderFlowError(STALE)

        expiry = _extend_until(
            now,
            timedelta(hours=settings.admin_review_hours),
            calendar_row.order_deadline_at,
        )
        order.language_code = locale
        order.subtotal = subtotal
        order.reservation_expires_at = expiry
        order.submitted_at = now
        order.updated_at = now
        await orders.replace_items(order.id, self._item_inputs(lines))
        from_status = order.status
        order.status = OrderStatus.PENDING_ADMIN_APPROVAL
        order.version += 1
        await orders.add_history(
            order.id,
            from_status=from_status,
            to_status=OrderStatus.PENDING_ADMIN_APPROVAL,
            actor_type=ActorType.CUSTOMER,
            actor_customer_id=customer_id,
            now=now,
        )
        await self.session.flush()
        return order

    async def cancel_draft(
        self,
        *,
        order_id: uuid.UUID,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        reason: str = "customer_cancelled_draft",
    ) -> bool:
        now = self._now()
        orders = OrderRepository(self.session)
        await orders.expire_overdue(now, order_id=order_id)
        order = await orders.get_for_update(order_id)
        if (
            order is None
            or order.customer_id != customer_id
            or order.conversation_id != conversation_id
            or order.status is not OrderStatus.DRAFT
        ):
            return False
        await orders.transition_status(
            order,
            to_status=OrderStatus.EXPIRED,
            actor_type=ActorType.CUSTOMER,
            now=now,
            actor_customer_id=customer_id,
            reason=reason,
            expected_from=OrderStatus.DRAFT,
        )
        return True
