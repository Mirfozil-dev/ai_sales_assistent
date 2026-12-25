"""Интеграционные тесты раздела ``/admin`` → «Состояние системы» (``adm:health``).

Проверяют снимок: активные AI-провайдеры и версию цепочки, остаток дневного
бюджета по провайдерам, открытые предохранители (истёкшие и ``__all__`` не
показываются), последние ошибки AI без текста, ошибки outbox, размер БД,
активные брони, заказы за бизнес-сутки и ``orders_paused``. Также проверяются
права (Owner/Admin — можно, Operator — нельзя), деактивированный админ,
устаревшие токены, ответ на каждый callback и отсутствие секретов в тексте.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import count
from typing import Any

import pytest
from aiogram.types import Update
from sqlalchemy import select, text

from app.channels.base import OutboundMessage, SentMessage
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.webhook import WebhookProcessor
from app.config import Settings
from app.db.models.admins import AdminUser, BusinessSetting
from app.db.models.ai import AiInteraction, AiRuntimeState, AiUsageDaily
from app.db.models.conversations import Conversation, OutboundStatus
from app.db.models.conversations import OutboundMessage as OutboundRow
from app.db.models.customers import (
    ConsentType,
    CustomerChannel,
    CustomerConsent,
)
from app.db.models.ordering import Order
from app.db.repositories.admin_users import AdminUserRepository
from app.db.session import Database
from app.domain.common.timeutils import business_date
from app.domain.ordering.statuses import OrderStatus
from app.i18n.translator import get_translator
from app.services.admins import AdminService
from app.services.health_admin import (
    HEALTH_FORBIDDEN,
    HealthAdminError,
    HealthAdminService,
    HealthConfig,
)

TEST_BOT_ID = 123456789
OWNER_ID = 900000001
ADMIN_CHAT_ID = 900000002
OPERATOR_CHAT_ID = 900000003
FIXED_NOW = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)
UPDATE_IDS = count(110_000, 1000)
TABLES_TO_TRUNCATE = (
    "ai_interactions",
    "ai_runtime_state",
    "ai_usage_minute",
    "ai_usage_daily",
    "knowledge_translations",
    "knowledge_entries",
    "business_settings",
    "admin_reply_sessions",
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
        self.sent_ids: list[int] = []

    async def send_text(self, message: OutboundMessage) -> SentMessage:
        self.sent.append(message)
        self._next_id += 1
        self.sent_ids.append(self._next_id)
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
    update_id: int, *, data: str, callback_id: str, chat_id: int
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
                "message_id": 1,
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

    async def text(self, text_value: str) -> list[OutboundMessage]:
        update_id = next(UPDATE_IDS)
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
        update_id = next(UPDATE_IDS)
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
    db: Database, messaging: FakeMessaging, settings: Settings
) -> WebhookProcessor:
    return WebhookProcessor(
        bot_id=TEST_BOT_ID,
        session_factory=db.session_factory,
        messaging=messaging,
        handler=BotHandler(
            get_translator(),
            clock=lambda: FIXED_NOW,
            health_config=HealthConfig.from_settings(settings),
        ),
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


def assert_callback_limits(reply_markup: dict[str, Any] | None) -> None:
    for data in callbacks(reply_markup):
        assert 1 <= len(data.encode("utf-8")) <= 64


async def get_admin(db: Database, telegram_user_id: int) -> tuple[AdminUser, str] | None:
    async with db.session_factory() as session:
        row = await AdminUserRepository(session).get_with_role_by_telegram_id(
            telegram_user_id
        )
        if row is None:
            return None
        return row[0], row[1].code


async def create_admin(
    db: Database, *, owner_id: uuid.UUID, telegram_user_id: int, role: str
) -> AdminUser:
    async with db.session_factory() as session:
        service = AdminService(session, clock=lambda: FIXED_NOW)
        record = await service.create_admin(
            actor_admin_id=owner_id,
            telegram_user_id=telegram_user_id,
            display_name="Staff",
            role_code=role,
            language_code="ru",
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


async def chat_ids(db: Database, chat_id: int) -> tuple[uuid.UUID, uuid.UUID]:
    async with db.session_factory() as session:
        channel = (
            await session.execute(
                select(CustomerChannel).where(CustomerChannel.external_chat_id == chat_id)
            )
        ).scalar_one()
        conversation = (
            await session.execute(
                select(Conversation).where(Conversation.external_chat_id == chat_id)
            )
        ).scalar_one()
        return channel.customer_id, conversation.id


async def seed_health_data(
    db: Database, *, customer_id: uuid.UUID, conversation_id: uuid.UUID
) -> None:
    day = business_date(FIXED_NOW, "Africa/Cairo")
    async with db.session_factory() as session:
        session.add(
            BusinessSetting(key="orders_paused", value=True, updated_at=FIXED_NOW)
        )
        session.add(
            AiUsageDaily(
                provider="gemini",
                usage_date=day,
                requests=12,
                input_tokens=100,
                output_tokens=50,
                failures=1,
            )
        )
        session.add(
            AiUsageDaily(
                provider="openrouter",
                usage_date=day,
                requests=60,
                input_tokens=0,
                output_tokens=0,
                failures=0,
            )
        )
        session.add(
            AiRuntimeState(
                provider="gemini",
                open_until=FIXED_NOW + timedelta(minutes=15),
                reason="rate_limited",
                updated_at=FIXED_NOW,
            )
        )
        # Истёкший предохранитель и служебная строка __all__ не показываются.
        session.add(
            AiRuntimeState(
                provider="openrouter",
                open_until=FIXED_NOW - timedelta(minutes=1),
                reason="expired",
                updated_at=FIXED_NOW,
            )
        )
        session.add(
            AiRuntimeState(
                provider="__all__",
                open_until=FIXED_NOW + timedelta(hours=1),
                last_notified_at=FIXED_NOW,
                reason="all_open",
                updated_at=FIXED_NOW,
            )
        )
        consent = CustomerConsent(
            id=uuid.uuid4(),
            customer_id=customer_id,
            consent_type=ConsentType.AI_PROCESSING,
            policy_version="v1",
            provider_chain_version="v2",
            granted_at=FIXED_NOW,
            conversation_id=conversation_id,
            source="test",
        )
        session.add(consent)
        await session.flush()
        session.add(
            AiInteraction(
                id=uuid.uuid4(),
                customer_id=customer_id,
                conversation_id=conversation_id,
                provider="gemini",
                model="ok-model",
                provider_chain_version="v2",
                purpose="extract",
                status="ok",
                latency_ms=100,
                input_tokens=10,
                output_tokens=5,
                error_code=None,
                consent_id=consent.id,
                created_at=FIXED_NOW,
            )
        )
        # Шесть ошибок: в снимок попадают только 5 последних.
        for index in range(6):
            session.add(
                AiInteraction(
                    id=uuid.uuid4(),
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    provider="gemini" if index % 2 == 0 else "openrouter",
                    model=f"err-model-{index}",
                    provider_chain_version="v2",
                    purpose="extract",
                    status="empty" if index == 1 else "error",
                    latency_ms=200,
                    error_code=None if index == 1 else f"code_{index}",
                    consent_id=consent.id,
                    created_at=FIXED_NOW - timedelta(minutes=index + 1),
                )
            )
        for key, status in (
            ("test:outbox:failed", OutboundStatus.FAILED),
            ("test:outbox:undeliverable-1", OutboundStatus.UNDELIVERABLE),
            ("test:outbox:undeliverable-2", OutboundStatus.UNDELIVERABLE),
            ("test:outbox:uncertain", OutboundStatus.UNCERTAIN),
            ("test:outbox:pending", OutboundStatus.PENDING),
            ("test:outbox:sent", OutboundStatus.SENT),
        ):
            session.add(
                OutboundRow(
                    id=uuid.uuid4(),
                    dedup_key=key,
                    conversation_id=conversation_id,
                    kind="text",
                    text_content="x",
                    status=status,
                    attempts=1,
                    telegram_message_id=999 if status is OutboundStatus.SENT else None,
                    sent_at=FIXED_NOW if status is OutboundStatus.SENT else None,
                )
            )
        # Две активные/сегодняшние брони: H-1 активна и создана сегодня,
        # H-2 создана вчера и истекла, H-3 создана сегодня без брони.
        session.add_all(
            [
                Order(
                    id=uuid.uuid4(),
                    public_number="H-1",
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    language_code="ru",
                    status=OrderStatus.DRAFT,
                    subtotal=Decimal("110.00"),
                    scheduled_date=date(2026, 12, 25),
                    reservation_expires_at=FIXED_NOW + timedelta(minutes=20),
                    created_at=FIXED_NOW,
                    updated_at=FIXED_NOW,
                ),
                Order(
                    id=uuid.uuid4(),
                    public_number="H-2",
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    language_code="ru",
                    status=OrderStatus.DRAFT,
                    subtotal=Decimal("110.00"),
                    scheduled_date=date(2026, 12, 23),
                    reservation_expires_at=FIXED_NOW - timedelta(minutes=5),
                    created_at=FIXED_NOW - timedelta(days=1),
                    updated_at=FIXED_NOW - timedelta(days=1),
                ),
                Order(
                    id=uuid.uuid4(),
                    public_number="H-3",
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    language_code="ru",
                    status=OrderStatus.DRAFT,
                    subtotal=Decimal("85.00"),
                    scheduled_date=date(2026, 12, 25),
                    reservation_expires_at=None,
                    created_at=FIXED_NOW - timedelta(minutes=10),
                    updated_at=FIXED_NOW - timedelta(minutes=10),
                ),
            ]
        )
        await session.commit()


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


async def test_health_snapshot_shows_budget_breakers_errors_outbox_and_orders(
    clean_db: Database, make_settings: Callable[..., Settings]
) -> None:
    t = get_translator()
    settings = make_settings(
        ai_provider_chain="gemini,cloudflare,openrouter",
        ai_provider_chain_version="v2",
        ai_daily_request_limit=60,
        ai_rpm_limit=10,
        ai_total_timeout_ms=6500,
        ai_customer_daily_limit=25,
        ai_customer_cooldown_seconds=5,
        ai_alert_window_seconds=600,
        timezone="Africa/Cairo",
        gemini_api_key="test-gemini-key",
        openrouter_api_key="test-openrouter-key",
    )
    config = HealthConfig.from_settings(settings)
    assert config.configured_providers == ("gemini", "openrouter")

    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging, settings)
    owner, _owner_id = await owner_driver(clean_db, processor, messaging)
    customer_id, conversation_id = await chat_ids(clean_db, OWNER_ID)
    await seed_health_data(
        clean_db, customer_id=customer_id, conversation_id=conversation_id
    )

    replies, answers = await owner.cb("adm:health")
    assert len(replies) == 1
    assert len(answers) == 1
    assert answers[0]["text"] is None
    assert answers[0]["show_alert"] is False
    text_out = replies[0].text
    lines = text_out.splitlines()
    at = "24.12.2026 13:00 (Africa/Cairo)"

    assert lines[0] == t.t("ru", "admin.health.title")
    assert t.t("ru", "admin.health.generated_at", at=at) in lines
    assert t.t("ru", "admin.health.section_orders") in lines
    assert t.t("ru", "admin.health.orders_paused_on") in lines
    assert t.t("ru", "admin.health.active_bookings", count="1") in lines
    assert (
        t.t("ru", "admin.health.orders_today", count="2", tz="Africa/Cairo") in lines
    )
    assert t.t("ru", "admin.health.section_db") in lines
    db_line = next(
        line for line in lines if line.startswith("Размер БД: ")
    )
    assert db_line.endswith("из 1024 МБ") is False
    assert "из 1024 МБ (" in db_line and db_line.endswith("%)")
    assert (
        t.t(
            "ru",
            "admin.health.outbox_errors",
            failed="1",
            undeliverable="2",
            uncertain="1",
        )
        in lines
    )

    assert t.t("ru", "admin.health.section_limits") in lines
    assert (
        t.t(
            "ru",
            "admin.health.limits_ai",
            daily="60",
            rpm="10",
            timeout="6500",
            customer_daily="25",
            cooldown="5",
            alert="600",
        )
        in lines
    )

    assert t.t("ru", "admin.health.section_ai") in lines
    assert t.t("ru", "admin.health.ai_enabled") in lines
    assert t.t("ru", "admin.health.chain_version", version="v2") in lines
    assert (
        t.t("ru", "admin.health.providers_active", providers="gemini, openrouter")
        in lines
    )
    assert (
        t.t(
            "ru",
            "admin.health.provider_usage",
            provider="gemini",
            used="12",
            limit="60",
            remaining="48",
            failures="1",
        )
        in lines
    )
    assert (
        t.t(
            "ru",
            "admin.health.provider_usage",
            provider="openrouter",
            used="60",
            limit="60",
            remaining="0",
            failures="0",
        )
        in lines
    )
    assert t.t("ru", "admin.health.provider_not_configured", provider="cloudflare") in lines

    # Открыт только gemini; истёкший openrouter и строка __all__ не попадают.
    expected_breaker = t.t(
        "ru",
        "admin.health.breaker_item",
        provider="gemini",
        until="24.12.2026 13:15 (Africa/Cairo)",
        reason="rate_limited",
    )
    assert (
        t.t("ru", "admin.health.breakers_open", items=expected_breaker) in lines
    )
    assert "expired" not in text_out
    assert "all_open" not in text_out
    assert "__all__" not in text_out

    # Последние 5 ошибок AI, без ok и без самой старой (err-model-5).
    assert t.t("ru", "admin.health.recent_errors_title") in lines
    assert (
        t.t(
            "ru",
            "admin.health.error_item",
            provider="gemini",
            model="err-model-0",
            status="error",
            code="code_0",
            at="24.12.2026 12:59 (Africa/Cairo)",
        )
        in lines
    )
    assert (
        t.t(
            "ru",
            "admin.health.error_item",
            provider="openrouter",
            model="err-model-1",
            status="empty",
            code="—",
            at="24.12.2026 12:58 (Africa/Cairo)",
        )
        in lines
    )
    assert "err-model-4" in text_out
    assert "err-model-5" not in text_out
    assert "ok-model" not in text_out

    # Секреты и служебные подписи провайдеров в снимок не попадают.
    assert "test-gemini-key" not in text_out
    assert "test-openrouter-key" not in text_out
    assert "replace-with-" not in text_out

    assert callbacks(replies[0].reply_markup) == ["adm:health", "adm:menu"]
    assert_callback_limits(replies[0].reply_markup)
    # После первой отправки снимка старое меню /admin (inline) удаляется
    # штатной очисткой, а само сообщение снимка остаётся в чате.
    first_health_id = messaging.sent_ids[-1]
    assert first_health_id not in [mid for _chat, mid in messaging.deleted]

    # Обновление снимка: пауза снята → «открыт», новое сообщение уходит,
    # старое меню с inline-кнопками удаляется как устаревшее.
    async with clean_db.session_factory() as session:
        setting = await session.get(BusinessSetting, "orders_paused")
        assert setting is not None
        setting.value = False
        await session.commit()
    replies, answers = await owner.cb("adm:health")
    assert answers[0]["text"] is None
    refreshed = replies[0].text
    assert t.t("ru", "admin.health.orders_paused_off") in refreshed
    assert t.t("ru", "admin.health.orders_paused_on") not in refreshed
    # При обновлении предыдущий экран состояния (inline) удаляется как устаревший.
    assert (OWNER_ID, first_health_id) in messaging.deleted
    assert messaging.sent_ids[-1] not in [mid for _chat, mid in messaging.deleted]


async def test_health_ai_disabled_and_empty_errors(
    clean_db: Database, make_settings: Callable[..., Settings]
) -> None:
    t = get_translator()
    settings = make_settings(
        ai_enabled=False,
        ai_provider_chain="gemini,cloudflare,openrouter",
        ai_daily_request_limit=60,
        timezone="Africa/Cairo",
        gemini_api_key="test-gemini-key",
        openrouter_api_key="test-openrouter-key",
    )
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging, settings)
    owner, _owner_id = await owner_driver(clean_db, processor, messaging)

    replies, answers = await owner.cb("adm:health")
    assert answers[0]["text"] is None
    text_out = replies[0].text
    lines = text_out.splitlines()
    assert t.t("ru", "admin.health.orders_paused_off") in lines
    assert t.t("ru", "admin.health.active_bookings", count="0") in lines
    assert t.t("ru", "admin.health.orders_today", count="0", tz="Africa/Cairo") in lines
    assert (
        t.t(
            "ru",
            "admin.health.outbox_errors",
            failed="0",
            undeliverable="0",
            uncertain="0",
        )
        in lines
    )
    assert (
        t.t(
            "ru",
            "admin.health.limits_ai",
            daily="60",
            rpm="8",
            timeout="7000",
            customer_daily="20",
            cooldown="3",
            alert="900",
        )
        in lines
    )
    assert t.t("ru", "admin.health.ai_disabled") in lines
    assert t.t("ru", "admin.health.providers_none") in lines
    assert t.t("ru", "admin.health.breakers_none") in lines
    assert t.t("ru", "admin.health.recent_errors_none") in lines
    assert (
        t.t(
            "ru",
            "admin.health.provider_usage",
            provider="gemini",
            used="0",
            limit="60",
            remaining="60",
            failures="0",
        )
        in lines
    )


async def test_health_permissions_admin_allowed_operator_denied_stale_tokens(
    clean_db: Database, make_settings: Callable[..., Settings]
) -> None:
    t = get_translator()
    settings = make_settings(
        timezone="Africa/Cairo",
        gemini_api_key="test-gemini-key",
        openrouter_api_key="test-openrouter-key",
    )
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging, settings)
    _owner, owner_id = await owner_driver(clean_db, processor, messaging)
    admin_user = await create_admin(
        clean_db, owner_id=owner_id, telegram_user_id=ADMIN_CHAT_ID, role="admin"
    )
    operator_user = await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=OPERATOR_CHAT_ID,
        role="operator",
    )

    # Operator: раздел недоступен, ничего не отправляется, всегда alert.
    operator = Driver(processor, messaging, OPERATOR_CHAT_ID)
    replies, answers = await operator.cb("adm:health")
    assert replies == []
    assert len(answers) == 1
    assert answers[0]["show_alert"] is True
    assert answers[0]["text"] == t.t("ru", "admin.access_denied")

    # Admin (право settings.manage есть): снимок открывается.
    admin = Driver(processor, messaging, ADMIN_CHAT_ID)
    replies, answers = await admin.cb("adm:health")
    assert len(replies) == 1
    assert replies[0].text.startswith(t.t("ru", "admin.health.title"))
    assert answers[0]["text"] is None

    # Текстовая команда /admin health: оператору — отказ, админу — снимок.
    operator_replies = await operator.text("/admin health")
    assert len(operator_replies) == 1
    assert operator_replies[0].text == t.t("ru", "admin.access_denied")
    admin_replies = await admin.text("/admin health")
    assert len(admin_replies) == 1
    assert admin_replies[0].text.startswith(t.t("ru", "admin.health.title"))
    assert callbacks(admin_replies[0].reply_markup) == ["adm:health", "adm:menu"]

    # Устаревшие/неизвестные токены — alert и ответ на callback.
    for token in ("adm:health:extra", "adm:healthx"):
        replies, answers = await admin.cb(token)
        assert replies == []
        assert len(answers) == 1
        assert answers[0]["show_alert"] is True
        assert answers[0]["text"] == t.t("ru", "error.stale_button")

    # Деактивированный администратор не проходит проверку в сервисе.
    async with clean_db.session_factory() as session:
        await AdminService(session, clock=lambda: FIXED_NOW).set_active(
            actor_admin_id=owner_id,
            target_admin_id=admin_user.id,
            active=False,
            request_id="test:deactivate",
        )
        await session.commit()
    async with clean_db.session_factory() as session:
        service = HealthAdminService(
            session, HealthConfig.from_settings(settings), clock=lambda: FIXED_NOW
        )
        with pytest.raises(HealthAdminError) as exc_info:
            await service.snapshot(actor_admin_id=admin_user.id)
        assert exc_info.value.code == HEALTH_FORBIDDEN
        with pytest.raises(HealthAdminError) as exc_info:
            await service.snapshot(actor_admin_id=operator_user.id)
        assert exc_info.value.code == HEALTH_FORBIDDEN
