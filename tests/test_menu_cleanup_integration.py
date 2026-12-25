"""Интеграционные тесты очистки старых inline-меню при навигации.

При переходе в новый раздел/шаг новый экран отправляется, а прежние
сообщения-меню обработчика с inline-кнопками удаляются из чата и помечаются
``deleted_at``. Служебные уведомления (карточки заказов/тикетов с другими
ключами outbox) не удаляются.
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
from sqlalchemy import select, text

from app.channels.base import OutboundMessage, SentMessage
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.webhook import WebhookProcessor
from app.db.models.conversations import (
    Conversation,
    OutboundStatus,
)
from app.db.models.conversations import OutboundMessage as OutboundRow
from app.db.session import Database
from app.i18n.translator import get_translator

TEST_BOT_ID = 123456789
OWNER_ID = 900000001
CLIENT_CHAT_ID = 6001
FIXED_NOW = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)
UPDATE_IDS = count(90_000, 1000)
TABLES_TO_TRUNCATE = (
    "ai_interactions",
    "ai_runtime_state",
    "ai_usage_minute",
    "ai_usage_daily",
    "knowledge_translations",
    "knowledge_entries",
    "business_settings",
    "admin_reply_sessions",
    "support_tickets",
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
        self.sent_ids: list[int] = []
        self.deleted: list[tuple[int, int]] = []
        self.callback_answers: list[dict[str, Any]] = []
        self._next_id = 1000

    async def send_text(self, message: OutboundMessage) -> SentMessage:
        self.sent.append(message)
        self._next_id += 1
        self.sent_ids.append(self._next_id)
        return SentMessage(message_id=self._next_id)

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        self.deleted.append((chat_id, message_id))

    async def edit_text(self, *args: Any, **kwargs: Any) -> None:  # pragma: no cover
        return None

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
    update_id: int,
    *,
    data: str,
    callback_id: str,
    chat_id: int,
    message_id: int = 1,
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

    async def text(self, text_value: str) -> int:
        update_id = next(UPDATE_IDS)
        before = len(self.messaging.sent_ids)
        await self.processor.process(
            Update.model_validate(
                message_update(update_id, text=text_value, chat_id=self.chat_id)
            )
        )
        assert len(self.messaging.sent_ids) == before + 1
        return self.messaging.sent_ids[-1]

    async def cb(self, data: str) -> tuple[int, list[dict[str, Any]]]:
        update_id = next(UPDATE_IDS)
        before_sent = len(self.messaging.sent_ids)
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
        assert len(self.messaging.sent_ids) == before_sent + 1
        return (
            self.messaging.sent_ids[-1],
            self.messaging.callback_answers[before_answers:],
        )


def build_processor(db: Database, messaging: FakeMessaging) -> WebhookProcessor:
    return WebhookProcessor(
        bot_id=TEST_BOT_ID,
        session_factory=db.session_factory,
        messaging=messaging,
        handler=BotHandler(get_translator(), clock=lambda: FIXED_NOW),
        lease_seconds=30,
        bootstrap_owner_telegram_id=OWNER_ID,
    )


async def row_by_message_id(db: Database, message_id: int) -> OutboundRow:
    async with db.session_factory() as session:
        return (
            await session.execute(
                select(OutboundRow)
                .where(OutboundRow.telegram_message_id == message_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()


async def conversation_id(db: Database, chat_id: int) -> uuid.UUID:
    async with db.session_factory() as session:
        return (
            await session.execute(
                select(Conversation.id).where(
                    Conversation.external_chat_id == chat_id
                )
            )
        ).scalar_one()


async def seed_notification_card(
    db: Database, *, conversation_id: uuid.UUID, telegram_message_id: int
) -> uuid.UUID:
    row_id = uuid.uuid4()
    async with db.session_factory() as session:
        session.add(
            OutboundRow(
                id=row_id,
                dedup_key="order:test:final:v1",
                conversation_id=conversation_id,
                kind="text",
                text_content="final terms",
                reply_markup={
                    "inline_keyboard": [
                        [{"text": "Accept", "callback_data": "t:accept"}]
                    ]
                },
                status=OutboundStatus.SENT,
                attempts=1,
                telegram_message_id=telegram_message_id,
                sent_at=FIXED_NOW,
            )
        )
        await session.commit()
    return row_id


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


async def test_menu_navigation_deletes_old_inline_messages(
    clean_db: Database,
) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    client = Driver(processor, messaging, CLIENT_CHAT_ID)

    # /start → экран выбора языка (inline-меню).
    chooser_id = await client.text("/start")
    assert messaging.deleted == []

    # Выбор языка присылает приветствие с reply-меню; старый chooser удалён.
    welcome_id, _answers = await client.cb("lang:ru")
    assert (CLIENT_CHAT_ID, chooser_id) in messaging.deleted
    assert (CLIENT_CHAT_ID, welcome_id) not in messaging.deleted

    chooser_row = await row_by_message_id(clean_db, chooser_id)
    welcome_row = await row_by_message_id(clean_db, welcome_id)
    assert chooser_row.deleted_at is not None
    assert welcome_row.deleted_at is None

    # Служебная карточка заказа с inline-кнопками не считается меню.
    client_conversation = await conversation_id(clean_db, CLIENT_CHAT_ID)
    notification_id = await seed_notification_card(
        clean_db,
        conversation_id=client_conversation,
        telegram_message_id=7777,
    )

    # Reply-кнопка «Заказать» → каталог.
    catalog_id = await client.text("Заказать")
    assert (CLIENT_CHAT_ID, catalog_id) not in messaging.deleted

    # Переход каталог → карточка товара удаляет прежний экран.
    product_id, _answers = await client.cb("cat:open:samosa_beef")
    assert (CLIENT_CHAT_ID, catalog_id) in messaging.deleted
    assert (CLIENT_CHAT_ID, product_id) not in messaging.deleted

    # cat:noop (нажатие на счётчик количества) ничего не меняет и не удаляет.
    update_id = next(UPDATE_IDS)
    await processor.process(
        Update.model_validate(
            callback_update(
                update_id,
                data="cat:noop",
                callback_id="cb-noop",
                chat_id=CLIENT_CHAT_ID,
            )
        )
    )
    product_row = await row_by_message_id(clean_db, product_id)
    assert product_row.deleted_at is None

    catalog_again_id, _answers = await client.cb("catalog:open")
    assert (CLIENT_CHAT_ID, product_id) in messaging.deleted

    # Повторное нажатие reply-кнопки «Заказать» тоже убирает старый каталог.
    catalog_reply_id = await client.text("Заказать")
    assert (CLIENT_CHAT_ID, catalog_again_id) in messaging.deleted
    assert (CLIENT_CHAT_ID, catalog_reply_id) not in messaging.deleted

    # Карточка-уведомление и её строка в outbox не тронуты.
    assert (CLIENT_CHAT_ID, 7777) not in messaging.deleted
    async with clean_db.session_factory() as session:
        notification = await session.get(OutboundRow, notification_id)
        assert notification is not None
        assert notification.deleted_at is None
        assert notification.status is OutboundStatus.SENT

    # Админская навигация: старые экраны разделов тоже удаляются.
    owner = Driver(processor, messaging, OWNER_ID)
    admin_menu_id = await owner.text("/admin")
    assert (OWNER_ID, admin_menu_id) not in messaging.deleted

    catalog_list_id, _answers = await owner.cb("adm:catalog")
    assert (OWNER_ID, admin_menu_id) in messaging.deleted
    assert (OWNER_ID, catalog_list_id) not in messaging.deleted

    menu_again_id, _answers = await owner.cb("adm:menu")
    assert (OWNER_ID, catalog_list_id) in messaging.deleted
    assert (OWNER_ID, menu_again_id) not in messaging.deleted

    # Повторная навигация не пытается удалить уже удалённые сообщения.
    deleted_once = list(messaging.deleted)
    catalog_list_again_id, _answers = await owner.cb("adm:catalog")
    new_deletions = messaging.deleted[len(deleted_once) :]
    assert new_deletions == [(OWNER_ID, menu_again_id)]
    assert (OWNER_ID, catalog_list_again_id) not in messaging.deleted

    # В outbox у новых экранов deleted_at пуст.
    assert (await row_by_message_id(clean_db, catalog_reply_id)).deleted_at is None
    assert (
        await row_by_message_id(clean_db, catalog_list_again_id)
    ).deleted_at is None


class FailingDeleteMessaging(FakeMessaging):
    async def delete_message(self, chat_id: int, message_id: int) -> None:
        raise RuntimeError("delete failed")


async def test_admin_close_deletes_menu_message(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    owner = Driver(processor, messaging, OWNER_ID)

    menu_id = await owner.text("/admin")
    menu_row = await row_by_message_id(clean_db, menu_id)
    assert menu_row.deleted_at is None
    assert menu_row.reply_markup is not None

    before_sent = len(messaging.sent_ids)
    before_answers = len(messaging.callback_answers)
    await processor.process(
        Update.model_validate(
            callback_update(
                next(UPDATE_IDS),
                data="adm:close",
                callback_id="cb-close",
                chat_id=OWNER_ID,
                message_id=menu_id,
            )
        )
    )
    assert (OWNER_ID, menu_id) in messaging.deleted
    assert len(messaging.sent_ids) == before_sent
    answers = messaging.callback_answers[before_answers:]
    assert len(answers) == 1
    assert answers[0]["text"] == t.t("ru", "common.done")
    assert answers[0]["show_alert"] is False
    assert (await row_by_message_id(clean_db, menu_id)).deleted_at is not None

    # После закрытия старое меню уже помечено удалённым: следующая навигация
    # не пытается удалить его повторно.
    deleted_before = len(messaging.deleted)
    new_menu_id = await owner.text("/admin")
    catalog_id, _answers = await owner.cb("adm:catalog")
    new_deletions = messaging.deleted[deleted_before:]
    assert (OWNER_ID, menu_id) not in new_deletions
    assert (OWNER_ID, new_menu_id) in new_deletions
    assert (OWNER_ID, catalog_id) not in new_deletions


async def test_admin_close_delete_error_does_not_break_update(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FailingDeleteMessaging()
    processor = build_processor(clean_db, messaging)
    owner = Driver(processor, messaging, OWNER_ID)
    menu_id = await owner.text("/admin")

    before_answers = len(messaging.callback_answers)
    await processor.process(
        Update.model_validate(
            callback_update(
                next(UPDATE_IDS),
                data="adm:close",
                callback_id="cb-close-fail",
                chat_id=OWNER_ID,
                message_id=menu_id,
            )
        )
    )
    answers = messaging.callback_answers[before_answers:]
    assert len(answers) == 1
    assert answers[0]["text"] == t.t("ru", "common.done")
    # Строка outbox не помечена удалённой, так как вызов Telegram упал.
    assert (await row_by_message_id(clean_db, menu_id)).deleted_at is None

    # Бот продолжает отвечать на следующие команды.
    before_sent = len(messaging.sent_ids)
    menu_again_id = await owner.text("/admin")
    assert len(messaging.sent_ids) == before_sent + 1
    assert menu_again_id != menu_id
    assert (await row_by_message_id(clean_db, menu_again_id)).deleted_at is None
