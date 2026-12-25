"""Интеграционные тесты администрирования календаря и сока на сегодня.

Проверяют открытие/закрытие даты (подтверждение при активных заказах),
дневной лимит, лимиты товаров, дедлайн в Africa/Cairo, заметку, массовое
открытие месяца, остаток сока на сегодня (открытие/закрытие, литры,
занято/свободно, подтверждение при уменьшении ниже занятого), фиксацию
бизнес-даты Africa/Cairo, права ролей, устаревшие кнопки и аудит.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import count
from typing import Any

import pytest
from aiogram.types import Update
from sqlalchemy import select, text

from app.channels.base import OutboundMessage, SentMessage
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.webhook import WebhookProcessor
from app.db.models.admins import AdminAuditLog, AdminUser
from app.db.models.calendar import (
    DailyCapacity,
    DailyProductCapacity,
    PreorderCalendar,
    ProductDailyStock,
)
from app.db.models.catalog import Product
from app.db.models.conversations import Conversation
from app.db.models.customers import Customer, CustomerChannel
from app.db.models.ordering import Order, OrderItem
from app.db.repositories.admin_users import AdminUserRepository
from app.db.session import Database
from app.domain.calendar.month import month_title
from app.domain.ordering.statuses import (
    DeliveryPricingStatus,
    FulfillmentMode,
    FulfillmentType,
    OrderStatus,
    PaymentStatus,
)
from app.i18n.formatters import format_date
from app.i18n.translator import get_translator
from app.services.admins import AdminService
from app.services.calendar_admin import (
    CalendarAdminError,
    parse_deadline,
)

TEST_BOT_ID = 123456789
OWNER_ID = 900000001
ADMIN_CHAT_ID = 900000002
OPERATOR_CHAT_ID = 900000003
FIXED_NOW = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)
LATE_UTC = datetime(2026, 12, 24, 22, 30, tzinfo=UTC)
TODAY = date(2026, 12, 24)
UPDATE_IDS = count(80_000, 1000)
ORDER_SEQ = count(1)
TABLES_TO_TRUNCATE = (
    "ai_interactions",
    "ai_runtime_state",
    "ai_usage_minute",
    "ai_usage_daily",
    "knowledge_translations",
    "knowledge_entries",
    "business_settings",
    "order_notes",
    "payment_status_history",
    "order_status_history",
    "order_items",
    "orders",
    "product_daily_stock",
    "daily_product_capacities",
    "daily_capacity",
    "preorder_calendar",
    "outbound_messages",
    "conversation_messages",
    "callback_tokens",
    "conversations",
    "customer_language_preferences",
    "customer_consents",
    "customer_channels",
    "customers",
    "telegram_updates",
)


class FakeMessaging:
    def __init__(self) -> None:
        self.sent: list[OutboundMessage] = []
        self.callback_answers: list[dict[str, Any]] = []
        self._next_id = 1000
        self.deleted: list[tuple[int, int]] = []

    async def send_text(self, message: OutboundMessage) -> SentMessage:
        self.sent.append(message)
        self._next_id += 1
        return SentMessage(message_id=self._next_id)

    async def edit_text(self, *args: Any, **kwargs: Any) -> None:  # pragma: no cover
        return None

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        self.deleted.append((chat_id, message_id))

    async def remove_reply_keyboard(self, chat_id: int) -> None:  # pragma: no cover
        return None

    async def answer_callback(
        self,
        callback_id: str,
        *,
        text: str | None = None,
        show_alert: bool = False,
    ) -> None:
        self.callback_answers.append(
            {"callback_id": callback_id, "text": text, "show_alert": show_alert}
        )

    async def send_chat_action(self, *args: Any, **kwargs: Any) -> None:  # pragma: no cover
        return None


def message_update(update_id: int, *, text: str, chat_id: int) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {
            "message_id": 10 + update_id,
            "date": 1766500000,
            "chat": {"id": chat_id, "type": "private"},
            "from": {
                "id": chat_id,
                "is_bot": False,
                "first_name": "Test",
                "username": "tester",
            },
            "text": text,
        },
    }


def callback_update(
    update_id: int, *, data: str, callback_id: str, chat_id: int, message_id: int = 1
) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": callback_id,
            "from": {
                "id": chat_id,
                "is_bot": False,
                "first_name": "Test",
                "username": "tester",
            },
            "chat_instance": "ci",
            "data": data,
            "message": {
                "message_id": message_id,
                "date": 1766500000,
                "chat": {"id": chat_id, "type": "private"},
                "from": {"id": TEST_BOT_ID, "is_bot": True, "first_name": "Bot"},
                "text": "menu",
            },
        },
    }


class Driver:
    def __init__(
        self, processor: WebhookProcessor, messaging: FakeMessaging, chat_id: int
    ) -> None:
        self.processor = processor
        self.messaging = messaging
        self.chat_id = chat_id
        self.message_id = 0

    def _next_update(self) -> int:
        return next(UPDATE_IDS)

    async def text(self, text_value: str) -> list[OutboundMessage]:
        update_id = self._next_update()
        self.message_id += 1
        before = len(self.messaging.sent)
        await self.processor.process(
            Update.model_validate(
                message_update(update_id, text=text_value, chat_id=self.chat_id)
            )
        )
        return self.messaging.sent[before:]

    async def cb(
        self, data: str
    ) -> tuple[list[OutboundMessage], list[dict[str, Any]]]:
        update_id = self._next_update()
        before_sent = len(self.messaging.sent)
        before_answers = len(self.messaging.callback_answers)
        await self.processor.process(
            Update.model_validate(
                callback_update(
                    update_id,
                    data=data,
                    callback_id=f"cb-{self.chat_id}-{update_id}",
                    chat_id=self.chat_id,
                )
            )
        )
        return (
            self.messaging.sent[before_sent:],
            self.messaging.callback_answers[before_answers:],
        )


def build_processor(
    db: Database,
    messaging: FakeMessaging,
    *,
    now: datetime = FIXED_NOW,
) -> WebhookProcessor:
    return WebhookProcessor(
        bot_id=TEST_BOT_ID,
        session_factory=db.session_factory,
        messaging=messaging,
        handler=BotHandler(get_translator(), clock=lambda: now),
        lease_seconds=30,
        bootstrap_owner_telegram_id=OWNER_ID,
    )


def callbacks(reply_markup: dict[str, Any] | None) -> list[str]:
    assert reply_markup is not None
    return [
        button["callback_data"]
        for row in reply_markup["inline_keyboard"]
        for button in row
    ]


def buttons(reply_markup: dict[str, Any] | None) -> dict[str, str]:
    assert reply_markup is not None
    return {
        button["callback_data"]: button["text"]
        for row in reply_markup["inline_keyboard"]
        for button in row
    }


def assert_callback_limits(reply_markup: dict[str, Any] | None) -> None:
    for data in callbacks(reply_markup):
        assert 1 <= len(data.encode("utf-8")) <= 64


async def get_audit(db: Database) -> list[AdminAuditLog]:
    async with db.session_factory() as session:
        return list(
            (await session.execute(select(AdminAuditLog).order_by(AdminAuditLog.id)))
            .scalars()
            .all()
        )


async def get_admin(db: Database, telegram_user_id: int) -> tuple[AdminUser, str] | None:
    async with db.session_factory() as session:
        row = await AdminUserRepository(session).get_with_role_by_telegram_id(
            telegram_user_id
        )
        if row is None:
            return None
        return row[0], row[1].code


async def create_admin(
    db: Database,
    *,
    owner_id: uuid.UUID,
    telegram_user_id: int,
    role: str,
) -> AdminUser:
    async with db.session_factory() as session:
        service = AdminService(session, clock=lambda: FIXED_NOW)
        record = await service.create_admin(
            actor_admin_id=owner_id,
            telegram_user_id=telegram_user_id,
            display_name="Staff",
            role_code=role,
            language_code="en",
            request_id="test:seed",
        )
        await session.commit()
        return record.user


async def owner_driver(
    db: Database, processor: WebhookProcessor, messaging: FakeMessaging
) -> tuple[Driver, uuid.UUID]:
    driver = Driver(processor, messaging, OWNER_ID)
    replies = await driver.text("/admin")
    assert replies and replies[0].reply_markup is not None
    owner = await get_admin(db, OWNER_ID)
    assert owner is not None
    return driver, owner[0].id


async def product_id_by_sku(db: Database, sku: str) -> uuid.UUID:
    async with db.session_factory() as session:
        product = (
            await session.execute(select(Product).where(Product.sku == sku))
        ).scalar_one()
        return product.id


async def seed_active_order(
    db: Database,
    *,
    day: date,
    items: list[tuple[str, int, FulfillmentMode]],
    status: OrderStatus = OrderStatus.CONFIRMED,
) -> uuid.UUID:
    seq = next(ORDER_SEQ)
    telegram_id = 8_000_000_000 + seq
    async with db.session_factory() as session:
        customer = Customer(
            telegram_user_id=telegram_id,
            first_name="Client",
        )
        session.add(customer)
        await session.flush()
        channel = CustomerChannel(
            customer_id=customer.id,
            channel_type="telegram_bot",
            bot_id=TEST_BOT_ID,
            external_chat_id=telegram_id,
            external_user_id=telegram_id,
        )
        session.add(channel)
        await session.flush()
        conversation = Conversation(
            customer_id=customer.id,
            customer_channel_id=channel.id,
            channel_type="telegram_bot",
            bot_id=TEST_BOT_ID,
            external_chat_id=telegram_id,
        )
        session.add(conversation)
        await session.flush()
        products: dict[str, Product] = {}
        subtotal = Decimal("0.00")
        item_rows: list[dict[str, Any]] = []
        for sku, units, mode in items:
            product = (
                await session.execute(select(Product).where(Product.sku == sku))
            ).scalar_one()
            products[sku] = product
            unit_price = product.price
            line_total = unit_price * units
            subtotal += line_total
            item_rows.append(
                {
                    "product_id": product.id,
                    "product_name_snapshot": sku,
                    "unit_label_snapshot": sku,
                    "units": units,
                    "pack_size_snapshot": product.pack_size,
                    "qty_pieces": units * product.pack_size,
                    "fulfillment_mode": mode,
                    "unit_price": unit_price,
                    "line_total": line_total,
                    "currency": "EGP",
                }
            )
        order = Order(
            public_number=f"T{seq:08d}",
            customer_id=customer.id,
            conversation_id=conversation.id,
            language_code="ru",
            status=status,
            payment_status=PaymentStatus.UNPAID,
            currency="EGP",
            subtotal=subtotal,
            delivery_fee=Decimal("0.00"),
            total=subtotal,
            scheduled_date=day,
            fulfillment_type=FulfillmentType.PICKUP,
            delivery_pricing_status=DeliveryPricingStatus.PICKUP_FREE,
        )
        session.add(order)
        await session.flush()
        session.add_all(
            [OrderItem(order_id=order.id, **row) for row in item_rows]
        )
        await session.commit()
        return order.id


async def seed_stock(
    db: Database,
    *,
    day: date,
    available_qty: int,
    is_available: bool = True,
) -> None:
    product_id = await product_id_by_sku(db, "tomato_juice_1l")
    async with db.session_factory() as session:
        session.add(
            ProductDailyStock(
                date=day,
                product_id=product_id,
                available_qty=available_qty,
                is_available=is_available,
                version=0,
            )
        )
        await session.commit()


async def get_calendar_rows(
    db: Database, day: date
) -> tuple[PreorderCalendar | None, DailyCapacity | None]:
    async with db.session_factory() as session:
        return (
            await session.get(PreorderCalendar, day),
            await session.get(DailyCapacity, day),
        )


async def get_stock_row(
    db: Database, day: date
) -> ProductDailyStock | None:
    product_id = await product_id_by_sku(db, "tomato_juice_1l")
    async with db.session_factory() as session:
        return await session.get(ProductDailyStock, (day, product_id))


async def get_product_limit(
    db: Database, day: date, sku: str
) -> int | None:
    product_id = await product_id_by_sku(db, sku)
    async with db.session_factory() as session:
        row = await session.get(DailyProductCapacity, (day, product_id))
        return row.max_qty if row is not None else None


async def order_status(db: Database, order_id: uuid.UUID) -> OrderStatus:
    async with db.session_factory() as session:
        order = await session.get(Order, order_id)
        assert order is not None
        return order.status


@pytest.fixture
async def db() -> AsyncIterator[Database]:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL не задан — интеграционные тесты PostgreSQL пропущены")
    database = Database(url)
    try:
        await database.ping()
    except Exception as exc:
        await database.dispose()
        pytest.skip(f"PostgreSQL недоступен: {type(exc).__name__}")
    try:
        yield database
    finally:
        await database.dispose()


@pytest.fixture
async def calendar_db(db: Database) -> AsyncIterator[Database]:
    """Очистить изменяемые таблицы перед тестом календаря/остатка."""
    async with db.engine.begin() as connection:
        await connection.execute(
            text(
                f"TRUNCATE TABLE {', '.join(TABLES_TO_TRUNCATE)} "
                "RESTART IDENTITY CASCADE"
            )
        )
        await connection.execute(text("DELETE FROM admin_audit_log"))
        await connection.execute(text("DELETE FROM admin_users"))
    yield db


# ---------- Календарь ----------


async def test_calendar_open_edit_deadline_note_bulk_and_audit(
    calendar_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(calendar_db, messaging)
    owner, _owner_id = await owner_driver(calendar_db, processor, messaging)
    today_text = format_date(TODAY, "ru")
    beef_label = t.t("ru", "admin.calendar.product.samosa_beef")

    # Меню → календарь: сетка месяца с днями, навигацией и массовым открытием.
    replies, answers = await owner.cb("adm:calendar")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(
        t.t(
            "ru",
            "admin.calendar.month_title",
            month=month_title(2026, 12, "ru"),
        )
    )
    assert t.t("ru", "admin.calendar.month_card") in replies[0].text
    month_callbacks = callbacks(replies[0].reply_markup)
    assert "adm:cal:d:2026-12-24" in month_callbacks
    assert "adm:cal:m:2027-01" in month_callbacks
    assert "adm:cal:m:2026-11" in month_callbacks
    assert "adm:cal:b:2026-12" in month_callbacks
    assert "adm:menu" in month_callbacks
    assert_callback_limits(replies[0].reply_markup)

    # Карточка ещё не открытой даты: статус «не открыта», действия недоступны.
    replies, answers = await owner.cb("adm:cal:d:2026-12-24")
    assert answers[0]["text"] is None
    assert (
        t.t(
            "ru",
            "admin.calendar.card_title",
            date=today_text,
            tz="Africa/Cairo",
        )
        in replies[0].text
    )
    assert t.t("ru", "admin.calendar.status_none") in replies[0].text
    date_callbacks = callbacks(replies[0].reply_markup)
    assert "adm:cal:t:2026-12-24" in date_callbacks
    assert "adm:cal:e:2026-12-24:m" in date_callbacks
    assert "adm:cal:e:2026-12-24:p:b" in date_callbacks
    assert "adm:cal:e:2026-12-24:p:c" in date_callbacks
    assert "adm:cal:e:2026-12-24:p:j" in date_callbacks
    assert "adm:cal:e:2026-12-24:d" in date_callbacks
    assert "adm:cal:e:2026-12-24:n" in date_callbacks
    assert "adm:menu" in date_callbacks
    assert_callback_limits(replies[0].reply_markup)

    # Редактирование до открытия отклоняется.
    _replies, answers = await owner.cb("adm:cal:e:2026-12-24:m")
    assert answers[0]["text"] == t.t("ru", "admin.calendar.open_first")

    # Открытие даты создаёт preorder_calendar и daily_capacity.
    replies, answers = await owner.cb("adm:cal:t:2026-12-24")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))
    assert t.t("ru", "admin.calendar.status_open") in replies[0].text
    assert t.t("ru", "admin.calendar.max_orders_line", max="10") in replies[0].text
    calendar_row, capacity_row = await get_calendar_rows(calendar_db, TODAY)
    assert calendar_row is not None and calendar_row.is_enabled is True
    assert capacity_row is not None
    assert capacity_row.is_closed is False
    assert capacity_row.max_orders == 10

    # Дневной лимит заказов: серверная валидация и сохранение.
    replies, answers = await owner.cb("adm:cal:e:2026-12-24:m")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t(
        "ru", "admin.calendar.prompt_max_orders", date=today_text
    )
    assert_callback_limits(replies[0].reply_markup)
    replies = await owner.text("-1")
    assert replies[0].text == t.t("ru", "admin.calendar.invalid_number")
    replies = await owner.text("abc")
    assert replies[0].text == t.t("ru", "admin.calendar.invalid_number")
    replies = await owner.text("30")
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))
    assert t.t("ru", "admin.calendar.max_orders_line", max="30") in replies[0].text
    _calendar_row, capacity_row = await get_calendar_rows(calendar_db, TODAY)
    assert capacity_row is not None and capacity_row.max_orders == 30

    # Лимит товара (самса — в штуках): установка, ошибка, снятие «-».
    replies, _answers = await owner.cb("adm:cal:e:2026-12-24:p:b")
    assert replies[0].text == t.t(
        "ru",
        "admin.calendar.prompt_product_limit",
        product=beef_label,
        date=today_text,
    )
    replies = await owner.text("x")
    assert replies[0].text == t.t("ru", "admin.calendar.invalid_number")
    replies = await owner.text("-")
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))
    assert await get_product_limit(calendar_db, TODAY, "samosa_beef") is None
    await owner.cb("adm:cal:e:2026-12-24:p:b")
    replies = await owner.text("16")
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))
    assert (
        t.t(
            "ru",
            "admin.calendar.product_limit_line",
            product=beef_label,
            limit="16",
            used="0",
        )
        in replies[0].text
    )
    assert await get_product_limit(calendar_db, TODAY, "samosa_beef") == 16
    await owner.cb("adm:cal:e:2026-12-24:p:b")
    replies = await owner.text("-")
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))
    assert await get_product_limit(calendar_db, TODAY, "samosa_beef") is None

    # Дедлайн: локальное время Africa/Cairo переводится в UTC.
    replies, _answers = await owner.cb("adm:cal:e:2026-12-24:d")
    assert replies[0].text == t.t(
        "ru", "admin.calendar.prompt_deadline", date=today_text
    )
    replies = await owner.text("25:00")
    assert replies[0].text == t.t("ru", "admin.calendar.invalid_date")
    replies = await owner.text("20:30")
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))
    assert "20:30 (Africa/Cairo)" in replies[0].text
    calendar_row, _capacity_row = await get_calendar_rows(calendar_db, TODAY)
    assert calendar_row is not None
    assert calendar_row.order_deadline_at is not None
    assert calendar_row.order_deadline_at.astimezone(UTC) == datetime(
        2026, 12, 24, 18, 30, tzinfo=UTC
    )
    await owner.cb("adm:cal:e:2026-12-24:d")
    replies = await owner.text("-")
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))
    assert t.t("ru", "admin.calendar.deadline_none") in replies[0].text
    calendar_row, _capacity_row = await get_calendar_rows(calendar_db, TODAY)
    assert calendar_row is not None and calendar_row.order_deadline_at is None

    # Заметка: ограничение длины, сохранение и удаление.
    replies, _answers = await owner.cb("adm:cal:e:2026-12-24:n")
    assert replies[0].text == t.t(
        "ru", "admin.calendar.prompt_note", date=today_text
    )
    replies = await owner.text("я" * 256)
    assert replies[0].text == t.t("ru", "admin.calendar.invalid_text")
    replies = await owner.text("Самса свежая")
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))
    assert (
        t.t("ru", "admin.calendar.note_line", value="Самса свежая")
        in replies[0].text
    )
    calendar_row, _capacity_row = await get_calendar_rows(calendar_db, TODAY)
    assert calendar_row is not None and calendar_row.note == "Самса свежая"
    await owner.cb("adm:cal:e:2026-12-24:n")
    replies = await owner.text("-")
    assert t.t("ru", "admin.calendar.note_none") in replies[0].text
    calendar_row, _capacity_row = await get_calendar_rows(calendar_db, TODAY)
    assert calendar_row is not None and calendar_row.note is None

    # Массовое открытие месяца: декабрь ограничен сегодняшним днём и горизонтом.
    replies, _answers = await owner.cb("adm:cal:b:2026-12")
    assert replies[0].text == t.t(
        "ru",
        "admin.calendar.prompt_bulk",
        month=month_title(2026, 12, "ru"),
    )
    replies = await owner.text("0")
    assert replies[0].text == t.t("ru", "admin.calendar.invalid_number")
    replies = await owner.text("15")
    assert replies[0].text.startswith(
        t.t("ru", "admin.calendar.bulk_saved", count=8)
    )
    calendar_row, capacity_row = await get_calendar_rows(calendar_db, TODAY)
    assert capacity_row is not None and capacity_row.max_orders == 15
    assert calendar_row is not None and calendar_row.is_enabled is True

    # Полный будущий месяц в пределах горизонта — 31 день с лимитом 12.
    await owner.cb("adm:cal:b:2027-01")
    replies = await owner.text("12")
    assert replies[0].text.startswith(
        t.t("ru", "admin.calendar.bulk_saved", count=31)
    )
    assert "adm:cal:d:2027-01-01" in callbacks(replies[0].reply_markup)
    async with calendar_db.session_factory() as session:
        rows = (
            await session.execute(
                select(PreorderCalendar).where(
                    PreorderCalendar.date >= date(2027, 1, 1),
                    PreorderCalendar.date <= date(2027, 1, 31),
                )
            )
        ).scalars().all()
        capacities = (
            await session.execute(
                select(DailyCapacity).where(
                    DailyCapacity.date >= date(2027, 1, 1),
                    DailyCapacity.date <= date(2027, 1, 31),
                )
            )
        ).scalars().all()
    assert len(rows) == 31 and all(row.is_enabled for row in rows)
    assert len(capacities) == 31
    assert all(cap.max_orders == 12 and not cap.is_closed for cap in capacities)

    # Месяц вне горизонта: ошибка без создания строк.
    await owner.cb("adm:cal:b:2026-11")
    replies = await owner.text("5")
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.out_of_horizon"))
    async with calendar_db.session_factory() as session:
        november = (
            await session.execute(
                select(PreorderCalendar).where(
                    PreorderCalendar.date <= date(2026, 11, 30)
                )
            )
        ).scalars().all()
    assert november == []

    # Устаревшие/некорректные кнопки.
    _replies, answers = await owner.cb("adm:cal:d:bad")
    assert answers[0]["text"] == t.t("ru", "error.stale_button")
    assert answers[0]["show_alert"] is True
    _replies, answers = await owner.cb("adm:cal:noop")
    assert answers[0]["text"] is None
    _replies, answers = await owner.cb("adm:cal:unknown:1")
    assert answers[0]["text"] == t.t("ru", "error.stale_button")

    # Аудит всех изменений.
    actions = [entry.action for entry in await get_audit(calendar_db)]
    for expected in (
        "calendar.date.open",
        "calendar.capacity.update",
        "calendar.product_limit.update",
        "calendar.date.update",
        "calendar.month.bulk_open",
    ):
        assert expected in actions


async def test_calendar_active_orders_confirm_and_overbook_warning(
    calendar_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(calendar_db, messaging)
    owner, _owner_id = await owner_driver(calendar_db, processor, messaging)
    day = date(2026, 12, 28)
    beef_label = t.t("ru", "admin.calendar.product.samosa_beef")

    await owner.cb(f"adm:cal:t:{day.isoformat()}")
    _replies, _answers = await owner.cb(f"adm:cal:e:{day.isoformat()}:m")
    replies = await owner.text("1")
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))

    order_id = await seed_active_order(
        calendar_db,
        day=day,
        items=[("samosa_beef", 2, FulfillmentMode.PREORDER)],
    )

    # Занятые заказы и использованный лимит товара видны в карточке.
    replies, _answers = await owner.cb(f"adm:cal:d:{day.isoformat()}")
    assert (
        t.t("ru", "admin.calendar.active_orders_line", count="1")
        in replies[0].text
    )
    assert (
        t.t(
            "ru",
            "admin.calendar.product_limit_line",
            product=beef_label,
            limit=t.t("ru", "admin.calendar.no_limit"),
            used="8",
        )
        in replies[0].text
    )

    # Уменьшение лимита товара ниже занятого: предупреждение, заказ не отменён.
    await owner.cb(f"adm:cal:e:{day.isoformat()}:p:b")
    replies = await owner.text("4")
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))
    assert (
        t.t(
            "ru",
            "admin.calendar.product_overbooked_warning",
            product=beef_label,
            limit="4",
            used="8",
        )
        in replies[0].text
    )
    assert await order_status(calendar_db, order_id) == OrderStatus.CONFIRMED

    # Уменьшение дневного лимита ниже занятого: предупреждение и метка «!» в сетке.
    await owner.cb(f"adm:cal:e:{day.isoformat()}:m")
    replies = await owner.text("0")
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))
    assert t.t("ru", "admin.calendar.overbooked_warning") in replies[0].text
    assert t.t("ru", "admin.calendar.active_orders_line", count="1") in replies[0].text
    assert await order_status(calendar_db, order_id) == OrderStatus.CONFIRMED
    month_replies, _answers = await owner.cb("adm:cal:m:2026-12")
    month_buttons = buttons(month_replies[0].reply_markup)
    assert month_buttons[f"adm:cal:d:{day.isoformat()}"].startswith("28!")

    # Закрытие даты с активным заказом требует подтверждения.
    replies, answers = await owner.cb(f"adm:cal:t:{day.isoformat()}")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t(
        "ru", "admin.calendar.active_orders_warning", count="1"
    )
    confirm_callbacks = callbacks(replies[0].reply_markup)
    assert f"adm:cal:tok:{day.isoformat()}" in confirm_callbacks
    assert f"adm:cal:d:{day.isoformat()}" in confirm_callbacks
    assert_callback_limits(replies[0].reply_markup)
    calendar_row, capacity_row = await get_calendar_rows(calendar_db, day)
    assert calendar_row is not None and calendar_row.is_enabled is True
    assert capacity_row is not None and capacity_row.is_closed is False

    # Подтверждение закрывает дату, заказ остаётся активным.
    replies, answers = await owner.cb(f"adm:cal:tok:{day.isoformat()}")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("ru", "admin.calendar.saved"))
    assert t.t("ru", "admin.calendar.status_closed") in replies[0].text
    calendar_row, capacity_row = await get_calendar_rows(calendar_db, day)
    assert calendar_row is not None and calendar_row.is_enabled is False
    assert capacity_row is not None and capacity_row.is_closed is True
    assert await order_status(calendar_db, order_id) == OrderStatus.CONFIRMED

    # Повторное нажатие устаревшей кнопки подтверждения не открывает дату заново.
    _replies, answers = await owner.cb(f"adm:cal:tok:{day.isoformat()}")
    assert answers[0]["text"] == t.t("ru", "error.stale_button")
    calendar_row, capacity_row = await get_calendar_rows(calendar_db, day)
    assert calendar_row is not None and calendar_row.is_enabled is False
    assert capacity_row is not None and capacity_row.is_closed is True

    # Месяц показывает закрытую дату обычным числом (без значка «×»).
    month_replies, _answers = await owner.cb("adm:cal:m:2026-12")
    month_buttons = buttons(month_replies[0].reply_markup)
    assert month_buttons[f"adm:cal:d:{day.isoformat()}"] == "28"
    assert month_buttons["adm:cal:d:2026-12-24"].endswith("·")

    audit = await get_audit(calendar_db)
    close_entries = [entry for entry in audit if entry.action == "calendar.date.close"]
    assert close_entries
    entry = close_entries[-1]
    assert entry.entity_id == day.isoformat()
    assert entry.after is not None
    assert entry.after["calendar"]["is_enabled"] is False
    assert entry.after["capacity"]["is_closed"] is True


async def test_calendar_permissions_and_role_access(calendar_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(calendar_db, messaging)
    owner, owner_id = await owner_driver(calendar_db, processor, messaging)

    await create_admin(
        calendar_db,
        owner_id=owner_id,
        telegram_user_id=ADMIN_CHAT_ID,
        role="admin",
    )
    await create_admin(
        calendar_db,
        owner_id=owner_id,
        telegram_user_id=OPERATOR_CHAT_ID,
        role="operator",
    )

    # Роль admin имеет calendar.manage и ready_stock.manage.
    admin_driver = Driver(processor, messaging, ADMIN_CHAT_ID)
    menu_replies = await admin_driver.text("/admin")
    menu_callbacks = callbacks(menu_replies[0].reply_markup)
    assert "adm:calendar" in menu_callbacks
    assert "adm:juice_today" in menu_callbacks
    replies, answers = await admin_driver.cb("adm:calendar")
    assert answers[0]["text"] is None
    assert t.t("en", "admin.calendar.month_card") in replies[0].text
    replies, answers = await admin_driver.cb("adm:juice_today")
    assert answers[0]["text"] is None
    assert t.t("en", "admin.juice.status_closed") in replies[0].text

    # Operator не видит разделы и получает отказ на сервере.
    operator = Driver(processor, messaging, OPERATOR_CHAT_ID)
    op_replies = await operator.text("/admin")
    op_callbacks = callbacks(op_replies[0].reply_markup)
    assert "adm:calendar" not in op_callbacks
    assert "adm:juice_today" not in op_callbacks
    for token in (
        "adm:calendar",
        "adm:cal:d:2026-12-24",
        "adm:juice_today",
        "adm:juice:toggle",
    ):
        _replies, answers = await operator.cb(token)
        assert answers[0]["text"] == t.t("en", "admin.access_denied")
        assert answers[0]["show_alert"] is True

    # Дата/остаток не изменились после запрещённых действий.
    calendar_row, capacity_row = await get_calendar_rows(calendar_db, TODAY)
    assert calendar_row is None and capacity_row is None
    assert await get_stock_row(calendar_db, TODAY) is None
    assert owner  # владелец остаётся активным


# ---------- Сок на сегодня ----------


async def test_juice_today_flow_and_confirmation(calendar_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(calendar_db, messaging)
    owner, _owner_id = await owner_driver(calendar_db, processor, messaging)
    today_text = format_date(TODAY, "ru")
    tomorrow = date(2026, 12, 25)

    # Будущая строка остатка не должна использоваться для «сегодня».
    await seed_stock(calendar_db, day=tomorrow, available_qty=99, is_available=True)

    replies, answers = await owner.cb("adm:juice_today")
    assert answers[0]["text"] is None
    assert (
        t.t(
            "ru",
            "admin.juice.title",
            date=today_text,
            tz="Africa/Cairo",
        )
        in replies[0].text
    )
    assert (
        t.t("ru", "admin.juice.status_line", value=t.t("ru", "admin.juice.status_closed"))
        in replies[0].text
    )
    assert (
        t.t(
            "ru",
            "admin.juice.qty_line",
            value=t.t("ru", "admin.juice.qty_none"),
        )
        in replies[0].text
    )
    assert t.t("ru", "admin.juice.occupied_line", value="0") in replies[0].text
    assert t.t("ru", "admin.juice.free_line", value="0") in replies[0].text
    juice_callbacks = callbacks(replies[0].reply_markup)
    assert "adm:juice:toggle" in juice_callbacks
    assert "adm:juice:qty" in juice_callbacks
    assert "adm:menu" in juice_callbacks
    assert_callback_limits(replies[0].reply_markup)

    # Открытие наличия без строки сначала запрашивает количество литров.
    replies, answers = await owner.cb("adm:juice:toggle")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("ru", "admin.juice.prompt_open_qty")
    replies = await owner.text("0")
    assert replies[0].text == t.t("ru", "admin.juice.invalid_number")
    replies = await owner.text("6")
    assert replies[0].text.startswith(t.t("ru", "admin.juice.saved"))
    assert (
        t.t("ru", "admin.juice.status_line", value=t.t("ru", "admin.juice.status_open"))
        in replies[0].text
    )
    assert t.t("ru", "admin.juice.qty_line", value="6") in replies[0].text
    assert t.t("ru", "admin.juice.occupied_line", value="0") in replies[0].text
    assert t.t("ru", "admin.juice.free_line", value="6") in replies[0].text
    row = await get_stock_row(calendar_db, TODAY)
    assert row is not None
    assert row.available_qty == 6 and row.is_available is True

    # Закрытие и повторное открытие наличия.
    replies, answers = await owner.cb("adm:juice:toggle")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("ru", "admin.juice.saved"))
    assert (
        t.t("ru", "admin.juice.status_line", value=t.t("ru", "admin.juice.status_closed"))
        in replies[0].text
    )
    assert t.t("ru", "admin.juice.free_line", value="0") in replies[0].text
    row = await get_stock_row(calendar_db, TODAY)
    assert row is not None and row.is_available is False and row.available_qty == 6
    replies, _answers = await owner.cb("adm:juice:toggle")
    assert (
        t.t("ru", "admin.juice.status_line", value=t.t("ru", "admin.juice.status_open"))
        in replies[0].text
    )

    # Изменение общего количества литров.
    replies, answers = await owner.cb("adm:juice:qty")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("ru", "admin.juice.prompt_qty")
    replies = await owner.text("-3")
    assert replies[0].text == t.t("ru", "admin.juice.invalid_number")
    replies = await owner.text("10")
    assert replies[0].text.startswith(t.t("ru", "admin.juice.saved"))
    row = await get_stock_row(calendar_db, TODAY)
    assert row is not None and row.available_qty == 10

    # Активный заказ на сегодня занимает 4 л.
    order_id = await seed_active_order(
        calendar_db,
        day=TODAY,
        items=[("tomato_juice_1l", 4, FulfillmentMode.READY_STOCK)],
    )
    replies, _answers = await owner.cb("adm:juice_today")
    assert t.t("ru", "admin.juice.occupied_line", value="4") in replies[0].text
    assert t.t("ru", "admin.juice.free_line", value="6") in replies[0].text

    # Уменьшение ниже занятого: предупреждение и подтверждение, заказ не отменён.
    await owner.cb("adm:juice:qty")
    replies = await owner.text("2")
    assert replies[0].text == t.t(
        "ru", "admin.juice.confirm_lower", qty="2", occupied="4"
    )
    confirm_callbacks = callbacks(replies[0].reply_markup)
    assert "adm:juice:c:2:0" in confirm_callbacks
    assert "adm:juice_today" in confirm_callbacks
    assert_callback_limits(replies[0].reply_markup)
    row = await get_stock_row(calendar_db, TODAY)
    assert row is not None and row.available_qty == 10

    # Отмена подтверждения ничего не меняет.
    replies, _answers = await owner.cb("adm:juice_today")
    assert t.t("ru", "admin.juice.qty_line", value="10") in replies[0].text
    assert t.t("ru", "admin.juice.free_line", value="6") in replies[0].text

    # Повтор ввода и подтверждение: 2 л при занятых 4 л, новые брони блокируются.
    await owner.cb("adm:juice:qty")
    await owner.text("2")
    replies, answers = await owner.cb("adm:juice:c:2:0")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("ru", "admin.juice.saved"))
    assert t.t("ru", "admin.juice.qty_line", value="2") in replies[0].text
    assert t.t("ru", "admin.juice.occupied_line", value="4") in replies[0].text
    assert t.t("ru", "admin.juice.free_line", value="0") in replies[0].text
    assert t.t("ru", "admin.juice.overbooked_warning") in replies[0].text
    row = await get_stock_row(calendar_db, TODAY)
    assert row is not None and row.available_qty == 2 and row.is_available is True
    assert await order_status(calendar_db, order_id) == OrderStatus.CONFIRMED

    # Будущая дата не затронута действиями «на сегодня».
    future_row = await get_stock_row(calendar_db, tomorrow)
    assert future_row is not None
    assert future_row.available_qty == 99 and future_row.is_available is True

    # Устаревшие/некорректные кнопки.
    _replies, answers = await owner.cb("adm:juice:zzz")
    assert answers[0]["text"] == t.t("ru", "error.stale_button")
    _replies, answers = await owner.cb("adm:juice:c:abc:0")
    assert answers[0]["text"] == t.t("ru", "error.stale_button")

    audit = await get_audit(calendar_db)
    stock_entries = [entry for entry in audit if entry.action == "ready_stock.update"]
    assert len(stock_entries) >= 5
    assert all(entry.entity_type == "product_daily_stock" for entry in stock_entries)
    assert all(
        entry.entity_id.startswith(f"{TODAY.isoformat()}:")
        for entry in stock_entries
    )


async def test_juice_today_uses_cairo_business_date(calendar_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    # 22:30 UTC 24 декабря = 00:30 25 декабря в Africa/Cairo.
    processor = build_processor(calendar_db, messaging, now=LATE_UTC)
    owner, _owner_id = await owner_driver(calendar_db, processor, messaging)
    cairo_today = date(2026, 12, 25)
    replies, _answers = await owner.cb("adm:juice_today")
    assert (
        t.t(
            "ru",
            "admin.juice.title",
            date=format_date(cairo_today, "ru"),
            tz="Africa/Cairo",
        )
        in replies[0].text
    )
    await owner.cb("adm:juice:toggle")
    replies = await owner.text("3")
    assert replies[0].text.startswith(t.t("ru", "admin.juice.saved"))
    row = await get_stock_row(calendar_db, cairo_today)
    assert row is not None and row.available_qty == 3 and row.is_available is True
    assert await get_stock_row(calendar_db, date(2026, 12, 24)) is None


def test_deadline_conversion_handles_cairo_dst() -> None:
    # Зимой Каир UTC+2, летом (DST) UTC+3.
    assert parse_deadline("20:00", date(2026, 12, 24), "Africa/Cairo") == datetime(
        2026, 12, 24, 18, 0, tzinfo=UTC
    )
    assert parse_deadline("20:00", date(2026, 7, 15), "Africa/Cairo") == datetime(
        2026, 7, 15, 17, 0, tzinfo=UTC
    )
    assert parse_deadline("-", date(2026, 7, 15), "Africa/Cairo") is None
    with pytest.raises(CalendarAdminError):
        parse_deadline("24:00", date(2026, 7, 15), "Africa/Cairo")
