"""Администрирование календаря предзаказов и остатка сока на сегодня.

Права и активность администратора перепроверяются по БД на каждое действие.
Изменения даты (открытие/закрытие, лимиты, дедлайн, заметка, массовое
открытие месяца) и остатка сока на сегодня выполняются в транзакции webhook с
записью в ``admin_audit_log``. Все писатели соблюдают единый порядок
блокировок: сначала ``daily_capacity`` (строка даты), затем
``product_daily_stock`` — поэтому взаимные блокировки не возникают.

Остаток сока открывается только на текущую бизнес-дату ``Africa/Cairo``
(из ``business_settings.timezone``, по умолчанию ``Africa/Cairo``). Уменьшение
количества ниже уже занятого не отменяет существующие заказы, но требует
подтверждения администратора.
"""

from __future__ import annotations

import calendar as pycalendar
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.admins import AdminUser
from app.db.models.calendar import (
    DailyCapacity,
    DailyProductCapacity,
    PreorderCalendar,
    ProductDailyStock,
)
from app.db.models.catalog import Product
from app.db.models.common import utc_now
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.orders import OrderRepository
from app.db.repositories.settings import BusinessSettingsRepository
from app.domain.admins.permissions import Permission, has_permission
from app.domain.common.timeutils import business_date, business_timezone
from app.domain.ordering.settings import FlowSettings
from app.domain.ordering.statuses import FulfillmentMode

CALENDAR_FORBIDDEN = "calendar_forbidden"
CALENDAR_NOT_FOUND = "calendar_not_found"
CALENDAR_INVALID_NUMBER = "calendar_invalid_number"
CALENDAR_INVALID_DATE = "calendar_invalid_date"
CALENDAR_INVALID_TEXT = "calendar_invalid_text"
CALENDAR_ACTIVE_ORDERS = "calendar_active_orders"
CALENDAR_OUT_OF_HORIZON = "calendar_out_of_horizon"
CALENDAR_STALE = "calendar_stale"
JUICE_NEEDS_QTY = "juice_needs_qty"
JUICE_CONFIRM_REQUIRED = "juice_confirm_required"

JUICE_SKU = "tomato_juice_1l"
DEFAULT_MAX_ORDERS = 10
MAX_ORDERS_PER_DAY = 100_000
MAX_PRODUCT_LIMIT = 1_000_000
MAX_JUICE_QTY = 100_000
MAX_NOTE_LENGTH = 255
DEADLINE_PATTERN = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
EMPTY_MARKERS: frozenset[str] = frozenset({"-", "—", "–"})

# Состояния дня для сетки админского календаря.
DAY_OPEN = "open"
DAY_OVERBOOKED = "over"
DAY_CLOSED = "closed"
DAY_NONE = "none"

Clock = Callable[[], datetime]


