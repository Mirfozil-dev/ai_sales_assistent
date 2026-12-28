"""Интеграционные тесты клиентского заказа: каталог → корзина → календарь →
бронирование → способ получения → геолокация → резюме → отправка.

Запускаются только при заданном ``TEST_DATABASE_URL``. Перед каждым тестом
очищаются рабочие таблицы; сиды товаров/зон/тарифов сохраняются.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from aiogram.types import Update
from sqlalchemy import select, text

from app.channels.base import OutboundMessage, SentMessage
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.keyboards import main_reply_keyboard
from app.channels.telegram.webhook import WebhookProcessor
from app.db.models.admins import BusinessSetting
from app.db.models.calendar import (
    DailyCapacity,
    DailyProductCapacity,
    PreorderCalendar,
    ProductDailyStock,
)
from app.db.models.catalog import Product
from app.db.models.conversations import Conversation
from app.db.models.customers import Customer
from app.db.models.ordering import Order, OrderItem, OrderStatusHistory
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.orders import OrderRepository
from app.db.session import Database
from app.domain.conversations.states import FlowState
from app.domain.ordering.errors import (
    DATE_FULL,
    DATE_UNAVAILABLE,
    FULFILLMENT_REQUIRED,
    INVALID_QUANTITY,
    JUICE_UNAVAILABLE_TODAY,
    LOCATION_INVALID,
    LOCATION_REQUIRED,
    MULTIPLE_OF_4,
    ORDERS_PAUSED,
    PHONE_INVALID,
    PHONE_REQUIRED,
    PRODUCT_UNAVAILABLE,
    OrderFlowError,
)
from app.domain.ordering.statuses import (
    ActorType,
    DeliveryPricingStatus,
    FulfillmentMode,
    FulfillmentType,
    OrderStatus,
    PaymentStatus,
)
from app.i18n.translator import get_translator
from app.services.booking import BookingService

TEST_BOT_ID = 123456789
FIXED_NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
TODAY = date(2026, 12, 24)
TOMORROW = date(2026, 12, 25)
TABLES_TO_TRUNCATE = (
    "ai_interactions",
    "ai_runtime_state",
    "ai_usage_minute",
    "ai_usage_daily",
    "knowledge_translations",
    "knowledge_entries",
    "business_settings",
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
        self.send_error: BaseException | None = None
        self.callback_error: BaseException | None = None
        self._next_id = 1000
        self.deleted: list[tuple[int, int]] = []

    async def send_text(self, message: OutboundMessage) -> SentMessage:
        if self.send_error is not None:
            raise self.send_error
        self.sent.append(message)
        self._next_id += 1
        return SentMessage(message_id=self._next_id)

    async def edit_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> None:  # pragma: no cover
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
        if self.callback_error is not None:
            raise self.callback_error
        self.callback_answers.append(
            {"callback_id": callback_id, "text": text, "show_alert": show_alert}
        )

    async def send_chat_action(  # pragma: no cover
        self, chat_id: int, action: str = "typing"
    ) -> None:
        return None


def message_update(
    update_id: int,
    *,
    text: str | None = "/start",
    chat_id: int = 5001,
    message_id: int = 10,
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "message_id": message_id,
        "date": 1766500000,
        "chat": {"id": chat_id, "type": "private"},
        "from": {
            "id": chat_id,
            "is_bot": False,
            "first_name": "Test",
            "username": "tester",
        },
    }
    if text is not None:
        message["text"] = text
    return {"update_id": update_id, "message": message}


def location_update(
    update_id: int,
    *,
    latitude: float,
    longitude: float,
    accuracy: float | None = None,
    chat_id: int = 5001,
    message_id: int = 10,
) -> dict[str, Any]:
    location: dict[str, Any] = {"latitude": latitude, "longitude": longitude}
    if accuracy is not None:
        location["horizontal_accuracy"] = accuracy
    return {
        "update_id": update_id,
        "message": {
            "message_id": message_id,
            "date": 1766500000,
            "chat": {"id": chat_id, "type": "private"},
            "from": {
                "id": chat_id,
                "is_bot": False,
                "first_name": "Test",
                "username": "tester",
            },
            "location": location,
        },
    }


def contact_update(
    update_id: int,
    *,
    phone_number: str,
    first_name: str = "Test",
    user_id: int | None = None,
    chat_id: int = 5001,
    message_id: int = 10,
    username: str = "tester",
) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {
            "message_id": message_id,
            "date": 1766500000,
            "chat": {"id": chat_id, "type": "private"},
            "from": {
                "id": chat_id,
                "is_bot": False,
                "first_name": "Test",
                "username": username,
            },
            "contact": {
                "phone_number": phone_number,
                "first_name": first_name,
                "user_id": chat_id if user_id is None else user_id,
            },
        },
    }


def callback_update(
    update_id: int,
    *,
    data: str,
    callback_id: str,
    chat_id: int = 5001,
    message_id: int = 10,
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
            "chat_instance": "ci-1",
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
    """Пошаговый драйвер пользователя: отправляет update-ы и возвращает ответы."""

    def __init__(
        self,
        processor: WebhookProcessor,
        messaging: FakeMessaging,
        chat_id: int,
        *,
        start_update_id: int = 10_000,
    ) -> None:
        self.processor = processor
        self.messaging = messaging
        self.chat_id = chat_id
        self.update_id = start_update_id
        self.message_id = 100

    def _next_update(self) -> int:
        self.update_id += 1
        return self.update_id

    async def text(self, text: str) -> list[OutboundMessage]:
        self.message_id += 1
        before = len(self.messaging.sent)
        await self.processor.process(
            Update.model_validate(
                message_update(
                    self._next_update(),
                    text=text,
                    chat_id=self.chat_id,
                    message_id=self.message_id,
                )
            )
        )
        return self.messaging.sent[before:]

    async def media(self) -> list[OutboundMessage]:
        self.message_id += 1
        before = len(self.messaging.sent)
        await self.processor.process(
            Update.model_validate(
                message_update(
                    self._next_update(),
                    text=None,
                    chat_id=self.chat_id,
                    message_id=self.message_id,
                )
            )
        )
        return self.messaging.sent[before:]

    async def location(
        self, latitude: float, longitude: float, *, accuracy: float | None = None
    ) -> list[OutboundMessage]:
        self.message_id += 1
        before = len(self.messaging.sent)
        await self.processor.process(
            Update.model_validate(
                location_update(
                    self._next_update(),
                    latitude=latitude,
                    longitude=longitude,
                    accuracy=accuracy,
                    chat_id=self.chat_id,
                    message_id=self.message_id,
                )
            )
        )
        return self.messaging.sent[before:]

    async def contact(
        self,
        phone_number: str,
        *,
        first_name: str = "Test",
        user_id: int | None = None,
    ) -> list[OutboundMessage]:
        self.message_id += 1
        before = len(self.messaging.sent)
        await self.processor.process(
            Update.model_validate(
                contact_update(
                    self._next_update(),
                    phone_number=phone_number,
                    first_name=first_name,
                    user_id=user_id,
                    chat_id=self.chat_id,
                    message_id=self.message_id,
                )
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
                    callback_id=f"cb-{update_id}",
                    chat_id=self.chat_id,
                    message_id=self.message_id,
                )
            )
        )
        return (
            self.messaging.sent[before_sent:],
            self.messaging.callback_answers[before_answers:],
        )

    async def onboard(self, lang: str = "en") -> None:
        await self.text("/start")
        await self.cb(f"lang:{lang}")


def build_processor(
    db: Database,
    messaging: FakeMessaging,
    *,
    clock: Callable[[], datetime] = lambda: FIXED_NOW,
) -> WebhookProcessor:
    return WebhookProcessor(
        bot_id=TEST_BOT_ID,
        session_factory=db.session_factory,
        messaging=messaging,
        handler=BotHandler(get_translator(), clock=clock),
        lease_seconds=30,
        bootstrap_owner_telegram_id=0,
    )


def callbacks(reply_markup: dict[str, Any] | None) -> list[str]:
    assert reply_markup is not None
    return [button["callback_data"] for row in reply_markup["inline_keyboard"] for button in row]


def texts(reply_markup: dict[str, Any] | None) -> list[str]:
    assert reply_markup is not None
    return [button["text"] for row in reply_markup["inline_keyboard"] for button in row]


def keyboard_buttons(reply_markup: dict[str, Any] | None) -> dict[str, str]:
    assert reply_markup is not None
    return {
        button["callback_data"]: button["text"]
        for row in reply_markup["inline_keyboard"]
        for button in row
    }


async def product_ids(db: Database) -> dict[str, uuid.UUID]:
    async with db.session_factory() as session:
        rows = (await session.execute(select(Product))).scalars().all()
        return {row.sku: row.id for row in rows}


async def seed_day(
    db: Database,
    day: date,
    *,
    enabled: bool = True,
    closed: bool = False,
    max_orders: int = 10,
    deadline: datetime | None = None,
    product_limits: dict[str, int] | None = None,
    stock: dict[str, tuple[int, bool]] | None = None,
) -> None:
    ids = await product_ids(db)
    async with db.session_factory() as session:
        session.add(
            PreorderCalendar(
                date=day,
                is_enabled=enabled,
                order_deadline_at=deadline,
            )
        )
        await session.flush()
        session.add(
            DailyCapacity(date=day, max_orders=max_orders, is_closed=closed)
        )
        for sku, max_qty in (product_limits or {}).items():
            session.add(
                DailyProductCapacity(
                    date=day, product_id=ids[sku], max_qty=max_qty
                )
            )
        for sku, (available_qty, is_available) in (stock or {}).items():
            session.add(
                ProductDailyStock(
                    date=day,
                    product_id=ids[sku],
                    available_qty=available_qty,
                    is_available=is_available,
                )
            )
        await session.commit()


async def set_setting(db: Database, key: str, value: Any) -> None:
    async with db.session_factory() as session:
        row = await session.get(BusinessSetting, key)
        if row is None:
            session.add(BusinessSetting(key=key, value=value))
        else:
            row.value = value
        await session.commit()


async def get_conversation(db: Database, chat_id: int) -> Conversation:
    async with db.session_factory() as session:
        return (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == chat_id)
            )
        ).scalar_one()


async def get_order(db: Database, order_id: uuid.UUID) -> Order:
    async with db.session_factory() as session:
        order = await OrderRepository(session).get(order_id)
        assert order is not None
        return order


async def get_items(db: Database, order_id: uuid.UUID) -> list[OrderItem]:
    async with db.session_factory() as session:
        return await OrderRepository(session).get_items(order_id)


async def get_history(db: Database, order_id: uuid.UUID) -> list[OrderStatusHistory]:
    async with db.session_factory() as session:
        rows = (
            await session.execute(
                select(OrderStatusHistory)
                .where(OrderStatusHistory.order_id == order_id)
                .order_by(OrderStatusHistory.id)
            )
        ).scalars().all()
        return list(rows)


async def customer_and_conversation(
    db: Database, chat_id: int
) -> tuple[uuid.UUID, uuid.UUID]:
    async with db.session_factory() as session:
        customer = (
            await session.execute(
                select(Customer).where(Customer.telegram_user_id == chat_id)
            )
        ).scalar_one()
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == chat_id)
            )
        ).scalar_one()
        return customer.id, conversation.id


async def create_customer_conversation(
    db: Database, messaging: FakeMessaging, chat_id: int
) -> tuple[uuid.UUID, uuid.UUID]:
    processor = build_processor(db, messaging)
    driver = Driver(processor, messaging, chat_id, start_update_id=chat_id * 100)
    await driver.onboard("en")
    return await customer_and_conversation(db, chat_id)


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
async def clean_db(db: Database) -> AsyncIterator[Database]:
    async with db.engine.begin() as connection:
        await connection.execute(
            text(f"TRUNCATE TABLE {', '.join(TABLES_TO_TRUNCATE)} RESTART IDENTITY CASCADE")
        )
        await connection.execute(text("DELETE FROM admin_audit_log"))
        await connection.execute(text("DELETE FROM admin_users"))
    yield db


# ---------- Полный путь самовывоза ----------


async def test_pickup_flow_samosa_cart_calendar_draft_review_submit(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await seed_day(clean_db, TODAY)
    await seed_day(clean_db, TOMORROW)
    chat_id = 7001
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")

    # Геолокация вне шага адреса не заменяет текст и не меняет заказ.
    replies = await driver.location(30.0, 31.0)
    assert replies[0].text == t.t("en", "error.open_menu")
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")

    # menu:order → каталог.
    replies, answers = await driver.cb("menu:order")
    assert answers == [
        {"callback_id": answers[0]["callback_id"], "text": None, "show_alert": False}
    ]
    assert len(replies) == 1
    assert replies[0].text.startswith(t.t("en", "catalog.title"))
    assert "Beef samosa" in replies[0].text
    catalog_callbacks = callbacks(replies[0].reply_markup)
    assert "cat:open:samosa_beef" in catalog_callbacks
    assert "cat:open:samosa_chicken" in catalog_callbacks
    assert "cat:open:tomato_juice_1l" in catalog_callbacks
    assert "cart:view" in catalog_callbacks

    # Карточка товара: +1 упаковка, затем «Добавить в корзину» открывает корзину.
    replies, answers = await driver.cb("cat:open:samosa_beef")
    assert answers[0]["text"] is None
    assert "Beef samosa" in replies[0].text
    assert "110.00 EGP" in replies[0].text
    assert callbacks(replies[0].reply_markup) == [
        "cat:dec:samosa_beef",
        "cat:noop",
        "cat:inc:samosa_beef",
        "cat:add:samosa_beef",
        "catalog:open",
        "cart:view",
    ]
    replies, answers = await driver.cb("cat:inc:samosa_beef")
    assert answers[0]["text"] is None
    assert "Quantity: 1" in replies[0].text
    replies, answers = await driver.cb("cart:view")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("en", "cart.title"))
    assert "Beef samosa: 1 × pack of 4 pcs — 110.00 EGP" in replies[0].text
    assert "Total: 110.00 EGP" in replies[0].text
    cart_callbacks = callbacks(replies[0].reply_markup)
    assert "cart:checkout" in cart_callbacks
    assert "cart:inc:samosa_beef" in cart_callbacks
    assert "cart:dec:samosa_beef" in cart_callbacks
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.CART
    assert conversation.context["cart_items"] == [
        {"product_id": conversation.context["cart_items"][0]["product_id"], "units": 1}
    ]
    assert conversation.context["cart_items"][0]["product_id"] == str(
        (await product_ids(clean_db))["samosa_beef"]
    )

    # Изменение количества в корзине: 2 упаковки → 220.00.
    replies, answers = await driver.cb("cart:inc:samosa_beef")
    assert "2 × pack of 4 pcs — 220.00 EGP" in replies[0].text
    assert "Total: 220.00 EGP" in replies[0].text
    replies, answers = await driver.cb("cart:dec:samosa_beef")
    assert "1 × pack of 4 pcs — 110.00 EGP" in replies[0].text

    # «Выбрать дату» → inline-календарь.
    replies, answers = await driver.cb("cart:checkout")
    assert answers[0]["text"] is None
    calendar = replies[0]
    assert calendar.text.startswith(t.t("en", "calendar.title"))
    cal_callbacks = callbacks(calendar.reply_markup)
    assert f"cal:pick:{TODAY.isoformat()}" in cal_callbacks
    assert f"cal:pick:{TOMORROW.isoformat()}" in cal_callbacks
    assert "cal:close" in cal_callbacks
    assert t.t("en", "calendar.today") in texts(calendar.reply_markup)
    assert t.t("en", "calendar.tomorrow") in texts(calendar.reply_markup)
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.CHOOSING_DATE

    # Нажатие доступного дня сразу выбирает дату и создаёт черновик.
    replies, answers = await driver.cb(f"cal:pick:{TODAY.isoformat()}")
    assert answers[0]["text"] is None
    assert len(replies) == 1
    assert t.t("en", "fulfillment.title") in replies[0].text
    assert callbacks(replies[0].reply_markup) == [
        "ff:nasr",
        "ff:outside",
        "ff:pickup",
        "ff:back",
        "flow:cancel",
    ]
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.CHOOSING_FULFILLMENT
    order_id = uuid.UUID(conversation.context["draft_order_id"])
    assert conversation.context["selected_date"] == TODAY.isoformat()
    assert "fulfillment_type" not in conversation.context
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.DRAFT
    assert order.payment_status is PaymentStatus.UNPAID
    assert order.scheduled_date == TODAY
    assert order.subtotal == Decimal("110.00")
    assert order.fulfillment_type is None
    assert order.total is None
    assert order.delivery_fee is None
    assert order.delivery_lat is None and order.delivery_lng is None
    assert order.language_code == "en"
    assert order.reservation_expires_at == FIXED_NOW + timedelta(minutes=30)
    assert order.version == 0
    items = await get_items(clean_db, order_id)
    assert len(items) == 1
    assert items[0].product_id == (await product_ids(clean_db))["samosa_beef"]
    assert items[0].units == 1
    assert items[0].pack_size_snapshot == 4
    assert items[0].qty_pieces == 4
    assert items[0].fulfillment_mode is FulfillmentMode.PREORDER
    assert items[0].unit_price == Decimal("110.00")
    assert items[0].line_total == Decimal("110.00")
    assert items[0].product_name_snapshot == "Beef samosa"
    history = await get_history(clean_db, order_id)
    assert [(row.from_status, row.to_status) for row in history] == [
        (None, OrderStatus.DRAFT)
    ]
    assert history[0].actor_type is ActorType.CUSTOMER

    # Самовывоз: без геолокации, но сначала обязательный телефон.
    replies, answers = await driver.cb("ff:pickup")
    assert answers[0]["text"] is None
    assert len(replies) == 1
    assert replies[0].text == t.t("en", "contact.ask")
    assert replies[0].reply_markup == {
        "keyboard": [[{"text": t.t("en", "contact.button"), "request_contact": True}]],
        "one_time_keyboard": True,
        "resize_keyboard": True,
    }
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_PHONE
    assert conversation.context["fulfillment_type"] == "pickup"
    order = await get_order(clean_db, order_id)
    assert order.fulfillment_type is FulfillmentType.PICKUP
    assert order.delivery_pricing_status is DeliveryPricingStatus.PICKUP_FREE
    assert order.delivery_fee == Decimal("0.00")
    assert order.total == Decimal("110.00")
    assert order.delivery_zone_id is None and order.delivery_zone_name is None
    assert order.delivery_lat is None and order.delivery_lng is None
    assert order.contact_phone is None

    # Невалидный номер и чужой контакт не меняют заказ — повтор подсказки.
    replies = await driver.text("not a phone")
    assert replies[0].text == t.t("en", "contact.invalid")
    assert replies[0].reply_markup["keyboard"][0][0]["request_contact"] is True
    replies = await driver.contact("+201009998877", user_id=chat_id + 1)
    assert replies[0].text == t.t("en", "contact.foreign")
    assert replies[0].reply_markup["keyboard"][0][0]["request_contact"] is True
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_PHONE
    assert (await get_order(clean_db, order_id)).contact_phone is None

    # Свой контакт: телефон и Telegram сохраняются, сразу предпросмотр заказа.
    replies = await driver.contact("+20 100 123 4567")
    assert len(replies) == 2
    assert replies[0].text == t.t("en", "common.done")
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")
    review = replies[1].text
    assert t.t("en", "review.title") in review
    assert "Beef samosa" in review
    assert t.t("en", "fulfillment.pickup") in review
    assert t.t("en", "fulfillment.pickup_hint") in review
    assert f"{t.t('en', 'review.delivery_fee')}: {t.t('en', 'review.delivery_free')}" in review
    assert "Total: 110.00 EGP" in review
    assert t.t("en", "review.phone", phone="+201001234567") in review
    assert t.t("en", "review.telegram", telegram="@tester") in review
    assert t.t("en", "review.pay_on_receipt") in review
    assert t.t("en", "review.pending_note") in review
    review_callbacks = callbacks(replies[1].reply_markup)
    assert review_callbacks == [
        "review:submit",
        "review:edit",
        "flow:cancel",
    ]
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.REVIEWING_DRAFT
    assert conversation.context["fulfillment_type"] == "pickup"
    order = await get_order(clean_db, order_id)
    assert order.contact_phone == "+201001234567"
    assert order.contact_telegram_user_id == chat_id
    assert order.contact_telegram_username == "tester"
    assert order.contact_telegram_first_name == "Test"

    # Отправка на проверку.
    replies, answers = await driver.cb("review:submit")
    assert answers[0]["text"] is None
    assert [reply.text for reply in replies] == [t.t("en", "review.sent")]
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.AWAITING_ADMIN_APPROVAL
    assert conversation.context == {}
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.PENDING_ADMIN_APPROVAL
    assert order.payment_status is PaymentStatus.UNPAID
    assert order.submitted_at == FIXED_NOW
    assert order.reservation_expires_at == FIXED_NOW + timedelta(hours=24)
    assert order.total == Decimal("110.00")
    history = await get_history(clean_db, order_id)
    assert [(row.from_status, row.to_status) for row in history] == [
        (None, OrderStatus.DRAFT),
        (OrderStatus.DRAFT, OrderStatus.PENDING_ADMIN_APPROVAL),
    ]
    assert history[1].actor_type is ActorType.CUSTOMER
    assert history[1].actor_customer_id == conversation.customer_id

    # Повторное нажатие старой кнопки → alert «Кнопка устарела», без изменений.
    replies, answers = await driver.cb("review:submit")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "error.stale_button")
    assert answers[0]["show_alert"] is True
    assert len(await get_history(clean_db, order_id)) == 2


async def test_review_submit_without_phone_asks_contact_instead_of_submitting(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await seed_day(clean_db, TODAY)
    chat_id = 7002
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_beef")
    await driver.cb("cart:checkout")
    await driver.cb(f"cal:pick:{TODAY.isoformat()}")
    await driver.cb("ff:pickup")
    conversation = await get_conversation(clean_db, chat_id)
    order_id = uuid.UUID(conversation.context["draft_order_id"])

    # Страховка для старого черновика в резюме без телефона: submit не проходит.
    async with clean_db.session_factory() as session:
        await ConversationRepository(session).save_flow(
            conversation.id,
            flow_state=FlowState.REVIEWING_DRAFT,
            context=conversation.context,
        )
        await session.commit()
    replies, answers = await driver.cb("review:submit")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("en", "contact.ask")
    assert replies[0].reply_markup["keyboard"][0][0]["request_contact"] is True
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_PHONE
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.DRAFT
    assert order.contact_phone is None

    # После телефона предпросмотр открывается, отправка проходит.
    replies = await driver.contact("+201001234567")
    assert t.t("en", "review.title") in replies[-1].text
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.REVIEWING_DRAFT
    replies, answers = await driver.cb("review:submit")
    assert answers[0]["text"] is None
    assert [reply.text for reply in replies] == [t.t("en", "review.sent")]
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.PENDING_ADMIN_APPROVAL
    assert order.contact_phone == "+201001234567"


# ---------- Сок на сегодня и на будущую дату ----------


async def test_juice_today_requires_stock_and_future_date_is_preorder(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await seed_day(clean_db, TODAY)
    await seed_day(clean_db, TOMORROW)
    chat_id = 7101
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")
    await driver.cb("menu:order")
    await driver.cb("cat:add:tomato_juice_1l")
    replies, _ = await driver.cb("cart:checkout")
    calendar = replies[0]
    assert t.t("en", "juice.today_unavailable") in calendar.text
    cal_map = keyboard_buttons(calendar.reply_markup)
    assert cal_map[f"cal:unavail:{TODAY.isoformat()}"] == str(TODAY.day)
    assert f"cal:pick:{TOMORROW.isoformat()}" in cal_map

    # Сегодня недоступен именно из-за отсутствия остатка сока.
    replies, answers = await driver.cb(f"cal:unavail:{TODAY.isoformat()}")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "juice.today_unavailable")
    assert answers[0]["show_alert"] is True

    # На будущую дату сок — preorder; черновик создаётся.
    replies, answers = await driver.cb(f"cal:pick:{TOMORROW.isoformat()}")
    assert answers[0]["text"] is None
    conversation = await get_conversation(clean_db, chat_id)
    order_id = uuid.UUID(conversation.context["draft_order_id"])
    items = await get_items(clean_db, order_id)
    assert len(items) == 1
    assert items[0].fulfillment_mode is FulfillmentMode.PREORDER
    assert items[0].units == 1 and items[0].qty_pieces == 1
    assert items[0].unit_price == Decimal("85.00")
    order = await get_order(clean_db, order_id)
    assert order.scheduled_date == TOMORROW
    assert order.subtotal == Decimal("85.00")

    # Другой клиент: открыт остаток на сегодня 1 л → дата доступна.
    async with clean_db.session_factory() as session:
        session.add(
            ProductDailyStock(
                date=TODAY,
                product_id=(await product_ids(clean_db))["tomato_juice_1l"],
                available_qty=1,
                is_available=True,
            )
        )
        await session.commit()

    chat_id2 = 7102
    driver2 = Driver(processor, messaging, chat_id2, start_update_id=20_000)
    await driver2.onboard("en")
    await driver2.cb("menu:order")
    await driver2.cb("cat:add:tomato_juice_1l")
    replies, _ = await driver2.cb("cart:checkout")
    calendar2 = replies[0]
    assert t.t("en", "juice.today_available", qty="1") in calendar2.text
    assert f"cal:pick:{TODAY.isoformat()}" in callbacks(calendar2.reply_markup)
    replies, answers = await driver2.cb(f"cal:pick:{TODAY.isoformat()}")
    assert answers[0]["text"] is None
    conversation2 = await get_conversation(clean_db, chat_id2)
    order_id2 = uuid.UUID(conversation2.context["draft_order_id"])
    items2 = await get_items(clean_db, order_id2)
    assert len(items2) == 1
    assert items2[0].fulfillment_mode is FulfillmentMode.READY_STOCK
    assert items2[0].qty_pieces == 1
    order2 = await get_order(clean_db, order_id2)
    assert order2.scheduled_date == TODAY
    # Остаток 1 л уже занят черновиком: новый клиент видит дату занятой.
    chat_id3 = 7103
    driver3 = Driver(processor, messaging, chat_id3, start_update_id=30_000)
    await driver3.onboard("en")
    await driver3.cb("menu:order")
    await driver3.cb("cat:add:tomato_juice_1l")
    replies, _ = await driver3.cb("cart:checkout")
    calendar3 = replies[0]
    cal_map3 = keyboard_buttons(calendar3.reply_markup)
    assert f"cal:full:{TODAY.isoformat()}" in cal_map3
    replies, answers = await driver3.cb(f"cal:full:{TODAY.isoformat()}")
    assert answers[0]["text"] == t.t("en", "calendar.full")
    assert answers[0]["show_alert"] is True


# ---------- Смешанная корзина, лимит товара и редактирование корзины ----------


async def test_mixed_cart_product_limit_and_edit_cart_keeps_draft(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await seed_day(
        clean_db, TOMORROW, product_limits={"samosa_beef": 4}
    )
    chat_id = 7201
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_beef")
    replies, _ = await driver.cb("cat:add:tomato_juice_1l")
    assert "Beef samosa: 1 × pack of 4 pcs — 110.00 EGP" in replies[0].text
    assert "Homemade tomato juice: 1 × 1 L — 85.00 EGP" in replies[0].text
    assert "Total: 195.00 EGP" in replies[0].text

    replies, _ = await driver.cb("cart:checkout")
    assert f"cal:pick:{TOMORROW.isoformat()}" in callbacks(replies[0].reply_markup)
    replies, answers = await driver.cb(f"cal:pick:{TOMORROW.isoformat()}")
    assert answers[0]["text"] is None
    conversation = await get_conversation(clean_db, chat_id)
    order_id = uuid.UUID(conversation.context["draft_order_id"])
    items = await get_items(clean_db, order_id)
    assert {
        (item.product_id, item.fulfillment_mode, item.qty_pieces, item.units)
        for item in items
    } == {
        ((await product_ids(clean_db))["samosa_beef"], FulfillmentMode.PREORDER, 4, 1),
        ((await product_ids(clean_db))["tomato_juice_1l"], FulfillmentMode.PREORDER, 1, 1),
    }
    order = await get_order(clean_db, order_id)
    assert order.subtotal == Decimal("195.00")

    await driver.cb("ff:pickup")
    replies = await driver.contact("+201001234567")
    assert t.t("en", "review.title") in replies[-1].text
    replies, answers = await driver.cb("review:edit")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("en", "cart.title"))
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.CART
    assert conversation.context["draft_order_id"] == str(order_id)
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.DRAFT
    assert order.fulfillment_type is FulfillmentType.PICKUP
    # Телефон сохраняется на черновике при изменении корзины.
    assert order.contact_phone == "+201001234567"
    assert order.contact_telegram_username == "tester"

    # Увеличение самсы до 2 упаковок (8 шт.) превышает лимит 4 шт. на дату.
    replies, answers = await driver.cb("cart:inc:samosa_beef")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "calendar.full")
    assert answers[0]["show_alert"] is True
    conversation = await get_conversation(clean_db, chat_id)
    beef_id = str((await product_ids(clean_db))["samosa_beef"])
    beef_entry = next(
        item for item in conversation.context["cart_items"] if item["product_id"] == beef_id
    )
    assert beef_entry["units"] == 1
    assert len(await get_items(clean_db, order_id)) == 2
    order = await get_order(clean_db, order_id)
    assert order.subtotal == Decimal("195.00")
    assert order.status is OrderStatus.DRAFT

    # Уменьшение самсы до 0 убирает её из корзины и пересчитывает черновик.
    replies, answers = await driver.cb("cart:dec:samosa_beef")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("en", "cart.title"))
    conversation = await get_conversation(clean_db, chat_id)
    assert [item["product_id"] for item in conversation.context["cart_items"]] == [
        str((await product_ids(clean_db))["tomato_juice_1l"])
    ]
    order = await get_order(clean_db, order_id)
    assert order.subtotal == Decimal("85.00")
    assert order.total == Decimal("85.00")
    assert order.fulfillment_type is FulfillmentType.PICKUP
    items = await get_items(clean_db, order_id)
    assert len(items) == 1
    assert items[0].product_id == (await product_ids(clean_db))["tomato_juice_1l"]

    # Возврат к календарю сохраняет выбранную дату (она всё ещё доступна).
    replies, answers = await driver.cb("cart:checkout")
    assert f"cal:pick:{TOMORROW.isoformat()}" in callbacks(replies[0].reply_markup)
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.CHOOSING_DATE


# ---------- Доставка, геолокация, оценка и смена языка ----------


async def test_delivery_nasr_location_review_and_submit(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await seed_day(clean_db, TODAY)
    chat_id = 7301
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_beef")
    await driver.cb("cart:checkout")
    await driver.cb(f"cal:pick:{TODAY.isoformat()}")

    replies, answers = await driver.cb("ff:nasr")
    assert answers[0]["text"] is None
    assert len(replies) == 2
    ask, actions = replies
    assert ask.text == t.t("en", "location.ask")
    reply_keyboard = ask.reply_markup
    assert reply_keyboard == {
        "keyboard": [[{"text": t.t("en", "location.button"), "request_location": True}]],
        "one_time_keyboard": True,
        "resize_keyboard": True,
    }
    assert callbacks(actions.reply_markup) == ["ff:back", "flow:cancel"]
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_LOCATION
    order_id = uuid.UUID(conversation.context["draft_order_id"])
    order = await get_order(clean_db, order_id)
    assert order.fulfillment_type is FulfillmentType.DELIVERY
    assert order.delivery_zone_name == "Nasr City"
    assert order.delivery_pricing_status is DeliveryPricingStatus.PENDING_ADMIN_QUOTE
    assert order.delivery_fee is None and order.total is None
    assert order.delivery_lat is None and order.delivery_lng is None
    assert order.delivery_zone_id is not None

    # Текст и медиа на шаге геолокации не принимаются.
    replies = await driver.text("My address is 12 Main Street")
    assert len(replies) == 1
    assert replies[0].text == t.t("en", "location.invalid")
    assert replies[0].reply_markup["keyboard"][0][0]["request_location"] is True
    replies = await driver.media()
    assert replies[0].text == t.t("en", "location.invalid")
    assert replies[0].reply_markup["keyboard"][0][0]["request_location"] is True
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_LOCATION
    order = await get_order(clean_db, order_id)
    assert order.delivery_lat is None and order.delivery_lng is None

    # Смена языка на шаге геолокации не ломает шаг и сохраняет черновик.
    replies, answers = await driver.cb("lang:ar")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("ar", "language.changed")
    assert replies[0].reply_markup["keyboard"][0][0]["text"] == t.t("ar", "location.button")
    assert replies[0].reply_markup["keyboard"][0][0]["request_location"] is True
    assert replies[1].text == t.t("ar", "location.actions_hint")
    assert callbacks(replies[1].reply_markup) == ["ff:back", "flow:cancel"]
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_LOCATION
    assert conversation.context["draft_order_id"] == str(order_id)
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.DRAFT
    assert order.fulfillment_type is FulfillmentType.DELIVERY
    assert order.delivery_lat is None

    # Невалидные координаты (вне диапазона) → повтор шага, заказ не меняется.
    # Telegram такие координаты не пришлёт, но backend проверяет и это.
    # Возвращаемся к английскому для дальнейших проверок текста.
    await driver.cb("lang:en")

    # Кнопка «Назад» с шага геолокации возвращает главное reply-меню и выбор.
    replies, answers = await driver.cb("ff:back")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("en", "common.done")
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")
    assert t.t("en", "fulfillment.title") in replies[1].text
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.CHOOSING_FULFILLMENT
    order = await get_order(clean_db, order_id)
    assert order.fulfillment_type is FulfillmentType.DELIVERY
    assert order.delivery_lat is None

    # Снова доставка Nasr City и отправка геолокации.
    replies, answers = await driver.cb("ff:nasr")
    assert replies[0].reply_markup["keyboard"][0][0]["text"] == t.t("en", "location.button")
    replies = await driver.location(30.0131, 31.3547, accuracy=12.5)
    assert len(replies) == 2
    received, phone_prompt = replies
    assert received.reply_markup == main_reply_keyboard(t, "en")
    assert received.text == t.t(
        "en", "location.received", lat="30.013100", lng="31.354700"
    )
    assert phone_prompt.text == t.t("en", "contact.ask")
    assert phone_prompt.reply_markup["keyboard"][0][0]["request_contact"] is True
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_PHONE
    order = await get_order(clean_db, order_id)
    assert order.delivery_lat == Decimal("30.013100")
    assert order.delivery_lng == Decimal("31.354700")
    assert order.contact_phone is None

    # Телефон обязателен и после геолокации — затем предпросмотр.
    replies = await driver.contact("+201001234567")
    assert len(replies) == 2
    assert replies[0].text == t.t("en", "common.done")
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")
    review = replies[1]
    assert t.t("en", "review.title") in review.text
    assert t.t("en", "review.phone", phone="+201001234567") in review.text
    assert t.t("en", "review.telegram", telegram="@tester") in review.text
    assert t.t("en", "fulfillment.nasr_city", fee="100.00") in review.text
    assert t.t("en", "review.delivery_nasr_estimate", fee="100.00") in review.text
    assert t.t("en", "review.delivery_estimate_note") in review.text
    assert t.t("en", "review.total_pending") in review.text
    assert "Total: " not in review.text
    assert t.t("en", "review.pay_on_receipt") in review.text
    assert t.t("en", "review.pending_note") in review.text
    assert t.t(
        "en", "review.location_line", lat="30.013100", lng="31.354700"
    ) in review.text
    review_callbacks = callbacks(review.reply_markup)
    assert review_callbacks == [
        "review:submit",
        "review:edit",
        "review:location",
        "flow:cancel",
    ]
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.REVIEWING_DRAFT
    assert conversation.context["fulfillment_type"] == "delivery"
    order = await get_order(clean_db, order_id)
    assert order.delivery_lat == Decimal("30.013100")
    assert order.delivery_lng == Decimal("31.354700")
    assert order.delivery_location_accuracy_m == Decimal("12.50")
    assert order.delivery_pricing_status is DeliveryPricingStatus.PENDING_ADMIN_QUOTE
    assert order.delivery_fee is None and order.total is None
    assert order.updated_at is not None

    # «Изменить локацию» открывает шаг геолокации заново.
    replies, answers = await driver.cb("review:location")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("en", "location.ask")
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_LOCATION
    replies = await driver.location(30.0200, 31.3600)
    assert t.t(
        "en", "review.location_line", lat="30.020000", lng="31.360000"
    ) in replies[1].text
    order = await get_order(clean_db, order_id)
    assert order.delivery_lat == Decimal("30.020000")
    assert order.delivery_lng == Decimal("31.360000")

    # Отправка доставки: финальная цена всё ещё не назначена.
    replies, answers = await driver.cb("review:submit")
    assert answers[0]["text"] is None
    assert [reply.text for reply in replies] == [t.t("en", "review.sent")]
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.PENDING_ADMIN_APPROVAL
    assert order.fulfillment_type is FulfillmentType.DELIVERY
    assert order.delivery_pricing_status is DeliveryPricingStatus.PENDING_ADMIN_QUOTE
    assert order.delivery_fee is None and order.total is None
    assert order.subtotal == Decimal("110.00")
    assert order.payment_status is PaymentStatus.UNPAID
    assert order.submitted_at == FIXED_NOW
    history = await get_history(clean_db, order_id)
    assert [(row.from_status, row.to_status) for row in history] == [
        (None, OrderStatus.DRAFT),
        (OrderStatus.DRAFT, OrderStatus.PENDING_ADMIN_APPROVAL),
    ]


async def test_delivery_outside_nasr_has_no_estimate(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await seed_day(clean_db, TODAY)
    chat_id = 7351
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_chicken")
    await driver.cb("cart:checkout")
    await driver.cb(f"cal:pick:{TODAY.isoformat()}")
    replies, _ = await driver.cb("ff:outside")
    assert replies[0].reply_markup["keyboard"][0][0]["request_location"] is True
    replies = await driver.location(30.1, 31.4)
    assert replies[1].text == t.t("en", "contact.ask")
    replies = await driver.contact("+201001234567")
    assert len(replies) == 2
    review = replies[1]
    assert t.t("en", "review.delivery_negotiated") in review.text
    assert t.t("en", "review.delivery_estimate_note") not in review.text
    assert t.t("en", "fulfillment.nasr_city", fee="100.00") not in review.text
    assert t.t("en", "fulfillment.outside_nasr_city") in review.text
    assert t.t("en", "review.total_pending") in review.text
    assert "Total: " not in review.text
    conversation = await get_conversation(clean_db, chat_id)
    order_id = uuid.UUID(conversation.context["draft_order_id"])
    order = await get_order(clean_db, order_id)
    assert order.delivery_zone_name == "За пределами Nasr City"
    assert order.subtotal == Decimal("85.00")
    assert order.delivery_fee is None and order.total is None


# ---------- Отмена, истечение удержания, меню и язык ----------


async def test_cancel_menu_and_cancel_command_clear_draft(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await seed_day(clean_db, TODAY)
    chat_id = 7401
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_beef")
    await driver.cb("cart:checkout")
    await driver.cb(f"cal:pick:{TODAY.isoformat()}")
    await driver.cb("ff:pickup")
    conversation = await get_conversation(clean_db, chat_id)
    order_id = uuid.UUID(conversation.context["draft_order_id"])

    # /cancel отменяет черновик и очищает корзину.
    replies = await driver.text("/cancel")
    assert replies[0].text == t.t("en", "flow.cancelled")
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.IDLE
    assert conversation.context == {}
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.EXPIRED
    history = await get_history(clean_db, order_id)
    assert history[-1].from_status is OrderStatus.DRAFT
    assert history[-1].to_status is OrderStatus.EXPIRED
    assert history[-1].actor_type is ActorType.CUSTOMER
    assert history[-1].reason == "customer_cancel_command"

    # menu:order во время активного черновика отменяет черновик, но корзину сохраняет.
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_beef")
    await driver.cb("cart:checkout")
    await driver.cb(f"cal:pick:{TODAY.isoformat()}")
    conversation = await get_conversation(clean_db, chat_id)
    second_order_id = uuid.UUID(conversation.context["draft_order_id"])
    replies, answers = await driver.cb("menu:order")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("en", "catalog.title"))
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.BROWSING
    assert conversation.context["cart_items"] == [
        {"product_id": conversation.context["cart_items"][0]["product_id"], "units": 1}
    ]
    assert "draft_order_id" not in conversation.context
    assert "selected_date" not in conversation.context
    assert "fulfillment_type" not in conversation.context
    order = await get_order(clean_db, second_order_id)
    assert order.status is OrderStatus.EXPIRED
    assert (await get_history(clean_db, second_order_id))[-1].reason == "menu_catalog"

    # flow:cancel из шага геолокации возвращает главное reply-меню и отменяет черновик.
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_beef")
    await driver.cb("cart:checkout")
    await driver.cb(f"cal:pick:{TODAY.isoformat()}")
    await driver.cb("ff:nasr")
    replies, answers = await driver.cb("flow:cancel")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("en", "flow.cancelled")
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")
    assert replies[1].text == t.t("en", "menu.title")
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.IDLE
    assert conversation.context == {}

    # /menu во время шага геолокации заменяет клавиатуру локации главным меню.
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_beef")
    await driver.cb("cart:checkout")
    await driver.cb(f"cal:pick:{TODAY.isoformat()}")
    await driver.cb("ff:nasr")
    replies = await driver.text("/menu")
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")
    assert replies[1].text == t.t("en", "menu.title")
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.IDLE


async def test_draft_expires_lazily_and_language_switch_keeps_state(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    now = {"value": FIXED_NOW}
    processor = build_processor(clean_db, messaging, clock=lambda: now["value"])
    await seed_day(clean_db, TODAY)
    chat_id = 7501
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_beef")
    await driver.cb("cart:checkout")
    await driver.cb(f"cal:pick:{TODAY.isoformat()}")
    conversation = await get_conversation(clean_db, chat_id)
    order_id = uuid.UUID(conversation.context["draft_order_id"])

    # Кнопка языка в меню и смена языка не отменяют черновик и текущий шаг.
    replies, answers = await driver.cb("menu:language")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("en", "language.choose")
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.CHOOSING_FULFILLMENT
    assert conversation.context["draft_order_id"] == str(order_id)
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.DRAFT

    replies, answers = await driver.cb("lang:ru")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("ru", "language.changed")
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.CHOOSING_FULFILLMENT
    assert conversation.context["draft_order_id"] == str(order_id)
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.DRAFT
    assert order.reservation_expires_at == FIXED_NOW + timedelta(minutes=30)

    # Продолжаем на новом языке: самовывоз → телефон → предпросмотр.
    replies, answers = await driver.cb("ff:pickup")
    assert replies[0].text == t.t("ru", "contact.ask")
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_PHONE
    replies = await driver.contact("+201001234567")
    assert replies[0].text == t.t("ru", "common.done")
    assert replies[1].text.startswith(t.t("ru", "review.title"))
    assert t.t("ru", "review.phone", phone="+201001234567") in replies[1].text
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.REVIEWING_DRAFT

    # Время удержания истекло: ленивое истечение при обращении.
    now["value"] = FIXED_NOW + timedelta(minutes=31)
    replies, answers = await driver.cb("review:submit")
    assert replies == []
    assert answers[0]["text"] == t.t("ru", "final.expired")
    assert answers[0]["show_alert"] is True
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.EXPIRED
    history = await get_history(clean_db, order_id)
    assert [(row.from_status, row.to_status) for row in history] == [
        (None, OrderStatus.DRAFT),
        (OrderStatus.DRAFT, OrderStatus.EXPIRED),
    ]
    assert history[-1].actor_type is ActorType.SYSTEM
    assert history[-1].reason == "reservation_expired"
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.CART
    assert "draft_order_id" not in conversation.context
    assert "selected_date" not in conversation.context
    assert conversation.context.get("cart_items")


# ---------- Закрытые даты, пауза, дедлайн ----------


async def test_closed_calendar_and_orders_paused(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await seed_day(clean_db, TODAY, enabled=False)
    await seed_day(clean_db, TOMORROW, closed=True)
    chat_id = 7601
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_beef")
    replies, _ = await driver.cb("cart:checkout")
    cal_map = keyboard_buttons(replies[0].reply_markup)
    assert f"cal:unavail:{TODAY.isoformat()}" in cal_map
    assert f"cal:unavail:{TOMORROW.isoformat()}" in cal_map
    assert t.t("en", "calendar.today") not in texts(replies[0].reply_markup)
    replies, answers = await driver.cb(f"cal:unavail:{TODAY.isoformat()}")
    assert answers[0]["text"] == t.t("en", "calendar.unavailable")
    assert answers[0]["show_alert"] is True

    # orders_paused=true → все даты недоступны, причина локализована.
    await set_setting(clean_db, "orders_paused", True)
    replies, _ = await driver.cb("cal:nav:2026-12")
    assert replies[0].text.startswith(t.t("en", "calendar.title"))
    replies, answers = await driver.cb(f"cal:unavail:{TOMORROW.isoformat()}")
    assert answers[0]["text"] == t.t("en", "error.orders_paused")
    assert answers[0]["show_alert"] is True
    # Прямой вызов сервиса тоже возвращает доменную ошибку ORDERS_PAUSED.
    ids = await product_ids(clean_db)
    with pytest.raises(OrderFlowError) as excinfo:
        async with clean_db.session_factory() as session:
            customer_id, conversation_id = await customer_and_conversation(clean_db, chat_id)
            await BookingService(session, clock=lambda: FIXED_NOW).select_date(
                customer_id=customer_id,
                conversation_id=conversation_id,
                locale="en",
                raw_cart_items=[{"product_id": str(ids["samosa_beef"]), "units": 1}],
                target_date=TODAY,
            )
    assert excinfo.value.code == ORDERS_PAUSED


# ---------- Сервис бронирования: ошибки без частичных изменений и TTL ----------


async def test_booking_service_errors_are_atomic_and_deadline_caps_expiry(
    clean_db: Database,
) -> None:
    messaging = FakeMessaging()
    ids = await product_ids(clean_db)
    deadline = FIXED_NOW + timedelta(hours=1)
    await seed_day(
        clean_db,
        TODAY,
        deadline=deadline,
        max_orders=5,
        product_limits={"samosa_beef": 4},
    )
    await seed_day(clean_db, TOMORROW, max_orders=5)
    customer_id, conversation_id = await create_customer_conversation(clean_db, messaging, 7701)

    async def select(raw: list[dict[str, Any]], target: date = TODAY) -> Any:
        async with clean_db.session_factory() as session:
            service = BookingService(session, clock=lambda: FIXED_NOW)
            result = await service.select_date(
                customer_id=customer_id,
                conversation_id=conversation_id,
                locale="en",
                raw_cart_items=raw,
                target_date=target,
            )
            await session.commit()
            return result.order

    async def expect_error(
        raw: list[dict[str, Any]], code: str, target: date = TODAY
    ) -> None:
        async with clean_db.session_factory() as session:
            service = BookingService(session, clock=lambda: FIXED_NOW)
            with pytest.raises(OrderFlowError) as excinfo:
                await service.select_date(
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    locale="en",
                    raw_cart_items=raw,
                    target_date=target,
                )
            assert excinfo.value.code == code
            await session.rollback()

    # Сок на сегодня без остатка → JUICE_UNAVAILABLE_TODAY, заказ не создан.
    await expect_error(
        [{"product_id": str(ids["tomato_juice_1l"]), "units": 1}],
        JUICE_UNAVAILABLE_TODAY,
    )

    # Сок на сегодня с остатком 1 л: 2 л → FULL, заказ не создан.
    async with clean_db.session_factory() as session:
        session.add(
            ProductDailyStock(
                date=TODAY,
                product_id=ids["tomato_juice_1l"],
                available_qty=1,
                is_available=True,
            )
        )
        await session.commit()
    await expect_error(
        [{"product_id": str(ids["tomato_juice_1l"]), "units": 2}],
        DATE_FULL,
    )
    # Превышение лимита самсы (8 шт. > 4) → FULL.
    await expect_error(
        [{"product_id": str(ids["samosa_beef"]), "units": 2}],
        DATE_FULL,
    )
    # Закрытая дата и просроченный дедлайн → DATE_UNAVAILABLE.
    await expect_error(
        [{"product_id": str(ids["samosa_beef"]), "units": 1}],
        DATE_UNAVAILABLE,
        target=date(2026, 12, 26),
    )
    async with clean_db.session_factory() as session:
        calendar = await session.get(PreorderCalendar, TOMORROW)
        assert calendar is not None
        calendar.order_deadline_at = FIXED_NOW - timedelta(seconds=1)
        await session.commit()
    await expect_error(
        [{"product_id": str(ids["samosa_beef"]), "units": 1}],
        DATE_UNAVAILABLE,
        target=TOMORROW,
    )
    assert (await get_conversation(clean_db, 7701)).context == {}

    # Успешное создание черновика: TTL = min(hold 30 мин, дедлайн 1 ч).
    order = await select([{"product_id": str(ids["samosa_beef"]), "units": 1}])
    assert order.reservation_expires_at == FIXED_NOW + timedelta(minutes=30)
    assert order.scheduled_date == TODAY

    # Доставка без координат: отправка запрещена, заказ остаётся draft.
    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        with pytest.raises(OrderFlowError) as excinfo:
            await service.set_location(
                order_id=order.id,
                customer_id=customer_id,
                conversation_id=conversation_id,
                latitude=91,
                longitude=31,
            )
        assert excinfo.value.code == LOCATION_INVALID
        await session.rollback()
    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        with pytest.raises(OrderFlowError) as excinfo:
            await service.submit_order(
                order_id=order.id,
                customer_id=customer_id,
                conversation_id=conversation_id,
                locale="en",
            )
        assert excinfo.value.code == FULFILLMENT_REQUIRED
        await session.rollback()

    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        updated = await service.set_fulfillment(
            order_id=order.id,
            customer_id=customer_id,
            conversation_id=conversation_id,
            zone_code="nasr_city",
        )
        assert updated.fulfillment_type is FulfillmentType.DELIVERY
        assert updated.delivery_pricing_status is DeliveryPricingStatus.PENDING_ADMIN_QUOTE
        assert updated.delivery_fee is None and updated.total is None
        assert updated.delivery_lat is None and updated.delivery_lng is None
        await session.commit()

    # Без телефона отправка запрещена, даже если способ получения выбран.
    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        with pytest.raises(OrderFlowError) as excinfo:
            await service.submit_order(
                order_id=order.id,
                customer_id=customer_id,
                conversation_id=conversation_id,
                locale="en",
            )
        assert excinfo.value.code == PHONE_REQUIRED
        await session.rollback()
    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        with pytest.raises(OrderFlowError) as excinfo:
            await service.set_contact(
                order_id=order.id,
                customer_id=customer_id,
                conversation_id=conversation_id,
                phone="12ab",
            )
        assert excinfo.value.code == PHONE_INVALID
        await session.rollback()
    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        contacted = await service.set_contact(
            order_id=order.id,
            customer_id=customer_id,
            conversation_id=conversation_id,
            phone="+20 (100) 123-4567",
            telegram_user_id=7701,
            telegram_username="@tester",
            telegram_first_name="Test",
        )
        assert contacted.contact_phone == "+201001234567"
        assert contacted.contact_telegram_user_id == 7701
        assert contacted.contact_telegram_username == "tester"
        assert contacted.contact_telegram_first_name == "Test"
        await session.commit()

    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        with pytest.raises(OrderFlowError) as excinfo:
            await service.submit_order(
                order_id=order.id,
                customer_id=customer_id,
                conversation_id=conversation_id,
                locale="en",
            )
        assert excinfo.value.code == LOCATION_REQUIRED
        await session.rollback()
    assert (await get_order(clean_db, order.id)).status is OrderStatus.DRAFT
    assert [
        (row.from_status, row.to_status) for row in await get_history(clean_db, order.id)
    ] == [(None, OrderStatus.DRAFT)]

    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        located = await service.set_location(
            order_id=order.id,
            customer_id=customer_id,
            conversation_id=conversation_id,
            latitude=30.0131,
            longitude=31.3547,
            accuracy=8,
        )
        assert located.delivery_lat == Decimal("30.013100")
        assert located.delivery_lng == Decimal("31.354700")
        assert located.delivery_location_accuracy_m == Decimal("8.00")
        await session.commit()

    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        submitted = await service.submit_order(
            order_id=order.id,
            customer_id=customer_id,
            conversation_id=conversation_id,
            locale="en",
        )
        assert submitted.status is OrderStatus.PENDING_ADMIN_APPROVAL
        # Дедлайн (1 ч) раньше срока проверки (24 ч) → удержание до дедлайна.
        assert submitted.reservation_expires_at == deadline
        await session.commit()
    order = await get_order(clean_db, order.id)
    assert order.status is OrderStatus.PENDING_ADMIN_APPROVAL
    assert order.payment_status is PaymentStatus.UNPAID
    assert order.total is None
    history = await get_history(clean_db, order.id)
    assert [(row.from_status, row.to_status) for row in history] == [
        (None, OrderStatus.DRAFT),
        (OrderStatus.DRAFT, OrderStatus.PENDING_ADMIN_APPROVAL),
    ]

    # Второй клиент на той же дате при max_orders=1 → FULL; истёкший не занимает.
    customer2, conversation2 = await create_customer_conversation(
        clean_db, messaging, 7702
    )
    customer3, conversation3 = await create_customer_conversation(
        clean_db, messaging, 7703
    )
    async with clean_db.session_factory() as session:
        capacity = await session.get(DailyCapacity, TOMORROW)
        calendar_tomorrow = await session.get(PreorderCalendar, TOMORROW)
        assert capacity is not None and calendar_tomorrow is not None
        capacity.max_orders = 1
        calendar_tomorrow.order_deadline_at = None
        await session.commit()
    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        first = await service.select_date(
            customer_id=customer3,
            conversation_id=conversation3,
            locale="en",
            raw_cart_items=[{"product_id": str(ids["samosa_beef"]), "units": 1}],
            target_date=TOMORROW,
        )
        await session.commit()
        first_id = first.order.id
    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        with pytest.raises(OrderFlowError) as excinfo:
            await service.select_date(
                customer_id=customer2,
                conversation_id=conversation2,
                locale="en",
                raw_cart_items=[{"product_id": str(ids["samosa_beef"]), "units": 1}],
                target_date=TOMORROW,
            )
        assert excinfo.value.code == DATE_FULL
        await session.rollback()
    # После истечения удержания ёмкость освобождается.
    later = FIXED_NOW + timedelta(minutes=31)
    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: later)
        second = await service.select_date(
            customer_id=customer2,
            conversation_id=conversation2,
            locale="en",
            raw_cart_items=[{"product_id": str(ids["samosa_beef"]), "units": 1}],
            target_date=TOMORROW,
        )
        await session.commit()
        assert second.order.scheduled_date == TOMORROW
    first_order = await get_order(clean_db, first_id)
    assert first_order.status is OrderStatus.EXPIRED


# ---------- Конкурентное бронирование ----------


async def _concurrent_booking(
    db: Database,
    *,
    customer_id: uuid.UUID,
    conversation_id: uuid.UUID,
    raw_cart: list[dict[str, Any]],
    target_date: date,
    now: datetime = FIXED_NOW,
) -> tuple[str, Any]:
    async with db.session_factory() as session:
        service = BookingService(session, clock=lambda: now)
        try:
            result = await service.select_date(
                customer_id=customer_id,
                conversation_id=conversation_id,
                locale="en",
                raw_cart_items=raw_cart,
                target_date=target_date,
            )
            await session.commit()
            return "ok", result.order.id
        except OrderFlowError as exc:
            await session.rollback()
            return "error", exc.code


async def test_concurrent_booking_respects_daily_order_limit(clean_db: Database) -> None:
    messaging = FakeMessaging()
    await seed_day(clean_db, TODAY, max_orders=1)
    ids = await product_ids(clean_db)
    c1, conv1 = await create_customer_conversation(clean_db, messaging, 7801)
    c2, conv2 = await create_customer_conversation(clean_db, messaging, 7802)
    raw = [{"product_id": str(ids["samosa_beef"]), "units": 1}]
    results = await asyncio.gather(
        _concurrent_booking(
            clean_db,
            customer_id=c1,
            conversation_id=conv1,
            raw_cart=raw,
            target_date=TODAY,
        ),
        _concurrent_booking(
            clean_db,
            customer_id=c2,
            conversation_id=conv2,
            raw_cart=raw,
            target_date=TODAY,
        ),
    )
    assert [status for status, _ in results].count("ok") == 1
    errors = [value for status, value in results if status == "error"]
    assert errors == [DATE_FULL]
    async with clean_db.session_factory() as session:
        orders = list((await session.execute(select(Order))).scalars())
        assert len(orders) == 1 and orders[0].status is OrderStatus.DRAFT


async def test_concurrent_booking_respects_product_limit(clean_db: Database) -> None:
    messaging = FakeMessaging()
    await seed_day(
        clean_db, TODAY, max_orders=10, product_limits={"samosa_beef": 4}
    )
    ids = await product_ids(clean_db)
    c1, conv1 = await create_customer_conversation(clean_db, messaging, 7811)
    c2, conv2 = await create_customer_conversation(clean_db, messaging, 7812)
    raw = [{"product_id": str(ids["samosa_beef"]), "units": 1}]
    results = await asyncio.gather(
        _concurrent_booking(
            clean_db,
            customer_id=c1,
            conversation_id=conv1,
            raw_cart=raw,
            target_date=TODAY,
        ),
        _concurrent_booking(
            clean_db,
            customer_id=c2,
            conversation_id=conv2,
            raw_cart=raw,
            target_date=TODAY,
        ),
    )
    assert [status for status, _ in results].count("ok") == 1
    assert [value for status, value in results if status == "error"] == [DATE_FULL]


async def test_concurrent_booking_respects_last_liter_of_juice(
    clean_db: Database,
) -> None:
    messaging = FakeMessaging()
    await seed_day(
        clean_db,
        TODAY,
        max_orders=10,
        stock={"tomato_juice_1l": (1, True)},
    )
    ids = await product_ids(clean_db)
    c1, conv1 = await create_customer_conversation(clean_db, messaging, 7821)
    c2, conv2 = await create_customer_conversation(clean_db, messaging, 7822)
    raw = [{"product_id": str(ids["tomato_juice_1l"]), "units": 1}]
    results = await asyncio.gather(
        _concurrent_booking(
            clean_db,
            customer_id=c1,
            conversation_id=conv1,
            raw_cart=raw,
            target_date=TODAY,
        ),
        _concurrent_booking(
            clean_db,
            customer_id=c2,
            conversation_id=conv2,
            raw_cart=raw,
            target_date=TODAY,
        ),
    )
    assert [status for status, _ in results].count("ok") == 1
    assert [value for status, value in results if status == "error"] == [DATE_FULL]
    async with clean_db.session_factory() as session:
        orders = list((await session.execute(select(Order))).scalars())
        assert len(orders) == 1
        items = await OrderRepository(session).get_items(orders[0].id)
        assert items[0].fulfillment_mode is FulfillmentMode.READY_STOCK


# ---------- /order продолжает с текущего шага ----------


async def test_order_command_continues_current_step(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await seed_day(clean_db, TODAY)
    chat_id = 7651
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_beef")
    await driver.cb("cart:checkout")
    await driver.cb(f"cal:pick:{TODAY.isoformat()}")

    # На выборе способа получения /order повторяет этот экран.
    replies = await driver.text("/order")
    assert t.t("en", "fulfillment.title") in replies[0].text
    assert "ff:pickup" in callbacks(replies[0].reply_markup)
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.CHOOSING_FULFILLMENT

    # На шаге телефона /order повторяет запрос телефона, черновик тот же.
    await driver.cb("ff:pickup")
    order_id = uuid.UUID(
        (await get_conversation(clean_db, chat_id)).context["draft_order_id"]
    )
    replies = await driver.text("/order")
    assert replies[0].text == t.t("en", "contact.ask")
    assert replies[0].reply_markup["keyboard"][0][0]["request_contact"] is True
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_PHONE
    assert conversation.context["draft_order_id"] == str(order_id)

    # После телефона /order в резюме повторяет резюме, черновик не пересоздаётся.
    replies = await driver.contact("+201001234567")
    assert t.t("en", "review.title") in replies[-1].text
    replies = await driver.text("/order")
    assert t.t("en", "review.title") in replies[0].text
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.REVIEWING_DRAFT
    assert conversation.context["draft_order_id"] == str(order_id)
    order = await get_order(clean_db, order_id)
    assert order.contact_phone == "+201001234567"

    # На шаге геолокации /order повторяет запрос локации.
    await driver.cb("review:edit")
    await driver.cb("cart:checkout")
    await driver.cb(f"cal:pick:{TODAY.isoformat()}")
    await driver.cb("ff:nasr")
    replies = await driver.text("/order")
    assert replies[0].text == t.t("en", "location.ask")
    assert replies[0].reply_markup["keyboard"][0][0]["request_location"] is True
    assert replies[1].text == t.t("en", "location.actions_hint")
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_LOCATION
    assert conversation.context["draft_order_id"] == str(order_id)


# ---------- Активные статусы занимают ёмкость ----------


async def test_confirmed_and_completed_orders_occupy_capacity_even_after_ttl(
    clean_db: Database,
) -> None:
    messaging = FakeMessaging()
    ids = await product_ids(clean_db)
    await seed_day(clean_db, TODAY, max_orders=1)
    customer1, conversation1 = await create_customer_conversation(
        clean_db, messaging, 7661
    )
    customer2, conversation2 = await create_customer_conversation(
        clean_db, messaging, 7662
    )
    raw = [{"product_id": str(ids["samosa_beef"]), "units": 1}]
    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        first = await service.select_date(
            customer_id=customer1,
            conversation_id=conversation1,
            locale="en",
            raw_cart_items=raw,
            target_date=TODAY,
        )
        await service.set_fulfillment(
            order_id=first.order.id,
            customer_id=customer1,
            conversation_id=conversation1,
            pickup=True,
        )
        await session.commit()
        order_id = first.order.id

    for active_status in (OrderStatus.CONFIRMED, OrderStatus.COMPLETED):
        async with clean_db.session_factory() as session:
            repo = OrderRepository(session)
            order = await repo.get_for_update(order_id)
            assert order is not None
            if order.status is not active_status:
                await repo.transition_status(
                    order,
                    to_status=active_status,
                    actor_type=ActorType.ADMIN,
                    now=FIXED_NOW,
                )
            # Даже с истёкшим reservation_expires_at подтверждённый/выполненный
            # заказ продолжает занимать дневную ёмкость и место по товару.
            order.reservation_expires_at = FIXED_NOW - timedelta(days=2)
            await session.commit()
        async with clean_db.session_factory() as session:
            service = BookingService(session, clock=lambda: FIXED_NOW)
            with pytest.raises(OrderFlowError) as excinfo:
                await service.select_date(
                    customer_id=customer2,
                    conversation_id=conversation2,
                    locale="en",
                    raw_cart_items=raw,
                    target_date=TODAY,
                )
            assert excinfo.value.code == DATE_FULL
            await session.rollback()

    # Отменённый заказ ёмкость не занимает.
    async with clean_db.session_factory() as session:
        repo = OrderRepository(session)
        order = await repo.get_for_update(order_id)
        assert order is not None
        await repo.transition_status(
            order,
            to_status=OrderStatus.CANCELLED,
            actor_type=ActorType.ADMIN,
            now=FIXED_NOW,
        )
        await session.commit()
    async with clean_db.session_factory() as session:
        service = BookingService(session, clock=lambda: FIXED_NOW)
        second = await service.select_date(
            customer_id=customer2,
            conversation_id=conversation2,
            locale="en",
            raw_cart_items=raw,
            target_date=TODAY,
        )
        await session.commit()
        assert second.order.status is OrderStatus.DRAFT


# ---------- Валидация корзины в сервисе ----------


async def test_cart_validation_errors_and_duplicate_entries_merge(
    clean_db: Database,
) -> None:
    messaging = FakeMessaging()
    await seed_day(clean_db, TODAY)
    ids = await product_ids(clean_db)
    customer_id, conversation_id = await create_customer_conversation(
        clean_db, messaging, 7901
    )

    async def attempt(raw: list[dict[str, Any]]) -> Any:
        async with clean_db.session_factory() as session:
            service = BookingService(session, clock=lambda: FIXED_NOW)
            try:
                result = await service.select_date(
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    locale="en",
                    raw_cart_items=raw,
                    target_date=TODAY,
                )
            except OrderFlowError as exc:
                await session.rollback()
                return exc.code
            await session.commit()
            return result.order

    # Ноль/отрицательное количество и нечисловые данные.
    assert await attempt([{"product_id": str(ids["samosa_beef"]), "units": 0}]) == MULTIPLE_OF_4
    assert await attempt([{"product_id": str(ids["samosa_beef"]), "units": -1}]) == MULTIPLE_OF_4
    assert (
        await attempt([{"product_id": str(ids["tomato_juice_1l"]), "units": 0}])
        == INVALID_QUANTITY
    )
    assert (
        await attempt([{"product_id": str(ids["samosa_beef"]), "units": "x"}])
        == INVALID_QUANTITY
    )
    assert await attempt([{"units": 1}]) == INVALID_QUANTITY
    # Неизвестный товар.
    assert (
        await attempt([{"product_id": str(uuid.uuid4()), "units": 1}])
        == PRODUCT_UNAVAILABLE
    )
    async with clean_db.session_factory() as session:
        assert list((await session.execute(select(Order))).scalars()) == []
    assert (await get_conversation(clean_db, 7901)).context == {}

    # Дубликаты одной позиции суммируются до проверки лимита: 1 + 3 упаковки = 16 шт.
    order = await attempt(
        [
            {"product_id": str(ids["samosa_beef"]), "units": 1},
            {"product_id": str(ids["samosa_beef"]), "units": 3},
        ]
    )
    assert isinstance(order, Order)
    items = await get_items(clean_db, order.id)
    assert len(items) == 1
    assert items[0].units == 4 and items[0].qty_pieces == 16
    assert order.subtotal == Decimal("440.00")
