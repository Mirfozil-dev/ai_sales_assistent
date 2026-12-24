"""Интеграционные тесты PostgreSQL: миграция/сиды, репозитории, webhook-flow.

Запускаются, только если задан ``TEST_DATABASE_URL`` (или локальная БД
недоступна — тесты пропускаются). Перед каждым тестом очищаются рабочие
таблицы; сиды (роли, зоны, товары, переводы) остаются.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from aiogram.types import Update
from sqlalchemy import select, text, update

from app.channels.base import OutboundMessage, SentMessage
from app.channels.telegram.client import TelegramAPIError
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.keyboards import main_reply_keyboard
from app.channels.telegram.webhook import ConversationBusyError, WebhookProcessor
from app.db.models.admins import AdminRole, AdminUser
from app.db.models.catalog import Product, ProductTranslation
from app.db.models.common import utc_now
from app.db.models.conversations import (
    CallbackToken,
    Conversation,
    ConversationMessage,
    Direction,
    OutboundStatus,
    SenderType,
    TelegramUpdate,
    TelegramUpdateStatus,
)
from app.db.models.conversations import OutboundMessage as OutboundRow
from app.db.models.customers import (
    Customer,
    CustomerLanguagePreference,
    LanguageSource,
)
from app.db.models.delivery import DeliveryTariff, DeliveryZone
from app.db.repositories.callback_tokens import CallbackTokenRepository
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.customers import CustomerRepository
from app.db.repositories.outbox import OutboxRepository
from app.db.repositories.telegram_updates import TelegramUpdateRepository
from app.db.session import Database
from app.domain.admins.permissions import ROLE_PERMISSIONS, RoleCode
from app.domain.conversations.states import FlowState
from app.i18n.translator import get_translator
from app.services.outbox import OutboxDeliverer

TEST_BOT_ID = 123456789
OWNER_ID = 900000001

TABLES_TO_TRUNCATE = (
    "ai_interactions",
    "ai_runtime_state",
    "ai_usage_minute",
    "ai_usage_daily",
    "knowledge_translations",
    "knowledge_entries",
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
    """MessagingPort для тестов: записывает отправленное и умеет падать."""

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
    ) -> None:  # pragma: no cover - в этом инкременте не используется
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

    async def send_chat_action(
        self, chat_id: int, action: str = "typing"
    ) -> None:  # pragma: no cover
        return None


def message_update(
    update_id: int,
    *,
    text: str | None = "/start",
    chat_id: int = 5001,
    user_id: int | None = None,
    message_id: int = 10,
    chat_type: str = "private",
    username: str = "tester",
    first_name: str = "Test",
) -> dict[str, Any]:
    sender_id = user_id if user_id is not None else chat_id
    message: dict[str, Any] = {
        "message_id": message_id,
        "date": 1766500000,
        "chat": {"id": chat_id, "type": chat_type},
        "from": {
            "id": sender_id,
            "is_bot": False,
            "first_name": first_name,
            "username": username,
        },
    }
    if text is not None:
        message["text"] = text
    return {"update_id": update_id, "message": message}


def callback_update(
    update_id: int,
    *,
    data: str,
    callback_id: str = "cb-1",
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


def build_processor(
    db: Database,
    messaging: FakeMessaging,
    *,
    lease_seconds: int = 30,
    owner_id: int = OWNER_ID,
) -> WebhookProcessor:
    return WebhookProcessor(
        bot_id=TEST_BOT_ID,
        session_factory=db.session_factory,
        messaging=messaging,
        handler=BotHandler(get_translator()),
        lease_seconds=lease_seconds,
        bootstrap_owner_telegram_id=owner_id,
    )


async def send(processor: WebhookProcessor, payload: dict[str, Any]) -> None:
    await processor.process(Update.model_validate(payload))


def inline_callbacks(reply_markup: dict[str, Any] | None) -> list[str]:
    assert reply_markup is not None
    return [button["callback_data"] for row in reply_markup["inline_keyboard"] for button in row]


def inline_texts(reply_markup: dict[str, Any] | None) -> list[str]:
    assert reply_markup is not None
    return [button["text"] for row in reply_markup["inline_keyboard"] for button in row]


def reply_keyboard_texts(reply_markup: dict[str, Any] | None) -> list[str]:
    assert reply_markup is not None
    return [button["text"] for row in reply_markup["keyboard"] for button in row]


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
        # admin_users не в TRUNCATE: на него ссылаются сидовые зоны/тарифы
        # (created_by/updated_by), и CASCADE снёс бы справочники.
        await connection.execute(text("DELETE FROM admin_audit_log"))
        await connection.execute(text("DELETE FROM admin_users"))
    yield db


# ---------- Сиды миграции ----------


async def test_seed_reference_data(clean_db: Database) -> None:
    async with clean_db.session_factory() as session:
        roles = {
            role.code: role
            for role in (await session.execute(select(AdminRole))).scalars()
        }
        assert set(roles) == {"owner", "admin", "operator"}
        for code in ("owner", "admin", "operator"):
            expected = {permission.value for permission in ROLE_PERMISSIONS[RoleCode(code)]}
            assert set(roles[code].permissions) == expected
        assert len(roles["owner"].permissions) == 18
        assert "admins.manage" in roles["owner"].permissions
        assert "admins.manage" not in roles["admin"].permissions
        assert "audit.view" in roles["admin"].permissions
        assert "audit.view" not in roles["operator"].permissions
        assert set(roles["operator"].permissions) == {
            "orders.view_assigned",
            "orders.update_status",
            "support.handle",
        }

        products = {
            product.sku: product
            for product in (await session.execute(select(Product))).scalars()
        }
        assert set(products) == {"samosa_beef", "samosa_chicken", "tomato_juice_1l"}
        beef = products["samosa_beef"]
        assert (beef.price, beef.pack_size, beef.min_qty, beef.qty_step) == (
            Decimal("110.00"),
            4,
            4,
            4,
        )
        assert beef.lead_time_days == 0 and beef.same_day_ready_stock is False
        chicken = products["samosa_chicken"]
        assert (chicken.price, chicken.pack_size, chicken.qty_step) == (Decimal("85.00"), 4, 4)
        assert chicken.lead_time_days == 0 and chicken.same_day_ready_stock is False
        juice = products["tomato_juice_1l"]
        assert (juice.price, juice.pack_size, juice.min_qty, juice.qty_step) == (
            Decimal("85.00"),
            1,
            1,
            1,
        )
        assert juice.lead_time_days == 0 and juice.same_day_ready_stock is True

        translations = list(
            (await session.execute(select(ProductTranslation))).scalars()
        )
        assert len(translations) == 12
        by_product: dict[uuid.UUID, set[str]] = {}
        for item in translations:
            by_product.setdefault(item.product_id, set()).add(item.locale)
        assert all(locales == {"uz", "ru", "en", "ar"} for locales in by_product.values())

        zones = {
            zone.code: zone for zone in (await session.execute(select(DeliveryZone))).scalars()
        }
        assert zones["nasr_city"].pricing_mode == "estimate"
        assert zones["outside_nasr_city"].pricing_mode == "negotiated"
        tariffs = list((await session.execute(select(DeliveryTariff))).scalars())
        assert len(tariffs) == 1
        assert tariffs[0].zone_id == zones["nasr_city"].id
        assert tariffs[0].fee == Decimal("100.00")
        assert tariffs[0].is_active is True


# ---------- telegram_updates: claim / lease / done / failed ----------


async def test_update_claim_lease_done_and_retry(clean_db: Database) -> None:
    base = utc_now()
    async with clean_db.session_factory() as session:
        repo = TelegramUpdateRepository(session)
        first = await repo.claim(101, "key-101", lease_seconds=30, now=base)
        assert first.acquired and first.attempts == 1
        await session.commit()

    async with clean_db.session_factory() as session:
        repo = TelegramUpdateRepository(session)
        live = await repo.claim(
            101, "key-101", lease_seconds=30, now=base + timedelta(seconds=5)
        )
        assert not live.acquired and live.reason == "in_progress" and live.attempts == 1
        await session.rollback()

    async with clean_db.session_factory() as session:
        repo = TelegramUpdateRepository(session)
        expired = await repo.claim(
            101, "key-101", lease_seconds=30, now=base + timedelta(seconds=31)
        )
        assert expired.acquired and expired.reason == "retry" and expired.attempts == 2
        await session.commit()

    async with clean_db.session_factory() as session:
        await TelegramUpdateRepository(session).mark_done(101, now=base + timedelta(seconds=32))
        await session.commit()

    async with clean_db.session_factory() as session:
        done = await TelegramUpdateRepository(session).claim(101, "key-101", lease_seconds=30)
        assert not done.acquired and done.reason == "done"
        await session.rollback()

    async with clean_db.session_factory() as session:
        repo = TelegramUpdateRepository(session)
        failed_claim = await repo.claim(102, "key-102", lease_seconds=30, now=base)
        assert failed_claim.acquired
        await session.commit()
    async with clean_db.session_factory() as session:
        await TelegramUpdateRepository(session).mark_failed(102, "temporary_error")
        await session.commit()
    async with clean_db.session_factory() as session:
        repo = TelegramUpdateRepository(session)
        retried = await repo.claim(102, "key-102", lease_seconds=30, now=base)
        assert retried.acquired and retried.reason == "retry" and retried.attempts == 2
        await session.commit()

    # Тот же dedup_key с другим update_id — тоже дубль.
    async with clean_db.session_factory() as session:
        repo = TelegramUpdateRepository(session)
        duplicate = await repo.claim(103, "key-102", lease_seconds=30, now=base)
        assert not duplicate.acquired and duplicate.update_id == 102


async def test_update_claim_long_lease_prevents_retry(clean_db: Database) -> None:
    """JSONB/attempts/lease: lease_until и last_error сохраняются в БД."""
    async with clean_db.session_factory() as session:
        repo = TelegramUpdateRepository(session)
        await repo.claim(201, "key-201", lease_seconds=60)
        await session.commit()
    async with clean_db.session_factory() as session:
        row = await session.get(TelegramUpdate, 201)
        assert row is not None
        assert row.status is TelegramUpdateStatus.PROCESSING
        assert row.attempts == 1
        assert row.lease_until is not None
        await repo_mark_failed(session, 201, "x" * 400)
        await session.commit()
    async with clean_db.session_factory() as session:
        row = await session.get(TelegramUpdate, 201, populate_existing=True)
        assert row is not None
        assert row.status is TelegramUpdateStatus.FAILED
        assert row.last_error is not None and len(row.last_error) == 255


async def repo_mark_failed(session: Any, update_id: int, error: str) -> None:
    await TelegramUpdateRepository(session).mark_failed(update_id, error)


# ---------- Сценарий /start → язык → меню ----------


async def test_start_language_choice_then_callback_shows_menu(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    t = get_translator()

    await send(processor, message_update(1001, text="/start", chat_id=5001, message_id=10))
    assert len(messaging.sent) == 1
    chooser = messaging.sent[0]
    assert chooser.chat_id == 5001
    assert chooser.text == t.t("en", "language.choose")
    assert inline_callbacks(chooser.reply_markup) == [
        "lang:uz",
        "lang:ru",
        "lang:en",
        "lang:ar",
    ]

    async with clean_db.session_factory() as session:
        update_row = await session.get(TelegramUpdate, 1001)
        assert update_row is not None
        assert update_row.status is TelegramUpdateStatus.DONE
        assert update_row.attempts == 1
        assert update_row.processed_at is not None
        assert update_row.lease_until is None

        customer = (
            await session.execute(select(Customer).where(Customer.telegram_user_id == 5001))
        ).scalar_one()
        assert customer.username == "tester" and customer.first_name == "Test"
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == 5001)
            )
        ).scalar_one()
        assert conversation.flow_state is FlowState.LANGUAGE
        assert conversation.version == 0
        assert conversation.handling_mode.value == "bot"
        assert conversation.bot_id == TEST_BOT_ID

        messages = list(
            (
                await session.execute(
                    select(ConversationMessage).where(
                        ConversationMessage.conversation_id == conversation.id
                    )
                )
            ).scalars()
        )
        assert len(messages) == 1
        assert messages[0].direction is Direction.IN
        assert messages[0].sender_type is SenderType.CUSTOMER
        assert messages[0].external_message_id == 10
        assert messages[0].text_content == "/start"
        assert messages[0].language_code is None

        outbound = list(
            (
                await session.execute(
                    select(OutboundRow).where(OutboundRow.conversation_id == conversation.id)
                )
            ).scalars()
        )
        assert len(outbound) == 1
        assert outbound[0].dedup_key == "update:1001:0"
        assert outbound[0].status is OutboundStatus.SENT
        assert outbound[0].attempts == 1
        assert outbound[0].telegram_message_id is not None
        assert outbound[0].sent_at is not None
        assert outbound[0].reply_markup == chooser.reply_markup

        admin = (
            await session.execute(select(AdminUser).where(AdminUser.telegram_user_id == 5001))
        ).scalar_one_or_none()
        assert admin is None

    # Выбор языка через inline-кнопку.
    await send(
        processor,
        callback_update(1002, callback_id="cb-1002", data="lang:ru", chat_id=5001),
    )
    assert len(messaging.sent) == 2
    welcome = messaging.sent[1]
    assert welcome.text == t.t("ru", "welcome")
    # Меню после выбора языка — reply-кнопки у поля ввода.
    assert welcome.reply_markup == main_reply_keyboard(t, "ru")
    assert reply_keyboard_texts(welcome.reply_markup) == [
        t.t("ru", key)
        for key in (
            "menu.order",
            "menu.orders",
            "menu.language",
            "menu.support",
            "menu.about",
        )
    ]
    assert messaging.callback_answers == [
        {"callback_id": "cb-1002", "text": None, "show_alert": False}
    ]

    async with clean_db.session_factory() as session:
        customer = (
            await session.execute(select(Customer).where(Customer.telegram_user_id == 5001))
        ).scalar_one()
        pref = await session.get(CustomerLanguagePreference, customer.id)
        assert pref is not None
        assert pref.language_code == "ru"
        assert pref.source is LanguageSource.ONBOARDING
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == 5001)
            )
        ).scalar_one()
        assert conversation.flow_state is FlowState.IDLE
        assert conversation.version == 1
        assert conversation.handling_lease_until is None
        assert conversation.last_customer_message_at is not None

        outbound = list(
            (await session.execute(select(OutboundRow).order_by(OutboundRow.dedup_key))).scalars()
        )
        assert [row.dedup_key for row in outbound] == ["update:1001:0", "update:1002:0"]
        assert all(row.status is OutboundStatus.SENT for row in outbound)

    # /menu после выбора языка — главное меню на русском, состояние остаётся idle.
    await send(processor, message_update(1003, text="/menu", chat_id=5001, message_id=11))
    assert len(messaging.sent) == 3
    assert messaging.sent[2].text == t.t("ru", "welcome")
    assert messaging.sent[2].reply_markup == main_reply_keyboard(t, "ru")
    async with clean_db.session_factory() as session:
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == 5001)
            )
        ).scalar_one()
        assert conversation.flow_state is FlowState.IDLE
        assert conversation.version == 1

    # Reply-кнопка «Заказать» работает как обычная кнопка меню.
    await send(
        processor,
        message_update(
            1004,
            text=t.t("ru", "menu.order"),
            chat_id=5001,
            message_id=12,
        ),
    )
    assert len(messaging.sent) == 4
    assert messaging.sent[3].text.startswith(t.t("ru", "catalog.title"))
    async with clean_db.session_factory() as session:
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == 5001)
            )
        ).scalar_one()
        assert conversation.flow_state is FlowState.BROWSING


async def test_reply_menu_buttons_dispatch_all_sections(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    t = get_translator()
    chat_id = 5501
    await send(processor, message_update(5001, text="/start", chat_id=chat_id, message_id=10))
    await send(
        processor,
        callback_update(5002, callback_id="cb-5002", data="lang:ru", chat_id=chat_id),
    )

    # «Заказать» и «Меню» открывают каталог.
    message_id = 10
    for update_id, key in ((5003, "menu.order"), (5004, "menu.catalog")):
        message_id += 1
        await send(
            processor,
            message_update(
                update_id,
                text=t.t("ru", key),
                chat_id=chat_id,
                message_id=message_id,
            ),
        )
        assert messaging.sent[-1].text.startswith(t.t("ru", "catalog.title"))

    # «Язык» открывает выбор языка, не вызывая AI и не сбрасывая каталог в idle.
    message_id += 1
    await send(
        processor,
        message_update(
            5005,
            text=t.t("ru", "menu.language"),
            chat_id=chat_id,
            message_id=message_id,
        ),
    )
    assert messaging.sent[-1].text == t.t("ru", "language.choose")
    assert inline_callbacks(messaging.sent[-1].reply_markup) == [
        "lang:uz",
        "lang:ru",
        "lang:en",
        "lang:ar",
    ]

    # Заглушки разделов отвечают тем же текстом, что и inline-меню.
    # «Помощь» реализована отдельно (тикет и human-режим).
    for update_id, key in (
        (5006, "menu.orders"),
        (5008, "menu.about"),
    ):
        message_id += 1
        await send(
            processor,
            message_update(
                update_id,
                text=t.t("ru", key),
                chat_id=chat_id,
                message_id=message_id,
            ),
        )
        assert messaging.sent[-1].text == t.t("ru", "error.section_unavailable")


async def test_duplicate_update_and_duplicate_callback_are_ignored(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    payload = message_update(2001, text="/start", chat_id=5101, message_id=10)

    await send(processor, payload)
    await send(processor, payload)
    await send(
        processor,
        message_update(2002, text="/start", chat_id=5101, message_id=10),
    )
    assert len(messaging.sent) == 1

    async with clean_db.session_factory() as session:
        rows = list((await session.execute(select(TelegramUpdate))).scalars())
        assert [(row.update_id, row.attempts, row.status) for row in rows] == [
            (2001, 1, TelegramUpdateStatus.DONE)
        ]
        outbound = list((await session.execute(select(OutboundRow))).scalars())
        assert len(outbound) == 1

    # Повторный callback с тем же callback_id не отвечает и не меняет язык.
    first_cb = callback_update(2010, callback_id="cb-same", data="lang:uz", chat_id=5101)
    await send(processor, first_cb)
    assert len(messaging.sent) == 2
    assert len(messaging.callback_answers) == 1
    await send(processor, first_cb)
    await send(
        processor,
        callback_update(2011, callback_id="cb-same", data="lang:uz", chat_id=5101),
    )
    assert len(messaging.sent) == 2
    assert len(messaging.callback_answers) == 1


async def test_busy_conversation_lease_fails_then_retries(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await send(processor, message_update(3001, text="/start", chat_id=5201, message_id=10))
    assert len(messaging.sent) == 1

    async with clean_db.session_factory() as session:
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == 5201)
            )
        ).scalar_one()
        conversation_id = conversation.id
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(handling_lease_until=utc_now() + timedelta(seconds=60))
        )
        await session.commit()

    busy_payload = message_update(3002, text="/start", chat_id=5201, message_id=11)
    with pytest.raises(ConversationBusyError):
        await send(processor, busy_payload)
    assert len(messaging.sent) == 1

    async with clean_db.session_factory() as session:
        row = await session.get(TelegramUpdate, 3002)
        assert row is not None
        assert row.status is TelegramUpdateStatus.FAILED
        assert row.last_error == "conversation_busy"
        assert row.attempts == 1
        outbound = list((await session.execute(select(OutboundRow))).scalars())
        assert len(outbound) == 1

    async with clean_db.session_factory() as session:
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(handling_lease_until=None)
        )
        await session.commit()

    await send(processor, busy_payload)
    assert len(messaging.sent) == 2
    async with clean_db.session_factory() as session:
        row = await session.get(TelegramUpdate, 3002, populate_existing=True)
        assert row is not None
        assert row.status is TelegramUpdateStatus.DONE
        assert row.attempts == 2
        assert row.last_error is None
        conversation = await session.get(Conversation, conversation_id, populate_existing=True)
        assert conversation is not None
        assert conversation.handling_lease_until is None


async def test_language_command_change_callback_and_unknown_callbacks(
    clean_db: Database,
) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    t = get_translator()
    chat_id = 5301
    await send(processor, message_update(4001, text="/start", chat_id=chat_id, message_id=10))
    await send(
        processor,
        callback_update(4002, callback_id="cb-4002", data="lang:ru", chat_id=chat_id),
    )
    assert len(messaging.sent) == 2

    # /language показывает 4 кнопки на текущем языке.
    await send(processor, message_update(4003, text="/language", chat_id=chat_id, message_id=11))
    assert len(messaging.sent) == 3
    chooser = messaging.sent[2]
    assert chooser.text == t.t("ru", "language.choose")
    assert inline_callbacks(chooser.reply_markup) == [
        "lang:uz",
        "lang:ru",
        "lang:en",
        "lang:ar",
    ]

    # Смена языка через callback: сообщение на новом языке, source=settings.
    await send(
        processor,
        callback_update(4004, callback_id="cb-4004", data="lang:ar", chat_id=chat_id),
    )
    assert len(messaging.sent) == 4
    assert messaging.sent[3].text == t.t("ar", "language.changed")
    assert messaging.sent[3].reply_markup == main_reply_keyboard(t, "ar")
    assert reply_keyboard_texts(messaging.sent[3].reply_markup)[0] == t.t("ar", "menu.order")
    async with clean_db.session_factory() as session:
        customer = (
            await session.execute(select(Customer).where(Customer.telegram_user_id == chat_id))
        ).scalar_one()
        pref = await session.get(CustomerLanguagePreference, customer.id)
        assert pref is not None
        assert pref.language_code == "ar"
        assert pref.source is LanguageSource.SETTINGS

    sent_before = len(messaging.sent)
    answers_before = len(messaging.callback_answers)

    # Неизвестный/просроченный токен → alert «Кнопка устарела», без сообщения.
    await send(
        processor,
        callback_update(4005, callback_id="cb-4005", data="t:deadbeef", chat_id=chat_id),
    )
    # Неизвестный язык → тот же alert.
    await send(
        processor,
        callback_update(4006, callback_id="cb-4006", data="lang:de", chat_id=chat_id),
    )
    # Раздел, который ещё не реализован → локализованный alert.
    await send(
        processor,
        callback_update(4007, callback_id="cb-4007", data="menu:orders", chat_id=chat_id),
    )
    # menu:language → экран выбора языка + пустой ответ на callback.
    await send(
        processor,
        callback_update(4008, callback_id="cb-4008", data="menu:language", chat_id=chat_id),
    )
    assert len(messaging.sent) == sent_before + 1
    assert messaging.sent[-1].text == t.t("ar", "language.choose")
    answers = messaging.callback_answers[answers_before:]
    assert answers[0]["text"] == t.t("ar", "error.stale_button")
    assert answers[0]["show_alert"] is True
    assert answers[1]["text"] == t.t("ar", "error.stale_button")
    assert answers[2]["text"] == t.t("ar", "error.section_unavailable")
    assert answers[2]["show_alert"] is True
    assert answers[3]["text"] is None


async def test_before_language_any_input_shows_only_language_chooser(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    chat_id = 5401
    await send(processor, message_update(4501, text="/help", chat_id=chat_id, message_id=10))
    await send(processor, message_update(4502, text="hello", chat_id=chat_id, message_id=11))
    await send(processor, message_update(4503, text="/unknown", chat_id=chat_id, message_id=12))
    t = get_translator()
    assert len(messaging.sent) == 3
    for sent in messaging.sent:
        assert sent.text == t.t("en", "language.choose")
        assert inline_callbacks(sent.reply_markup) == ["lang:uz", "lang:ru", "lang:en", "lang:ar"]

    # menu:* до выбора языка → stale alert, без сообщения.
    await send(
        processor,
        callback_update(4504, callback_id="cb-4504", data="menu:order", chat_id=chat_id),
    )
    assert len(messaging.sent) == 3
    assert messaging.callback_answers[-1]["text"] == t.t("en", "error.stale_button")
    async with clean_db.session_factory() as session:
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == chat_id)
            )
        ).scalar_one()
        assert conversation.flow_state is FlowState.LANGUAGE


async def test_unknown_command_free_text_and_help_after_language(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    t = get_translator()
    chat_id = 5501
    await send(processor, message_update(4601, text="/start", chat_id=chat_id, message_id=10))
    await send(
        processor,
        callback_update(4602, callback_id="cb-4602", data="lang:en", chat_id=chat_id),
    )
    sent_before = len(messaging.sent)

    await send(
        processor, message_update(4603, text="/doesnotexist", chat_id=chat_id, message_id=11)
    )
    await send(
        processor, message_update(4604, text="just some text", chat_id=chat_id, message_id=12)
    )
    await send(
        processor, message_update(4605, text="/help@SamsaBot", chat_id=chat_id, message_id=13)
    )
    # Медиа/стикер (без текста) — подсказка «пришлите текст».
    await send(processor, message_update(4606, text=None, chat_id=chat_id, message_id=14))

    replies = messaging.sent[sent_before:]
    assert [reply.text for reply in replies] == [
        t.t("en", "error.unknown_command"),
        t.t("en", "error.open_menu"),
        t.t("en", "help.text"),
        t.t("en", "error.text_only"),
    ]
    assert all(reply.reply_markup is not None for reply in replies)

    async with clean_db.session_factory() as session:
        messages = list(
            (
                await session.execute(
                    select(ConversationMessage)
                    .where(ConversationMessage.direction == Direction.IN)
                    .order_by(ConversationMessage.external_message_id)
                )
            ).scalars()
        )
        ids = [row.external_message_id for row in messages]
        assert 11 in ids and 12 in ids and 13 in ids
        assert any(row.external_message_id == 14 and row.text_content is None for row in messages)
        # Callback-сообщения не пишутся как входящие сообщения клиента.
        assert 10 not in ids or len([i for i in ids if i == 10]) == 1


async def test_group_chat_is_ignored_without_db_rows(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await send(
        processor,
        message_update(
            4701, text="/start", chat_id=-100123456, user_id=777, chat_type="group"
        ),
    )
    assert messaging.sent == []
    async with clean_db.session_factory() as session:
        assert list((await session.execute(select(TelegramUpdate))).scalars()) == []
        assert list((await session.execute(select(Customer))).scalars()) == []
        assert list((await session.execute(select(Conversation))).scalars()) == []


async def test_bootstrap_owner_created_for_owner_only(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging, owner_id=OWNER_ID)

    await send(processor, message_update(4801, text="/start", chat_id=OWNER_ID, message_id=10))
    await send(processor, message_update(4802, text="/start", chat_id=777001, message_id=10))

    async with clean_db.session_factory() as session:
        admins = list((await session.execute(select(AdminUser))).scalars())
        assert len(admins) == 1
        owner = admins[0]
        assert owner.telegram_user_id == OWNER_ID
        assert owner.is_active is True
        assert owner.display_name == "Test"
        role = await session.get(AdminRole, owner.role_id)
        assert role is not None and role.code == "owner"

    # Повторный update от owner не создаёт дубль и не меняет запись.
    await send(processor, message_update(4803, text="/start", chat_id=OWNER_ID, message_id=11))
    async with clean_db.session_factory() as session:
        admins = list((await session.execute(select(AdminUser))).scalars())
        assert len(admins) == 1


async def test_bootstrap_owner_disabled_when_placeholder_zero(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging, owner_id=0)
    await send(processor, message_update(4811, text="/start", chat_id=OWNER_ID, message_id=10))
    async with clean_db.session_factory() as session:
        assert list((await session.execute(select(AdminUser))).scalars()) == []


# ---------- callback_tokens ----------


async def test_callback_tokens_ttl_single_use_and_owner_check(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    chat_id = 5601
    await send(processor, message_update(4901, text="/start", chat_id=chat_id, message_id=10))
    async with clean_db.session_factory() as session:
        customer = (
            await session.execute(select(Customer).where(Customer.telegram_user_id == chat_id))
        ).scalar_one()
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == chat_id)
            )
        ).scalar_one()
        customer_id, conversation_id = customer.id, conversation.id

    now = utc_now()
    async with clean_db.session_factory() as session:
        repo = CallbackTokenRepository(session)
        token = await repo.create(
            conversation_id=conversation_id,
            customer_id=customer_id,
            action="order.accept",
            payload={"order_id": str(uuid.uuid4())},
            ttl_seconds=120,
            single_use=True,
            now=now,
        )
        assert len(token.token) <= 16
        await session.commit()
        token_value = token.token

    # Чужой клиент не может погасить токен.
    async with clean_db.session_factory() as session:
        repo = CallbackTokenRepository(session)
        assert (
            await repo.consume(
                token_value,
                customer_id=uuid.uuid4(),
                conversation_id=conversation_id,
                now=now,
            )
            is None
        )
        await session.rollback()

    async with clean_db.session_factory() as session:
        repo = CallbackTokenRepository(session)
        consumed = await repo.consume(
            token_value,
            customer_id=customer_id,
            conversation_id=conversation_id,
            action="order.accept",
            now=now + timedelta(seconds=1),
        )
        assert consumed is not None
        assert consumed.action == "order.accept"
        assert "order_id" in consumed.payload
        await session.commit()

    # Одноразовый токен повторно не срабатывает.
    async with clean_db.session_factory() as session:
        repo = CallbackTokenRepository(session)
        assert (
            await repo.consume(
                token_value,
                customer_id=customer_id,
                conversation_id=conversation_id,
                now=now + timedelta(seconds=2),
            )
            is None
        )
        await session.rollback()

    # Истёкший токен не срабатывает.
    async with clean_db.session_factory() as session:
        repo = CallbackTokenRepository(session)
        expired = await repo.create(
            conversation_id=conversation_id,
            customer_id=customer_id,
            action="nav",
            ttl_seconds=10,
            single_use=False,
            now=now,
        )
        await session.commit()
        expired_value = expired.token
    async with clean_db.session_factory() as session:
        repo = CallbackTokenRepository(session)
        assert (
            await repo.consume(
                expired_value,
                customer_id=customer_id,
                conversation_id=conversation_id,
                now=now + timedelta(seconds=11),
            )
            is None
        )
        await session.rollback()

    # Многоразовый токен можно использовать повторно до срока.
    async with clean_db.session_factory() as session:
        repo = CallbackTokenRepository(session)
        reusable = await repo.create(
            conversation_id=conversation_id,
            customer_id=customer_id,
            action="nav",
            ttl_seconds=120,
            single_use=False,
            now=now,
        )
        await session.commit()
        reusable_value = reusable.token
    for _ in range(2):
        async with clean_db.session_factory() as session:
            repo = CallbackTokenRepository(session)
            got = await repo.consume(
                reusable_value,
                customer_id=customer_id,
                conversation_id=conversation_id,
                now=now + timedelta(seconds=1),
            )
            assert got is not None
            await session.commit()

    async with clean_db.session_factory() as session:
        row = await session.get(CallbackToken, token_value)
        assert row is not None and row.consumed_at is not None
        assert list((await session.execute(select(CallbackToken))).scalars())


# ---------- outbox ----------


async def test_outbox_enqueue_is_idempotent_by_dedup_key(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await send(processor, message_update(5001, text="/start", chat_id=5701, message_id=10))
    async with clean_db.session_factory() as session:
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == 5701)
            )
        ).scalar_one()
        conversation_id = conversation.id

    async with clean_db.session_factory() as session:
        repo = OutboxRepository(session)
        first, created_first = await repo.enqueue(
            conversation_id=conversation_id,
            dedup_key="order:demo:summary:v1",
            text="one",
            reply_markup={"inline_keyboard": []},
        )
        second, created_second = await repo.enqueue(
            conversation_id=conversation_id,
            dedup_key="order:demo:summary:v1",
            text="two",
        )
        assert created_first is True and created_second is False
        assert first.id == second.id
        assert second.text_content == "one"
        await session.commit()


async def test_outbox_delivery_errors_are_classified(clean_db: Database) -> None:
    t = get_translator()

    # 403 → undeliverable.
    messaging = FakeMessaging()
    messaging.send_error = TelegramAPIError("sendMessage", 403, "Forbidden: bot was blocked")
    processor = build_processor(clean_db, messaging)
    await send(processor, message_update(5101, text="/start", chat_id=5801, message_id=10))
    async with clean_db.session_factory() as session:
        row = (
            await session.execute(
                select(OutboundRow).where(OutboundRow.dedup_key == "update:5101:0")
            )
        ).scalar_one()
        assert row.status is OutboundStatus.UNDELIVERABLE
        assert row.last_error == "telegram_403"
        update_row = await session.get(TelegramUpdate, 5101)
        assert update_row is not None and update_row.status is TelegramUpdateStatus.DONE

    # 5xx после retry клиента → failed (заказ/состояние не откатываются).
    messaging.send_error = TelegramAPIError("sendMessage", 502, "Bad Gateway")
    await send(processor, message_update(5102, text="/start", chat_id=5801, message_id=11))
    async with clean_db.session_factory() as session:
        row = (
            await session.execute(
                select(OutboundRow).where(OutboundRow.dedup_key == "update:5102:0")
            )
        ).scalar_one()
        assert row.status is OutboundStatus.FAILED
        assert row.last_error == "telegram_502"
        update_row = await session.get(TelegramUpdate, 5102)
        assert update_row is not None and update_row.status is TelegramUpdateStatus.DONE

    # Таймаут → uncertain: автоматически не переотправляется.
    messaging.send_error = httpx.ReadTimeout("timed out")
    await send(processor, message_update(5103, text="/start", chat_id=5801, message_id=12))
    async with clean_db.session_factory() as session:
        row = (
            await session.execute(
                select(OutboundRow).where(OutboundRow.dedup_key == "update:5103:0")
            )
        ).scalar_one()
        assert row.status is OutboundStatus.UNCERTAIN
        assert row.last_error == "ReadTimeout"

    messaging.send_error = None
    sent_before = len(messaging.sent)
    report = await OutboxDeliverer(clean_db.session_factory, messaging).deliver_update(5103)
    assert report.sent == 0 and report.uncertain == 0
    assert len(messaging.sent) == sent_before
    async with clean_db.session_factory() as session:
        row = (
            await session.execute(
                select(OutboundRow).where(OutboundRow.dedup_key == "update:5103:0")
            )
        ).scalar_one()
        assert row.status is OutboundStatus.UNCERTAIN
        assert row.attempts == 1
        assert t.t("en", "welcome")


async def test_outbox_stale_sending_becomes_uncertain_and_pending_is_sent(
    clean_db: Database,
) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    await send(processor, message_update(5201, text="/start", chat_id=5901, message_id=10))
    async with clean_db.session_factory() as session:
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == 5901)
            )
        ).scalar_one()
        conversation_id = conversation.id
        repo = OutboxRepository(session)
        stale, _ = await repo.enqueue(
            conversation_id=conversation_id,
            dedup_key="update:6001:0",
            text="stale",
        )
        pending, _ = await repo.enqueue(
            conversation_id=conversation_id,
            dedup_key="update:6001:1",
            text="fresh",
            reply_markup={"inline_keyboard": [[{"text": "OK", "callback_data": "menu:order"}]]},
        )
        # Имитация падения процесса после перевода в sending, но до отправки.
        await repo.mark_sending(stale.id)
        await session.commit()
        stale_id, pending_id = stale.id, pending.id

    sent_before = len(messaging.sent)
    report = await OutboxDeliverer(clean_db.session_factory, messaging).deliver_update(6001)
    assert report.uncertain == 1
    assert report.sent == 1
    assert len(messaging.sent) == sent_before + 1
    sent = messaging.sent[-1]
    assert sent.chat_id == 5901 and sent.text == "fresh"
    assert sent.reply_markup is not None

    async with clean_db.session_factory() as session:
        stale_row = await session.get(OutboundRow, stale_id, populate_existing=True)
        pending_row = await session.get(OutboundRow, pending_id, populate_existing=True)
        assert stale_row is not None and stale_row.status is OutboundStatus.UNCERTAIN
        assert stale_row.last_error == "stale_sending"
        assert stale_row.telegram_message_id is None
        assert pending_row is not None and pending_row.status is OutboundStatus.SENT
        assert pending_row.telegram_message_id is not None

    # Повторная доставка ничего не переотправляет.
    again = await OutboxDeliverer(clean_db.session_factory, messaging).deliver_update(6001)
    assert again.sent == 0 and again.failed == 0 and again.undeliverable == 0
    assert len(messaging.sent) == sent_before + 1


async def test_callback_answer_failure_does_not_rollback_action(clean_db: Database) -> None:
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)
    chat_id = 5951
    await send(processor, message_update(5301, text="/start", chat_id=chat_id, message_id=10))

    messaging.callback_error = TelegramAPIError("answerCallbackQuery", 500, "oops")
    await send(
        processor,
        callback_update(5302, callback_id="cb-5302", data="lang:en", chat_id=chat_id),
    )
    async with clean_db.session_factory() as session:
        customer = (
            await session.execute(select(Customer).where(Customer.telegram_user_id == chat_id))
        ).scalar_one()
        pref = await session.get(CustomerLanguagePreference, customer.id)
        assert pref is not None and pref.language_code == "en"
        welcome = (
            await session.execute(
                select(OutboundRow).where(OutboundRow.dedup_key == "update:5302:0")
            )
        ).scalar_one()
        assert welcome.status is OutboundStatus.SENT
        update_row = await session.get(TelegramUpdate, 5302)
        assert update_row is not None and update_row.status is TelegramUpdateStatus.DONE


async def test_customer_language_and_conversation_helpers(clean_db: Database) -> None:
    """Прямая проверка репозиториев клиентов/диалогов на реальной БД."""
    async with clean_db.session_factory() as session:
        customers = CustomerRepository(session)
        customer = await customers.upsert_customer(
            telegram_user_id=777, username="u1", first_name="First"
        )
        assert await customers.get_language_code(customer.id) is None
        await customers.set_language(customer.id, "uz", source=LanguageSource.ONBOARDING)
        await session.commit()
    async with clean_db.session_factory() as session:
        customers = CustomerRepository(session)
        customer = await customers.upsert_customer(
            telegram_user_id=777, username="u2", first_name="Second"
        )
        assert await customers.get_language_code(customer.id) == "uz"
        await customers.set_language(customer.id, "ar", source=LanguageSource.SETTINGS)
        await session.commit()
    async with clean_db.session_factory() as session:
        customers = CustomerRepository(session)
        assert await customers.get_language_code(customer.id) == "ar"
        channel = await customers.upsert_channel(
            customer_id=customer.id,
            channel_type="telegram_bot",
            bot_id=TEST_BOT_ID,
            external_chat_id=777,
            external_user_id=777,
        )
        conversations = ConversationRepository(session)
        conversation = await conversations.get_or_create(
            customer_id=customer.id,
            customer_channel_id=channel.id,
            channel_type="telegram_bot",
            bot_id=TEST_BOT_ID,
            external_chat_id=777,
        )
        assert conversation.flow_state is FlowState.LANGUAGE
        assert await conversations.acquire_lease(conversation.id, lease_seconds=30) is True
        assert await conversations.acquire_lease(conversation.id, lease_seconds=30) is False
        await conversations.release_lease(conversation.id)
        assert await conversations.acquire_lease(conversation.id, lease_seconds=30) is True
        await conversations.set_language_state(conversation.id, flow_state=FlowState.IDLE)
        await session.commit()
    async with clean_db.session_factory() as session:
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == 777)
            )
        ).scalar_one()
        assert conversation.flow_state is FlowState.IDLE
        assert conversation.version == 1
        # Повторный get_or_create возвращает тот же диалог.
        again = await ConversationRepository(session).get_or_create(
            customer_id=conversation.customer_id,
            customer_channel_id=conversation.customer_channel_id,
            channel_type="telegram_bot",
            bot_id=TEST_BOT_ID,
            external_chat_id=777,
        )
        assert again.id == conversation.id
