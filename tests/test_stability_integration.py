"""Нагрузочные и хаотичные проверки стабильности (этап 8).

Проверяют:
- 50 параллельных webhook (уникальные чаты + одновременные дубли) — каждый
  уникальный update обрабатывается ровно один раз, дубли игнорируются;
- недоступность БД — webhook отвечает 503 без утечки деталей и без отправки;
- параллельные ``/internal/tick`` — просрочка и дневная сводка выполняются
  ровно один раз (атомарный claim), без фоновых задач после ответа.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from aiogram.types import Update
from fastapi import FastAPI
from sqlalchemy import func, select, text

from app.channels.base import OutboundMessage, SentMessage
from app.channels.telegram.client import TelegramAPIError
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.webhook import WebhookProcessor
from app.db.models.admins import AdminRole, AdminUser
from app.db.models.conversations import (
    Conversation,
    OutboundStatus,
    TelegramUpdate,
    TelegramUpdateStatus,
)
from app.db.models.conversations import OutboundMessage as OutboundRow
from app.db.models.customers import Customer, CustomerChannel
from app.db.models.ordering import Order, OrderStatusHistory
from app.db.repositories.orders import OrderRepository
from app.db.session import Database
from app.domain.ordering.statuses import OrderStatus
from app.i18n.translator import get_translator
from app.services.maintenance import MaintenanceService
from app.web import telegram as telegram_web

TEST_BOT_ID = 123456789
FIXED_NOW = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)
TODAY = date(2026, 12, 24)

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
    def __init__(self, *, delay: bool = False) -> None:
        self.sent: list[OutboundMessage] = []
        self.delay = delay
        self._next_id = 1000

    async def send_text(self, message: OutboundMessage) -> SentMessage:
        if self.delay:
            await asyncio.sleep(0)
        self.sent.append(message)
        self._next_id += 1
        return SentMessage(message_id=self._next_id)

    async def edit_text(self, *args: object, **kwargs: object) -> None:
        return None

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        return None

    async def remove_reply_keyboard(self, chat_id: int) -> None:
        return None

    async def answer_callback(
        self,
        callback_id: str,
        *,
        text: str | None = None,
        show_alert: bool = False,
    ) -> None:
        return None

    async def send_chat_action(self, chat_id: int, action: str = "typing") -> None:
        return None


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


def _message_update(update_id: int, *, chat_id: int, text: str = "/start") -> dict[str, object]:
    return {
        "update_id": update_id,
        "message": {
            "message_id": 10,
            "date": 1766500000,
            "chat": {"id": chat_id, "type": "private"},
            "from": {
                "id": chat_id,
                "is_bot": False,
                "first_name": "Load",
                "username": f"load_{chat_id}",
            },
            "text": text,
        },
    }


def _processor(database: Database, messaging: FakeMessaging) -> WebhookProcessor:
    return WebhookProcessor(
        bot_id=TEST_BOT_ID,
        session_factory=database.session_factory,
        messaging=messaging,
        handler=BotHandler(get_translator()),
        lease_seconds=30,
        bootstrap_owner_telegram_id=0,
    )


async def test_fifty_parallel_webhooks_with_duplicates_processed_once(
    clean_db: Database,
) -> None:
    messaging = FakeMessaging(delay=True)
    processor = _processor(clean_db, messaging)

    payloads: list[dict[str, object]] = [
        _message_update(8000 + index, chat_id=6000 + index) for index in range(50)
    ]
    # 10 одновременных дублей тех же update (как повторная доставка Telegram).
    payloads.extend(payloads[:10])
    updates = [Update.model_validate(payload) for payload in payloads]

    # Один общий lease на чат: у каждого чата свой диалог, поэтому все 50 идут
    # параллельно; дубли должны отсечься на telegram_updates/conversations.
    results = await asyncio.gather(
        *(processor.process(update) for update in updates), return_exceptions=True
    )
    failures = [result for result in results if isinstance(result, BaseException)]
    assert failures == []

    sent_chats = [message.chat_id for message in messaging.sent]
    assert len(sent_chats) == 50
    assert len(set(sent_chats)) == 50
    assert set(sent_chats) == {6000 + index for index in range(50)}

    async with clean_db.session_factory() as session:
        updates_count = int(
            (await session.execute(select(func.count()).select_from(TelegramUpdate))).scalar_one()
        )
        statuses = (
            await session.execute(select(TelegramUpdate.status, TelegramUpdate.attempts))
        ).all()
        outbox_count = int(
            (await session.execute(select(func.count()).select_from(OutboundRow))).scalar_one()
        )
    assert updates_count == 50
    assert all(
        status is TelegramUpdateStatus.DONE and attempts == 1 for status, attempts in statuses
    )
    assert outbox_count == 50

    # После обработки не осталось фоновых задач.
    current = asyncio.current_task()
    leftovers = [task for task in asyncio.all_tasks() if task is not current and not task.done()]
    assert leftovers == []


async def test_webhook_returns_503_when_database_is_unavailable() -> None:
    messaging = FakeMessaging()
    down_db = Database(
        "postgresql+asyncpg://samsa:samsa@127.0.0.1:1/samsa",
        connect_timeout=0.5,
    )
    app = FastAPI()
    app.state.settings = type(
        "SettingsStub",
        (),
        {"telegram_webhook_secret": "hook-secret-for-down-db-test"},
    )()
    app.state.webhook_processor = _processor(down_db, messaging)
    app.include_router(telegram_web.router)

    payload = _message_update(9001, chat_id=7001)
    headers = {"X-Telegram-Bot-Api-Secret-Token": "hook-secret-for-down-db-test"}
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/telegram/webhook", json=payload, headers=headers)
            assert response.status_code == 503
            assert response.json() == {"detail": "temporarily_unavailable"}
            assert "asyncpg" not in response.text.lower()
            assert "127.0.0.1" not in response.text

            # Без/с неверным секретом — 403, обработчик БД не вызывается.
            assert (await client.post("/telegram/webhook", json=payload)).status_code == 403
            assert (
                await client.post(
                    "/telegram/webhook",
                    json=payload,
                    headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
                )
            ).status_code == 403
    finally:
        await down_db.dispose()
    assert messaging.sent == []


async def _seed_conversation(db: Database, *, chat_id: int) -> tuple[uuid.UUID, uuid.UUID]:
    async with db.session_factory() as session:
        customer = Customer(telegram_user_id=chat_id, first_name="Tick")
        session.add(customer)
        await session.flush()
        channel = CustomerChannel(
            customer_id=customer.id,
            channel_type="telegram_bot",
            bot_id=TEST_BOT_ID,
            external_chat_id=chat_id,
            external_user_id=chat_id,
        )
        session.add(channel)
        await session.flush()
        conversation = Conversation(
            customer_id=customer.id,
            customer_channel_id=channel.id,
            bot_id=TEST_BOT_ID,
            external_chat_id=chat_id,
        )
        session.add(conversation)
        await session.flush()
        order = Order(
            public_number="ORD-RACE",
            customer_id=customer.id,
            conversation_id=conversation.id,
            language_code="en",
            status=OrderStatus.DRAFT,
            subtotal=Decimal("110.00"),
            scheduled_date=TODAY,
            reservation_expires_at=FIXED_NOW - timedelta(minutes=5),
            created_at=FIXED_NOW - timedelta(minutes=30),
            updated_at=FIXED_NOW - timedelta(minutes=30),
        )
        session.add(order)
        role = (
            await session.execute(select(AdminRole).where(AdminRole.code == "owner"))
        ).scalar_one()
        session.add(
            AdminUser(
                telegram_user_id=900000301,
                role_id=role.id,
                display_name="Owner",
                language_code="ru",
                is_active=True,
            )
        )
        await session.commit()
        return conversation.id, order.id


async def test_parallel_ticks_expire_once_and_send_single_summary(
    clean_db: Database,
) -> None:
    _, order_id = await _seed_conversation(clean_db, chat_id=7101)
    messaging = FakeMessaging(delay=True)
    service = MaintenanceService(
        clean_db.session_factory,
        messaging=messaging,
        clock=lambda: FIXED_NOW,
        bootstrap_owner_telegram_id=900000399,
    )

    first, second = await asyncio.gather(service.run_tick(), service.run_tick())
    assert first.expired_orders + second.expired_orders == 1
    summary_messages = [
        message
        for message in messaging.sent
        if message.dedup_key.startswith("maintenance:daily_summary:")
    ]
    # Один админ из БД + bootstrap-владелец, но сводка отправлена один раз.
    assert len(summary_messages) == 2
    assert first.daily_summary is not None or second.daily_summary is not None
    assert (first.daily_summary is not None) + (second.daily_summary is not None) == 1

    async with clean_db.session_factory() as session:
        history = list(
            (
                await session.execute(
                    select(OrderStatusHistory).where(OrderStatusHistory.order_id == order_id)
                )
            ).scalars()
        )
        order = await session.get(Order, order_id)
        assert order is not None
        assert len(history) == 1
        assert order.version == 1
        assert order.status is OrderStatus.EXPIRED

    # Ленивое истечение и повторный tick не дублируют историю/сводку.
    async with clean_db.session_factory() as session:
        assert await OrderRepository(session).expire_overdue(FIXED_NOW) == []
        await session.commit()
    third = await service.run_tick()
    assert third.expired_orders == 0
    assert third.daily_summary is None
    assert len(messaging.sent) == 2


class OutageMessaging(FakeMessaging):
    """Telegram частично недоступен: для указанных чатов send_text падает."""

    def __init__(self, errors: dict[int, BaseException]) -> None:
        super().__init__()
        self.errors = errors

    async def send_text(self, message: OutboundMessage) -> SentMessage:
        if message.chat_id in self.errors:
            self.sent.append(message)
            raise self.errors[message.chat_id]
        return await super().send_text(message)


async def test_telegram_outage_classifies_outbox_and_tick_never_resends_uncertain(
    clean_db: Database,
) -> None:
    outage = OutageMessaging(
        {
            7201: TelegramAPIError("sendMessage", 403, "Forbidden: bot was blocked"),
            7202: TelegramAPIError("sendMessage", 500, "Internal Server Error"),
            7203: httpx.ReadTimeout("timed out"),
        }
    )
    processor = _processor(clean_db, outage)
    for index, chat_id in enumerate((7201, 7202, 7203, 7204)):
        update = Update.model_validate(_message_update(9100 + index, chat_id=chat_id))
        await processor.process(update)
    # Повторная доставка Telegram (тот же update_id) не вызывает send_text снова.
    await processor.process(Update.model_validate(_message_update(9100, chat_id=7201)))
    assert [message.chat_id for message in outage.sent] == [7201, 7202, 7203, 7204]

    async with clean_db.session_factory() as session:
        rows = list(
            (
                await session.execute(select(OutboundRow).order_by(OutboundRow.dedup_key))
            ).scalars()
        )
        by_key = {row.dedup_key: row for row in rows}
        statuses = sorted(row.status.value for row in rows)
        errors = {row.conversation_id: row.last_error for row in rows if row.last_error}
        updates = (
            await session.execute(select(TelegramUpdate.status, TelegramUpdate.attempts))
        ).all()
    assert len(rows) == 4  # по одному ответу на чат; повтор update не создал дубль
    assert "undeliverable" in statuses
    assert "failed" in statuses
    assert "uncertain" in statuses
    assert set(errors.values()) == {
        "telegram_403",
        "telegram_500",
        "ReadTimeout",
    }
    assert all(
        status is TelegramUpdateStatus.DONE and attempts == 1 for status, attempts in updates
    )
    assert statuses.count("sent") == 1  # только чат 7204 с рабочим Telegram
    assert len(by_key) == 4

    # Зависшее pending старше 5 минут — tick добирает ровно один раз.
    async with clean_db.session_factory() as session:
        customer = Customer(telegram_user_id=7205, first_name="Stuck")
        session.add(customer)
        await session.flush()
        channel = CustomerChannel(
            customer_id=customer.id,
            channel_type="telegram_bot",
            bot_id=TEST_BOT_ID,
            external_chat_id=7205,
            external_user_id=7205,
        )
        session.add(channel)
        await session.flush()
        conversation = Conversation(
            customer_id=customer.id,
            customer_channel_id=channel.id,
            bot_id=TEST_BOT_ID,
            external_chat_id=7205,
        )
        session.add(conversation)
        await session.flush()
        session.add(
            OutboundRow(
                dedup_key="stuck:7205",
                conversation_id=conversation.id,
                kind="text",
                text_content="stuck message",
                status=OutboundStatus.PENDING,
                created_at=FIXED_NOW - timedelta(minutes=10),
            )
        )
        await session.commit()

    healthy = FakeMessaging()
    service = MaintenanceService(
        clean_db.session_factory,
        messaging=healthy,
        clock=lambda: FIXED_NOW,
        bootstrap_owner_telegram_id=0,
    )
    first = await service.run_tick()
    assert first.outbox_attempted == 1
    assert first.outbox.sent == 1
    # failed / undeliverable / uncertain не переотправляются.
    assert [message.chat_id for message in healthy.sent] == [7205]

    second = await service.run_tick()
    assert second.outbox_attempted == 0
    assert [message.chat_id for message in healthy.sent] == [7205]

    async with clean_db.session_factory() as session:
        stuck = (
            await session.execute(
                select(OutboundRow).where(OutboundRow.dedup_key == "stuck:7205")
            )
        ).scalar_one()
        outage_rows = (
            await session.execute(
                select(OutboundRow.status).where(OutboundRow.dedup_key != "stuck:7205")
            )
        ).scalars()
        outage_statuses = sorted(status.value for status in outage_rows)
    assert stuck.status is OutboundStatus.SENT
    assert stuck.attempts == 1
    assert outage_statuses.count("uncertain") == 1
    assert outage_statuses.count("failed") == 1
    assert outage_statuses.count("undeliverable") == 1
    assert outage_statuses.count("sent") == 1
