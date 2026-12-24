"""Интеграционные тесты предохранителя и учёта AI (нужен TEST_DATABASE_URL)."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from app.ai.base import AIRequestContext
from app.ai.guard import AiUsageGuard
from app.config import Settings
from app.db.models.ai import AiInteraction, AiRuntimeState, AiUsageDaily, AiUsageMinute
from app.db.repositories.ai import ConsentRepository
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.customers import CustomerRepository
from app.db.session import Database

TABLES_TO_TRUNCATE = (
    "ai_interactions",
    "ai_runtime_state",
    "ai_usage_minute",
    "ai_usage_daily",
    "customer_consents",
    "conversations",
    "customer_channels",
    "customers",
)
FIXED_NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)


class Clock:
    def __init__(self, moment: datetime = FIXED_NOW) -> None:
        self.now = moment

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now = self.now + timedelta(**kwargs)


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "ai_enabled": True,
        "ai_provider_chain": "gemini,cloudflare,groq",
        "ai_provider_chain_version": "v1",
        "ai_policy_version": "v1",
        "gemini_api_key": "AQ.test-key",
        "groq_api_key": "",
        "ai_daily_request_limit": 60,
        "ai_rpm_limit": 8,
        "ai_customer_daily_limit": 10,
        "ai_customer_cooldown_seconds": 0,
        "ai_alert_window_seconds": 900,
        "timezone": "Africa/Cairo",
    }
    values.update(overrides)
    return Settings(**values)


async def make_context(
    db: Database, chat_id: int, *, policy_version: str = "v1", chain_version: str = "v1"
) -> AIRequestContext:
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
            policy_version=policy_version,
            provider_chain_version=chain_version,
            source="test",
            now=FIXED_NOW,
        )
        await session.commit()
        return AIRequestContext(
            consent_id=consent.id,
            customer_id=customer.id,
            conversation_id=conversation.id,
        )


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


async def test_daily_limit_is_per_provider_and_tokens_are_accumulated(
    clean_db: Database,
) -> None:
    guard = AiUsageGuard(
        clean_db.session_factory,
        make_settings(ai_daily_request_limit=2),
        clock=Clock(),
    )
    ctx = await make_context(clean_db, 9001)

    assert await guard.before("gemini", "extract", ctx) is True
    await guard.after(
        "gemini",
        "extract",
        ctx,
        model="gemini-test",
        status="ok",
        latency_ms=100,
        error_code=None,
        input_tokens=10,
        output_tokens=5,
    )
    assert await guard.before("gemini", "extract", ctx) is True
    await guard.after(
        "gemini",
        "extract",
        ctx,
        model="gemini-test",
        status="ok",
        latency_ms=80,
        error_code=None,
        input_tokens=7,
        output_tokens=3,
    )
    # Дневной лимит gemini исчерпан, но другой провайдер имеет свой счётчик.
    assert await guard.before("gemini", "extract", ctx) is False
    assert await guard.before("groq", "extract", ctx) is True

    async with clean_db.session_factory() as session:
        gemini_row = await session.get(
            AiUsageDaily, {"provider": "gemini", "usage_date": FIXED_NOW.date()}
        )
        assert gemini_row is not None
        assert gemini_row.requests == 2
        assert gemini_row.input_tokens == 17
        assert gemini_row.output_tokens == 8
        assert gemini_row.failures == 0
        groq_row = await session.get(
            AiUsageDaily, {"provider": "groq", "usage_date": FIXED_NOW.date()}
        )
        assert groq_row is not None and groq_row.requests == 1
        interactions = list(
            (await session.execute(select(AiInteraction))).scalars().all()
        )
        assert len(interactions) == 2
        assert all(row.consent_id == ctx.consent_id for row in interactions)
        assert {row.purpose for row in interactions} == {"extract"}
        # В журнале нет колонок с текстом запроса/ответа.
        assert "text" not in AiInteraction.__table__.columns
        assert "response" not in AiInteraction.__table__.columns


async def test_rpm_limit_is_per_minute_and_provider(clean_db: Database) -> None:
    clock = Clock()
    guard = AiUsageGuard(
        clean_db.session_factory,
        make_settings(ai_rpm_limit=1),
        clock=clock,
    )
    ctx = await make_context(clean_db, 9002)

    assert await guard.before("gemini", "extract", ctx) is True
    assert await guard.before("gemini", "extract", ctx) is False
    assert await guard.before("groq", "extract", ctx) is True

    clock.advance(minutes=1)
    assert await guard.before("gemini", "extract", ctx) is True

    async with clean_db.session_factory() as session:
        rows = list((await session.execute(select(AiUsageMinute))).scalars().all())
        gemini_rows = [row for row in rows if row.provider == "gemini"]
        groq_rows = [row for row in rows if row.provider == "groq"]
        assert len(gemini_rows) == 2
        assert sum(row.requests for row in gemini_rows) == 2
        assert [row.requests for row in groq_rows] == [1]


async def test_breaker_opens_for_transient_errors_and_longer_for_rate_limit(
    clean_db: Database,
) -> None:
    clock = Clock()
    guard = AiUsageGuard(
        clean_db.session_factory,
        make_settings(ai_customer_daily_limit=50, ai_rpm_limit=50),
        clock=clock,
    )
    ctx = await make_context(clean_db, 9003)

    assert await guard.before("gemini", "extract", ctx) is True
    await guard.after(
        "gemini",
        "extract",
        ctx,
        model="gemini-test",
        status="error",
        latency_ms=50,
        error_code="timeout",
    )
    # Временная ошибка открывает короткое окно предохранителя.
    assert await guard.before("gemini", "extract", ctx) is False
    assert await guard.active_open_providers() == ("gemini",)

    clock.advance(seconds=61)
    assert await guard.before("gemini", "extract", ctx) is True
    await guard.after(
        "gemini",
        "extract",
        ctx,
        model="gemini-test",
        status="error",
        latency_ms=50,
        error_code="rate_limited",
    )
    # 429 открывает длинное окно квоты: через 2 минуты ещё закрыто.
    clock.advance(minutes=2)
    assert await guard.before("gemini", "extract", ctx) is False
    clock.advance(minutes=14)
    assert await guard.before("gemini", "extract", ctx) is True

    async with clean_db.session_factory() as session:
        row = await session.get(
            AiUsageDaily, {"provider": "gemini", "usage_date": FIXED_NOW.date()}
        )
        assert row is not None and row.failures == 2
        assert row.requests == 3


def next_message(context: AIRequestContext) -> AIRequestContext:
    """Новый контекст-запрос того же клиента (как новое сообщение в чате)."""
    return AIRequestContext(
        consent_id=context.consent_id,
        customer_id=context.customer_id,
        conversation_id=context.conversation_id,
    )


async def test_per_customer_daily_limit_and_cooldown(clean_db: Database) -> None:
    clock = Clock()
    guard = AiUsageGuard(
        clean_db.session_factory,
        make_settings(
            ai_customer_daily_limit=1,
            ai_customer_cooldown_seconds=5,
        ),
        clock=clock,
    )
    ctx_a = await make_context(clean_db, 9004)
    ctx_b = await make_context(clean_db, 9005)

    assert await guard.before("gemini", "extract", ctx_a) is True
    await guard.after(
        "gemini",
        "extract",
        ctx_a,
        model="gemini-test",
        status="ok",
        latency_ms=10,
        error_code=None,
        input_tokens=5,
        output_tokens=2,
    )
    # Тот же клиент в новом сообщении: дневной лимит исчерпан.
    assert await guard.before("gemini", "extract", next_message(ctx_a)) is False
    # Другой клиент не затронут.
    assert await guard.before("gemini", "extract", ctx_b) is True

    cooldown_guard = AiUsageGuard(
        clean_db.session_factory,
        make_settings(
            ai_customer_daily_limit=10,
            ai_customer_cooldown_seconds=5,
        ),
        clock=clock,
    )
    ctx_c = await make_context(clean_db, 9006)
    assert await cooldown_guard.before("gemini", "extract", ctx_c) is True
    await cooldown_guard.after(
        "gemini",
        "extract",
        ctx_c,
        model="gemini-test",
        status="ok",
        latency_ms=10,
        error_code=None,
    )
    clock.advance(seconds=2)
    # Новое сообщение клиента в пределах паузы отклоняется...
    assert (
        await cooldown_guard.before("gemini", "extract", next_message(ctx_c))
        is False
    )
    # ...а fallback на резервного провайдера в рамках того же сообщения — нет.
    assert await cooldown_guard.before("groq", "extract", ctx_c) is True
    # Подбор FAQ в рамках того же сообщения не блокируется cooldown-ом.
    assert await cooldown_guard.before("gemini", "match_faq", ctx_c) is True
    clock.advance(seconds=4)
    assert (
        await cooldown_guard.before("gemini", "extract", next_message(ctx_c))
        is True
    )


async def test_all_open_notifier_fires_once_per_window(clean_db: Database) -> None:
    clock = Clock()
    notified: list[tuple[str, ...]] = []

    async def notifier(providers: tuple[str, ...]) -> None:
        notified.append(providers)

    settings = make_settings(
        ai_provider_chain="gemini,groq",
        groq_api_key="gsk-test-key",
        ai_customer_daily_limit=50,
        ai_rpm_limit=50,
    )
    guard = AiUsageGuard(
        clean_db.session_factory,
        settings,
        clock=clock,
        notifier=notifier,
    )
    ctx = await make_context(clean_db, 9007)

    async def fail(provider: str, code: str = "timeout") -> None:
        await guard.after(
            provider,
            "extract",
            ctx,
            model=f"{provider}-model",
            status="error",
            latency_ms=20,
            error_code=code,
        )

    # Открыт только gemini — уведомления ещё нет.
    await fail("gemini")
    assert notified == []
    # Открыты оба настроенных провайдера — одно уведомление.
    await fail("groq")
    assert notified == [("gemini", "groq")]
    # Повторные сбои в пределах окна не спамят.
    await fail("gemini")
    await fail("groq")
    assert notified == [("gemini", "groq")]

    # Через окно (900 с) при новом полном отказе — уведомление снова одно.
    clock.advance(seconds=901)
    await fail("gemini")
    assert notified == [("gemini", "groq")]
    await fail("groq")
    assert notified == [("gemini", "groq"), ("gemini", "groq")]

    async with clean_db.session_factory() as session:
        marker = await session.get(AiRuntimeState, "__all__")
        assert marker is not None
        assert marker.last_notified_at is not None
        assert marker.reason == "all_providers_open"


async def test_successful_call_clears_breaker(clean_db: Database) -> None:
    clock = Clock()
    guard = AiUsageGuard(
        clean_db.session_factory,
        make_settings(ai_customer_daily_limit=50, ai_rpm_limit=50),
        clock=clock,
    )
    ctx = await make_context(clean_db, 9008)
    await guard.after(
        "gemini",
        "extract",
        ctx,
        model="gemini-test",
        status="empty",
        latency_ms=5,
        error_code=None,
    )
    assert await guard.before("gemini", "extract", ctx) is False
    await guard.reset("gemini")
    assert await guard.before("gemini", "extract", ctx) is True
    await guard.after(
        "gemini",
        "extract",
        ctx,
        model="gemini-test",
        status="ok",
        latency_ms=5,
        error_code=None,
    )
    async with clean_db.session_factory() as session:
        state = await session.get(AiRuntimeState, "gemini")
        assert state is not None and state.open_until is None
