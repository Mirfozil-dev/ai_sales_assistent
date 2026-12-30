"""Интеграционные тесты админской карточки заказа.

Проверяют полный путь заказа после отправки клиентом: карточка у
администратора, ручная цена доставки с причиной, одобрение/отклонение,
заметки, оплата/возврат, принятие/отказ финальных условий клиентом,
смену способа получения/зоны, «Пересмотреть», токены и права ролей,
уведомления и ``admin_audit_log``.

Запускаются только при заданном ``TEST_DATABASE_URL``.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import count
from typing import Any

import pytest
from aiogram.types import Update
from sqlalchemy import select, text

from app.channels.base import OutboundMessage, SentMessage
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.keyboards import main_reply_keyboard
from app.channels.telegram.webhook import WebhookProcessor
from app.db.models.admins import AdminAuditLog, AdminUser
from app.db.models.calendar import DailyCapacity, PreorderCalendar
from app.db.models.catalog import Product
from app.db.models.conversations import Conversation
from app.db.models.customers import Customer
from app.db.models.ordering import (
    Order,
    OrderNote,
    OrderStatusHistory,
    PaymentStatusHistory,
)
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.orders import OrderRepository
from app.db.session import Database
from app.domain.admins.permissions import RoleCode
from app.domain.conversations.states import FlowState
from app.domain.ordering.statuses import (
    ActorType,
    DeliveryPricingStatus,
    FulfillmentType,
    OrderStatus,
    PaymentStatus,
)
from app.i18n.formatters import format_money
from app.i18n.translator import get_translator
from app.services.admins import AdminService
from app.services.order_admin import (
    ORDER_ALREADY_PAID,
    ORDER_ASSIGNEE_UNAVAILABLE,
    ORDER_EXPIRED,
    ORDER_FORBIDDEN,
    ORDER_NOT_PAID,
    ORDER_PAID_TOO_EARLY,
    ORDER_STALE,
    OrderAdminError,
    OrderAdminService,
)
from app.services.outbox import OutboxDeliverer

TEST_BOT_ID = 123456789
OWNER_ID = 900000001
ADMIN_CHAT_ID = 900000002
OPERATOR_CHAT_ID = 900000003
CLIENT_BASE = 9100
FIXED_NOW = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)
TODAY = date(2026, 12, 24)
UPDATE_IDS = count(30_000, 1000)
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


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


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


def message_update(
    update_id: int,
    *,
    text: str | None,
    chat_id: int,
    first_name: str = "Test",
    message_id: int = 10,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "message_id": message_id,
        "date": 1766500000,
        "chat": {"id": chat_id, "type": "private"},
        "from": {
            "id": chat_id,
            "is_bot": False,
            "first_name": first_name,
            "username": "tester",
        },
    }
    if text is not None:
        payload["text"] = text
    return {"update_id": update_id, "message": payload}


def location_update(
    update_id: int,
    *,
    latitude: float,
    longitude: float,
    accuracy: float | None = None,
    chat_id: int,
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
    chat_id: int,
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
    chat_id: int,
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
    def __init__(
        self,
        processor: WebhookProcessor,
        messaging: FakeMessaging,
        chat_id: int,
    ) -> None:
        self.processor = processor
        self.messaging = messaging
        self.chat_id = chat_id
        self.update_id = next(UPDATE_IDS)
        self.message_id = 100

    def _next_update(self) -> int:
        self.update_id += 1
        return self.update_id

    async def text(self, body: str) -> list[OutboundMessage]:
        self.message_id += 1
        before = len(self.messaging.sent)
        await self.processor.process(
            Update.model_validate(
                message_update(
                    self._next_update(),
                    text=body,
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
        self.message_id += 1
        before_sent = len(self.messaging.sent)
        before_answers = len(self.messaging.callback_answers)
        await self.processor.process(
            Update.model_validate(
                callback_update(
                    update_id,
                    data=data,
                    callback_id=f"cb-{self.chat_id}-{update_id}",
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
    db: Database, messaging: FakeMessaging, clock: Clock
) -> WebhookProcessor:
    return WebhookProcessor(
        bot_id=TEST_BOT_ID,
        session_factory=db.session_factory,
        messaging=messaging,
        handler=BotHandler(get_translator(), clock=clock),
        lease_seconds=30,
        bootstrap_owner_telegram_id=OWNER_ID,
    )


def for_chat(
    messages: list[OutboundMessage], chat_id: int
) -> list[OutboundMessage]:
    return [message for message in messages if message.chat_id == chat_id]


def buttons(reply_markup: dict[str, Any] | None) -> dict[str, str]:
    assert reply_markup is not None
    return {
        button["callback_data"]: button["text"]
        for row in reply_markup["inline_keyboard"]
        for button in row
    }


def callbacks(reply_markup: dict[str, Any] | None) -> list[str]:
    return list(buttons(reply_markup))


def assert_callback_limits(reply_markup: dict[str, Any] | None) -> None:
    for data in callbacks(reply_markup):
        assert 1 <= len(data.encode("utf-8")) <= 64


def token_of(reply_markup: dict[str, Any] | None, label: str) -> str:
    for data, caption in buttons(reply_markup).items():
        if caption == label and data.startswith("t:"):
            return data[len("t:") :]
    raise AssertionError(f"Не найдена токен-кнопка {label!r}")


def card_of(
    messages: list[OutboundMessage], chat_id: int
) -> OutboundMessage:
    own = for_chat(messages, chat_id)
    assert own, f"Нет сообщений для чата {chat_id}"
    card = own[-1]
    assert card.reply_markup is not None
    return card


async def seed_day(db: Database, day: date) -> None:
    async with db.session_factory() as session:
        session.add(
            PreorderCalendar(date=day, is_enabled=True, order_deadline_at=None)
        )
        await session.flush()
        session.add(DailyCapacity(date=day, max_orders=10, is_closed=False))
        await session.commit()


async def product_ids(db: Database) -> dict[str, uuid.UUID]:
    async with db.session_factory() as session:
        rows = (await session.execute(select(Product))).scalars().all()
        return {row.sku: row.id for row in rows}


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
            text(
                f"TRUNCATE TABLE {', '.join(TABLES_TO_TRUNCATE)} "
                "RESTART IDENTITY CASCADE"
            )
        )
        await connection.execute(text("DELETE FROM admin_audit_log"))
        await connection.execute(text("DELETE FROM admin_users"))
    yield db


async def create_admin(
    db: Database,
    *,
    owner_id: uuid.UUID,
    telegram_user_id: int,
    name: str,
    role: str,
    language: str,
) -> AdminUser:
    async with db.session_factory() as session:
        service = AdminService(session, clock=lambda: FIXED_NOW)
        record = await service.create_admin(
            actor_admin_id=owner_id,
            telegram_user_id=telegram_user_id,
            display_name=name,
            role_code=role,
            language_code=language,
            request_id="test:seed",
        )
        await session.commit()
        return record.user


async def get_admin(
    db: Database, telegram_user_id: int
) -> tuple[AdminUser, str] | None:
    async with db.session_factory() as session:
        row = await AdminUserRepository(session).get_with_role_by_telegram_id(
            telegram_user_id
        )
        if row is None:
            return None
        return row[0], row[1].code


async def owner_driver(
    db: Database, processor: WebhookProcessor, messaging: FakeMessaging
) -> tuple[Driver, uuid.UUID, AdminUser]:
    driver = Driver(processor, messaging, OWNER_ID)
    replies = await driver.text("/admin")
    assert for_chat(replies, OWNER_ID)
    owner = await get_admin(db, OWNER_ID)
    assert owner is not None
    return driver, owner[0].id, owner[0]


async def submit_order(
    db: Database,
    processor: WebhookProcessor,
    messaging: FakeMessaging,
    chat_id: int,
    *,
    kind: str = "pickup",
    lang: str = "en",
) -> tuple[Driver, uuid.UUID, list[OutboundMessage]]:
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard(lang)
    await driver.cb("menu:order")
    await driver.cb("cat:add:samosa_beef")
    await driver.cb("cart:checkout")
    await driver.cb(f"cal:pick:{TODAY.isoformat()}")
    if kind == "delivery":
        await driver.cb("ff:nasr")
        await driver.location(30.0131, 31.3547, accuracy=12.5)
    else:
        await driver.cb("ff:pickup")
    contact_replies = await driver.contact("+201001234567")
    assert get_translator().t(lang, "review.title") in contact_replies[-1].text
    conversation = await get_conversation(db, chat_id)
    order_id = uuid.UUID(str(conversation.context["draft_order_id"]))
    replies, answers = await driver.cb("review:submit")
    assert answers[0]["text"] is None
    return driver, order_id, replies


async def get_conversation(db: Database, chat_id: int) -> Conversation:
    async with db.session_factory() as session:
        return (
            await session.execute(
                select(Conversation).where(
                    Conversation.external_chat_id == chat_id
                )
            )
        ).scalar_one()


async def get_order(db: Database, order_id: uuid.UUID) -> Order:
    async with db.session_factory() as session:
        order = await OrderRepository(session).get(order_id)
        assert order is not None
        return order


async def get_history(
    db: Database, order_id: uuid.UUID
) -> list[OrderStatusHistory]:
    async with db.session_factory() as session:
        rows = (
            await session.execute(
                select(OrderStatusHistory)
                .where(OrderStatusHistory.order_id == order_id)
                .order_by(OrderStatusHistory.id)
            )
        ).scalars().all()
        return list(rows)


async def get_payment_history(
    db: Database, order_id: uuid.UUID
) -> list[PaymentStatusHistory]:
    async with db.session_factory() as session:
        rows = (
            await session.execute(
                select(PaymentStatusHistory)
                .where(PaymentStatusHistory.order_id == order_id)
                .order_by(PaymentStatusHistory.id)
            )
        ).scalars().all()
        return list(rows)


async def get_notes(db: Database, order_id: uuid.UUID) -> list[OrderNote]:
    async with db.session_factory() as session:
        rows = (
            await session.execute(
                select(OrderNote)
                .where(OrderNote.order_id == order_id)
                .order_by(OrderNote.created_at)
            )
        ).scalars().all()
        return list(rows)


async def get_audit(db: Database) -> list[AdminAuditLog]:
    async with db.session_factory() as session:
        return list(
            (
                await session.execute(
                    select(AdminAuditLog).order_by(AdminAuditLog.id)
                )
            )
            .scalars()
            .all()
        )


def order_audit(
    audit: list[AdminAuditLog], order_id: uuid.UUID, action: str | None = None
) -> list[AdminAuditLog]:
    return [
        entry
        for entry in audit
        if entry.entity_type == "order"
        and entry.entity_id == str(order_id)
        and (action is None or entry.action == action)
    ]


def alert_text(answers: list[dict[str, Any]]) -> str | None:
    assert len(answers) == 1
    assert answers[0]["show_alert"] is True
    return answers[0]["text"]


# ---------- Доставка: цена, одобрение, принятие клиентом ----------


async def test_delivery_quote_approve_and_customer_accept_flow(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    await seed_day(clean_db, TODAY)

    owner, owner_id, owner_user = await owner_driver(clean_db, processor, messaging)
    manager = await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=ADMIN_CHAT_ID,
        name="Manager",
        role="admin",
        language="ru",
    )
    await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=OPERATOR_CHAT_ID,
        name="Operator",
        role="operator",
        language="en",
    )
    client_chat = CLIENT_BASE + 1
    client, order_id, replies = await submit_order(
        clean_db, processor, messaging, client_chat, kind="delivery"
    )
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.PENDING_ADMIN_APPROVAL
    assert order.fulfillment_type is FulfillmentType.DELIVERY
    assert order.delivery_pricing_status is DeliveryPricingStatus.PENDING_ADMIN_QUOTE
    assert order.delivery_fee is None and order.total is None
    assert order.subtotal == Decimal("110.00")

    # Клиент получил подтверждение отправки.
    assert [m.text for m in for_chat(replies, client_chat)] == [
        t.t("en", "review.sent")
    ]
    # Карточка уведомления пришла владельцу и admin, но не operator-у.
    for admin_chat in (OWNER_ID, ADMIN_CHAT_ID):
        new_card = for_chat(replies, admin_chat)
        assert len(new_card) == 1
        assert t.t(
            "ru", "admin.order.new", number=order.public_number
        ) in new_card[0].text
        assert_callback_limits(new_card[0].reply_markup)
    assert for_chat(replies, OPERATOR_CHAT_ID) == []

    # Список заказов.
    replies, answers = await owner.cb("adm:orders")
    assert answers[0]["text"] is None
    list_message = for_chat(replies, OWNER_ID)[-1]
    assert list_message.text == t.t("ru", "admin.order.list_title")
    list_buttons = buttons(list_message.reply_markup)
    assert list_buttons[f"adm:order:view:{order_id}"] == (
        f"{order.public_number} — {t.t('ru', 'order.status.pending_admin_approval')}"
    )
    assert_callback_limits(list_message.reply_markup)

    # Карточка заказа с доставкой: геолокация, ссылка на карту, пометка о цене.
    replies, answers = await owner.cb(f"adm:order:view:{order_id}")
    assert answers[0]["text"] is None
    card = card_of(replies, OWNER_ID)
    assert_callback_limits(card.reply_markup)
    kb = buttons(card.reply_markup)
    assert t.t("ru", "admin.order.card_title", number=order.public_number) in card.text
    assert t.t("ru", "admin.order.fee_pending") in card.text
    assert t.t("ru", "review.fulfillment") + ": " + t.t(
        "ru", "admin.order.fulfillment.nasr_city"
    ) in card.text
    assert t.t("ru", "admin.order.zone", zone="Nasr City") in card.text
    assert t.t("ru", "admin.order.location") in card.text
    assert "https://maps.google.com/?q=30.013100,31.354700" in card.text
    assert t.t("ru", "admin.order.open_map") in card.text
    # Контакты клиента: телефон для связи и Telegram со ссылкой на профиль.
    assert t.t("ru", "admin.order.contact") in card.text
    assert t.t("ru", "admin.order.phone", phone="+201001234567") in card.text
    telegram_link = '<a href="https://t.me/tester">@tester</a> (Test)'
    assert (
        t.t("ru", "admin.order.telegram", telegram=telegram_link) in card.text
    )

    # Legacy-заказ без снимка контакта: Telegram берётся из customers.
    async with clean_db.session_factory() as session:
        legacy = await OrderRepository(session).get_for_update(order_id)
        assert legacy is not None
        legacy.contact_telegram_user_id = None
        legacy.contact_telegram_username = None
        legacy.contact_telegram_first_name = None
        await session.commit()
    replies, answers = await owner.cb(f"adm:order:view:{order_id}")
    legacy_card = card_of(replies, OWNER_ID)
    assert t.t("ru", "admin.order.contact") in legacy_card.text
    assert (
        t.t("ru", "admin.order.telegram", telegram=telegram_link)
        in legacy_card.text
    )

    # Без username показывается Telegram ID (из снимка или из customers).
    async with clean_db.session_factory() as session:
        customer = (
            await session.execute(
                select(Customer).where(Customer.telegram_user_id == client_chat)
            )
        ).scalar_one()
        customer.username = None
        await session.commit()
    replies, answers = await owner.cb(f"adm:order:view:{order_id}")
    id_card = card_of(replies, OWNER_ID)
    assert (
        t.t("ru", "contact.telegram_id", id=str(client_chat)) in id_card.text
    )
    async with clean_db.session_factory() as session:
        customer = (
            await session.execute(
                select(Customer).where(Customer.telegram_user_id == client_chat)
            )
        ).scalar_one()
        customer.username = "tester"
        await session.commit()
    assert t.t(
        "ru",
        "admin.order.estimate",
        fee=format_money(Decimal("100.00"), "ru"),
    ) in card.text
    assert t.t(
        "ru",
        "admin.order.subtotal",
        subtotal=format_money(Decimal("110.00"), "ru"),
    ) in card.text
    assert (
        t.t("ru", "admin.order.total", total=format_money(Decimal("110.00"), "ru"))
        not in card.text
    )

    labels = set(kb.values())
    assert t.t("ru", "admin.order.approve") in labels
    assert t.t("ru", "admin.order.reject") in labels
    assert t.t("ru", "admin.order.takeover") in labels
    assert t.t("ru", "admin.order.cancel") in labels
    assert t.t("ru", "admin.order.refresh") in labels
    assert t.t("ru", "admin.order.mark_paid") not in labels
    assert t.t("ru", "admin.order.refund") not in labels
    assert kb[f"adm:order:assign:{order_id}"] == t.t("ru", "admin.order.assign")
    assert kb[f"adm:order:quote:{order_id}"] == t.t("ru", "admin.delivery.set_fee")
    assert kb[f"adm:order:delivery:{order_id}"] == t.t(
        "ru", "admin.order.change_delivery"
    )
    assert kb[f"adm:order:note:{order_id}"] == t.t("ru", "admin.order.note")
    assert kb["adm:orders"] == t.t("ru", "common.back")
    assert kb["adm:menu"] == t.t("ru", "admin.menu.title")
    assert_callback_limits(card.reply_markup)

    # Экран выбора исполнителя: только другие активные администраторы
    # (Manager и Operator); себя можно взять кнопкой «Взять в работу».
    replies, answers = await owner.cb(f"adm:order:assign:{order_id}")
    assert answers[0]["text"] is None
    picker = for_chat(replies, OWNER_ID)[-1]
    assert picker.text == t.t(
        "ru", "admin.order.assign_title", number=order.public_number
    )
    assert_callback_limits(picker.reply_markup)
    assert set(buttons(picker.reply_markup).values()) == {
        f"Manager — {t.t('ru', 'admin.role.admin')}",
        f"Operator — {t.t('ru', 'admin.role.operator')}",
        t.t("ru", "common.cancel"),
    }
    assert buttons(picker.reply_markup)[f"adm:order:view:{order_id}"] == t.t(
        "ru", "common.cancel"
    )

    # Одобрение без цены доставки заблокировано; токен при этом погашен.
    approve_token = token_of(card.reply_markup, t.t("ru", "admin.order.approve"))
    replies, answers = await owner.cb(f"t:{approve_token}")
    assert replies == []
    assert alert_text(answers) == t.t("ru", "admin.delivery.quote_required")
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.PENDING_ADMIN_APPROVAL

    # Ручная цена доставки: невалидные значения не меняют шаг.
    replies, answers = await owner.cb(f"adm:order:quote:{order_id}")
    assert answers[0]["text"] is None
    prompt = for_chat(replies, OWNER_ID)[-1]
    assert prompt.text == t.t("ru", "admin.order.fee_prompt")
    assert callbacks(prompt.reply_markup) == [f"adm:order:view:{order_id}"]
    conversation = await get_conversation(clean_db, OWNER_ID)
    assert conversation.context["admin_state"]["step"] == "delivery_fee"

    for bad_fee in ("-5", "abc", "10.999", "NaN", "Infinity"):
        replies = await owner.text(bad_fee)
        error = for_chat(replies, OWNER_ID)[-1]
        assert error.text == t.t("ru", "admin.order.invalid_fee")
        assert callbacks(error.reply_markup) == [f"adm:order:view:{order_id}"]
        conversation = await get_conversation(clean_db, OWNER_ID)
        assert conversation.context["admin_state"]["step"] == "delivery_fee"

    replies = await owner.text("120.5")
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.order.fee_reason_prompt"
    )
    conversation = await get_conversation(clean_db, OWNER_ID)
    assert conversation.context["admin_state"] == {
        "step": "delivery_reason",
        "order_id": str(order_id),
        "version": order.version,
        "fee": "120.50",
    }

    # Пустая причина не принимается, шаг сохраняется.
    replies = await owner.text("   ")
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.order.invalid_reason"
    )
    conversation = await get_conversation(clean_db, OWNER_ID)
    assert conversation.context["admin_state"]["step"] == "delivery_reason"

    replies = await owner.text("Дорога")
    quoted_card = card_of(replies, OWNER_ID)
    order = await get_order(clean_db, order_id)
    assert order.delivery_pricing_status is DeliveryPricingStatus.ADMIN_QUOTE
    assert order.delivery_fee == Decimal("120.50")
    assert order.total == Decimal("230.50")
    assert order.delivery_fee_set_by_admin_id == owner_id
    assert order.delivery_quoted_at == FIXED_NOW
    assert order.delivery_fee_reason == "Дорога"
    conversation = await get_conversation(clean_db, OWNER_ID)
    assert "admin_state" not in conversation.context
    assert t.t(
        "ru",
        "review.delivery_fee",
    ) + ": " + format_money(Decimal("120.50"), "ru") in quoted_card.text
    assert t.t("ru", "admin.order.fee_reason", reason="Дорога") in quoted_card.text
    assert t.t(
        "ru", "admin.order.total", total=format_money(Decimal("230.50"), "ru")
    ) in quoted_card.text
    assert t.t("ru", "admin.order.fee_pending") not in quoted_card.text
    assert_callback_limits(quoted_card.reply_markup)

    audit = await get_audit(clean_db)
    quote_audit = order_audit(audit, order_id, "order.set_delivery_quote")
    assert len(quote_audit) == 1
    entry = quote_audit[0]
    assert entry.admin_user_id == owner_id
    assert entry.before is not None and entry.after is not None
    assert entry.before["delivery_fee"] is None
    assert entry.before["delivery_pricing_status"] == "pending_admin_quote"
    assert entry.after["delivery_fee"] == "120.50"
    assert entry.after["total"] == "230.50"
    assert entry.after["delivery_pricing_status"] == "admin_quote"
    assert entry.after["delivery_fee_reason"] == "Дорога"
    assert entry.after["reason"] == "Дорога"
    assert entry.request_id is not None and entry.request_id.startswith("update:")

    # Одобрение: финальные условия уходят клиенту, карточка меняется.
    approve_token = token_of(quoted_card.reply_markup, t.t("ru", "admin.order.approve"))
    replies, answers = await owner.cb(f"t:{approve_token}")
    assert answers[0]["text"] is None
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE
    assert order.approved_by_admin_id == owner_id
    assert order.approved_at == FIXED_NOW
    assert order.reservation_expires_at is not None
    assert order.reservation_expires_at > FIXED_NOW

    final_messages = for_chat(replies, client_chat)
    assert len(final_messages) == 1
    final_message = final_messages[0]
    assert_callback_limits(final_message.reply_markup)
    assert t.t("en", "final.title") in final_message.text
    assert order.public_number in final_message.text
    assert t.t("en", "admin.order.fulfillment.nasr_city") in final_message.text
    assert format_money(Decimal("110.00"), "en") in final_message.text
    assert format_money(Decimal("120.50"), "en") in final_message.text
    assert format_money(Decimal("230.50"), "en") in final_message.text
    assert set(buttons(final_message.reply_markup).values()) == {
        t.t("en", "final.accept"),
        t.t("en", "final.decline"),
    }
    accept_token = token_of(
        final_message.reply_markup, t.t("en", "final.accept")
    )
    decline_token = token_of(
        final_message.reply_markup, t.t("en", "final.decline")
    )

    owner_card = card_of(replies, OWNER_ID)
    owner_labels = set(buttons(owner_card.reply_markup).values())
    assert t.t("ru", "admin.order.revise") in owner_labels
    assert t.t("ru", "admin.order.approve") not in owner_labels

    # Повторная доставка того же уведомления не создаёт дублей.
    sent_before = len(messaging.sent)
    report = await OutboxDeliverer(
        clean_db.session_factory, messaging
    ).deliver_keys([f"order:{order_id}:final:v{order.version}"])
    assert report.sent == 0
    assert len(messaging.sent) == sent_before

    # Клиент принимает финальные условия.
    replies, answers = await client.cb(f"t:{accept_token}")
    assert answers[0]["text"] is None
    own = for_chat(replies, client_chat)
    assert own[0].text == t.t("en", "order.confirmed")
    assert own[0].reply_markup == main_reply_keyboard(t, "en")
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.CONFIRMED
    assert order.customer_responded_at == FIXED_NOW
    history = await get_history(clean_db, order_id)
    last = history[-1]
    assert last.from_status is OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE
    assert last.to_status is OrderStatus.CONFIRMED
    assert last.actor_type is ActorType.CUSTOMER
    client_conversation = await get_conversation(clean_db, client_chat)
    assert last.actor_customer_id == client_conversation.customer_id
    assert client_conversation.flow_state is FlowState.IDLE
    assert client_conversation.context == {}

    # Уведомления администраторам о решении клиента.
    expected_admin_text = t.t(
        "ru",
        "admin.order.customer_accepted",
        number=order.public_number,
        status=t.t("ru", "order.status.confirmed"),
    )
    for admin_chat in (OWNER_ID, ADMIN_CHAT_ID):
        admin_messages = for_chat(replies, admin_chat)
        assert [m.text for m in admin_messages] == [expected_admin_text]
        assert admin_messages[0].reply_markup is not None
    assert for_chat(replies, OPERATOR_CHAT_ID) == []

    # Повторное нажатие и устаревшая кнопка отказа → stale, статус не меняется.
    replies, answers = await client.cb(f"t:{accept_token}")
    assert replies == []
    assert alert_text(answers) == t.t("en", "error.stale_button")
    # Токен-кнопка, пересланная из чужого чата, не даёт прав.
    stranger = Driver(processor, messaging, CLIENT_BASE + 99)
    await stranger.onboard("en")
    replies, answers = await stranger.cb(f"t:{decline_token}")
    assert replies == []
    assert alert_text(answers) == t.t("en", "error.stale_button")
    replies, answers = await client.cb(f"t:{decline_token}")
    assert replies == []
    assert alert_text(answers) == t.t("en", "error.stale_button")
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.CONFIRMED
    # Карточка одобренного заказа больше не содержит кнопок одобрения.
    replies, answers = await owner.cb(f"adm:order:view:{order_id}")
    card_after = card_of(replies, OWNER_ID)
    after_labels = set(buttons(card_after.reply_markup).values())
    assert t.t("ru", "admin.order.approve") not in after_labels
    assert t.t("ru", "admin.order.revise") not in after_labels
    assert t.t("ru", "admin.order.advance.in_preparation") in after_labels
    audit = await get_audit(clean_db)
    assert len(order_audit(audit, order_id, "order.approve")) == 1
    assert owner_user.language_code == "ru"
    assert manager.is_active is True


# ---------- Самовывоз: отказ клиента, отклонение, «Пересмотреть», отмена ----------


async def test_pickup_order_decline_reject_revise_and_cancel(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    await seed_day(clean_db, TODAY)
    owner, owner_id, _owner_user = await owner_driver(
        clean_db, processor, messaging
    )

    # --- Заказ 1: одобрение самовывоза и отказ клиента ---
    chat1 = CLIENT_BASE + 11
    client1, order1_id, replies = await submit_order(
        clean_db, processor, messaging, chat1, kind="pickup"
    )
    order1 = await get_order(clean_db, order1_id)
    assert order1.fulfillment_type is FulfillmentType.PICKUP
    assert order1.delivery_pricing_status is DeliveryPricingStatus.PICKUP_FREE
    assert order1.total == Decimal("110.00")

    replies, _ = await owner.cb(f"adm:order:view:{order1_id}")
    card = card_of(replies, OWNER_ID)
    kb = buttons(card.reply_markup)
    assert t.t("ru", "admin.order.total", total=format_money(Decimal("110.00"), "ru")) in card.text
    assert kb.get(f"adm:order:quote:{order1_id}") is None
    assert kb.get(f"adm:order:delivery:{order1_id}") is None
    assert f"adm:order:setff:{order1_id}:pickup" not in kb
    approve_token = token_of(card.reply_markup, t.t("ru", "admin.order.approve"))

    replies, answers = await owner.cb(f"t:{approve_token}")
    assert answers[0]["text"] is None
    final_messages = for_chat(replies, chat1)
    assert len(final_messages) == 1
    assert t.t("en", "review.delivery_free") in final_messages[0].text
    assert t.t("en", "fulfillment.pickup") in final_messages[0].text
    decline_token = token_of(
        final_messages[0].reply_markup, t.t("en", "final.decline")
    )

    replies, answers = await client1.cb(f"t:{decline_token}")
    assert answers[0]["text"] is None
    order1 = await get_order(clean_db, order1_id)
    assert order1.status is OrderStatus.DECLINED_BY_CUSTOMER
    assert order1.customer_responded_at == FIXED_NOW
    own = for_chat(replies, chat1)
    assert own[0].text == t.t("en", "order.declined")
    assert own[0].reply_markup == main_reply_keyboard(t, "en")
    admin_notes = for_chat(replies, OWNER_ID)
    assert admin_notes[0].text == t.t(
        "ru",
        "admin.order.customer_declined",
        number=order1.public_number,
        status=t.t("ru", "order.status.declined_by_customer"),
    )
    conv1 = await get_conversation(clean_db, chat1)
    assert conv1.flow_state is FlowState.IDLE
    assert conv1.context == {}
    # Повторное нажатие кнопки отказа → stale.
    replies, answers = await client1.cb(f"t:{decline_token}")
    assert replies == []
    assert alert_text(answers) == t.t("en", "error.stale_button")

    # --- Заказ 2: отклонение администратором с обязательной причиной ---
    chat2 = CLIENT_BASE + 12
    _client2, order2_id, _ = await submit_order(
        clean_db, processor, messaging, chat2, kind="pickup"
    )
    replies, _ = await owner.cb(f"adm:order:view:{order2_id}")
    card2 = card_of(replies, OWNER_ID)
    reject_token = token_of(card2.reply_markup, t.t("ru", "admin.order.reject"))
    replies, answers = await owner.cb(f"t:{reject_token}")
    assert answers[0]["text"] is None
    prompt = for_chat(replies, OWNER_ID)[-1]
    assert prompt.text == t.t("ru", "admin.order.reject_prompt")
    assert callbacks(prompt.reply_markup) == [f"adm:order:view:{order2_id}"]
    conv = await get_conversation(clean_db, OWNER_ID)
    assert conv.context["admin_state"]["step"] == "reject_reason"
    order2 = await get_order(clean_db, order2_id)

    replies = await owner.text("x" * 501)
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.order.invalid_reason"
    )
    conv = await get_conversation(clean_db, OWNER_ID)
    assert conv.context["admin_state"]["step"] == "reject_reason"

    replies = await owner.text("Нет в наличии")
    order2 = await get_order(clean_db, order2_id)
    assert order2.status is OrderStatus.REJECTED
    client_texts = [m.text for m in for_chat(replies, chat2)]
    assert client_texts == [
        t.t(
            "en",
            "final.rejected",
            number=order2.public_number,
            reason="Нет в наличии",
        )
    ]
    conv2 = await get_conversation(clean_db, chat2)
    assert conv2.flow_state is FlowState.IDLE
    assert conv2.context == {}
    conv = await get_conversation(clean_db, OWNER_ID)
    assert "admin_state" not in conv.context
    audit = await get_audit(clean_db)
    reject_audit = order_audit(audit, order2_id, "order.reject")
    assert len(reject_audit) == 1
    assert reject_audit[0].admin_user_id == owner_id
    assert reject_audit[0].after is not None
    assert reject_audit[0].after["status"] == "rejected"
    assert reject_audit[0].after["reason"] == "Нет в наличии"
    assert order2.public_number in for_chat(replies, OWNER_ID)[-1].text

    # --- Заказ 3: «Пересмотреть», повторное одобрение и отмена ---
    chat3 = CLIENT_BASE + 13
    client3, order3_id, _ = await submit_order(
        clean_db, processor, messaging, chat3, kind="pickup"
    )
    replies, _ = await owner.cb(f"adm:order:view:{order3_id}")
    card3 = card_of(replies, OWNER_ID)
    approve3 = token_of(card3.reply_markup, t.t("ru", "admin.order.approve"))
    replies, _ = await owner.cb(f"t:{approve3}")
    old_final = for_chat(replies, chat3)
    assert len(old_final) == 1
    old_accept = token_of(old_final[0].reply_markup, t.t("en", "final.accept"))
    owner_card = card_of(replies, OWNER_ID)
    revise_token = token_of(
        owner_card.reply_markup, t.t("ru", "admin.order.revise")
    )
    version_before_revise = (await get_order(clean_db, order3_id)).version

    replies, answers = await owner.cb(f"t:{revise_token}")
    assert answers[0]["text"] is None
    order3 = await get_order(clean_db, order3_id)
    assert order3.status is OrderStatus.PENDING_ADMIN_APPROVAL
    assert order3.version > version_before_revise
    client_texts = [m.text for m in for_chat(replies, chat3)]
    assert client_texts == [
        t.t("en", "final.terms_updated", number=order3.public_number)
    ]
    audit = await get_audit(clean_db)
    revise_audit = order_audit(audit, order3_id, "order.revise")
    assert len(revise_audit) == 1
    assert revise_audit[0].before is not None and revise_audit[0].after is not None
    assert revise_audit[0].before["status"] == "awaiting_customer_acceptance"
    assert revise_audit[0].after["status"] == "pending_admin_approval"
    # Старые кнопки клиента аннулированы.
    replies, answers = await client3.cb(f"t:{old_accept}")
    assert replies == []
    assert alert_text(answers) == t.t("en", "error.stale_button")
    assert (await get_order(clean_db, order3_id)).status is OrderStatus.PENDING_ADMIN_APPROVAL

    # Свежая карточка снова даёт «Одобрить».
    replies, _ = await owner.cb(f"adm:order:view:{order3_id}")
    card3 = card_of(replies, OWNER_ID)
    approve3 = token_of(card3.reply_markup, t.t("ru", "admin.order.approve"))
    replies, _ = await owner.cb(f"t:{approve3}")
    client_final = for_chat(replies, chat3)
    assert len(client_final) == 1
    # Теперь отменяем заказ с причиной.
    owner_card = card_of(replies, OWNER_ID)
    cancel_token = token_of(owner_card.reply_markup, t.t("ru", "admin.order.cancel"))
    replies, answers = await owner.cb(f"t:{cancel_token}")
    assert answers[0]["text"] is None
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.order.cancel_prompt"
    )
    conv = await get_conversation(clean_db, OWNER_ID)
    assert conv.context["admin_state"]["step"] == "cancel_reason"

    replies = await owner.text("   ")
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.order.invalid_reason"
    )
    replies = await owner.text("Клиент попросил отменить")
    order3 = await get_order(clean_db, order3_id)
    assert order3.status is OrderStatus.CANCELLED
    client_texts = [m.text for m in for_chat(replies, chat3)]
    assert client_texts == [
        t.t(
            "en",
            "order.cancelled_by_admin",
            number=order3.public_number,
            reason="Клиент попросил отменить",
        )
    ]
    audit = await get_audit(clean_db)
    cancel_audit = order_audit(audit, order3_id, "order.cancel")
    assert len(cancel_audit) == 1
    assert cancel_audit[0].after is not None
    assert cancel_audit[0].after["status"] == "cancelled"
    assert cancel_audit[0].after["reason"] == "Клиент попросил отменить"
    conv3 = await get_conversation(clean_db, chat3)
    assert conv3.flow_state is FlowState.IDLE
    assert conv3.context == {}


# ---------- Смена доставки, заметки, роли, оплата и возврат ----------


async def test_delivery_change_operator_permissions_and_payments(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    await seed_day(clean_db, TODAY)

    owner, owner_id, owner_user = await owner_driver(clean_db, processor, messaging)
    await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=ADMIN_CHAT_ID,
        name="Manager",
        role="admin",
        language="ru",
    )
    operator = await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=OPERATOR_CHAT_ID,
        name="Operator",
        role="operator",
        language="en",
    )
    client_chat = CLIENT_BASE + 21
    client, order_id, _ = await submit_order(
        clean_db, processor, messaging, client_chat, kind="delivery"
    )
    order = await get_order(clean_db, order_id)
    version0 = order.version

    # Клавиатура смены способа получения/зоны.
    replies, answers = await owner.cb(f"adm:order:delivery:{order_id}")
    assert answers[0]["text"] is None
    delivery_msg = for_chat(replies, OWNER_ID)[-1]
    assert delivery_msg.text == t.t("ru", "admin.order.change_delivery_title")
    assert callbacks(delivery_msg.reply_markup) == [
        f"adm:order:setff:{order_id}:nasr",
        f"adm:order:setff:{order_id}:outside",
        f"adm:order:setff:{order_id}:pickup",
        f"adm:order:view:{order_id}",
    ]
    assert_callback_limits(delivery_msg.reply_markup)

    # Выбор той же зоны ничего не меняет.
    replies, answers = await owner.cb(f"adm:order:setff:{order_id}:nasr")
    assert replies == []
    assert alert_text(answers) == t.t("ru", "admin.order.nothing_to_change")
    replies, answers = await owner.cb(f"adm:order:setff:{order_id}:moon")
    assert replies == []
    assert alert_text(answers) == t.t("ru", "error.stale_button")

    # Смена зоны Nasr City → за пределами Nasr City с причиной.
    replies, answers = await owner.cb(f"adm:order:setff:{order_id}:outside")
    assert answers[0]["text"] is None
    prompt = for_chat(replies, OWNER_ID)[-1]
    assert prompt.text == t.t("ru", "admin.order.change_delivery_reason_prompt")
    assert callbacks(prompt.reply_markup) == [f"adm:order:view:{order_id}"]
    conv = await get_conversation(clean_db, OWNER_ID)
    state = conv.context["admin_state"]
    assert state["step"] == "delivery_change_reason"
    assert state["target"] == "outside_nasr_city"
    assert state["version"] == version0

    replies = await owner.text("   ")
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.order.invalid_reason"
    )
    replies = await owner.text("Дальний район")
    order = await get_order(clean_db, order_id)
    assert order.fulfillment_type is FulfillmentType.DELIVERY
    assert order.delivery_zone_name == "За пределами Nasr City"
    assert order.delivery_pricing_status is DeliveryPricingStatus.PENDING_ADMIN_QUOTE
    assert order.delivery_fee is None and order.total is None
    # Геолокация клиента сохраняется при смене зоны.
    assert order.delivery_lat == Decimal("30.013100")
    assert order.delivery_lng == Decimal("31.354700")
    assert order.version > version0
    zone_card = card_of(replies, OWNER_ID)
    assert t.t("ru", "admin.order.fee_pending") in zone_card.text
    assert t.t("ru", "admin.order.fulfillment.outside_nasr_city") in zone_card.text
    assert t.t(
        "ru", "admin.order.zone", zone="За пределами Nasr City"
    ) in zone_card.text

    audit = await get_audit(clean_db)
    change_audit = order_audit(audit, order_id, "order.change_delivery")
    assert len(change_audit) == 1
    assert change_audit[0].before is not None and change_audit[0].after is not None
    assert change_audit[0].before["delivery_zone_name"] == "Nasr City"
    assert change_audit[0].after["delivery_zone_name"] == "За пределами Nasr City"
    assert change_audit[0].after["reason"] == "Дальний район"

    # Назначаем цену доставки для новой зоны.
    replies, _ = await owner.cb(f"adm:order:quote:{order_id}")
    assert for_chat(replies, OWNER_ID)[-1].text == t.t("ru", "admin.order.fee_prompt")
    await owner.text("150")
    replies = await owner.text("Дорога за город")
    order = await get_order(clean_db, order_id)
    assert order.delivery_fee == Decimal("150.00")
    assert order.total == Decimal("260.00")

    # Смена на самовывоз: зона/координаты очищаются, прежние значения в аудите.
    replies, answers = await owner.cb(f"adm:order:setff:{order_id}:pickup")
    assert answers[0]["text"] is None
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.order.change_delivery_reason_prompt"
    )
    replies = await owner.text("Клиент заберёт сам")
    order = await get_order(clean_db, order_id)
    assert order.fulfillment_type is FulfillmentType.PICKUP
    assert order.delivery_zone_id is None and order.delivery_zone_name is None
    assert order.delivery_lat is None and order.delivery_lng is None
    assert order.delivery_pricing_status is DeliveryPricingStatus.PICKUP_FREE
    assert order.delivery_fee == Decimal("0.00")
    assert order.total == Decimal("110.00")
    assert order.delivery_fee_reason is None
    assert order.delivery_fee_set_by_admin_id is None
    assert order.delivery_quoted_at is None
    pickup_card = card_of(replies, OWNER_ID)
    assert t.t("ru", "admin.order.fulfillment.pickup") in pickup_card.text
    audit = await get_audit(clean_db)
    change_audit = order_audit(audit, order_id, "order.change_delivery")
    assert len(change_audit) == 2
    last_change = change_audit[1]
    assert last_change.before is not None and last_change.after is not None
    assert last_change.before["delivery_zone_name"] == "За пределами Nasr City"
    assert last_change.before["delivery_lat"] == "30.013100"
    assert last_change.before["delivery_lng"] == "31.354700"
    assert last_change.before["delivery_fee"] == "150.00"
    assert last_change.after["fulfillment_type"] == "pickup"
    assert last_change.after["delivery_zone_name"] is None
    assert last_change.after["delivery_lat"] is None
    assert last_change.after["delivery_lng"] is None
    assert last_change.after["reason"] == "Клиент заберёт сам"

    # Обратный переход pickup → delivery без новой геолокации запрещён.
    replies, answers = await owner.cb(f"adm:order:setff:{order_id}:nasr")
    assert replies == []
    assert alert_text(answers) == t.t(
        "ru", "admin.order.delivery_requires_location"
    )
    replies, answers = await owner.cb(f"adm:order:setff:{order_id}:pickup")
    assert replies == []
    assert alert_text(answers) == t.t("ru", "admin.order.nothing_to_change")
    replies, answers = await owner.cb(f"adm:order:quote:{order_id}")
    assert replies == []
    assert alert_text(answers) == t.t("ru", "error.stale_button")
    order = await get_order(clean_db, order_id)
    assert order.fulfillment_type is FulfillmentType.PICKUP

    # Заметка: валидация и отображение в карточке, версия не меняется.
    version_before_note = order.version
    replies, answers = await owner.cb(f"adm:order:note:{order_id}")
    assert answers[0]["text"] is None
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.order.note_prompt"
    )
    replies = await owner.text("   ")
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.order.invalid_note"
    )
    replies = await owner.text("Клиент просил позвонить")
    note_card = card_of(replies, OWNER_ID)
    assert t.t("ru", "admin.order.notes") in note_card.text
    assert "• Клиент просил позвонить" in note_card.text
    order = await get_order(clean_db, order_id)
    assert order.version == version_before_note
    notes = await get_notes(clean_db, order_id)
    assert [(n.body, n.author_admin_id) for n in notes] == [
        ("Клиент просил позвонить", owner_id)
    ]
    audit = await get_audit(clean_db)
    note_audit = order_audit(audit, order_id, "order.add_note")
    assert len(note_audit) == 1
    assert note_audit[0].after is not None
    assert note_audit[0].after["note"] == "Клиент просил позвонить"

    # «Взять в работу» назначает заказ на администратора (не на operator).
    takeover_token = token_of(
        note_card.reply_markup, t.t("ru", "admin.order.takeover")
    )
    replies, answers = await owner.cb(f"t:{takeover_token}")
    assert answers[0]["text"] is None
    order = await get_order(clean_db, order_id)
    assert order.assigned_admin_id == owner_id
    assert order.claimed_at == FIXED_NOW
    taken_card = card_of(replies, OWNER_ID)
    assert t.t(
        "ru", "admin.order.assigned", name=owner_user.display_name
    ) in taken_card.text
    audit = await get_audit(clean_db)
    assert len(order_audit(audit, order_id, "order.take")) == 1
    owner_approve_token = token_of(
        taken_card.reply_markup, t.t("ru", "admin.order.approve")
    )

    # Operator до назначения не видит заказ и не имеет прав на действия.
    operator_driver = Driver(processor, messaging, OPERATOR_CHAT_ID)
    await operator_driver.text("/admin")
    replies, answers = await operator_driver.cb("adm:orders")
    assert answers[0]["text"] is None
    assert for_chat(replies, OPERATOR_CHAT_ID)[-1].text == t.t(
        "en", "admin.order.list_empty"
    )
    replies, answers = await operator_driver.cb(f"adm:order:view:{order_id}")
    assert replies == []
    assert alert_text(answers) == t.t("en", "admin.access_denied")
    for forbidden in (
        f"adm:order:quote:{order_id}",
        f"adm:order:delivery:{order_id}",
        f"adm:order:note:{order_id}",
        f"adm:order:assign:{order_id}",
    ):
        replies, answers = await operator_driver.cb(forbidden)
        assert replies == []
        assert alert_text(answers) == t.t("en", "admin.access_denied")

    # Владелец открывает карточку и назначает заказ operator-у через UI.
    replies, answers = await owner.cb(f"adm:order:view:{order_id}")
    owner_card = card_of(replies, OWNER_ID)
    owner_kb = buttons(owner_card.reply_markup)
    assert owner_kb[f"adm:order:assign:{order_id}"] == t.t(
        "ru", "admin.order.reassign"
    )
    replies, answers = await owner.cb(f"adm:order:assign:{order_id}")
    assert answers[0]["text"] is None
    picker = for_chat(replies, OWNER_ID)[-1]
    assert picker.text == "\n".join(
        [
            t.t("ru", "admin.order.assign_title", number=order.public_number),
            t.t("ru", "admin.order.assigned", name=owner_user.display_name),
        ]
    )
    assert_callback_limits(picker.reply_markup)
    picker_kb = buttons(picker.reply_markup)
    operator_label = f"Operator — {t.t('ru', 'admin.role.operator')}"
    manager_label = f"Manager — {t.t('ru', 'admin.role.admin')}"
    assert set(picker_kb.values()) == {
        operator_label,
        manager_label,
        t.t("ru", "common.cancel"),
    }
    assert picker_kb[f"adm:order:view:{order_id}"] == t.t("ru", "common.cancel")
    operator_token = token_of(picker.reply_markup, operator_label)
    manager_token = token_of(picker.reply_markup, manager_label)
    replies, answers = await owner.cb(f"t:{operator_token}")
    assert answers[0]["text"] == t.t(
        "ru", "admin.order.assigned_done", name="Operator"
    )
    assert answers[0]["show_alert"] is False
    order = await get_order(clean_db, order_id)
    assert order.assigned_admin_id == operator.id
    assert order.claimed_at == FIXED_NOW
    order_after_assign = order.version
    assigned_card = card_of(replies, OWNER_ID)
    assert t.t("ru", "admin.order.assigned", name="Operator") in assigned_card.text
    assert t.t("ru", "admin.order.reassign") in buttons(
        assigned_card.reply_markup
    ).values()
    # Назначение подняло версию: кнопки одобрения из старой карточки устарели,
    # поэтому одобрение дальше идёт по свежему токену из новой карточки.
    owner_approve_token = token_of(
        assigned_card.reply_markup, t.t("ru", "admin.order.approve")
    )
    # Operator получил уведомление с карточкой заказа на своём языке.
    operator_notice = for_chat(replies, OPERATOR_CHAT_ID)
    assert len(operator_notice) == 1
    assert operator_notice[0].text.startswith(
        t.t("en", "admin.order.assigned_to_you", number=order.public_number)
        + "\n\n"
        + t.t("en", "admin.order.card_title", number=order.public_number)
    )
    assert t.t("en", "admin.order.assigned", name="Operator") in operator_notice[0].text
    assert t.t("en", "admin.order.refresh") in buttons(
        operator_notice[0].reply_markup
    ).values()
    audit = await get_audit(clean_db)
    assign_audit = order_audit(audit, order_id, "order.assign")
    assert len(assign_audit) == 1
    assert assign_audit[0].admin_user_id == owner_id
    assert assign_audit[0].before is not None and assign_audit[0].after is not None
    assert assign_audit[0].before["assigned_admin_id"] == str(owner_id)
    assert assign_audit[0].after["assigned_admin_id"] == str(operator.id)
    assert assign_audit[0].after["assignee_name"] == "Operator"

    # Второй токен из того же экрана выбора устарел после назначения.
    replies, answers = await owner.cb(f"t:{manager_token}")
    assert replies == []
    assert alert_text(answers) == t.t("ru", "error.stale_button")
    order = await get_order(clean_db, order_id)
    assert order.assigned_admin_id == operator.id
    assert order.version == order_after_assign

    replies, answers = await operator_driver.cb("adm:orders")
    list_message = for_chat(replies, OPERATOR_CHAT_ID)[-1]
    assert list_message.text == t.t("en", "admin.order.list_title")
    assert f"adm:order:view:{order_id}" in callbacks(list_message.reply_markup)

    replies, answers = await operator_driver.cb(f"adm:order:view:{order_id}")
    assert answers[0]["text"] is None
    op_card = card_of(replies, OPERATOR_CHAT_ID)
    op_kb = buttons(op_card.reply_markup)
    assert_callback_limits(op_card.reply_markup)
    op_labels = set(op_kb.values())
    for forbidden_label in (
        "admin.order.approve",
        "admin.order.reject",
        "admin.order.revise",
        "admin.order.cancel",
        "admin.order.mark_paid",
        "admin.order.refund",
        "admin.delivery.set_fee",
        "admin.order.change_delivery",
        "admin.order.assign",
        "admin.order.reassign",
        "admin.order.takeover",
    ):
        assert t.t("en", forbidden_label) not in op_labels
    assert op_kb[f"adm:order:note:{order_id}"] == t.t("en", "admin.order.note")
    assert t.t("en", "admin.order.refresh") in op_labels
    assert all(not data.startswith("t:") for data in op_kb)

    # Operator не может воспользоваться токеном, выданным владельцу.
    replies, answers = await operator_driver.cb(f"t:{owner_approve_token}")
    assert replies == []
    assert alert_text(answers) == t.t("en", "error.stale_button")
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.PENDING_ADMIN_APPROVAL
    assert order.version == order_after_assign

    # Владелец одобряет самовывоз, клиент принимает.
    replies, answers = await owner.cb(f"t:{owner_approve_token}")
    assert answers[0]["text"] is None
    assert (await get_order(clean_db, order_id)).status is (
        OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE
    )
    client_final = for_chat(replies, client_chat)
    assert len(client_final) == 1
    accept_token = token_of(
        client_final[0].reply_markup, t.t("en", "final.accept")
    )
    replies, answers = await client.cb(f"t:{accept_token}")
    assert answers[0]["text"] is None
    assert (await get_order(clean_db, order_id)).status is OrderStatus.CONFIRMED

    # Operator ведёт статусы назначенного заказа: подготовка → готов → выдан.
    replies, answers = await operator_driver.cb(f"adm:order:view:{order_id}")
    op_card = card_of(replies, OPERATOR_CHAT_ID)
    for step_key, target_status, next_key in (
        (
            "admin.order.advance.in_preparation",
            OrderStatus.IN_PREPARATION,
            "admin.order.advance.ready",
        ),
        (
            "admin.order.advance.ready",
            OrderStatus.READY,
            "admin.order.advance.completed_pickup",
        ),
    ):
        token = token_of(op_card.reply_markup, t.t("en", step_key))
        replies, answers = await operator_driver.cb(f"t:{token}")
        assert answers[0]["text"] is None
        order = await get_order(clean_db, order_id)
        assert order.status is target_status
        op_card = card_of(replies, OPERATOR_CHAT_ID)
        client_status_messages = [m.text for m in for_chat(replies, client_chat)]
        assert client_status_messages == [
            t.t(
                "en",
                "order.status_changed",
                number=order.public_number,
                status=t.t("en", f"order.status.{target_status.value}"),
            )
        ]
        assert token_of(op_card.reply_markup, t.t("en", next_key))

    # После ready → completed (самовывоз); оплата всё ещё не отмечена.
    completed_token = token_of(
        op_card.reply_markup, t.t("en", "admin.order.advance.completed_pickup")
    )
    replies, answers = await operator_driver.cb(f"t:{completed_token}")
    assert answers[0]["text"] is None
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.COMPLETED
    assert order.payment_status is PaymentStatus.UNPAID
    history = await get_history(clean_db, order_id)
    assert [row.to_status for row in history][-5:] == [
        OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
        OrderStatus.CONFIRMED,
        OrderStatus.IN_PREPARATION,
        OrderStatus.READY,
        OrderStatus.COMPLETED,
    ]
    assert history[-1].actor_admin_id == operator.id
    op_card = card_of(replies, OPERATOR_CHAT_ID)
    op_labels = set(buttons(op_card.reply_markup).values())
    assert t.t("en", "admin.order.mark_paid") not in op_labels
    assert t.t("en", "admin.order.refund") not in op_labels

    # Владелец отмечает оплату наличными и оформляет возврат.
    replies, answers = await owner.cb(f"adm:order:view:{order_id}")
    paid_card = card_of(replies, OWNER_ID)
    mark_paid_token = token_of(
        paid_card.reply_markup, t.t("ru", "admin.order.mark_paid")
    )
    replies, answers = await owner.cb(f"t:{mark_paid_token}")
    assert answers[0]["text"] is None
    order = await get_order(clean_db, order_id)
    assert order.payment_status is PaymentStatus.PAID
    assert order.status is OrderStatus.COMPLETED
    payments = await get_payment_history(clean_db, order_id)
    assert len(payments) == 1
    assert payments[0].from_status is PaymentStatus.UNPAID
    assert payments[0].to_status is PaymentStatus.PAID
    assert payments[0].amount == Decimal("110.00")
    assert payments[0].actor_admin_id == owner_id
    assert payments[0].reason == "cash_received"
    paid_card = card_of(replies, OWNER_ID)
    paid_labels = set(buttons(paid_card.reply_markup).values())
    assert t.t("ru", "admin.order.mark_paid") not in paid_labels
    assert t.t("ru", "admin.order.refund") in paid_labels
    assert t.t(
        "ru",
        "admin.order.payment",
        status=t.t("ru", "payment.paid"),
    ) in paid_card.text

    refund_token = token_of(paid_card.reply_markup, t.t("ru", "admin.order.refund"))
    replies, answers = await owner.cb(f"t:{refund_token}")
    assert answers[0]["text"] is None
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.order.refund_prompt"
    )
    conv = await get_conversation(clean_db, OWNER_ID)
    assert conv.context["admin_state"]["step"] == "refund_reason"
    replies = await owner.text("Клиент вернул наличные")
    order = await get_order(clean_db, order_id)
    assert order.payment_status is PaymentStatus.REFUNDED
    payments = await get_payment_history(clean_db, order_id)
    assert len(payments) == 2
    assert payments[1].from_status is PaymentStatus.PAID
    assert payments[1].to_status is PaymentStatus.REFUNDED
    assert payments[1].amount == Decimal("110.00")
    assert payments[1].actor_admin_id == owner_id
    assert payments[1].reason == "Клиент вернул наличные"
    refunded_card = card_of(replies, OWNER_ID)
    refunded_labels = set(buttons(refunded_card.reply_markup).values())
    assert t.t("ru", "admin.order.refund") not in refunded_labels
    assert t.t("ru", "admin.order.mark_paid") not in refunded_labels
    assert t.t(
        "ru", "admin.order.payment", status=t.t("ru", "payment.refunded")
    ) in refunded_card.text
    audit = await get_audit(clean_db)
    assert len(order_audit(audit, order_id, "order.mark_paid")) == 1
    refund_audit = order_audit(audit, order_id, "order.refund")
    assert len(refund_audit) == 1
    assert refund_audit[0].after is not None
    assert refund_audit[0].after["payment_status"] == "refunded"
    assert refund_audit[0].after["reason"] == "Клиент вернул наличные"
    advance_audit = order_audit(audit, order_id, "order.advance_status")
    assert len(advance_audit) == 3
    assert [a.after["target"] for a in advance_audit] == [
        "in_preparation",
        "ready",
        "completed",
    ]
    # Все записи аудита привязаны к заказу и содержат инициатора.
    for entry in order_audit(audit, order_id):
        assert entry.entity_type == "order"
        assert entry.entity_id == str(order_id)
        assert entry.admin_user_id in {owner_id, operator.id}
        assert entry.request_id is not None and entry.request_id.startswith("update:")


# ---------- Правила оплаты, версии и истечение срока ----------


async def test_payment_rules_stale_version_and_expiry(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    await seed_day(clean_db, TODAY)

    owner, owner_id, _owner_user = await owner_driver(
        clean_db, processor, messaging
    )
    await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=ADMIN_CHAT_ID,
        name="Manager",
        role="admin",
        language="ru",
    )
    manager_driver = Driver(processor, messaging, ADMIN_CHAT_ID)
    await manager_driver.text("/admin")

    # --- Заказ A: конкурентное одобрение по одной версии и оплата ---
    chat_a = CLIENT_BASE + 31
    client_a, order_a_id, _ = await submit_order(
        clean_db, processor, messaging, chat_a, kind="pickup"
    )
    replies, _ = await owner.cb(f"adm:order:view:{order_a_id}")
    owner_card = card_of(replies, OWNER_ID)
    replies, _ = await manager_driver.cb(f"adm:order:view:{order_a_id}")
    manager_card = card_of(replies, ADMIN_CHAT_ID)
    owner_approve = token_of(
        owner_card.reply_markup, t.t("ru", "admin.order.approve")
    )
    manager_approve = token_of(
        manager_card.reply_markup, t.t("ru", "admin.order.approve")
    )
    assert owner_approve != manager_approve
    version_before = (await get_order(clean_db, order_a_id)).version

    replies, answers = await owner.cb(f"t:{owner_approve}")
    assert answers[0]["text"] is None
    order_a = await get_order(clean_db, order_a_id)
    assert order_a.status is OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE
    assert order_a.version > version_before
    client_final = for_chat(replies, chat_a)
    assert len(client_final) == 1
    assert t.t("en", "final.title") in client_final[0].text
    accept_token = token_of(
        client_final[0].reply_markup, t.t("en", "final.accept")
    )
    # Второй администратор нажимает кнопку той же версии → stale.
    manager_replies, answers = await manager_driver.cb(f"t:{manager_approve}")
    assert manager_replies == []
    assert alert_text(answers) == t.t("ru", "error.stale_button")
    order_a = await get_order(clean_db, order_a_id)
    assert order_a.status is OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE
    assert order_a.approved_by_admin_id == owner_id
    assert order_a.version > version_before

    replies, answers = await client_a.cb(f"t:{accept_token}")
    assert answers[0]["text"] is None
    order_a = await get_order(clean_db, order_a_id)
    assert order_a.status is OrderStatus.CONFIRMED

    # Оплата/возврат до готовности заказа запрещены.
    async with clean_db.session_factory() as session:
        service = OrderAdminService(session, clock=clock)
        with pytest.raises(OrderAdminError) as paid_error:
            await service.mark_paid(
                actor_admin_id=owner_id, order_id=order_a_id
            )
        assert paid_error.value.code == ORDER_PAID_TOO_EARLY
        with pytest.raises(OrderAdminError) as refund_error:
            await service.refund(
                actor_admin_id=owner_id,
                order_id=order_a_id,
                reason="Возврат",
            )
        assert refund_error.value.code == ORDER_NOT_PAID
        await session.rollback()

    # Ведём заказ до ready и оплачиваем, затем проверяем повторные попытки.
    replies, _ = await owner.cb(f"adm:order:view:{order_a_id}")
    card = card_of(replies, OWNER_ID)
    for step_key in (
        "admin.order.advance.in_preparation",
        "admin.order.advance.ready",
        "admin.order.advance.completed_pickup",
    ):
        token = token_of(card.reply_markup, t.t("ru", step_key))
        # Повторная отрисовка после каждого шага не нужна: в карточке только
        # один доступный advance-переход для текущего статуса.
        replies, answers = await owner.cb(f"t:{token}")
        assert answers[0]["text"] is None
        card = card_of(replies, OWNER_ID)
    order_a = await get_order(clean_db, order_a_id)
    assert order_a.status is OrderStatus.COMPLETED

    mark_paid_token = token_of(
        card.reply_markup, t.t("ru", "admin.order.mark_paid")
    )
    replies, answers = await owner.cb(f"t:{mark_paid_token}")
    assert answers[0]["text"] is None
    order_a = await get_order(clean_db, order_a_id)
    assert order_a.payment_status is PaymentStatus.PAID

    async with clean_db.session_factory() as session:
        service = OrderAdminService(session, clock=clock)
        with pytest.raises(OrderAdminError) as again_error:
            await service.mark_paid(
                actor_admin_id=owner_id,
                order_id=order_a_id,
                expected_version=order_a.version,
            )
        assert again_error.value.code == ORDER_ALREADY_PAID
        await session.rollback()

    card = card_of(replies, OWNER_ID)
    refund_token = token_of(card.reply_markup, t.t("ru", "admin.order.refund"))
    replies, _ = await owner.cb(f"t:{refund_token}")
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.order.refund_prompt"
    )
    replies = await owner.text("Возврат после жалобы")
    order_a = await get_order(clean_db, order_a_id)
    assert order_a.payment_status is PaymentStatus.REFUNDED
    payments = await get_payment_history(clean_db, order_a_id)
    assert [p.to_status for p in payments] == [
        PaymentStatus.PAID,
        PaymentStatus.REFUNDED,
    ]

    async with clean_db.session_factory() as session:
        service = OrderAdminService(session, clock=clock)
        with pytest.raises(OrderAdminError) as refund_again:
            await service.refund(
                actor_admin_id=owner_id,
                order_id=order_a_id,
                reason="Ещё раз",
                expected_version=order_a.version,
            )
        assert refund_again.value.code == ORDER_STALE
        with pytest.raises(OrderAdminError) as paid_again:
            await service.mark_paid(
                actor_admin_id=owner_id,
                order_id=order_a_id,
                expected_version=order_a.version,
            )
        assert paid_again.value.code == ORDER_STALE
        await session.rollback()

    # --- Заказ B: истечение срока ожидания ---
    chat_b = CLIENT_BASE + 32
    _client_b, order_b_id, _ = await submit_order(
        clean_db, processor, messaging, chat_b, kind="delivery"
    )
    replies, _ = await owner.cb(f"adm:order:view:{order_b_id}")
    old_card = card_of(replies, OWNER_ID)
    old_approve = token_of(old_card.reply_markup, t.t("ru", "admin.order.approve"))
    order_b = await get_order(clean_db, order_b_id)
    assert order_b.reservation_expires_at is not None
    assert order_b.status is OrderStatus.PENDING_ADMIN_APPROVAL

    clock.now = order_b.reservation_expires_at + timedelta(seconds=1)
    replies, answers = await owner.cb("adm:orders")
    assert answers[0]["text"] is None
    order_b = await get_order(clean_db, order_b_id)
    assert order_b.status is OrderStatus.EXPIRED
    history = await get_history(clean_db, order_b_id)
    assert history[-1].to_status is OrderStatus.EXPIRED
    assert history[-1].actor_type is ActorType.SYSTEM
    assert history[-1].reason == "reservation_expired"

    # Старая кнопка одобрения после истечения срока недействительна.
    replies, answers = await owner.cb(f"t:{old_approve}")
    assert replies == []
    assert alert_text(answers) == t.t("ru", "error.stale_button")

    replies, answers = await owner.cb(f"adm:order:view:{order_b_id}")
    expired_card = card_of(replies, OWNER_ID)
    assert t.t("ru", "order.status.expired") in expired_card.text
    assert t.t("ru", "admin.order.approve") not in set(
        buttons(expired_card.reply_markup).values()
    )
    assert all(
        not data.startswith("t:") for data in buttons(expired_card.reply_markup)
    )

    async with clean_db.session_factory() as session:
        service = OrderAdminService(session, clock=clock)
        with pytest.raises(OrderAdminError) as expired_error:
            await service.approve(
                actor_admin_id=owner_id,
                order_id=order_b_id,
                expected_version=order_b.version,
            )
        assert expired_error.value.code == ORDER_EXPIRED
        with pytest.raises(OrderAdminError) as stale_error:
            await service.approve(
                actor_admin_id=owner_id,
                order_id=order_b_id,
                expected_version=order_b.version - 1,
            )
        assert stale_error.value.code == ORDER_STALE
        await session.rollback()

    # Роли и права: owner — owner, manager — admin.
    manager = await get_admin(clean_db, ADMIN_CHAT_ID)
    assert manager is not None and manager[1] == RoleCode.ADMIN.value
    assert (await product_ids(clean_db))["samosa_beef"]


async def test_assign_order_service_rules_and_empty_picker(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    await seed_day(clean_db, TODAY)
    owner, owner_id, _ = await owner_driver(clean_db, processor, messaging)
    _, order_id, _ = await submit_order(
        clean_db, processor, messaging, CLIENT_BASE + 41, kind="pickup"
    )

    # Единственный администратор (owner): других исполнителей нет,
    # себя можно взять кнопкой «Взять в работу».
    replies, answers = await owner.cb(f"adm:order:assign:{order_id}")
    assert replies == []
    assert alert_text(answers) == t.t("ru", "admin.order.assign_empty")

    manager = await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=ADMIN_CHAT_ID,
        name="Manager",
        role="admin",
        language="ru",
    )
    operator = await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=OPERATOR_CHAT_ID,
        name="Operator",
        role="operator",
        language="en",
    )

    async with clean_db.session_factory() as session:
        await AdminService(session, clock=clock).set_active(
            actor_admin_id=owner_id,
            target_admin_id=manager.id,
            active=False,
            request_id="test:deactivate",
        )
        await session.commit()

    async with clean_db.session_factory() as session:
        service = OrderAdminService(session, clock=clock)
        order = await get_order(clean_db, order_id)
        # Operator не может назначать (нет orders.assign).
        with pytest.raises(OrderAdminError) as forbidden:
            await service.assign_order(
                actor_admin_id=operator.id,
                order_id=order_id,
                assignee_admin_id=operator.id,
            )
        assert forbidden.value.code == ORDER_FORBIDDEN
        # Деактивированный администратор — не исполнитель.
        with pytest.raises(OrderAdminError) as unavailable:
            await service.assign_order(
                actor_admin_id=owner_id,
                order_id=order_id,
                assignee_admin_id=manager.id,
            )
        assert unavailable.value.code == ORDER_ASSIGNEE_UNAVAILABLE
        # Активный operator назначается; повторное назначение идемпотентно.
        first = await service.assign_order(
            actor_admin_id=owner_id,
            order_id=order_id,
            assignee_admin_id=operator.id,
            expected_version=order.version,
            request_id="test:assign",
        )
        assert first.changed is True
        assert first.role_code == "operator"
        version_after = first.order.version
        second = await service.assign_order(
            actor_admin_id=owner_id,
            order_id=order_id,
            assignee_admin_id=operator.id,
            expected_version=version_after,
        )
        assert second.changed is False
        assert second.order.version == version_after
        await session.commit()

    order = await get_order(clean_db, order_id)
    assert order.assigned_admin_id == operator.id
    assert order.version == version_after
    audit = await get_audit(clean_db)
    assign_audit = order_audit(audit, order_id, "order.assign")
    assert len(assign_audit) == 1
    assert assign_audit[0].request_id == "test:assign"

    # В списке кандидатов только активные администраторы с доступом к заказам.
    async with clean_db.session_factory() as session:
        service = OrderAdminService(session, clock=clock)
        options = await service.list_assignees(actor_admin_id=owner_id)
        assert {(o.admin_id, o.role_code) for o in options} == {
            (owner_id, "owner"),
            (operator.id, "operator"),
        }
        with pytest.raises(OrderAdminError) as op_list:
            await service.list_assignees(actor_admin_id=operator.id)
        assert op_list.value.code == ORDER_FORBIDDEN


async def test_admin_ordering_as_customer_can_accept_own_order(
    clean_db: Database,
) -> None:
    """Один Telegram-пользователь может быть и админом, и клиентом.

    Кнопка принятия финальных условий в его клиентском заказе должна
    обрабатываться как клиентская, а не сгорать в админском токен-обработчике.
    """
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    await seed_day(clean_db, TODAY)

    owner, _owner_id, _owner_user = await owner_driver(clean_db, processor, messaging)
    # Тот же чат оформляет заказ как клиент (owner остаётся администратором).
    await owner.onboard("en")
    await owner.cb("menu:order")
    await owner.cb("cat:add:samosa_beef")
    await owner.cb("cart:checkout")
    await owner.cb(f"cal:pick:{TODAY.isoformat()}")
    await owner.cb("ff:pickup")
    contact_replies = await owner.contact("+201001234567")
    assert t.t("en", "review.title") in contact_replies[-1].text
    conversation = await get_conversation(clean_db, OWNER_ID)
    order_id = uuid.UUID(str(conversation.context["draft_order_id"]))
    replies, answers = await owner.cb("review:submit")
    assert answers[0]["text"] is None
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.PENDING_ADMIN_APPROVAL

    approve_token: str | None = None
    for message in for_chat(replies, OWNER_ID):
        if message.reply_markup is None:
            continue
        try:
            approve_token = token_of(
                message.reply_markup, t.t("ru", "admin.order.approve")
            )
            break
        except AssertionError:
            continue
    assert approve_token is not None
    replies, answers = await owner.cb(f"t:{approve_token}")
    assert answers[0]["text"] is None
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE

    accept_token: str | None = None
    for message in for_chat(replies, OWNER_ID):
        if message.reply_markup is None:
            continue
        if t.t("en", "final.accept") in buttons(message.reply_markup).values():
            accept_token = token_of(
                message.reply_markup, t.t("en", "final.accept")
            )
            break
    assert accept_token is not None
    replies, answers = await owner.cb(f"t:{accept_token}")
    assert answers[0]["text"] is None
    assert any(
        message.text == t.t("en", "order.confirmed")
        for message in for_chat(replies, OWNER_ID)
    )
    order = await get_order(clean_db, order_id)
    assert order.status is OrderStatus.CONFIRMED
    conversation = await get_conversation(clean_db, OWNER_ID)
    assert conversation.flow_state is FlowState.IDLE
    assert conversation.context == {}
