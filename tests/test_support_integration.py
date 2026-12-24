"""Интеграционные тесты поддержки: тикеты, human takeover и relay-ответы.

Проверяют сценарии T7/T8 из ``docs/04``: администратор отвечает в тикете, и
клиент получает сообщение от имени бота с автором/тикетом в БД и без дублей;
клиент со старой inline-кнопкой в human-режиме получает только alert.
Также: уведомления администраторам, гонка «Взять диалог», конфликт сессий
ответа, «Отмена ответа», «Вернуть боту», закрытие/переоткрытие тикета,
видимость только назначенных тикетов для operator и аудит.

Запускаются только при заданном ``TEST_DATABASE_URL``.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from itertools import count
from typing import Any

import pytest
from aiogram.types import Update
from sqlalchemy import select, text, update

from app.channels.base import OutboundMessage, SentMessage
from app.channels.telegram.client import TelegramAPIError
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.webhook import WebhookProcessor
from app.db.models.admins import (
    AdminAuditLog,
    AdminReplySession,
    AdminUser,
)
from app.db.models.conversations import (
    Conversation,
    ConversationMessage,
    SenderType,
)
from app.db.models.ordering import SupportTicket, SupportTicketStatus
from app.db.repositories.admin_users import AdminUserRepository
from app.db.session import Database
from app.domain.conversations.states import FlowState, HandlingMode
from app.i18n.translator import get_translator
from app.services.admins import AdminService
from app.services.support import SupportError, SupportService

TEST_BOT_ID = 123456789
OWNER_ID = 900000011
ADMIN_CHAT_ID = 900000012
OPERATOR_CHAT_ID = 900000013
CLIENT_BASE = 9200
FIXED_NOW = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)
UPDATE_IDS = count(40_000, 1000)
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
    "admin_reply_sessions",
    "support_tickets",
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
        self.blocked_chats: set[int] = set()
        self._next_id = 1000
        self.deleted: list[tuple[int, int]] = []

    async def send_text(self, message: OutboundMessage) -> SentMessage:
        if message.chat_id in self.blocked_chats:
            raise TelegramAPIError("sendMessage", 403, "Forbidden: bot was blocked")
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
    chat_id: int,
    message_id: int = 10,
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
                "username": "tester",
            },
            "location": {"latitude": latitude, "longitude": longitude},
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
        self, latitude: float, longitude: float
    ) -> list[OutboundMessage]:
        self.message_id += 1
        before = len(self.messaging.sent)
        await self.processor.process(
            Update.model_validate(
                location_update(
                    self._next_update(),
                    latitude=latitude,
                    longitude=longitude,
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
) -> tuple[Driver, AdminUser]:
    driver = Driver(processor, messaging, OWNER_ID)
    replies = await driver.text("/admin")
    assert for_chat(replies, OWNER_ID)
    owner = await get_admin(db, OWNER_ID)
    assert owner is not None
    return driver, owner[0]


async def get_conversation(db: Database, chat_id: int) -> Conversation:
    async with db.session_factory() as session:
        return (
            await session.execute(
                select(Conversation).where(
                    Conversation.external_chat_id == chat_id
                )
            )
        ).scalar_one()


async def get_ticket(db: Database, ticket_id: uuid.UUID) -> SupportTicket:
    async with db.session_factory() as session:
        ticket = await session.get(SupportTicket, ticket_id)
        assert ticket is not None
        return ticket


async def open_support(
    driver: Driver, db: Database, *, via_callback: bool = True
) -> SupportTicket:
    if via_callback:
        await driver.cb("menu:support")
    else:
        await driver.text("/support")
    conversation = await get_conversation(db, driver.chat_id)
    async with db.session_factory() as session:
        ticket = (
            await session.execute(
                select(SupportTicket)
                .where(
                    SupportTicket.conversation_id == conversation.id,
                    SupportTicket.status != SupportTicketStatus.CLOSED,
                )
                .order_by(SupportTicket.created_at.desc())
            )
        ).scalars().first()
        assert ticket is not None
        return ticket


async def audit_actions(db: Database) -> list[str]:
    async with db.session_factory() as session:
        rows = (
            await session.execute(
                select(AdminAuditLog)
                .where(AdminAuditLog.entity_type == "support_ticket")
                .order_by(AdminAuditLog.id)
            )
        ).scalars().all()
        return [row.action for row in rows]


# ---------- T7/T8: human takeover и relay-ответ ----------


async def test_support_ticket_human_mode_and_t8(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    owner, owner_row = await owner_driver(clean_db, processor, messaging)
    admin_user = await create_admin(
        clean_db,
        owner_id=owner_row.id,
        telegram_user_id=ADMIN_CHAT_ID,
        name="Second",
        role="admin",
        language="en",
    )
    assert admin_user.is_active

    client = Driver(processor, messaging, CLIENT_BASE + 1)
    await client.onboard("en")
    replies, answers = await client.cb("menu:support")
    assert answers[-1]["text"] is None
    own = for_chat(replies, client.chat_id)
    assert len(own) == 1
    ticket = await open_support(client, clean_db)
    assert own[0].text == t.t(
        "en", "support.ticket_opened", number=ticket.public_number
    )
    # Уведомления получили Owner (на ru) и Admin (на en) со своими ID/именами.
    assert for_chat(replies, OWNER_ID)
    assert for_chat(replies, ADMIN_CHAT_ID)
    assert ticket.public_number in for_chat(replies, OWNER_ID)[0].text
    assert ticket.public_number in for_chat(replies, ADMIN_CHAT_ID)[0].text
    assert "adm:ticket:view:" + str(ticket.id) in callbacks(
        for_chat(replies, OWNER_ID)[0].reply_markup
    )

    conversation = await get_conversation(clean_db, client.chat_id)
    assert conversation.handling_mode is HandlingMode.HUMAN
    assert conversation.flow_state is FlowState.SUPPORT
    assert conversation.handling_by_admin_id is None
    assert ticket.status is SupportTicketStatus.OPEN
    assert ticket.assigned_admin_id is None

    # T8: текст клиента в human не получает автоответа, но уходит админам.
    before_client = len(for_chat(messaging.sent, client.chat_id))
    replies = await client.text("Where is my order?")
    assert len(for_chat(messaging.sent, client.chat_id)) == before_client
    owner_notes = for_chat(replies, OWNER_ID)
    assert len(owner_notes) == 1
    assert ticket.public_number in owner_notes[0].text
    assert "Where is my order?" in owner_notes[0].text
    assert len(for_chat(replies, ADMIN_CHAT_ID)) == 1
    # Повторное нажатие «Нужен человек» не создаёт второй тикет и не шлёт шум.
    replies, answers = await client.cb("menu:support")
    assert for_chat(replies, OWNER_ID) == []
    async with clean_db.session_factory() as session:
        tickets = list(
            (
                await session.execute(
                    select(SupportTicket).where(
                        SupportTicket.conversation_id == conversation.id
                    )
                )
            ).scalars()
        )
    assert len(tickets) == 1

    # T8: старая inline-кнопка в human — только alert, без автоответа.
    before_client = len(for_chat(messaging.sent, client.chat_id))
    replies, answers = await client.cb("menu:order")
    assert replies == []
    assert answers[-1]["text"] == t.t("en", "support.human_mode")
    assert answers[-1]["show_alert"] is True
    assert len(for_chat(messaging.sent, client.chat_id)) == before_client
    # Геолокация в human тоже только пересылается админам.
    replies = await client.location(30.0, 31.0)
    assert len(for_chat(messaging.sent, client.chat_id)) == before_client
    assert for_chat(replies, OWNER_ID)

    async with clean_db.session_factory() as session:
        incoming = list(
            (
                await session.execute(
                    select(ConversationMessage)
                    .where(ConversationMessage.ticket_id == ticket.id)
                    .order_by(ConversationMessage.created_at)
                )
            ).scalars()
        )
    assert [row.sender_type for row in incoming] == [
        SenderType.CUSTOMER,
        SenderType.CUSTOMER,
    ]
    assert incoming[0].text_content == "Where is my order?"
    assert incoming[1].text_content is None


async def test_admin_takeover_reply_and_followup(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    owner, owner_row = await owner_driver(clean_db, processor, messaging)
    client = Driver(processor, messaging, CLIENT_BASE + 2)
    await client.onboard("en")
    await client.cb("menu:support")
    ticket = await open_support(client, clean_db)
    await client.text("Hello? I need help")

    # Владелец берёт диалог.
    replies, answers = await owner.cb(f"adm:ticket:takeover:{ticket.id}")
    assert answers[-1]["text"] == t.t(
        "ru", "admin.tickets.taken", number=ticket.public_number
    )
    own = for_chat(replies, OWNER_ID)
    assert own and ticket.public_number in own[-1].text
    refreshed = await get_ticket(clean_db, ticket.id)
    assert refreshed.assigned_admin_id == owner_row.id
    assert refreshed.status is SupportTicketStatus.ASSIGNED
    conversation = await get_conversation(clean_db, client.chat_id)
    assert conversation.handling_by_admin_id == owner_row.id

    # «Ответить» → подсказка, состояние формы и активная сессия ответа.
    replies, answers = await owner.cb(f"adm:ticket:reply:{ticket.id}")
    assert answers[-1]["text"] is None
    assert for_chat(replies, OWNER_ID)[-1].text == t.t(
        "ru", "admin.tickets.reply_prompt", number=ticket.public_number
    )
    async with clean_db.session_factory() as session:
        session_row = await session.get(AdminReplySession, owner_row.id)
        assert session_row is not None
        assert session_row.ticket_id == ticket.id
        assert session_row.expires_at > FIXED_NOW
    conversation = await get_conversation(clean_db, OWNER_ID)
    assert conversation.context["admin_state"]["step"] == "ticket_reply"

    # T7: текст администратора уходит клиенту от имени бота, автор и тикет в БД.
    before_client = len(for_chat(messaging.sent, client.chat_id))
    before_owner = len(for_chat(messaging.sent, OWNER_ID))
    # Один и тот же update доставляем дважды — дубля нет (update_id дедупликация).
    update_id = owner.update_id + 900
    owner.message_id += 1
    payload = Update.model_validate(
        message_update(
            update_id,
            text="Your order is ready",
            chat_id=OWNER_ID,
            message_id=owner.message_id,
        )
    )
    await processor.process(payload)
    await processor.process(payload)
    client_msgs = for_chat(messaging.sent, client.chat_id)[before_client:]
    assert len(client_msgs) == 1
    assert client_msgs[0].text == "Your order is ready"
    assert client_msgs[0].reply_markup is None
    owner_after = for_chat(messaging.sent, OWNER_ID)[before_owner:]
    assert any(
        t.t("ru", "admin.tickets.reply_sent", number=ticket.public_number)
        == message.text
        for message in owner_after
    )
    async with clean_db.session_factory() as session:
        rows = list(
            (
                await session.execute(
                    select(ConversationMessage)
                    .where(
                        ConversationMessage.ticket_id == ticket.id,
                        ConversationMessage.direction == "out",
                    )
                )
            ).scalars()
        )
        assert len(rows) == 1
        row = rows[0]
        assert row.sender_type is SenderType.ADMIN
        assert row.sender_admin_id == owner_row.id
        assert row.text_content == "Your order is ready"
        assert row.delivery_status == "sent"
        assert await session.get(AdminReplySession, owner_row.id) is None
    refreshed = await get_ticket(clean_db, ticket.id)
    assert refreshed.status is SupportTicketStatus.WAITING_CUSTOMER
    conversation = await get_conversation(clean_db, OWNER_ID)
    assert "admin_state" not in (conversation.context or {})
    assert "support.ticket.assign" in await audit_actions(clean_db)
    assert "support.ticket.reply" in await audit_actions(clean_db)

    # Клиент написал снова → тикет вернулся в работу, админам ушло уведомление.
    replies = await client.text("Thanks, waiting")
    assert for_chat(replies, OWNER_ID)
    assert (await get_ticket(clean_db, ticket.id)).status is SupportTicketStatus.ASSIGNED

    # 403 от Telegram: сообщение помечено undeliverable, админу — follow-up.
    messaging.blocked_chats.add(client.chat_id)
    await owner.cb(f"adm:ticket:reply:{ticket.id}")
    before_owner = len(for_chat(messaging.sent, OWNER_ID))
    replies = await owner.text("Second attempt")
    owner_after = for_chat(messaging.sent, OWNER_ID)[before_owner:]
    assert any(
        t.t("ru", "admin.tickets.reply_undeliverable", number=ticket.public_number)
        == message.text
        for message in owner_after
    )
    async with clean_db.session_factory() as session:
        row = (
            await session.execute(
                select(ConversationMessage)
                .where(
                    ConversationMessage.ticket_id == ticket.id,
                    ConversationMessage.text_content == "Second attempt",
                )
            )
        ).scalar_one()
        assert row.delivery_status == "undeliverable"
    assert for_chat(replies, client.chat_id) == []


# ---------- Гонка «Взять диалог» и права operator ----------


async def test_two_admins_takeover_race_and_operator_visibility(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    owner, owner_row = await owner_driver(clean_db, processor, messaging)
    admin_user = await create_admin(
        clean_db,
        owner_id=owner_row.id,
        telegram_user_id=ADMIN_CHAT_ID,
        name="Admin Two",
        role="admin",
        language="en",
    )
    operator_user = await create_admin(
        clean_db,
        owner_id=owner_row.id,
        telegram_user_id=OPERATOR_CHAT_ID,
        name="Operator",
        role="operator",
        language="en",
    )
    admin = Driver(processor, messaging, ADMIN_CHAT_ID)
    operator = Driver(processor, messaging, OPERATOR_CHAT_ID)
    await admin.text("/admin")
    await operator.text("/admin")

    client = Driver(processor, messaging, CLIENT_BASE + 3)
    await client.onboard("en")
    await client.cb("menu:support")
    ticket = await open_support(client, clean_db)

    # Operator не видит неназначенный тикет и не может его взять/открыть.
    replies, answers = await operator.cb("adm:tickets")
    assert replies[-1].text == t.t("en", "admin.tickets.empty")
    replies, answers = await operator.cb(f"adm:ticket:view:{ticket.id}")
    assert replies == []
    assert answers[-1]["text"] == t.t("en", "admin.access_denied")
    replies, answers = await operator.cb(f"adm:ticket:takeover:{ticket.id}")
    assert replies == []
    assert answers[-1]["text"] == t.t("en", "admin.access_denied")

    # Первый администратор берёт диалог, второй видит актуальный статус.
    replies, answers = await admin.cb(f"adm:ticket:takeover:{ticket.id}")
    assert answers[-1]["text"] == t.t(
        "en", "admin.tickets.taken", number=ticket.public_number
    )
    replies, answers = await owner.cb(f"adm:ticket:takeover:{ticket.id}")
    assert answers[-1]["text"] == t.t("ru", "admin.tickets.taken_other")
    refreshed = await get_ticket(clean_db, ticket.id)
    assert refreshed.assigned_admin_id == admin_user.id
    # Второй админ видит карточку с именем первого и без кнопок ответа/взятия.
    own = for_chat(replies, OWNER_ID)
    assert own
    assert "Admin Two" in own[-1].text
    available = callbacks(own[-1].reply_markup)
    assert f"adm:ticket:reply:{ticket.id}" not in available
    assert f"adm:ticket:takeover:{ticket.id}" not in available

    # Назначенный operator видит тикет, может ответить; чужой — нет.
    async with clean_db.session_factory() as session:
        await session.execute(
            update(SupportTicket)
            .where(SupportTicket.id == ticket.id)
            .values(assigned_admin_id=operator_user.id)
        )
        await session.commit()
    replies, answers = await operator.cb("adm:tickets")
    assert replies[-1].text == t.t("en", "admin.tickets.list_title")
    assert ticket.public_number in replies[-1].reply_markup["inline_keyboard"][0][0]["text"]
    assert f"adm:ticket:view:{ticket.id}" in callbacks(replies[-1].reply_markup)
    replies, answers = await operator.cb(f"adm:ticket:view:{ticket.id}")
    assert ticket.public_number in replies[-1].text
    assert f"adm:ticket:reply:{ticket.id}" in callbacks(replies[-1].reply_markup)

    # Прямой вызов сервиса: operator не может вести чужой (не назначенный) тикет.
    async with clean_db.session_factory() as session:
        await session.execute(
            update(SupportTicket)
            .where(SupportTicket.id == ticket.id)
            .values(assigned_admin_id=owner_row.id)
        )
        await session.commit()
        service = SupportService(session, clock=clock)
        with pytest.raises(SupportError) as exc_info:
            await service.take_dialog(
                actor_admin_id=operator_user.id, ticket_id=ticket.id
            )
        assert exc_info.value.code == "ticket_forbidden"
    assert admin_user.id != operator_user.id


# ---------- Сессии ответа: конфликт, замена, отмена ----------


async def test_reply_session_conflict_replace_and_cancel(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    owner, owner_row = await owner_driver(clean_db, processor, messaging)

    client_a = Driver(processor, messaging, CLIENT_BASE + 4)
    await client_a.onboard("en")
    await client_a.cb("menu:support")
    ticket_a = await open_support(client_a, clean_db)
    client_b = Driver(processor, messaging, CLIENT_BASE + 5)
    await client_b.onboard("ru")
    await client_b.cb("menu:support")
    ticket_b = await open_support(client_b, clean_db)
    assert ticket_a.id != ticket_b.id

    # Активная сессия по тикету A.
    replies, answers = await owner.cb(f"adm:ticket:reply:{ticket_a.id}")
    assert for_chat(replies, OWNER_ID)[-1].reply_markup is not None
    async with clean_db.session_factory() as session:
        assert (await session.get(AdminReplySession, owner_row.id)).ticket_id == ticket_a.id

    # Клик «Ответить» по тикету B — конфликт, требуется подтверждение.
    replies, answers = await owner.cb(f"adm:ticket:reply:{ticket_b.id}")
    assert answers[-1]["text"] is None
    conflict = for_chat(replies, OWNER_ID)[-1]
    assert conflict.text == t.t(
        "ru", "admin.tickets.reply_conflict", number=ticket_a.public_number
    )
    replace_cb = f"adm:ticket:reply_force:{ticket_b.id}"
    assert replace_cb in callbacks(conflict.reply_markup)
    assert f"adm:ticket:view:{ticket_b.id}" in callbacks(conflict.reply_markup)
    # Сессия всё ещё указывает на A.
    async with clean_db.session_factory() as session:
        assert (await session.get(AdminReplySession, owner_row.id)).ticket_id == ticket_a.id
    # Отказ от замены (просмотр B) не удаляет сессию A.
    await owner.cb(f"adm:ticket:view:{ticket_b.id}")
    async with clean_db.session_factory() as session:
        assert (await session.get(AdminReplySession, owner_row.id)).ticket_id == ticket_a.id

    # Подтверждение заменяет сессию на B.
    replies, answers = await owner.cb(replace_cb)
    assert answers[-1]["text"] is None
    async with clean_db.session_factory() as session:
        assert (await session.get(AdminReplySession, owner_row.id)).ticket_id == ticket_b.id
    assert (await get_conversation(clean_db, OWNER_ID)).context["admin_state"][
        "ticket_id"
    ] == str(ticket_b.id)

    # «Отмена ответа» удаляет сессию, состояние формы очищается.
    replies, answers = await owner.cb("adm:ticket:cancel_reply")
    assert answers[-1]["text"] == t.t("ru", "admin.tickets.reply_cancelled")
    async with clean_db.session_factory() as session:
        assert await session.get(AdminReplySession, owner_row.id) is None
    assert "admin_state" not in (await get_conversation(clean_db, OWNER_ID)).context

    # После отмены текст не уходит клиенту (сессии нет), состояние обычное.
    before = len(for_chat(messaging.sent, client_a.chat_id)) + len(
        for_chat(messaging.sent, client_b.chat_id)
    )
    await owner.text("should not be relayed")
    assert before == len(for_chat(messaging.sent, client_a.chat_id)) + len(
        for_chat(messaging.sent, client_b.chat_id)
    )
    # Просроченная сессия не отправляет текст.
    await owner.cb(f"adm:ticket:reply:{ticket_b.id}")
    async with clean_db.session_factory() as session:
        await session.execute(
            update(AdminReplySession)
            .where(AdminReplySession.admin_user_id == owner_row.id)
            .values(expires_at=datetime(2020, 1, 1, tzinfo=UTC))
        )
        await session.commit()
    replies = await owner.text("expired reply")
    own = for_chat(replies, OWNER_ID)
    assert own
    assert t.t("ru", "admin.tickets.reply_session_expired") in own[-1].text
    async with clean_db.session_factory() as session:
        assert await session.get(AdminReplySession, owner_row.id) is None
        rows = list(
            (
                await session.execute(
                    select(ConversationMessage).where(
                        ConversationMessage.text_content == "expired reply"
                    )
                )
            ).scalars()
        )
        assert rows == []


# ---------- Возврат боту, закрытие и переоткрытие ----------


async def test_return_to_bot_close_and_reopen_ticket(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    owner, owner_row = await owner_driver(clean_db, processor, messaging)
    client = Driver(processor, messaging, CLIENT_BASE + 6)
    await client.onboard("en")
    ticket = await open_support(client, clean_db, via_callback=False)
    # Проверяем вывод /support: тикет создан, human включён.
    conversation = await get_conversation(clean_db, client.chat_id)
    assert conversation.handling_mode is HandlingMode.HUMAN
    assert conversation.flow_state is FlowState.SUPPORT
    assert "support.ticket.create" in await audit_actions(clean_db)

    # «Вернуть боту»: режим bot, тикет ждёт клиента, клиент снова получает бота.
    replies, answers = await owner.cb(f"adm:ticket:bot:{ticket.id}")
    assert answers[-1]["text"] == t.t(
        "ru", "admin.tickets.returned_bot", number=ticket.public_number
    )
    conversation = await get_conversation(clean_db, client.chat_id)
    assert conversation.handling_mode is HandlingMode.BOT
    assert conversation.handling_by_admin_id is None
    assert conversation.flow_state is FlowState.IDLE
    refreshed = await get_ticket(clean_db, ticket.id)
    assert refreshed.status is SupportTicketStatus.WAITING_CUSTOMER
    assert "support.ticket.return_to_bot" in await audit_actions(clean_db)

    # Текст клиента теперь обрабатывается ботом (AI не подключён — open_menu).
    replies = await client.text("hello bot")
    own = for_chat(replies, client.chat_id)
    assert own and own[-1].text == t.t("en", "error.open_menu")

    # Повторный /support переоткрывает тот же открытый тикет (новый version).
    old_version = refreshed.version
    replies, answers = await client.cb("menu:support")
    reopened = await open_support(client, clean_db)
    assert reopened.id == ticket.id
    assert reopened.version > old_version
    assert reopened.status is SupportTicketStatus.OPEN
    conversation = await get_conversation(clean_db, client.chat_id)
    assert conversation.handling_mode is HandlingMode.HUMAN
    assert "support.ticket.reopen" in await audit_actions(clean_db)
    # Уведомление о переоткрытии пришло (новый ключ по версии).
    assert for_chat(replies, OWNER_ID)

    # Закрытие тикета возвращает диалог боту и ставит closed_at.
    replies, answers = await owner.cb(f"adm:ticket:close:{ticket.id}")
    assert answers[-1]["text"] == t.t(
        "ru", "admin.tickets.closed_done", number=ticket.public_number
    )
    closed = await get_ticket(clean_db, ticket.id)
    assert closed.status is SupportTicketStatus.CLOSED
    assert closed.closed_at is not None
    conversation = await get_conversation(clean_db, client.chat_id)
    assert conversation.handling_mode is HandlingMode.BOT
    assert "support.ticket.close" in await audit_actions(clean_db)
    # На закрытом тикете кнопок действий нет, только обновление/назад/меню.
    own = for_chat(replies, OWNER_ID)
    available = callbacks(own[-1].reply_markup)
    assert f"adm:ticket:reply:{ticket.id}" not in available
    assert f"adm:ticket:close:{ticket.id}" not in available
    # Повторные действия по закрытому тикету — alert, без изменений.
    replies, answers = await owner.cb(f"adm:ticket:takeover:{ticket.id}")
    assert answers[-1]["show_alert"] is True
    assert answers[-1]["text"] == t.t("ru", "admin.tickets.closed")

    # Новый /support после закрытия создаёт новый тикет с новым номером.
    await client.text("/support")
    second = await open_support(client, clean_db, via_callback=False)
    assert second.id != ticket.id
    assert second.public_number != ticket.public_number
    assert second.status is SupportTicketStatus.OPEN
    conversation = await get_conversation(clean_db, client.chat_id)
    assert conversation.handling_mode is HandlingMode.HUMAN


async def test_operator_reply_uses_own_language_and_audit(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    clock = Clock(FIXED_NOW)
    processor = build_processor(clean_db, messaging, clock)
    owner, owner_row = await owner_driver(clean_db, processor, messaging)
    operator_user = await create_admin(
        clean_db,
        owner_id=owner_row.id,
        telegram_user_id=OPERATOR_CHAT_ID,
        name="Op",
        role="operator",
        language="en",
    )
    client = Driver(processor, messaging, CLIENT_BASE + 7)
    await client.onboard("ru")
    await client.cb("menu:support")
    ticket = await open_support(client, clean_db)
    async with clean_db.session_factory() as session:
        await session.execute(
            update(SupportTicket)
            .where(SupportTicket.id == ticket.id)
            .values(assigned_admin_id=operator_user.id)
        )
        await session.commit()
    operator = Driver(processor, messaging, OPERATOR_CHAT_ID)
    await operator.text("/admin")
    replies, answers = await operator.cb(f"adm:ticket:reply:{ticket.id}")
    assert answers[-1]["text"] is None
    prompt = for_chat(replies, OPERATOR_CHAT_ID)[-1]
    assert prompt.text == t.t(
        "en", "admin.tickets.reply_prompt", number=ticket.public_number
    )
    replies = await operator.text("Operator reply")
    client_msgs = for_chat(replies, client.chat_id)
    assert client_msgs and client_msgs[-1].text == "Operator reply"
    async with clean_db.session_factory() as session:
        row = (
            await session.execute(
                select(ConversationMessage).where(
                    ConversationMessage.ticket_id == ticket.id,
                    ConversationMessage.sender_type == SenderType.ADMIN,
                )
            )
        ).scalar_one()
        assert row.sender_admin_id == operator_user.id
        audit_row = (
            await session.execute(
                select(AdminAuditLog).where(
                    AdminAuditLog.action == "support.ticket.reply"
                )
            )
        ).scalar_one()
        assert audit_row.admin_user_id == operator_user.id
        assert audit_row.entity_type == "support_ticket"
        assert audit_row.entity_id == str(ticket.id)
        assert audit_row.after["message_id"] == str(row.id)
        assert audit_row.after["sender_admin_id"] == str(operator_user.id)