class CalendarAdminError(ValueError):
    """Ошибка административного действия с календарём или остатком сока."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True, slots=True)
class CalendarMonthView:
    year: int
    month: int
    today: date
    marks: dict[date, str]
    horizon_end: date


@dataclass(frozen=True, slots=True)
class CalendarProductLimit:
    product_id: uuid.UUID
    sku: str
    limit: int | None
    used: int


@dataclass(frozen=True, slots=True)
class CalendarDateView:
    day: date
    today: date
    timezone: str
    exists: bool
    is_open: bool
    is_enabled: bool
    is_closed: bool
    max_orders: int | None
    active_orders: int
    products: list[CalendarProductLimit]
    deadline_at: datetime | None
    note: str | None

    @property
    def overbooked(self) -> bool:
        return (
            self.max_orders is not None
            and self.active_orders > self.max_orders
        )


@dataclass(frozen=True, slots=True)
class JuiceTodayView:
    day: date
    timezone: str
    product_id: uuid.UUID
    sku: str
    has_row: bool
    is_available: bool
    available_qty: int
    occupied: int

    @property
    def free(self) -> int:
        if not self.has_row or not self.is_available or self.available_qty <= 0:
            return 0
        return max(0, self.available_qty - self.occupied)


def parse_calendar_int(raw: str, *, min_value: int, max_value: int) -> int:
    text = (raw or "").strip()
    if not text or not text.isdigit():
        raise CalendarAdminError(CALENDAR_INVALID_NUMBER)
    value = int(text)
    if value < min_value or value > max_value:
        raise CalendarAdminError(CALENDAR_INVALID_NUMBER)
    return value


def parse_limit(raw: str) -> int | None:
    """Лимит товара на дату: целое ≥ 0 или «-»/«—» для снятия лимита."""
    text = (raw or "").strip()
    if text in EMPTY_MARKERS:
        return None
    return parse_calendar_int(text, min_value=0, max_value=MAX_PRODUCT_LIMIT)


def parse_deadline(raw: str, day: date, tz: str) -> datetime | None:
    """Дедлайн приёма на дату: локальное время ЧЧ:ММ (Africa/Cairo) → UTC."""
    text = (raw or "").strip()
    if text in EMPTY_MARKERS:
        return None
    match = DEADLINE_PATTERN.match(text)
    if match is None:
        raise CalendarAdminError(CALENDAR_INVALID_DATE)
    hour, minute = int(match.group(1)), int(match.group(2))
    try:
        zone = business_timezone(tz)
        local = datetime.combine(day, time(hour=hour, minute=minute), tzinfo=zone)
        return local.astimezone(UTC)
    except (ValueError, OverflowError) as exc:
        raise CalendarAdminError(CALENDAR_INVALID_DATE) from exc


def parse_note(raw: str) -> str | None:
    text = (raw or "").strip()
    if text in EMPTY_MARKERS:
        return None
    if not text:
        raise CalendarAdminError(CALENDAR_INVALID_TEXT)
    if len(text) > MAX_NOTE_LENGTH:
        raise CalendarAdminError(CALENDAR_INVALID_TEXT)
    return text


def month_bounds(year: int, month: int) -> tuple[date, date]:
    if year < 2000 or year > 2100 or month < 1 or month > 12:
        raise CalendarAdminError(CALENDAR_INVALID_DATE)
    last_day = pycalendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def _calendar_snapshot(row: PreorderCalendar) -> dict[str, Any]:
    return {
        "date": row.date.isoformat(),
        "is_enabled": row.is_enabled,
        "order_deadline_at": (
            row.order_deadline_at.astimezone(UTC).isoformat()
            if row.order_deadline_at is not None
            and row.order_deadline_at.tzinfo is not None
            else (row.order_deadline_at.isoformat() if row.order_deadline_at else None)
        ),
        "note": row.note,
    }


def _capacity_snapshot(row: DailyCapacity) -> dict[str, Any]:
    return {
        "date": row.date.isoformat(),
        "max_orders": row.max_orders,
        "is_closed": row.is_closed,
    }


def _stock_snapshot(
    day: date, product_id: uuid.UUID, sku: str, available_qty: int, is_available: bool
) -> dict[str, Any]:
    return {
        "date": day.isoformat(),
        "product_id": str(product_id),
        "sku": sku,
        "available_qty": available_qty,
        "is_available": is_available,
    }


class _CalendarActorMixin:
    session: AsyncSession
    _clock: Clock

    async def _require_actor(
        self, actor_admin_id: uuid.UUID, permission: Permission
    ) -> AdminUser:
        record = await AdminUserRepository(self.session).get_with_role(actor_admin_id)
        if (
            record is None
            or not record[0].is_active
            or not has_permission(record[1].code, permission)
        ):
            raise CalendarAdminError(CALENDAR_FORBIDDEN)
        return record[0]

    async def _audit(
        self,
        *,
        actor_id: uuid.UUID,
        action: str,
        entity_type: str,
        entity_id: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        request_id: str | None,
    ) -> None:
        await AdminUserRepository(self.session).add_audit(
            admin_user_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before=before,
            after=after,
            request_id=request_id,
            now=self._clock(),
        )

    async def _flow_settings(self) -> FlowSettings:
        return await BusinessSettingsRepository(self.session).get_flow_settings()


class CalendarAdminService(_CalendarActorMixin):
    def __init__(self, session: AsyncSession, *, clock: Clock = utc_now) -> None:
        self.session = session
        self._clock = clock

    # ---------- Чтение ----------

    async def _calendar(self, day: date, *, populate: bool = False) -> PreorderCalendar | None:
        stmt = select(PreorderCalendar).where(PreorderCalendar.date == day)
        if populate:
            stmt = stmt.execution_options(populate_existing=True)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def _capacity(self, day: date, *, populate: bool = False) -> DailyCapacity | None:
        stmt = select(DailyCapacity).where(DailyCapacity.date == day)
        if populate:
            stmt = stmt.execution_options(populate_existing=True)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def _products(self) -> list[Product]:
        return list(
            (
                await self.session.execute(
                    select(Product).order_by(Product.sort_order, Product.sku)
                )
            )
            .scalars()
            .all()
        )

    async def month_view(
        self,
        *,
        actor_admin_id: uuid.UUID,
        year: int | None = None,
        month: int | None = None,
    ) -> CalendarMonthView:
        await self._require_actor(actor_admin_id, Permission.CALENDAR_MANAGE)
        settings = await self._flow_settings()
        now = self._clock()
        today = business_date(now, settings.timezone)
        if year is None or month is None:
            year, month = today.year, today.month
        first_day, last_day = month_bounds(year, month)
        orders = OrderRepository(self.session)
        calendars = await orders.get_calendars(first_day, last_day)
        capacities = await orders.get_daily_capacities(first_day, last_day)
        active_counts = await orders.active_order_counts(first_day, last_day, now=now)
        horizon_end = today + timedelta(days=settings.preorder_horizon_days)
        marks: dict[date, str] = {}
        cursor = first_day
        while cursor <= last_day:
            calendar_row = calendars.get(cursor)
            capacity = capacities.get(cursor)
            enabled = bool(
                calendar_row is not None
                and calendar_row.is_enabled
                and capacity is not None
                and not capacity.is_closed
            )
            if enabled and cursor >= today and cursor <= horizon_end:
                max_orders = capacity.max_orders if capacity is not None else 0
                if active_counts.get(cursor, 0) > max_orders:
                    marks[cursor] = DAY_OVERBOOKED
                else:
                    marks[cursor] = DAY_OPEN
            elif calendar_row is not None or capacity is not None:
                marks[cursor] = DAY_CLOSED
            else:
                marks[cursor] = DAY_NONE
            cursor += timedelta(days=1)
        return CalendarMonthView(
            year=year,
            month=month,
            today=today,
            marks=marks,
            horizon_end=horizon_end,
        )

    async def date_view(
        self, *, actor_admin_id: uuid.UUID, day: date
    ) -> CalendarDateView:
        await self._require_actor(actor_admin_id, Permission.CALENDAR_MANAGE)
        settings = await self._flow_settings()
        now = self._clock()
        today = business_date(now, settings.timezone)
        calendar_row = await self._calendar(day)
        capacity = await self._capacity(day)
        orders = OrderRepository(self.session)
        products = await self._products()
        limits = await orders.get_daily_product_capacities(day)
        sums = await orders.active_item_sums(day, day, now=now)
        active_orders = await orders.count_active_orders(day, now=now)
        used_preorder: dict[uuid.UUID, int] = {}
        for (sum_date, product_id, mode), qty in sums.items():
            if sum_date == day and mode is FulfillmentMode.PREORDER:
                used_preorder[product_id] = used_preorder.get(product_id, 0) + qty
        exists = calendar_row is not None and capacity is not None
        is_enabled = bool(calendar_row is not None and calendar_row.is_enabled)
        is_closed = bool(capacity is not None and capacity.is_closed)
        is_open = exists and is_enabled and not is_closed
        return CalendarDateView(
            day=day,
            today=today,
            timezone=settings.timezone,
            exists=exists,
            is_open=is_open,
            is_enabled=is_enabled,
            is_closed=is_closed,
            max_orders=capacity.max_orders if capacity is not None else None,
            active_orders=active_orders,
            products=[
                CalendarProductLimit(
                    product_id=product.id,
                    sku=product.sku,
                    limit=limits.get(product.id),
                    used=used_preorder.get(product.id, 0),
                )
                for product in products
            ],
            deadline_at=calendar_row.order_deadline_at if calendar_row else None,
            note=calendar_row.note if calendar_row else None,
        )

    # ---------- Изменение дат ----------

    async def _ensure_rows(
        self,
        *,
        day: date,
        actor_id: uuid.UUID,
        now: datetime,
        default_max_orders: int = DEFAULT_MAX_ORDERS,
    ) -> tuple[PreorderCalendar, DailyCapacity]:
        """Создать отсутствующие строки даты и вернуть их под блокировкой."""
        await self.session.execute(
            pg_insert(PreorderCalendar)
            .values(
                date=day,
                is_enabled=False,
                updated_by_admin_id=actor_id,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=[PreorderCalendar.date])
        )
        await self.session.execute(
            pg_insert(DailyCapacity)
            .values(
                date=day,
                max_orders=default_max_orders,
                is_closed=True,
                version=0,
                updated_by_admin_id=actor_id,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=[DailyCapacity.date])
        )
        capacity = await self.session.execute(
            select(DailyCapacity)
            .where(DailyCapacity.date == day)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        capacity_row = capacity.scalar_one()
        calendar_row = await self._calendar(day, populate=True)
        assert calendar_row is not None  # noqa: S101 - строка только что вставлена
        return calendar_row, capacity_row

    async def _lock_existing(
        self, day: date
    ) -> tuple[PreorderCalendar, DailyCapacity] | None:
        capacity = await self.session.execute(
            select(DailyCapacity)
            .where(DailyCapacity.date == day)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        capacity_row = capacity.scalar_one_or_none()
        if capacity_row is None:
            return None
        calendar_row = await self._calendar(day, populate=True)
        if calendar_row is None:
            return None
        return calendar_row, capacity_row

    async def toggle_enabled(
        self,
        *,
        actor_admin_id: uuid.UUID,
        day: date,
        confirm: bool = False,
        close_only: bool = False,
        request_id: str | None = None,
    ) -> CalendarDateView:
        actor = await self._require_actor(actor_admin_id, Permission.CALENDAR_MANAGE)
        settings = await self._flow_settings()
        now = self._clock()
        today = business_date(now, settings.timezone)
        locked = await self._lock_existing(day)
        if locked is None:
            if close_only:
                raise CalendarAdminError(CALENDAR_STALE)
            # Открытие ещё не созданной даты: календарь и дневной лимит по умолчанию.
            if day < today:
                raise CalendarAdminError(CALENDAR_INVALID_DATE)
            calendar_row, capacity = await self._ensure_rows(
                day=day, actor_id=actor.id, now=now
            )
            calendar_row.is_enabled = True
            calendar_row.updated_by_admin_id = actor.id
            calendar_row.updated_at = now
            capacity.is_closed = False
            capacity.version += 1
            capacity.updated_by_admin_id = actor.id
            capacity.updated_at = now
            await self.session.flush()
            await self._audit(
                actor_id=actor.id,
                action="calendar.date.open",
                entity_type="preorder_calendar",
                entity_id=day.isoformat(),
                before={
                    "calendar": None,
                    "capacity": None,
                },
                after={
                    "calendar": _calendar_snapshot(calendar_row),
                    "capacity": _capacity_snapshot(capacity),
                },
                request_id=request_id,
            )
            return await self.date_view(actor_admin_id=actor.id, day=day)

        calendar_row, capacity = locked
        was_open = calendar_row.is_enabled and not capacity.is_closed
        if close_only and not was_open:
            raise CalendarAdminError(CALENDAR_STALE)
        before = {
            "calendar": _calendar_snapshot(calendar_row),
            "capacity": _capacity_snapshot(capacity),
        }
        if was_open:
            if not confirm:
                active = await OrderRepository(self.session).count_active_orders(
                    day, now=now
                )
                if active > 0:
                    raise CalendarAdminError(CALENDAR_ACTIVE_ORDERS)
            calendar_row.is_enabled = False
            capacity.is_closed = True
            action = "calendar.date.close"
        else:
            if day < today:
                raise CalendarAdminError(CALENDAR_INVALID_DATE)
            calendar_row.is_enabled = True
            capacity.is_closed = False
            action = "calendar.date.open"
        calendar_row.updated_by_admin_id = actor.id
        calendar_row.updated_at = now
        capacity.version += 1
        capacity.updated_by_admin_id = actor.id
        capacity.updated_at = now
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action=action,
            entity_type="preorder_calendar",
            entity_id=day.isoformat(),
            before=before,
            after={
                "calendar": _calendar_snapshot(calendar_row),
                "capacity": _capacity_snapshot(capacity),
            },
            request_id=request_id,
        )
        return await self.date_view(actor_admin_id=actor.id, day=day)

    async def _locked_date(
        self, actor_id: uuid.UUID, day: date
    ) -> tuple[PreorderCalendar, DailyCapacity]:
        locked = await self._lock_existing(day)
        if locked is None:
            raise CalendarAdminError(CALENDAR_NOT_FOUND)
        return locked

    async def set_max_orders(
        self,
        *,
        actor_admin_id: uuid.UUID,
        day: date,
        raw: str,
        request_id: str | None = None,
    ) -> CalendarDateView:
        actor = await self._require_actor(actor_admin_id, Permission.CALENDAR_MANAGE)
        value = parse_calendar_int(
            raw, min_value=0, max_value=MAX_ORDERS_PER_DAY
        )
        now = self._clock()
        _calendar_row, capacity = await self._locked_date(actor.id, day)
        old = capacity.max_orders
        if old == value:
            return await self.date_view(actor_admin_id=actor.id, day=day)
        before = _capacity_snapshot(capacity)
        capacity.max_orders = value
        capacity.version += 1
        capacity.updated_by_admin_id = actor.id
        capacity.updated_at = now
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="calendar.capacity.update",
            entity_type="daily_capacity",
            entity_id=day.isoformat(),
            before=before,
            after=_capacity_snapshot(capacity),
            request_id=request_id,
        )
        return await self.date_view(actor_admin_id=actor.id, day=day)

    async def set_product_limit(
        self,
        *,
        actor_admin_id: uuid.UUID,
        day: date,
        product_id: uuid.UUID,
        raw: str,
        request_id: str | None = None,
    ) -> CalendarDateView:
        actor = await self._require_actor(actor_admin_id, Permission.CALENDAR_MANAGE)
        value = parse_limit(raw)
        now = self._clock()
        await self._locked_date(actor.id, day)
        product = await self.session.get(Product, product_id)
        if product is None:
            raise CalendarAdminError(CALENDAR_NOT_FOUND)
        row = (
            await self.session.execute(
                select(DailyProductCapacity)
                .where(
                    DailyProductCapacity.date == day,
                    DailyProductCapacity.product_id == product_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        old = row.max_qty if row is not None else None
        if old == value:
            return await self.date_view(actor_admin_id=actor.id, day=day)
        entity_id = f"{day.isoformat()}:{product_id}"
        if value is None:
            if row is not None:
                await self.session.execute(
                    delete(DailyProductCapacity).where(
                        DailyProductCapacity.date == day,
                        DailyProductCapacity.product_id == product_id,
                    )
                )
        elif row is None:
            self.session.add(
                DailyProductCapacity(
                    date=day,
                    product_id=product_id,
                    max_qty=value,
                    updated_by_admin_id=actor.id,
                    updated_at=now,
                )
            )
        else:
            row.max_qty = value
            row.updated_by_admin_id = actor.id
            row.updated_at = now
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="calendar.product_limit.update",
            entity_type="daily_product_capacity",
            entity_id=entity_id,
            before={"max_qty": old, "sku": product.sku},
            after={"max_qty": value, "sku": product.sku},
            request_id=request_id,
        )
        return await self.date_view(actor_admin_id=actor.id, day=day)

    async def set_deadline(
        self,
        *,
        actor_admin_id: uuid.UUID,
        day: date,
        raw: str,
        request_id: str | None = None,
    ) -> CalendarDateView:
        actor = await self._require_actor(actor_admin_id, Permission.CALENDAR_MANAGE)
        settings = await self._flow_settings()
        deadline = parse_deadline(raw, day, settings.timezone)
        now = self._clock()
        calendar_row, _capacity = await self._locked_date(actor.id, day)
        old = calendar_row.order_deadline_at
        same = (old is None and deadline is None) or (
            old is not None
            and deadline is not None
            and old.astimezone(UTC) == deadline.astimezone(UTC)
        )
        if same:
            return await self.date_view(actor_admin_id=actor.id, day=day)
        before = _calendar_snapshot(calendar_row)
        calendar_row.order_deadline_at = deadline
        calendar_row.updated_by_admin_id = actor.id
        calendar_row.updated_at = now
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="calendar.date.update",
            entity_type="preorder_calendar",
            entity_id=day.isoformat(),
            before=before,
            after=_calendar_snapshot(calendar_row),
            request_id=request_id,
        )
        return await self.date_view(actor_admin_id=actor.id, day=day)

    async def set_note(
        self,
        *,
        actor_admin_id: uuid.UUID,
        day: date,
        raw: str,
        request_id: str | None = None,
    ) -> CalendarDateView:
        actor = await self._require_actor(actor_admin_id, Permission.CALENDAR_MANAGE)
        note = parse_note(raw)
        now = self._clock()
        calendar_row, _capacity = await self._locked_date(actor.id, day)
        old = calendar_row.note
        if old == note:
            return await self.date_view(actor_admin_id=actor.id, day=day)
        before = _calendar_snapshot(calendar_row)
        calendar_row.note = note
        calendar_row.updated_by_admin_id = actor.id
        calendar_row.updated_at = now
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="calendar.date.update",
            entity_type="preorder_calendar",
            entity_id=day.isoformat(),
            before=before,
            after=_calendar_snapshot(calendar_row),
            request_id=request_id,
        )
        return await self.date_view(actor_admin_id=actor.id, day=day)

    async def bulk_open_month(
        self,
        *,
        actor_admin_id: uuid.UUID,
        year: int,
        month: int,
        raw: str,
        request_id: str | None = None,
    ) -> tuple[CalendarMonthView, int]:
        """Открыть все дни месяца (с сегодняшнего и в пределах горизонта)."""
        actor = await self._require_actor(actor_admin_id, Permission.CALENDAR_MANAGE)
        max_orders = parse_calendar_int(raw, min_value=1, max_value=MAX_ORDERS_PER_DAY)
        first_day, last_day = month_bounds(year, month)
        settings = await self._flow_settings()
        now = self._clock()
        today = business_date(now, settings.timezone)
        horizon_end = today + timedelta(days=settings.preorder_horizon_days)
        start = max(first_day, today)
        end = min(last_day, horizon_end)
        if start > end:
            raise CalendarAdminError(CALENDAR_OUT_OF_HORIZON)
        days_total = (end - start).days + 1
        changed = 0
        cursor = start
        while cursor <= end:
            locked = await self._lock_existing(cursor)
            if locked is None:
                calendar_row, capacity = await self._ensure_rows(
                    day=cursor,
                    actor_id=actor.id,
                    now=now,
                    default_max_orders=max_orders,
                )
            else:
                calendar_row, capacity = locked
            if (
                calendar_row.is_enabled
                and not capacity.is_closed
                and capacity.max_orders == max_orders
            ):
                cursor += timedelta(days=1)
                continue
            changed += 1
            calendar_row.is_enabled = True
            calendar_row.updated_by_admin_id = actor.id
            calendar_row.updated_at = now
            capacity.is_closed = False
            capacity.max_orders = max_orders
            capacity.version += 1
            capacity.updated_by_admin_id = actor.id
            capacity.updated_at = now
            cursor += timedelta(days=1)
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="calendar.month.bulk_open",
            entity_type="preorder_calendar_month",
            entity_id=f"{year:04d}-{month:02d}",
            before=None,
            after={
                "max_orders": max_orders,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "days_changed": changed,
            },
            request_id=request_id,
        )
        view = await self.month_view(actor_admin_id=actor.id, year=year, month=month)
        return view, days_total


class JuiceTodayAdminService(_CalendarActorMixin):
    def __init__(self, session: AsyncSession, *, clock: Clock = utc_now) -> None:
        self.session = session
        self._clock = clock

    async def _juice_product(self) -> Product:
        product = (
            await self.session.execute(select(Product).where(Product.sku == JUICE_SKU))
        ).scalar_one_or_none()
        if product is None:
            raise CalendarAdminError(CALENDAR_NOT_FOUND)
        return product

    async def _occupied(
        self, *, day: date, product_id: uuid.UUID, now: datetime
    ) -> int:
        sums = await OrderRepository(self.session).active_item_sums(
            day, day, now=now
        )
        return sum(
            qty
            for (sum_date, sum_product_id, mode), qty in sums.items()
            if sum_date == day
            and sum_product_id == product_id
            and mode is FulfillmentMode.READY_STOCK
        )

    async def today_view(
        self, *, actor_admin_id: uuid.UUID
    ) -> JuiceTodayView:
        await self._require_actor(actor_admin_id, Permission.READY_STOCK_MANAGE)
        settings = await self._flow_settings()
        now = self._clock()
        today = business_date(now, settings.timezone)
        product = await self._juice_product()
        row = await self.session.get(ProductDailyStock, (today, product.id))
        occupied = await self._occupied(day=today, product_id=product.id, now=now)
        return JuiceTodayView(
            day=today,
            timezone=settings.timezone,
            product_id=product.id,
            sku=product.sku,
            has_row=row is not None,
            is_available=bool(row.is_available) if row is not None else False,
            available_qty=row.available_qty if row is not None else 0,
            occupied=occupied,
        )

    async def _lock_stock(
        self, *, day: date, product_id: uuid.UUID
    ) -> ProductDailyStock | None:
        """Заблокировать строку остатка, соблюдая порядок: ёмкость → остаток."""
        await OrderRepository(self.session).lock_daily_capacity(day)
        return (
            await self.session.execute(
                select(ProductDailyStock)
                .where(
                    ProductDailyStock.date == day,
                    ProductDailyStock.product_id == product_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

    async def toggle_available(
        self,
        *,
        actor_admin_id: uuid.UUID,
        request_id: str | None = None,
    ) -> JuiceTodayView:
        actor = await self._require_actor(actor_admin_id, Permission.READY_STOCK_MANAGE)
        settings = await self._flow_settings()
        now = self._clock()
        today = business_date(now, settings.timezone)
        product = await self._juice_product()
        row = await self._lock_stock(day=today, product_id=product.id)
        if row is None or (not row.is_available and row.available_qty <= 0):
            raise CalendarAdminError(JUICE_NEEDS_QTY)
        before = _stock_snapshot(
            today, product.id, product.sku, row.available_qty, row.is_available
        )
        row.is_available = not row.is_available
        row.version += 1
        row.updated_by_admin_id = actor.id
        row.updated_at = now
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="ready_stock.update",
            entity_type="product_daily_stock",
            entity_id=f"{today.isoformat()}:{product.id}",
            before=before,
            after=_stock_snapshot(
                today, product.id, product.sku, row.available_qty, row.is_available
            ),
            request_id=request_id,
        )
        return await self.today_view(actor_admin_id=actor.id)

    async def set_quantity(
        self,
        *,
        actor_admin_id: uuid.UUID,
        quantity: int,
        confirm: bool = False,
        is_available: bool | None = None,
        request_id: str | None = None,
    ) -> JuiceTodayView:
        if (
            isinstance(quantity, bool)
            or quantity < 0
            or quantity > MAX_JUICE_QTY
        ):
            raise CalendarAdminError(CALENDAR_INVALID_NUMBER)
        actor = await self._require_actor(actor_admin_id, Permission.READY_STOCK_MANAGE)
        settings = await self._flow_settings()
        now = self._clock()
        today = business_date(now, settings.timezone)
        product = await self._juice_product()
        row = await self._lock_stock(day=today, product_id=product.id)
        occupied = await self._occupied(day=today, product_id=product.id, now=now)
        if quantity < occupied and not confirm:
            raise CalendarAdminError(JUICE_CONFIRM_REQUIRED)
        if is_available is None:
            available = row.is_available if row is not None else quantity > 0
        else:
            available = is_available
        if quantity == 0:
            available = False
        created = False
        if row is None:
            inserted = await self.session.execute(
                pg_insert(ProductDailyStock)
                .values(
                    date=today,
                    product_id=product.id,
                    available_qty=quantity,
                    is_available=available,
                    version=0,
                    updated_by_admin_id=actor.id,
                    updated_at=now,
                )
                .on_conflict_do_nothing(
                    index_elements=[
                        ProductDailyStock.date,
                        ProductDailyStock.product_id,
                    ]
                )
                .returning(ProductDailyStock.date)
            )
            created = inserted.scalar_one_or_none() is not None
            row = (
                await self.session.execute(
                    select(ProductDailyStock)
                    .where(
                        ProductDailyStock.date == today,
                        ProductDailyStock.product_id == product.id,
                    )
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalar_one()
        if not created and row.available_qty == quantity and row.is_available == available:
            return await self.today_view(actor_admin_id=actor.id)
        before = (
            None
            if created
            else _stock_snapshot(
                today, product.id, product.sku, row.available_qty, row.is_available
            )
        )
        row.available_qty = quantity
        row.is_available = available
        if not created:
            row.version += 1
        row.updated_by_admin_id = actor.id
        row.updated_at = now
        after = _stock_snapshot(
            today, product.id, product.sku, row.available_qty, row.is_available
        )
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="ready_stock.update",
            entity_type="product_daily_stock",
            entity_id=f"{today.isoformat()}:{product.id}",
            before=before,
            after=after,
            request_id=request_id,
        )
        return await self.today_view(actor_admin_id=actor.id)


__all__ = [
    "CALENDAR_ACTIVE_ORDERS",
    "CALENDAR_FORBIDDEN",
    "CALENDAR_INVALID_DATE",
    "CALENDAR_INVALID_NUMBER",
    "CALENDAR_INVALID_TEXT",
    "CALENDAR_NOT_FOUND",
    "CALENDAR_OUT_OF_HORIZON",
    "CALENDAR_STALE",
    "DEFAULT_MAX_ORDERS",
    "DAY_CLOSED",
    "DAY_NONE",
    "DAY_OPEN",
    "DAY_OVERBOOKED",
    "JUICE_CONFIRM_REQUIRED",
    "JUICE_NEEDS_QTY",
    "JUICE_SKU",
    "CalendarAdminError",
    "CalendarAdminService",
    "CalendarDateView",
    "CalendarMonthView",
    "CalendarProductLimit",
    "JuiceTodayAdminService",
    "JuiceTodayView",
    "parse_calendar_int",
    "parse_deadline",
    "parse_limit",
    "parse_note",
]
