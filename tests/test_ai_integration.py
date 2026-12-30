"""Интеграционные тесты AI-слоя через webhook-процессор.

Проверяется согласие, redaction, вызов AI только после согласия, ответы
backend/БД вместо генерации, лимиты/предохранитель и деградация на кнопки.
Нужен TEST_DATABASE_URL; таблицы очищаются перед каждым тестом.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from aiogram.types import Update
from sqlalchemy import select, text

from app.ai.base import (
    AIResponseInvalidError,
    CatalogHint,
    ExtractionResult,
    FaqMatchResult,
    FaqSnippet,
)
from app.ai.chain import AIChain
from app.ai.guard import AiUsageGuard
from app.ai.policy import AiHandlerConfig
from app.channels.base import OutboundMessage, SentMessage
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.keyboards import main_reply_keyboard
from app.channels.telegram.webhook import WebhookProcessor
from app.config import Settings
from app.db.models.admins import AdminAuditLog
from app.db.models.ai import AiInteraction, AiRuntimeState, AiUsageDaily
from app.db.models.calendar import DailyCapacity, PreorderCalendar
from app.db.models.catalog import KnowledgeEntry, KnowledgeTranslation, Product
from app.db.models.conversations import Conversation
from app.db.models.customers import CustomerConsent
from app.db.models.ordering import Order, SupportTicket, SupportTicketStatus
from app.db.repositories.orders import OrderRepository
from app.db.session import Database
from app.domain.conversations.states import FlowState, HandlingMode
from app.domain.ordering.statuses import (
    FulfillmentMode,
    FulfillmentType,
    OrderStatus,
)
from app.i18n.translator import get_translator
from app.services.ai import AiService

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
        self._next_id = 1000
        self.deleted: list[tuple[int, int]] = []

    async def send_text(self, message: OutboundMessage) -> SentMessage:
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
    chat_id: int = 8001,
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
    chat_id: int = 8001,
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


def contact_update(
    update_id: int,
    *,
    phone_number: str,
    first_name: str = "Test",
    user_id: int | None = None,
    chat_id: int = 8001,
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
    chat_id: int = 8001,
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

    async def location(self, latitude: float, longitude: float) -> list[OutboundMessage]:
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


class RecordingProvider:
    """Провайдер-заглушка: записывает всё, что хотел отправить AI."""

    def __init__(
        self,
        name: str = "gemini",
        *,
        extraction: ExtractionResult | None = None,
        faq: FaqMatchResult | None = None,
        error: Exception | None = None,
        faq_error: Exception | None = None,
        last_usage: tuple[int | None, int | None] = (None, None),
    ) -> None:
        self.name = name
        self.model = f"{name}-model"
        self.last_usage = last_usage
        self.extraction = extraction
        self.faq = faq
        self.error = error
        self.faq_error = faq_error
        self.extract_calls: list[dict[str, Any]] = []
        self.faq_calls: list[dict[str, Any]] = []

    async def extract(
        self,
        text: str,
        locale: str,
        allowed_intents: Sequence[str],
        catalog_hints: Sequence[CatalogHint],
    ) -> ExtractionResult | None:
        self.extract_calls.append(
            {
                "text": text,
                "locale": locale,
                "allowed_intents": tuple(allowed_intents),
                "catalog": [hint.model_dump() for hint in catalog_hints],
            }
        )
        if self.error is not None:
            raise self.error
        return self.extraction

    async def match_faq(
        self,
        question: str,
        locale: str,
        verified_faq_snippets: Sequence[FaqSnippet],
    ) -> FaqMatchResult | None:
        self.faq_calls.append(
            {
                "question": question,
                "locale": locale,
                "snippets": [snippet.model_dump() for snippet in verified_faq_snippets],
            }
        )
        if self.faq_error is not None:
            raise self.faq_error
        return self.faq


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "environment": "test",
        "ai_enabled": True,
        "ai_provider_chain": "gemini,cloudflare,groq",
        "ai_provider_chain_version": "v1",
        "ai_policy_version": "v1",
        "gemini_api_key": "AQ.test-key",
        "ai_daily_request_limit": 60,
        "ai_rpm_limit": 8,
        "ai_customer_daily_limit": 20,
        "ai_customer_cooldown_seconds": 0,
        "ai_alert_window_seconds": 900,
        "timezone": "Africa/Cairo",
    }
    values.update(overrides)
    return Settings(**values)


def build_ai_processor(
    db: Database,
    messaging: FakeMessaging,
    providers: Sequence[RecordingProvider],
    *,
    settings: Settings | None = None,
    clock: Callable[[], datetime] = lambda: FIXED_NOW,
) -> WebhookProcessor:
    resolved = settings or make_settings()
    guard = AiUsageGuard(db.session_factory, resolved, clock=clock)
    chain = AIChain(
        list(providers),
        total_timeout_ms=resolved.ai_total_timeout_ms,
        guard=guard,
    )
    handler = BotHandler(
        get_translator(),
        clock=clock,
        ai_config=AiHandlerConfig.from_settings(
            resolved, chain.active_provider_names
        ),
    )
    return WebhookProcessor(
        bot_id=TEST_BOT_ID,
        session_factory=db.session_factory,
        messaging=messaging,
        handler=handler,
        lease_seconds=30,
        bootstrap_owner_telegram_id=0,
        ai_service=AiService(db.session_factory, chain),
    )


def callbacks(reply_markup: dict[str, Any] | None) -> list[str]:
    assert reply_markup is not None
    return [button["callback_data"] for row in reply_markup["inline_keyboard"] for button in row]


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


async def get_conversation(db: Database, chat_id: int) -> Conversation:
    async with db.session_factory() as session:
        return (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == chat_id)
            )
        ).scalar_one()


async def seed_day(db: Database, day: date, *, max_orders: int = 10) -> None:
    async with db.session_factory() as session:
        session.add(PreorderCalendar(date=day, is_enabled=True))
        await session.flush()
        session.add(
            DailyCapacity(date=day, max_orders=max_orders, is_closed=False)
        )
        await session.commit()


async def seed_knowledge(
    db: Database,
    key: str,
    translations: dict[str, tuple[str, str]],
    *,
    sort_order: int = 0,
) -> uuid.UUID:
    async with db.session_factory() as session:
        entry = KnowledgeEntry(
            key=key, category="general", is_active=True, sort_order=sort_order
        )
        session.add(entry)
        await session.flush()
        for locale, (question, answer) in translations.items():
            session.add(
                KnowledgeTranslation(
                    entry_id=entry.id,
                    locale=locale,
                    question=question,
                    answer=answer,
                )
            )
        await session.commit()
        return entry.id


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
    yield db


# ---------- Согласие и /privacy ----------


async def test_language_selection_grants_consent_and_free_text_answers_immediately(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    provider = RecordingProvider(
        extraction=ExtractionResult(intent="catalog", confidence=0.95),
        last_usage=(11, 4),
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    chat_id = 8001
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")

    # Согласие на AI фиксируется при выборе языка вместе с подсказкой в приветствии.
    async with clean_db.session_factory() as session:
        consent = (await session.execute(select(CustomerConsent))).scalar_one()
        assert consent.revoked_at is None
        assert consent.policy_version == "v1"
        assert consent.provider_chain_version == "v1"
        assert consent.source == "language_selected"
        consent_id = consent.id
        assert list((await session.execute(select(AiInteraction))).scalars()) == []
        assert list((await session.execute(select(AiUsageDaily))).scalars()) == []

    # Первый же свободный текст получает ответ AI, без экрана подтверждения.
    replies = await driver.text("hello")
    assert len(replies) == 1
    assert not replies[0].text.startswith(t.t("en", "ai.consent.title"))
    assert replies[0].text.startswith(t.t("en", "catalog.title"))
    assert len(provider.extract_calls) == 1
    call = provider.extract_calls[0]
    assert call["text"] == "hello"
    assert call["locale"] == "en"
    assert set(call["allowed_intents"]) == {
        "greeting",
        "thanks",
        "goodbye",
        "operator",
        "catalog",
        "cart_add",
        "faq",
        "order",
        "other",
    }
    assert {item["sku"] for item in call["catalog"]} == {
        "samosa_beef",
        "samosa_chicken",
        "tomato_juice_1l",
    }
    for item in call["catalog"]:
        assert set(item) == {"product_id", "sku", "name", "pack_size"}
    payload_text = json.dumps(call, ensure_ascii=False)
    # В AI не уходят цены, Telegram ID/username/имя клиента.
    assert "price" not in payload_text.lower()
    assert "110" not in payload_text and "EGP" not in payload_text
    assert "tester" not in payload_text and "Test" not in payload_text

    async with clean_db.session_factory() as session:
        interaction = (await session.execute(select(AiInteraction))).scalar_one()
        assert interaction.provider == "gemini"
        assert interaction.model == "gemini-model"
        assert interaction.purpose == "extract"
        assert interaction.status == "ok"
        assert interaction.consent_id == consent_id
        assert interaction.input_tokens == 11 and interaction.output_tokens == 4
        usage = await session.get(
            AiUsageDaily, {"provider": "gemini", "usage_date": FIXED_NOW.date()}
        )
        assert usage is not None
        assert usage.requests == 1 and usage.failures == 0
        assert usage.input_tokens == 11 and usage.output_tokens == 4


async def test_consent_callback_before_language_is_stale(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    provider = RecordingProvider()
    processor = build_ai_processor(clean_db, messaging, [provider])
    driver = Driver(processor, messaging, 8002)
    await driver.text("/start")  # экран выбора языка

    replies, answers = await driver.cb("ai:consent:accept")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "error.stale_button")
    assert answers[0]["show_alert"] is True
    assert provider.extract_calls == []


async def test_privacy_revoke_buttons_mode_and_privacy_accept(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    provider = RecordingProvider(
        extraction=ExtractionResult(intent="other", confidence=0.9)
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    chat_id = 8003
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")

    # Старые кнопки запроса согласия больше не показываются и считаются устаревшими.
    replies, answers = await driver.cb("ai:consent:decline")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "error.stale_button")
    assert answers[0]["show_alert"] is True

    replies = await driver.text("/privacy")
    assert replies[0].text == (
        t.t("en", "privacy.title")
        + "\n\n"
        + t.t(
            "en",
            "privacy.text",
            active_providers="Google Gemini",
            retention_days="30",
        )
    )
    assert callbacks(replies[0].reply_markup) == ["privacy:ai:revoke"]

    replies, answers = await driver.cb("privacy:ai:revoke")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("en", "ai.consent.revoked")
    async with clean_db.session_factory() as session:
        consent = (await session.execute(select(CustomerConsent))).scalar_one()
        assert consent.revoked_at == FIXED_NOW

    # Явный отзыв не включает AI молча при следующем свободном тексте.
    replies = await driver.text("hello again")
    assert replies[0].text == t.t("en", "ai.buttons_mode")
    assert provider.extract_calls == []

    # /privacy снова предлагает включить AI.
    replies = await driver.text("/privacy")
    assert callbacks(replies[0].reply_markup) == ["privacy:ai:accept"]

    replies, answers = await driver.cb("privacy:ai:accept")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("en", "ai.consent.granted")
    async with clean_db.session_factory() as session:
        active = (
            await session.execute(
                select(CustomerConsent).where(CustomerConsent.revoked_at.is_(None))
            )
        ).scalar_one()
        assert active.source == "privacy"

    replies = await driver.text("hello after consent")
    assert len(provider.extract_calls) == 1
    assert replies[0].text == t.t("en", "ai.not_understood")


async def test_consent_is_regranted_on_chain_or_policy_version_change(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    provider = RecordingProvider(
        extraction=ExtractionResult(intent="other", confidence=0.9)
    )
    chat_id = 8004
    processor_v1 = build_ai_processor(clean_db, messaging, [provider])
    driver = Driver(processor_v1, messaging, chat_id, start_update_id=10_000)
    await driver.onboard("en")

    # Новая версия цепочки: старое согласие не подходит, но экран подтверждения
    # не показывается — согласие новой версии оформляется с первым свободным текстом.
    processor_v2 = build_ai_processor(
        clean_db,
        messaging,
        [provider],
        settings=make_settings(ai_provider_chain_version="v2"),
    )
    driver_v2 = Driver(processor_v2, messaging, chat_id, start_update_id=11_000)
    driver_v2.message_id = 500  # уникальные message_id для дедупликации update
    replies, answers = await driver_v2.cb("ai:consent:accept")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "error.stale_button")
    replies = await driver_v2.text("hello v2")
    assert not replies[0].text.startswith(t.t("en", "ai.consent.title"))
    assert replies[0].text == t.t("en", "ai.not_understood")
    assert len(provider.extract_calls) == 1
    async with clean_db.session_factory() as session:
        rows = list((await session.execute(select(CustomerConsent))).scalars())
        assert {
            (row.policy_version, row.provider_chain_version, row.source)
            for row in rows
        } == {
            ("v1", "v1", "language_selected"),
            ("v1", "v2", "first_free_text"),
        }
        assert all(row.revoked_at is None for row in rows)

    # Новая версия политики: согласие снова оформляется автоматически.
    processor_p2 = build_ai_processor(
        clean_db,
        messaging,
        [provider],
        settings=make_settings(
            ai_provider_chain_version="v2", ai_policy_version="v2"
        ),
    )
    driver_p2 = Driver(processor_p2, messaging, chat_id, start_update_id=12_000)
    driver_p2.message_id = 900
    replies = await driver_p2.text("hello policy v2")
    assert replies[0].text == t.t("en", "ai.not_understood")
    assert len(provider.extract_calls) == 2
    async with clean_db.session_factory() as session:
        rows = list(
            (
                await session.execute(
                    select(CustomerConsent).where(CustomerConsent.revoked_at.is_(None))
                )
            ).scalars()
        )
        assert {
            (row.policy_version, row.provider_chain_version, row.source)
            for row in rows
        } == {
            ("v1", "v1", "language_selected"),
            ("v1", "v2", "first_free_text"),
            ("v2", "v2", "first_free_text"),
        }
        interactions = list((await session.execute(select(AiInteraction))).scalars())
        assert len(interactions) == 2
        current_consent = next(
            row for row in rows if (row.policy_version, row.provider_chain_version) == ("v2", "v2")
        )
        assert current_consent.id in {row.consent_id for row in interactions}


async def test_consent_revoke_via_privacy(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    provider = RecordingProvider(
        extraction=ExtractionResult(intent="other", confidence=0.9)
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    chat_id = 8005
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")

    replies = await driver.text("/privacy")
    assert "Google Gemini" in replies[0].text
    assert callbacks(replies[0].reply_markup) == ["privacy:ai:revoke"]

    replies, answers = await driver.cb("privacy:ai:revoke")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("en", "ai.consent.revoked")
    async with clean_db.session_factory() as session:
        consent = (await session.execute(select(CustomerConsent))).scalar_one()
        assert consent.revoked_at == FIXED_NOW

    # После отзыва AI не вызывается: показываем режим кнопок, не запрос согласия.
    replies = await driver.text("hello again")
    assert replies[0].text == t.t("en", "ai.buttons_mode")
    assert provider.extract_calls == []
    # Старая кнопка «Отозвать» уже не активна, /privacy снова предлагает включить.
    replies = await driver.text("/privacy")
    assert callbacks(replies[0].reply_markup) == ["privacy:ai:accept"]

    # После отзыва подсказка про AI при смене языка не показывается.
    replies, answers = await driver.cb("lang:ru")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("ru", "language.changed")
    assert replies[0].reply_markup == main_reply_keyboard(t, "ru")


async def test_language_selected_uses_reply_menu_and_free_text_answers_immediately(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    provider = RecordingProvider(
        extraction=ExtractionResult(intent="other", confidence=0.95),
        last_usage=(10, 3),
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    chat_id = 8030
    driver = Driver(processor, messaging, chat_id)

    await driver.text("/start")
    replies, answers = await driver.cb("lang:en")
    assert answers[0]["text"] is None
    expected = t.t("en", "welcome") + "\n\n" + t.t("en", "welcome.ai_hint")
    assert replies[0].text == expected
    # Меню — reply-кнопки у поля ввода текста.
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")
    assert [button["text"] for row in replies[0].reply_markup["keyboard"] for button in row] == [
        t.t("en", key)
        for key in (
            "menu.order",
            "menu.orders",
            "menu.language",
            "menu.support",
            "menu.about",
        )
    ]

    # Кнопка reply-меню работает сразу после выбора языка и не уходит в AI.
    replies = await driver.text(t.t("en", "menu.order"))
    assert replies[0].text.startswith(t.t("en", "catalog.title"))
    assert provider.extract_calls == []

    # Свободный текст после выбора языка сразу получает ответ AI (без запроса согласия).
    replies = await driver.text("tell me about samosa")
    assert replies[0].text == t.t("en", "ai.not_understood")
    assert len(provider.extract_calls) == 1

    # Inline-кнопка меню тоже продолжает работать.
    replies, answers = await driver.cb("menu:order")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("en", "catalog.title"))

    # Смена языка уже выбравшим клиентом тоже напоминает про кнопки и AI,
    # а reply-меню переключается на новый язык.
    replies, answers = await driver.cb("lang:ru")
    assert answers[0]["text"] is None
    assert replies[0].text == (
        t.t("ru", "language.changed") + "\n\n" + t.t("ru", "welcome.ai_hint")
    )
    assert replies[0].reply_markup == main_reply_keyboard(t, "ru")
    replies = await driver.text(t.t("ru", "menu.order"))
    assert replies[0].text.startswith(t.t("ru", "catalog.title"))


async def test_language_selected_message_without_ai_does_not_mention_ai(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_ai_processor(
        clean_db,
        messaging,
        [],
        settings=make_settings(ai_enabled=False),
    )
    chat_id = 8031
    driver = Driver(processor, messaging, chat_id)

    await driver.text("/start")
    replies, answers = await driver.cb("lang:en")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("en", "welcome")
    assert "AI" not in replies[0].text
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")

    replies = await driver.text("hello")
    assert replies[0].text == t.t("en", "error.ai_unavailable")
    replies, answers = await driver.cb("lang:ru")
    assert replies[0].text == t.t("ru", "language.changed")
    assert replies[0].reply_markup == main_reply_keyboard(t, "ru")


# ---------- Redaction и запрет PII ----------


async def test_sensitive_text_and_location_are_never_sent_to_ai(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    provider = RecordingProvider(
        extraction=ExtractionResult(intent="other", confidence=0.9)
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    chat_id = 8006
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")
    assert provider.extract_calls == []

    for sensitive in (
        "my phone is +20 100 123 4567",
        "email me at client@example.com",
        "street 12, building 3",
        "order #12345",
        "my name is John",
        "IBAN EG380019000500000000263180002",
        "30.044400, 31.235700",
    ):
        replies = await driver.text(sensitive)
        assert replies[0].text == t.t("en", "ai.pii_blocked"), sensitive

    replies = await driver.location(30.0444, 31.2357)
    assert replies[0].text == t.t("en", "error.open_menu")
    assert provider.extract_calls == []

    # Чистый текст после этого по-прежнему обрабатывается AI.
    replies = await driver.text("what drinks do you have")
    assert replies[0].text == t.t("en", "ai.not_understood")
    assert len(provider.extract_calls) == 1
    assert provider.extract_calls[0]["text"] == "what drinks do you have"


# ---------- Извлечение намерения, корзина и FAQ ----------


async def test_ai_cart_add_offers_backend_priced_options_and_waits_for_confirmation(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    ids = await product_ids(clean_db)
    provider = RecordingProvider(
        extraction=ExtractionResult(
            intent="cart_add",
            confidence=0.92,
            product_id=str(ids["samosa_beef"]),
            quantity=8,
            fulfillment_mode="delivery",
            language="en",
        )
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    chat_id = 8007
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")

    replies = await driver.text("I want 8 beef samosas")
    assert replies[0].text == t.t("en", "ai.add_clarify")
    buttons = keyboard_buttons(replies[0].reply_markup)
    # 8 штук = 2 упаковки по 4; цены и итог считает backend из БД.
    assert buttons["ai:add:samosa_beef:2"] == t.t(
        "en",
        "ai.add_option",
        name="Beef samosa",
        qty="2",
        unit="pack of 4 pcs",
        total="220.00 EGP",
    )
    assert buttons["ai:add:samosa_beef:3"] == t.t(
        "en",
        "ai.add_option",
        name="Beef samosa",
        qty="3",
        unit="pack of 4 pcs",
        total="330.00 EGP",
    )
    assert all(key.startswith("ai:add:") for key in buttons)
    # До подтверждения корзина не меняется.
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.context.get("cart_items") in (None, [])

    # Неверное нажатие не меняет корзину и получает понятный ответ.
    replies, answers = await driver.cb("ai:add:samosa_beef:0")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "error.invalid_quantity")
    assert answers[0]["show_alert"] is True

    replies, answers = await driver.cb("ai:add:samosa_beef:2")
    assert answers[0]["text"] is None
    assert "Beef samosa: 2 × pack of 4 pcs — 220.00 EGP" in replies[0].text
    assert "Total: 220.00 EGP" in replies[0].text
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.CART
    assert [entry["units"] for entry in conversation.context["cart_items"]] == [2]

    # «2 самсы» меньше упаковки: backend предлагает 1 или 2 упаковки,
    # никогда не создавая позицию на 2 шт. в обход кратности 4.
    provider.extraction = ExtractionResult(
        intent="cart_add",
        confidence=0.9,
        product_id=str(ids["samosa_beef"]),
        quantity=2,
    )
    replies = await driver.text("maybe 2 samosas")
    buttons = keyboard_buttons(replies[0].reply_markup)
    assert "ai:add:samosa_beef:1" in buttons and "ai:add:samosa_beef:2" in buttons
    assert "220.00 EGP" in buttons["ai:add:samosa_beef:2"]
    replies, answers = await driver.cb("ai:add:samosa_beef:1")
    assert answers[0]["text"] is None
    assert "Beef samosa: 3 × pack of 4 pcs — 330.00 EGP" in replies[0].text

    # В payload AI не попадают состав заказа, username, ID чата и имя.
    provider.extraction = ExtractionResult(intent="other", confidence=0.9)
    await driver.text("hello from cart")
    payload_text = json.dumps(provider.extract_calls[-1], ensure_ascii=False)
    assert "cart_items" not in payload_text.lower()
    assert "units" not in payload_text.lower()
    assert "220.00" not in payload_text and "330.00" not in payload_text
    assert "tester" not in payload_text and str(chat_id) not in payload_text
    assert "Test" not in payload_text


async def test_ai_free_text_pickup_goes_to_phone_review_and_submits(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    ids = await product_ids(clean_db)
    await seed_day(clean_db, TODAY)
    provider = RecordingProvider(
        extraction=ExtractionResult(
            intent="cart_add",
            confidence=0.93,
            product_id=str(ids["samosa_chicken"]),
            quantity=2,
            fulfillment_mode="pickup",
            language="ru",
        )
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    chat_id = 8009
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("ru")

    # «Хочу 2 самсы с курицей самовывоз» → сразу заказ на самовывоз и шаг телефона.
    replies = await driver.text("хочу 2 самсы с курицей самовывоз")
    assert len(replies) == 1
    assert replies[0].text == t.t("ru", "contact.ask")
    assert replies[0].reply_markup == {
        "keyboard": [
            [{"text": t.t("ru", "contact.button"), "request_contact": True}]
        ],
        "one_time_keyboard": True,
        "resize_keyboard": True,
    }
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_PHONE
    assert conversation.context["fulfillment_type"] == "pickup"
    assert conversation.context["selected_date"] == TODAY.isoformat()
    assert conversation.context["cart_items"] == [
        {"product_id": str(ids["samosa_chicken"]), "units": 1}
    ]
    order_id = uuid.UUID(str(conversation.context["draft_order_id"]))
    async with clean_db.session_factory() as session:
        order = await OrderRepository(session).get(order_id)
        assert order is not None
        items = await OrderRepository(session).get_items(order_id)
    assert order.status is OrderStatus.DRAFT
    assert order.fulfillment_type is FulfillmentType.PICKUP
    assert order.scheduled_date == TODAY
    assert order.subtotal == Decimal("85.00")
    assert order.total == Decimal("85.00")
    assert order.contact_phone is None
    # 2 штуки самсы = 1 упаковка (4 шт.), не 2 штуки в обход кратности.
    assert [
        (item.fulfillment_mode, item.units, item.qty_pieces) for item in items
    ] == [(FulfillmentMode.PREORDER, 1, 4)]

    # Телефон и Telegram сохраняются, сразу открывается предпросмотр заказа.
    replies = await driver.contact("+201001234567")
    assert len(replies) == 2
    assert replies[0].text == t.t("ru", "common.done")
    assert replies[0].reply_markup == main_reply_keyboard(t, "ru")
    review = replies[1]
    assert t.t("ru", "review.title") in review.text
    assert "Самса с курицей" in review.text
    assert t.t("ru", "fulfillment.pickup") in review.text
    assert t.t("ru", "review.phone", phone="+201001234567") in review.text
    assert t.t("ru", "review.telegram", telegram="@tester") in review.text
    assert callbacks(review.reply_markup) == [
        "review:submit",
        "review:edit",
        "flow:cancel",
    ]
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.REVIEWING_DRAFT

    replies, answers = await driver.cb("review:submit")
    assert answers[0]["text"] is None
    assert [reply.text for reply in replies] == [t.t("ru", "review.sent")]
    async with clean_db.session_factory() as session:
        submitted = await OrderRepository(session).get(order_id)
        assert submitted is not None
    assert submitted.status is OrderStatus.PENDING_ADMIN_APPROVAL
    assert submitted.fulfillment_type is FulfillmentType.PICKUP
    assert submitted.contact_phone == "+201001234567"
    assert submitted.contact_telegram_user_id == chat_id
    assert submitted.contact_telegram_username == "tester"
    assert submitted.contact_telegram_first_name == "Test"
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.AWAITING_ADMIN_APPROVAL


async def test_ai_pickup_uses_requested_date_and_reports_unavailable_without_draft(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    ids = await product_ids(clean_db)
    await seed_day(clean_db, TODAY)
    await seed_day(clean_db, TOMORROW)
    provider = RecordingProvider(
        extraction=ExtractionResult(
            intent="cart_add",
            confidence=0.9,
            product_id=str(ids["tomato_juice_1l"]),
            quantity=3,
            fulfillment_mode="pickup",
            requested_date=TOMORROW,
        )
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    chat_id = 8010
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")

    # Явная дата из фразы уважается, сок без упаковки — 3 единицы.
    replies = await driver.text("3 juices tomorrow pickup")
    assert replies[0].text == t.t("en", "contact.ask")
    conversation = await get_conversation(clean_db, chat_id)
    assert conversation.flow_state is FlowState.ENTERING_PHONE
    assert conversation.context["selected_date"] == TOMORROW.isoformat()
    assert conversation.context["cart_items"] == [
        {"product_id": str(ids["tomato_juice_1l"]), "units": 3}
    ]
    order_id = uuid.UUID(str(conversation.context["draft_order_id"]))
    async with clean_db.session_factory() as session:
        order = await OrderRepository(session).get(order_id)
        assert order is not None
        items = await OrderRepository(session).get_items(order_id)
    assert order.scheduled_date == TOMORROW
    assert order.subtotal == Decimal("255.00")
    assert [(item.units, item.qty_pieces) for item in items] == [(3, 3)]

    # Недоступная дата: локализованное пояснение, черновик не создаётся.
    provider.extraction = ExtractionResult(
        intent="cart_add",
        confidence=0.9,
        product_id=str(ids["samosa_beef"]),
        quantity=4,
        fulfillment_mode="pickup",
        requested_date=date(2026, 12, 28),
    )
    chat_id2 = 8011
    driver2 = Driver(processor, messaging, chat_id2, start_update_id=11_000)
    await driver2.onboard("en")
    replies = await driver2.text("4 beef samosas pickup on december 28")
    assert len(replies) == 1
    assert replies[0].text == t.t("en", "calendar.unavailable")
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")
    conversation2 = await get_conversation(clean_db, chat_id2)
    assert conversation2.flow_state is FlowState.IDLE
    assert "draft_order_id" not in conversation2.context
    async with clean_db.session_factory() as session:
        orders = list((await session.execute(select(Order))).scalars().all())
    assert [o.id for o in orders] == [order_id]


async def test_ai_faq_returns_db_translation_and_filters_price_entries(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    faq_ok = await seed_knowledge(
        clean_db,
        "faq-payment",
        {
            "ar": ("كيف أدفع؟", "الدفع نقدًا عند الاستلام."),
            "en": ("How do I pay?", "You pay cash on receipt."),
        },
    )
    await seed_knowledge(
        clean_db,
        "faq-delivery",
        {"en": ("How much is delivery?", "Delivery costs 100 EGP.")},
        sort_order=1,
    )
    provider = RecordingProvider(
        extraction=ExtractionResult(intent="faq", confidence=0.9),
        faq=FaqMatchResult(knowledge_entry_id=str(faq_ok), confidence=0.85),
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    chat_id = 8008
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("ar")

    replies = await driver.text("كيف أدفع؟")
    assert len(provider.extract_calls) == 1
    assert provider.extract_calls[0]["locale"] == "ar"
    assert provider.extract_calls[0]["text"] == "كيف أدفع؟"
    assert len(provider.faq_calls) == 1
    faq_call = provider.faq_calls[0]
    assert faq_call["question"] == "كيف أدفع؟"
    assert [item["knowledge_entry_id"] for item in faq_call["snippets"]] == [
        str(faq_ok)
    ]
    # Ответ — локализованный текст из knowledge_translations, а не текст AI.
    assert replies[0].text == "الدفع نقدًا عند الاستلام."
    assert replies[0].reply_markup == main_reply_keyboard(t, "ar")

    # Неизвестный ID записи FAQ отклоняется без fallback: клиент получает
    # шаблонный ответ, а не сгенерированный текст, и следующий провайдер не зовётся.
    provider.faq = FaqMatchResult(knowledge_entry_id="ghost-entry", confidence=0.9)
    replies = await driver.text("سؤال آخر")
    assert replies[0].text == t.t("ar", "ai.faq_not_found")
    assert len(provider.faq_calls) == 2


async def test_ai_faq_with_empty_knowledge_base_reports_missing_answer(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    ids = await product_ids(clean_db)
    provider = RecordingProvider(
        extraction=ExtractionResult(
            intent="faq",
            confidence=0.95,
            product_id=str(ids["samosa_beef"]),
        ),
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    driver = Driver(processor, messaging, 8021)
    await driver.onboard("ru")

    # База знаний пуста: вопрос распознан как FAQ, но match_faq не вызывается —
    # клиент получает честный ответ про отсутствие проверенной записи и
    # описание распознанного товара из БД (а не «не удалось разобрать»).
    replies = await driver.text("а какой состав сомсы с говядиной?")
    assert provider.faq_calls == []
    expected_prefix = (
        "Самса с говядиной — Классическая самса с говядиной ручной лепки."
    )
    assert replies[0].text == expected_prefix + "\n\n" + t.t("ru", "ai.faq_not_found")
    assert replies[0].reply_markup == main_reply_keyboard(t, "ru")

    # Если товар не распознан, остаётся только сообщение об отсутствии ответа.
    provider.extraction = ExtractionResult(intent="faq", confidence=0.95)
    replies = await driver.text("а какие у вас часы работы?")
    assert replies[0].text == t.t("ru", "ai.faq_not_found")
    assert provider.faq_calls == []


async def test_ai_social_intents_use_backend_templates_and_unknown_suggests_operator(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    provider = RecordingProvider(
        extraction=ExtractionResult(intent="greeting", confidence=0.95)
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    driver = Driver(processor, messaging, 8022)
    await driver.onboard("ru")

    # Приветствие/благодарность/прощание: AI только распознаёт интент, а ответ —
    # локализованный шаблон backend; меню остаётся reply-клавиатурой.
    for intent, key in (
        ("greeting", "ai.greeting"),
        ("thanks", "ai.thanks"),
        ("goodbye", "ai.goodbye"),
    ):
        provider.extraction = ExtractionResult(intent=intent, confidence=0.95)
        replies = await driver.text(f"text-{intent}")
        assert replies[0].text == t.t("ru", key)
        assert replies[0].reply_markup == main_reply_keyboard(t, "ru")

    # Неизвестный вопрос без ответа в базе знаний: честное «не знаю» и
    # предложение связаться с оператором (кнопка «Помощь» / /support).
    provider.extraction = ExtractionResult(intent="other", confidence=0.9)
    replies = await driver.text("непонятный вопрос")
    assert replies[0].text == t.t("ru", "ai.not_understood")
    assert "не знаю" in replies[0].text
    assert "Помощь" in replies[0].text and "/support" in replies[0].text
    assert replies[0].reply_markup == main_reply_keyboard(t, "ru")

    # Низкая уверенность модели даёт тот же безопасный ответ, а не догадку.
    provider.extraction = ExtractionResult(intent="catalog", confidence=0.1)
    replies = await driver.text("что-то невнятное")
    assert replies[0].text == t.t("ru", "ai.not_understood")
    assert len(provider.extract_calls) == 5


async def test_ai_operator_intent_opens_support_ticket_immediately(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    provider = RecordingProvider(
        extraction=ExtractionResult(intent="operator", confidence=0.95)
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    chat_id = 8023
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("ru")

    replies = await driver.text("позови оператора")
    assert len(replies) == 1
    async with clean_db.session_factory() as session:
        ticket = (await session.execute(select(SupportTicket))).scalar_one()
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == chat_id)
            )
        ).scalar_one()
        audit = (
            await session.execute(
                select(AdminAuditLog).where(
                    AdminAuditLog.entity_id == str(ticket.id)
                )
            )
        ).scalars().all()

    assert replies[0].text == t.t(
        "ru", "support.ticket_opened", number=ticket.public_number
    )
    assert replies[0].reply_markup == main_reply_keyboard(t, "ru")
    assert conversation.handling_mode is HandlingMode.HUMAN
    assert conversation.flow_state is FlowState.SUPPORT
    assert ticket.status is SupportTicketStatus.OPEN
    assert [row.action for row in audit] == ["support.ticket.create"]

    # Диалог уже в human: следующее сообщение не уходит в AI и не получает
    # автоответа бота.
    replies = await driver.text("алло")
    assert replies == []
    assert len(provider.extract_calls) == 1


async def test_ai_invalid_product_or_schema_is_rejected_without_fallback(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    settings = make_settings(
        ai_provider_chain="gemini,groq", groq_api_key="gsk-test-key"
    )

    # 1) Валидная схема, но неизвестный товар.
    first = RecordingProvider(
        "gemini",
        extraction=ExtractionResult(
            intent="cart_add", confidence=0.9, product_id="ghost-product"
        ),
    )
    second = RecordingProvider(
        "groq", extraction=ExtractionResult(intent="catalog", confidence=0.9)
    )
    processor = build_ai_processor(
        clean_db, messaging, [first, second], settings=settings
    )
    driver = Driver(processor, messaging, 8009, start_update_id=20_000)
    await driver.onboard("en")

    replies = await driver.text("add ghost")
    assert replies[0].text == t.t("en", "error.ai_unavailable")
    assert len(first.extract_calls) == 1
    assert second.extract_calls == []

    # 2) Структурно невалидный ответ провайдера (лишние поля/цена).
    bad = RecordingProvider(
        "gemini", error=AIResponseInvalidError("extraction_schema")
    )
    second2 = RecordingProvider(
        "groq", extraction=ExtractionResult(intent="catalog", confidence=0.9)
    )
    processor2 = build_ai_processor(
        clean_db, messaging, [bad, second2], settings=settings
    )
    driver2 = Driver(processor2, messaging, 8010, start_update_id=21_000)
    await driver2.onboard("en")

    replies = await driver2.text("add something")
    assert replies[0].text == t.t("en", "error.ai_unavailable")
    assert len(bad.extract_calls) == 1
    assert second2.extract_calls == []

    async with clean_db.session_factory() as session:
        rows = list(
            (
                await session.execute(
                    select(AiInteraction).order_by(AiInteraction.created_at)
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 2
        assert {row.provider for row in rows} == {"gemini"}
        assert all(row.status == "invalid" for row in rows)
        assert all(row.error_code == "invalid_result" for row in rows)
        assert all(row.consent_id is not None for row in rows)
        # Невалидный ответ не открывает предохранитель.
        assert (await session.get(AiRuntimeState, "gemini")) is None


# ---------- Fallback, лимиты, предохранитель и деградация ----------


async def test_ai_fallback_failure_records_usage_and_buttons_keep_working(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    notified: list[tuple[str, ...]] = []

    async def notifier(providers: tuple[str, ...]) -> None:
        notified.append(providers)

    settings = make_settings(
        ai_provider_chain="gemini,groq", groq_api_key="gsk-test-key"
    )
    first = RecordingProvider("gemini", error=TimeoutError())
    second = RecordingProvider(
        "groq",
        extraction=ExtractionResult(intent="catalog", confidence=0.9),
        last_usage=(20, 6),
    )
    guard = AiUsageGuard(
        clean_db.session_factory, settings, clock=lambda: FIXED_NOW, notifier=notifier
    )
    chain = AIChain([first, second], guard=guard)
    handler = BotHandler(
        get_translator(),
        clock=lambda: FIXED_NOW,
        ai_config=AiHandlerConfig.from_settings(settings, chain.active_provider_names),
    )
    processor = WebhookProcessor(
        bot_id=TEST_BOT_ID,
        session_factory=clean_db.session_factory,
        messaging=messaging,
        handler=handler,
        lease_seconds=30,
        bootstrap_owner_telegram_id=0,
        ai_service=AiService(clean_db.session_factory, chain),
    )
    chat_id = 8011
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")

    # Gemini упал по таймауту → успех Groq; один вызов каждого провайдера.
    replies = await driver.text("show me the menu")
    assert len(first.extract_calls) == 1
    assert len(second.extract_calls) == 1
    assert replies[0].text.startswith(t.t("en", "catalog.title"))
    assert notified == []

    async with clean_db.session_factory() as session:
        rows = list((await session.execute(select(AiInteraction))).scalars())
        by_provider = {row.provider: row for row in rows}
        assert set(by_provider) == {"gemini", "groq"}
        assert by_provider["gemini"].status == "error"
        assert by_provider["gemini"].error_code == "timeout"
        assert by_provider["gemini"].input_tokens is None
        assert by_provider["groq"].status == "ok"
        assert by_provider["groq"].error_code is None
        assert by_provider["groq"].input_tokens == 20
        assert by_provider["groq"].output_tokens == 6
        assert all(row.consent_id is not None for row in rows)

        gemini_usage = await session.get(
            AiUsageDaily, {"provider": "gemini", "usage_date": FIXED_NOW.date()}
        )
        groq_usage = await session.get(
            AiUsageDaily, {"provider": "groq", "usage_date": FIXED_NOW.date()}
        )
        assert gemini_usage is not None
        assert (gemini_usage.requests, gemini_usage.failures) == (1, 1)
        assert groq_usage is not None
        assert (groq_usage.requests, groq_usage.failures) == (1, 0)
        assert (groq_usage.input_tokens, groq_usage.output_tokens) == (20, 6)
        gemini_state = await session.get(AiRuntimeState, "gemini")
        assert gemini_state is not None and gemini_state.open_until is not None
        groq_state = await session.get(AiRuntimeState, "groq")
        assert groq_state is not None and groq_state.open_until is None

    # Теперь падает и Groq, а Gemini уже открыт предохранителем: цепочка
    # не дёргает Gemini повторно и деградирует без исключений.
    second.error = RuntimeError("provider down")
    replies = await driver.text("one more question")
    assert len(first.extract_calls) == 1
    assert len(second.extract_calls) == 2
    assert replies[0].text == t.t("en", "error.ai_unavailable")
    assert replies[0].reply_markup == main_reply_keyboard(t, "en")
    # Открыты все настроенные провайдеры → владельцу уведомление один раз на окно.
    assert notified == [("gemini", "groq")]

    # Третий текст: оба провайдера пропущены предохранителем, уведомления нет.
    replies = await driver.text("third message")
    assert len(first.extract_calls) == 1
    assert len(second.extract_calls) == 2
    assert replies[0].text == t.t("en", "error.ai_unavailable")
    assert notified == [("gemini", "groq")]

    # Кнопки и заказ продолжают работать при полном отказе AI.
    replies, answers = await driver.cb("menu:order")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("en", "catalog.title"))
    replies, answers = await driver.cb("cat:add:samosa_beef")
    assert answers[0]["text"] is None
    assert "Beef samosa: 1 × pack of 4 pcs — 110.00 EGP" in replies[0].text

    async with clean_db.session_factory() as session:
        marker = await session.get(AiRuntimeState, "__all__")
        assert marker is not None and marker.last_notified_at == FIXED_NOW
        second_usage = await session.get(
            AiUsageDaily, {"provider": "groq", "usage_date": FIXED_NOW.date()}
        )
        assert second_usage is not None
        assert (second_usage.requests, second_usage.failures) == (2, 1)


async def test_ai_daily_limit_degrades_without_breaking_buttons(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    provider = RecordingProvider(
        extraction=ExtractionResult(intent="other", confidence=0.9),
        last_usage=(3, 1),
    )
    settings = make_settings(ai_daily_request_limit=1, ai_customer_cooldown_seconds=0)
    processor = build_ai_processor(
        clean_db, messaging, [provider], settings=settings
    )
    driver = Driver(processor, messaging, 8012)
    await driver.onboard("en")

    replies = await driver.text("hello")
    assert replies[0].text == t.t("en", "ai.not_understood")
    assert len(provider.extract_calls) == 1

    replies = await driver.text("hello again")
    assert replies[0].text == t.t("en", "error.ai_unavailable")
    assert len(provider.extract_calls) == 1

    async with clean_db.session_factory() as session:
        usage = await session.get(
            AiUsageDaily, {"provider": "gemini", "usage_date": FIXED_NOW.date()}
        )
        assert usage is not None
        assert (usage.requests, usage.failures) == (1, 0)
        assert list((await session.execute(select(AiInteraction))).scalars())

    replies, answers = await driver.cb("menu:order")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("en", "catalog.title"))


async def test_ai_disabled_or_without_providers_returns_unavailable_without_prompt(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    for index, overrides in enumerate(
        ({"ai_enabled": False}, {"ai_enabled": True})
    ):
        settings = make_settings(**overrides)
        processor = build_ai_processor(clean_db, messaging, [], settings=settings)
        chat_id = 8020 + index
        driver = Driver(
            processor, messaging, chat_id, start_update_id=30_000 + index * 100
        )
        await driver.onboard("en")
        replies = await driver.text("hello")
        assert replies[0].text == t.t("en", "error.ai_unavailable")
        assert replies[0].reply_markup == main_reply_keyboard(t, "en")
        async with clean_db.session_factory() as session:
            assert list((await session.execute(select(CustomerConsent))).scalars()) == []
            assert list((await session.execute(select(AiInteraction))).scalars()) == []

        # Кнопки каталога работают сразу, без согласия и AI.
        replies, answers = await driver.cb("menu:order")
        assert answers[0]["text"] is None
        assert replies[0].text.startswith(t.t("en", "catalog.title"))


async def test_ai_is_not_called_in_human_mode(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    provider = RecordingProvider(
        extraction=ExtractionResult(intent="other", confidence=0.9)
    )
    processor = build_ai_processor(clean_db, messaging, [provider])
    chat_id = 8013
    driver = Driver(processor, messaging, chat_id)
    await driver.onboard("en")
    assert provider.extract_calls == []

    async with clean_db.session_factory() as session:
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == chat_id)
            )
        ).scalar_one()
        conversation.handling_mode = HandlingMode.HUMAN
        await session.commit()

    replies = await driver.text("hello")
    assert [message for message in replies if message.chat_id == chat_id] == []
    assert provider.extract_calls == []
    replies, answers = await driver.cb("menu:order")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "support.human_mode")
