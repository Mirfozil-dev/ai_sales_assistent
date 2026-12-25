"""Интеграционные тесты уведомления администраторов о полном отказе AI.

Проверяется: одно уведомление на окно, языки администраторов, права
(Owner/Admin с ``settings.manage``), bootstrap-владелец, отсутствие дублей,
устойчивость к ошибке отправки одному получателю и пустой список админов.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from app.ai.base import AIRequestContext
from app.ai.guard import AiUsageGuard
from app.channels.base import OutboundMessage, SentMessage
from app.config import Settings
from app.db.models.admins import AdminRole, AdminUser
from app.db.models.ai import AiRuntimeState
from app.db.repositories.ai import ConsentRepository
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.customers import CustomerRepository
from app.db.session import Database
from app.i18n.translator import get_translator
from app.services.ai_alerts import ALL_OPEN_DEDUP_KEY, make_admin_notifier

FIXED_NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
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
    "support_tickets",
    "admin_audit_log",
)


class Clock:
    def __init__(self, moment: datetime = FIXED_NOW) -> None:
        self.now = moment

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now = self.now + timedelta(**kwargs)


class FakeMessaging:
    def __init__(self, *, fail_for: set[int] | None = None) -> None:
        self.sent: list[OutboundMessage] = []
        self.attempts: list[int] = []
        self.fail_for = fail_for or set()
        self._next_id = 1000

    async def send_text(self, message: OutboundMessage) -> SentMessage:
        self.attempts.append(message.chat_id)
        if message.chat_id in self.fail_for:
            raise RuntimeError("send failed")
        self.sent.append(message)
        self._next_id += 1
        return SentMessage(message_id=self._next_id)


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "ai_enabled": True,
        "ai_provider_chain": "gemini,groq",
        "ai_provider_chain_version": "v1",
        "ai_policy_version": "v1",
        "gemini_api_key": "AQ.test-key",
        "groq_api_key": "gsk-test-key",
        "ai_customer_daily_limit": 50,
        "ai_rpm_limit": 50,
        "ai_customer_cooldown_seconds": 0,
        "ai_alert_window_seconds": 900,
        "timezone": "Africa/Cairo",
    }
    values.update(overrides)
    return Settings(**values)


async def make_context(db: Database, chat_id: int) -> AIRequestContext:
    async with db.session_factory() as session:
        customers = CustomerRepository(session)
        customer = await customers.upsert_customer(
            telegram_user_id=chat_id, username=f"user{chat_id}", first_name="Test"
        )
        channel = await customers.upsert_channel(
            customer_id=customer.id,
            channel_type="telegram_bot",
            bot_id=123456789,
            external_chat_id=chat_id,
            external_user_id=chat_id,
        )
        conversation = await ConversationRepository(session).get_or_create(
            customer_id=customer.id,
            customer_channel_id=channel.id,
            channel_type="telegram_bot",
            bot_id=123456789,
            external_chat_id=chat_id,
        )
        consent = await ConsentRepository(session).grant(
            customer_id=customer.id,
            conversation_id=conversation.id,
            policy_version="v1",
            provider_chain_version="v1",
            source="test",
            now=FIXED_NOW,
        )
        await session.commit()
        return AIRequestContext(
            consent_id=consent.id,
            customer_id=customer.id,
            conversation_id=conversation.id,
        )


async def seed_admins(
    db: Database,
    entries: list[tuple[int, str, str, bool]],
) -> None:
    async with db.session_factory() as session:
        roles = {
            role.code: role
            for role in (await session.execute(select(AdminRole))).scalars().all()
        }
        for index, (telegram_user_id, role_code, language_code, is_active) in enumerate(
            entries
        ):
            moment = FIXED_NOW + timedelta(seconds=index)
            session.add(
                AdminUser(
                    id=uuid.uuid4(),
                    telegram_user_id=telegram_user_id,
                    role_id=roles[role_code].id,
                    display_name=f"Admin {index}",
                    language_code=language_code,
                    is_active=is_active,
                    created_at=moment,
                    updated_at=moment,
                )
            )
        await session.commit()


def callback_data(message: OutboundMessage) -> list[str]:
    assert message.reply_markup is not None
    return [
        button["callback_data"]
        for row in message.reply_markup["inline_keyboard"]
        for button in row
    ]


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


async def test_all_open_notifier_sends_localized_alert_once_per_window(
    clean_db: Database,
) -> None:
    clock = Clock()
    messaging = FakeMessaging()
    t = get_translator()
    owner_id = 700_001
    admin_id = 700_002
    operator_id = 700_003
    inactive_admin_id = 700_004
    bootstrap_id = 700_005
    await seed_admins(
        clean_db,
        [
            (owner_id, "owner", "ru", True),
            (admin_id, "admin", "uz", True),
            (operator_id, "operator", "en", True),
            (inactive_admin_id, "admin", "ar", False),
        ],
    )
    notifier = make_admin_notifier(
        clean_db.session_factory,
        messaging,
        translator=t,
        bootstrap_owner_telegram_id=bootstrap_id,
    )
    guard = AiUsageGuard(
        clean_db.session_factory,
        make_settings(),
        clock=clock,
        notifier=notifier,
    )
    ctx = await make_context(clean_db, 9101)

    async def fail(provider: str) -> None:
        await guard.after(
            provider,
            "extract",
            ctx,
            model=f"{provider}-model",
            status="error",
            latency_ms=10,
            error_code="timeout",
        )

    # Пока открыт не весь настроенный состав цепочки — уведомлений нет.
    await fail("gemini")
    assert messaging.attempts == []

    # Открыты оба провайдера: Owner, Admin и bootstrap-владелец; Operator
    # и деактивированный Admin уведомление не получают.
    await fail("groq")
    assert [message.chat_id for message in messaging.sent] == [
        owner_id,
        admin_id,
        bootstrap_id,
    ]
    assert messaging.sent[0].text == t.t(
        "ru", "admin.ai_alert.all_open", providers="gemini, groq"
    )
    assert messaging.sent[1].text == t.t(
        "uz", "admin.ai_alert.all_open", providers="gemini, groq"
    )
    assert messaging.sent[2].text == t.t(
        "ru", "admin.ai_alert.all_open", providers="gemini, groq"
    )
    for message in messaging.sent:
        assert message.dedup_key == ALL_OPEN_DEDUP_KEY
        assert callback_data(message) == ["adm:health"]
        assert "gsk-test-key" not in message.text
        assert "AQ.test-key" not in message.text

    # Повторные сбои в пределах окна не спамят.
    await fail("gemini")
    await fail("groq")
    assert len(messaging.sent) == 3

    # Через окно при новом полном отказе — снова по одному сообщению.
    clock.advance(seconds=901)
    await fail("gemini")
    assert len(messaging.sent) == 3
    await fail("groq")
    assert len(messaging.sent) == 6

    async with clean_db.session_factory() as session:
        marker = await session.get(AiRuntimeState, "__all__")
        assert marker is not None
        assert marker.last_notified_at is not None
        assert marker.reason == "all_providers_open"


async def test_all_open_notifier_isolates_failure_and_skips_duplicate_bootstrap(
    clean_db: Database,
) -> None:
    clock = Clock()
    owner_id = 710_001
    admin_id = 710_002
    await seed_admins(
        clean_db,
        [
            (owner_id, "owner", "ar", True),
            (admin_id, "admin", "en", True),
        ],
    )
    messaging = FakeMessaging(fail_for={owner_id})
    t = get_translator()
    guard = AiUsageGuard(
        clean_db.session_factory,
        make_settings(),
        clock=clock,
        notifier=make_admin_notifier(
            clean_db.session_factory,
            messaging,
            translator=t,
            # Bootstrap-владелец уже есть в admin_users: дубля нет.
            bootstrap_owner_telegram_id=admin_id,
        ),
    )
    ctx = await make_context(clean_db, 9102)

    for provider in ("gemini", "groq"):
        await guard.after(
            provider,
            "extract",
            ctx,
            model=f"{provider}-model",
            status="error",
            latency_ms=10,
            error_code="timeout",
        )

    # Ошибка отправки Owner-у не мешает уведомить Admin-а.
    assert messaging.attempts == [owner_id, admin_id]
    assert [message.chat_id for message in messaging.sent] == [admin_id]
    assert messaging.sent[0].text == t.t(
        "en", "admin.ai_alert.all_open", providers="gemini, groq"
    )


async def test_all_open_notifier_without_admins_sends_nothing(
    clean_db: Database,
) -> None:
    messaging = FakeMessaging()
    notifier = make_admin_notifier(
        clean_db.session_factory,
        messaging,
        translator=get_translator(),
    )
    await notifier(("gemini", "groq"))
    assert messaging.attempts == []
    assert messaging.sent == []
