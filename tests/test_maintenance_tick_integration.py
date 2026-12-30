"""Интеграционные тесты идемпотентной уборки ``/internal/tick``.

Проверяют: истечение просроченных броней (с историей и без отмены остальных
заказов), добор только зависших ``pending``-сообщений outbox (``uncertain``
и ``sending`` не повторяются), ретенцию переписки и технических строк,
сохранность заказов/тикетов/аудита и идемпотентность повторного вызова.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.channels.base import OutboundMessage, SentMessage
from app.db.models.admins import AdminReplySession, AdminRole, AdminUser
from app.db.models.ai import AiInteraction, AiUsageMinute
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
    ConsentType,
    Customer,
    CustomerChannel,
    CustomerConsent,
)
from app.db.models.ordering import Order, OrderStatusHistory, SupportTicket
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.orders import OrderRepository
from app.db.session import Database
from app.domain.conversations.states import FlowState
from app.domain.ordering.statuses import ActorType, OrderStatus
from app.services.maintenance import MaintenanceService, TickReport
from app.web.internal import router as internal_router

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
    def __init__(self, fail_chats: set[int] | None = None) -> None:
        self.sent: list[OutboundMessage] = []
        self.fail_chats = fail_chats or set()
        self._next_id = 1000

    async def send_text(self, message: OutboundMessage) -> SentMessage:
        if message.chat_id in self.fail_chats:
            raise RuntimeError("send failed")
        self.sent.append(message)
        self._next_id += 1
        return SentMessage(message_id=self._next_id)

    async def edit_text(self, *args: object, **kwargs: object) -> None:  # pragma: no cover
        return None

    async def delete_message(self, chat_id: int, message_id: int) -> None:  # pragma: no cover
        return None

    async def remove_reply_keyboard(self, chat_id: int) -> None:  # pragma: no cover
        return None

    async def answer_callback(
        self,
        callback_id: str,
        *,
        text: str | None = None,
        show_alert: bool = False,
    ) -> None:  # pragma: no cover
        return None

    async def send_chat_action(self, *args: object, **kwargs: object) -> None:  # pragma: no cover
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


async def _seed_conversation(db: Database, chat_id: int = 7001) -> tuple[uuid.UUID, uuid.UUID]:
    """Клиент + канал + диалог; возвращает (customer_id, conversation_id)."""
    async with db.session_factory() as session:
        customer = Customer(telegram_user_id=chat_id, first_name="Tester")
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
        await session.commit()
        return customer.id, conversation.id


async def _seed_order(
    db: Database,
    *,
    customer_id: uuid.UUID,
    conversation_id: uuid.UUID,
    number: str,
    status: OrderStatus,
    reservation_expires_at: datetime | None,
    created_at: datetime,
    pickup: bool = False,
) -> uuid.UUID:
    async with db.session_factory() as session:
        order = Order(
            public_number=number,
            customer_id=customer_id,
            conversation_id=conversation_id,
            language_code="en",
            status=status,
            subtotal=Decimal("110.00"),
            scheduled_date=TODAY,
            reservation_expires_at=reservation_expires_at,
            created_at=created_at,
            updated_at=created_at,
        )
        if pickup:
            order.fulfillment_type = "pickup"
            order.delivery_pricing_status = "pickup_free"
            order.delivery_fee = Decimal("0.00")
            order.total = Decimal("110.00")
        session.add(order)
        await session.commit()
        return order.id


async def _get_order(db: Database, order_id: uuid.UUID) -> Order:
    async with db.session_factory() as session:
        order = await session.get(Order, order_id)
        assert order is not None
        return order


async def test_tick_expires_orders_retries_outbox_and_applies_retention(
    clean_db: Database,
) -> None:
    customer_id, conversation_id = await _seed_conversation(clean_db)
    old = FIXED_NOW - timedelta(days=40)
    recent = FIXED_NOW - timedelta(days=2)

    # --- Заказы: просроченный черновик истекает, остальные не трогаем ---
    expired_id = await _seed_order(
        clean_db,
        customer_id=customer_id,
        conversation_id=conversation_id,
        number="ORD-EXPIRED",
        status=OrderStatus.DRAFT,
        reservation_expires_at=FIXED_NOW - timedelta(minutes=1),
        created_at=recent,
    )
    live_id = await _seed_order(
        clean_db,
        customer_id=customer_id,
        conversation_id=conversation_id,
        number="ORD-LIVE",
        status=OrderStatus.DRAFT,
        reservation_expires_at=FIXED_NOW + timedelta(minutes=20),
        created_at=recent,
    )
    confirmed_id = await _seed_order(
        clean_db,
        customer_id=customer_id,
        conversation_id=conversation_id,
        number="ORD-CONFIRMED",
        status=OrderStatus.CONFIRMED,
        reservation_expires_at=FIXED_NOW - timedelta(days=1),
        created_at=old,
        pickup=True,
    )

    async with clean_db.session_factory() as session:
        # --- Переписка и технические строки ---
        session.add_all(
            [
                TelegramUpdate(
                    update_id=701,
                    dedup_key="tg:old",
                    status=TelegramUpdateStatus.DONE,
                    attempts=1,
                    received_at=old,
                    processed_at=old,
                ),
                TelegramUpdate(
                    update_id=702,
                    dedup_key="tg:new",
                    status=TelegramUpdateStatus.DONE,
                    attempts=1,
                    received_at=recent,
                    processed_at=recent,
                ),
                CallbackToken(
                    token="old-expired-tok",
                    conversation_id=conversation_id,
                    customer_id=customer_id,
                    action="order.takeover",
                    payload={},
                    single_use=True,
                    expires_at=FIXED_NOW - timedelta(days=2),
                    created_at=old,
                ),
                CallbackToken(
                    token="recent-exp-tok",
                    conversation_id=conversation_id,
                    customer_id=customer_id,
                    action="order.takeover",
                    payload={},
                    single_use=True,
                    expires_at=FIXED_NOW - timedelta(hours=1),
                    created_at=recent,
                ),
                CallbackToken(
                    token="valid-token-1",
                    conversation_id=conversation_id,
                    customer_id=customer_id,
                    action="order.takeover",
                    payload={},
                    single_use=True,
                    expires_at=FIXED_NOW + timedelta(hours=1),
                    created_at=recent,
                ),
                ConversationMessage(
                    conversation_id=conversation_id,
                    direction=Direction.OUT,
                    sender_type=SenderType.BOT,
                    text_content="old message",
                    created_at=old,
                ),
                ConversationMessage(
                    conversation_id=conversation_id,
                    direction=Direction.OUT,
                    sender_type=SenderType.BOT,
                    text_content="recent message",
                    created_at=recent,
                ),
                AiUsageMinute(
                    provider="gemini",
                    minute_start=FIXED_NOW - timedelta(days=2),
                    requests=3,
                ),
                AiUsageMinute(
                    provider="gemini",
                    minute_start=FIXED_NOW - timedelta(minutes=5),
                    requests=1,
                ),
            ]
        )
        consent = CustomerConsent(
            customer_id=customer_id,
            consent_type=ConsentType.AI_PROCESSING,
            policy_version="v1",
            provider_chain_version="v2",
            granted_at=old,
            conversation_id=conversation_id,
            source="language_selected",
        )
        session.add(consent)
        await session.flush()
        session.add_all(
            [
                AiInteraction(
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    provider="gemini",
                    model="gemini-3.5-flash-lite",
                    provider_chain_version="v2",
                    purpose="extract",
                    status="ok",
                    consent_id=consent.id,
                    created_at=old,
                ),
                AiInteraction(
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    provider="gemini",
                    model="gemini-3.5-flash-lite",
                    provider_chain_version="v2",
                    purpose="extract",
                    status="ok",
                    consent_id=consent.id,
                    created_at=recent,
                ),
            ]
        )
        await session.commit()

    # --- Outbox: pending старше grace доставляются, остальные не трогаем ---
    async with clean_db.session_factory() as session:
        session.add_all(
            [
                OutboundRow(
                    dedup_key="order:stuck-recent",
                    conversation_id=conversation_id,
                    kind="text",
                    text_content="stuck 10m",
                    status=OutboundStatus.PENDING,
                    attempts=0,
                    created_at=FIXED_NOW - timedelta(minutes=10),
                ),
                OutboundRow(
                    dedup_key="order:stuck-fresh",
                    conversation_id=conversation_id,
                    kind="text",
                    text_content="fresh",
                    status=OutboundStatus.PENDING,
                    attempts=0,
                    created_at=FIXED_NOW - timedelta(seconds=10),
                ),
                OutboundRow(
                    dedup_key="order:stuck-ancient",
                    conversation_id=conversation_id,
                    kind="text",
                    text_content="stuck 40d",
                    status=OutboundStatus.PENDING,
                    attempts=0,
                    created_at=old,
                ),
                OutboundRow(
                    dedup_key="order:sending-ancient",
                    conversation_id=conversation_id,
                    kind="text",
                    text_content="sending 40d",
                    status=OutboundStatus.SENDING,
                    attempts=1,
                    created_at=old,
                ),
                OutboundRow(
                    dedup_key="order:uncertain-ancient",
                    conversation_id=conversation_id,
                    kind="text",
                    text_content="uncertain 40d",
                    status=OutboundStatus.UNCERTAIN,
                    attempts=1,
                    created_at=old,
                ),
                OutboundRow(
                    dedup_key="order:uncertain-fresh",
                    conversation_id=conversation_id,
                    kind="text",
                    text_content="uncertain fresh",
                    status=OutboundStatus.UNCERTAIN,
                    attempts=1,
                    created_at=recent,
                ),
                OutboundRow(
                    dedup_key="order:sent-ancient",
                    conversation_id=conversation_id,
                    kind="text",
                    text_content="sent 40d",
                    status=OutboundStatus.SENT,
                    attempts=1,
                    telegram_message_id=55,
                    created_at=old,
                    sent_at=old,
                ),
            ]
        )
        await session.commit()

    messaging = FakeMessaging()
    service = MaintenanceService(
        clean_db.session_factory,
        messaging=messaging,
        clock=lambda: FIXED_NOW,
        retention_days=30,
    )
    report = await service.run_tick()
    assert isinstance(report, TickReport)
    assert report.expired_orders == 1
    assert report.outbox_attempted == 2
    # Два pending старше grace доставлены; fresh — нет (он и не выбирался).
    assert {m.dedup_key for m in messaging.sent} == {
        "order:stuck-recent",
        "order:stuck-ancient",
    }
    assert report.outbox.sent == 2
    assert report.outbox.failed == 0
    assert report.outbox.uncertain == 0

    # --- Заказы: изменён только просроченный черновик ---
    expired = await _get_order(clean_db, expired_id)
    assert expired.status is OrderStatus.EXPIRED
    assert expired.version == 1
    assert (await _get_order(clean_db, live_id)).status is OrderStatus.DRAFT
    confirmed = await _get_order(clean_db, confirmed_id)
    assert confirmed.status is OrderStatus.CONFIRMED
    assert confirmed.created_at == old  # бизнес-данные не удаляются ретенцией

    async with clean_db.session_factory() as session:
        rows = (
            await session.execute(
                select(OrderStatusHistory)
                .where(OrderStatusHistory.order_id == expired_id)
                .order_by(OrderStatusHistory.id)
            )
        ).scalars().all()
        assert len(rows) == 1
        assert rows[0].from_status is OrderStatus.DRAFT
        assert rows[0].to_status is OrderStatus.EXPIRED
        assert rows[0].actor_type is ActorType.SYSTEM
        assert rows[0].reason == "reservation_expired"
        assert rows[0].created_at == FIXED_NOW

    # --- Outbox: pending доставлены, uncertain/sending не повторялись ---
    async with clean_db.session_factory() as session:
        rows = {
            row.dedup_key: row
            for row in (await session.execute(select(OutboundRow))).scalars().all()
        }
    assert set(rows) == {
        "order:stuck-recent",
        "order:stuck-fresh",
        "order:uncertain-fresh",
    }
    assert rows["order:stuck-recent"].status is OutboundStatus.SENT
    assert rows["order:stuck-recent"].attempts == 1
    assert rows["order:stuck-recent"].telegram_message_id is not None
    assert rows["order:stuck-fresh"].status is OutboundStatus.PENDING
    assert rows["order:uncertain-fresh"].status is OutboundStatus.UNCERTAIN
    # Старый pending доставлен и затем удалён ретенцией; старые sending/uncertain
    # удалены без повторной отправки.
    assert "order:stuck-ancient" not in rows
    assert "order:sending-ancient" not in rows
    assert "order:uncertain-ancient" not in rows
    assert "order:sent-ancient" not in rows

    # --- Ретенция переписки и технических строк ---
    async with clean_db.session_factory() as session:
        texts = (
            await session.execute(select(ConversationMessage.text_content))
        ).scalars().all()
        assert texts == ["recent message"]
        update_keys = (
            await session.execute(select(TelegramUpdate.dedup_key))
        ).scalars().all()
        assert update_keys == ["tg:new"]
        tokens = (
            await session.execute(select(CallbackToken.token))
        ).scalars().all()
        assert set(tokens) == {"recent-exp-tok", "valid-token-1"}
        interactions = (
            await session.execute(select(AiInteraction))
        ).scalars().all()
        assert len(interactions) == 1
        assert interactions[0].created_at == recent
        minutes = (
            await session.execute(select(AiUsageMinute.minute_start))
        ).scalars().all()
        assert len(minutes) == 1
        assert minutes[0] == FIXED_NOW - timedelta(minutes=5)

    assert report.cleanup.conversation_messages == 1
    assert report.cleanup.outbound_messages == 4
    assert report.cleanup.telegram_updates == 1
    assert report.cleanup.callback_tokens == 1
    assert report.cleanup.ai_interactions == 1
    assert report.cleanup.ai_usage_minute == 1
    assert report.cleanup.admin_reply_sessions == 0

    # --- Повторный tick идемпотентен ---
    second = await service.run_tick()
    assert second.expired_orders == 0
    assert second.outbox_attempted == 0
    assert second.outbox.sent == 0
    assert second.cleanup.as_dict() == {
        "conversation_messages": 0,
        "outbound_messages": 0,
        "telegram_updates": 0,
        "callback_tokens": 0,
        "ai_interactions": 0,
        "ai_usage_minute": 0,
        "admin_reply_sessions": 0,
    }
    assert len(messaging.sent) == 2
    async with clean_db.session_factory() as session:
        history_rows = (
            await session.execute(
                select(OrderStatusHistory).where(
                    OrderStatusHistory.order_id == expired_id
                )
            )
        ).scalars().all()
    assert len(history_rows) == 1
    expired_again = await _get_order(clean_db, expired_id)
    assert expired_again.status is OrderStatus.EXPIRED
    assert expired_again.version == 1

    # Отчёт для HTTP-ответа содержит только счётчики, без ключей/текстов.
    actions = report.actions()
    assert [item["action"] for item in actions] == [
        "expire_orders",
        "retry_outbox",
        "cleanup",
        "daily_summary",
    ]
    assert actions[0]["count"] == 1
    assert actions[1]["sent"] == 2
    assert actions[2]["conversation_messages"] == 1
    assert actions[3]["sent"] is True
    assert actions[3]["date"] == TODAY.isoformat()
    assert actions[3]["recipients"] == 0
    assert "order:stuck-recent" not in str(actions)


async def test_tick_cleans_expired_reply_sessions_and_keeps_tickets(
    clean_db: Database,
) -> None:
    customer_id, conversation_id = await _seed_conversation(clean_db, chat_id=7002)
    old = FIXED_NOW - timedelta(days=40)
    async with clean_db.session_factory() as session:
        owner = await AdminUserRepository(session).ensure_bootstrap_owner(
            900000099, display_name="Owner"
        )
        assert owner is not None
        ticket = SupportTicket(
            public_number="T261124-ABCDEF01",
            customer_id=customer_id,
            conversation_id=conversation_id,
            status="open",
            created_at=old,
            updated_at=old,
        )
        session.add(ticket)
        await session.flush()
        session.add_all(
            [
                AdminReplySession(
                    admin_user_id=owner.id,
                    ticket_id=ticket.id,
                    created_at=old,
                    expires_at=FIXED_NOW - timedelta(days=2),
                ),
            ]
        )
        await session.commit()
        ticket_id = ticket.id

    messaging = FakeMessaging()
    service = MaintenanceService(
        clean_db.session_factory,
        messaging=messaging,
        clock=lambda: FIXED_NOW,
        retention_days=30,
    )
    report = await service.run_tick()
    assert report.cleanup.admin_reply_sessions == 1
    # Владелец из bootstrap получает дневную сводку на языке по умолчанию (ru).
    assert report.daily_summary is not None
    assert report.daily_summary_recipients == 1
    summary_messages = [
        m for m in messaging.sent if m.dedup_key.startswith("maintenance:daily_summary:")
    ]
    assert len(summary_messages) == 1
    assert summary_messages[0].chat_id == 900000099
    assert "Дневная сводка" in summary_messages[0].text
    assert "adm:health" in str(summary_messages[0].reply_markup)

    async with clean_db.session_factory() as session:
        sessions = (await session.execute(select(AdminReplySession))).scalars().all()
        assert sessions == []
        tickets = (await session.execute(select(SupportTicket))).scalars().all()
        assert [row.id for row in tickets] == [ticket_id]

    # Свежая pending-строка без просрочки не выбирается, даже если messaging есть.
    async with clean_db.session_factory() as session:
        session.add(
            OutboundRow(
                dedup_key="support:reply-result:1",
                conversation_id=conversation_id,
                kind="text",
                text_content="fresh pending",
                status=OutboundStatus.PENDING,
                attempts=0,
                created_at=FIXED_NOW - timedelta(seconds=30),
            )
        )
        await session.commit()
    messaging = FakeMessaging()
    service = MaintenanceService(
        clean_db.session_factory,
        messaging=messaging,
        clock=lambda: FIXED_NOW,
    )
    second = await service.run_tick()
    assert second.outbox_attempted == 0
    assert messaging.sent == []


async def test_order_repository_expire_overdue_is_idempotent(clean_db: Database) -> None:
    """Прямой вызов репозитория (ленивое истечение) не дублирует историю."""
    customer_id, conversation_id = await _seed_conversation(clean_db, chat_id=7003)
    order_id = await _seed_order(
        clean_db,
        customer_id=customer_id,
        conversation_id=conversation_id,
        number="ORD-LAZY",
        status=OrderStatus.DRAFT,
        reservation_expires_at=FIXED_NOW - timedelta(seconds=1),
        created_at=FIXED_NOW - timedelta(minutes=30),
    )
    async with clean_db.session_factory() as session:
        expired = await OrderRepository(session).expire_overdue(FIXED_NOW)
        await session.commit()
        assert expired == [order_id]
    async with clean_db.session_factory() as session:
        again = await OrderRepository(session).expire_overdue(FIXED_NOW)
        await session.commit()
        assert again == []
    order = await _get_order(clean_db, order_id)
    assert order.status is OrderStatus.EXPIRED
    assert order.version == 1


async def test_expire_overdue_resets_awaiting_admin_conversation(
    clean_db: Database,
) -> None:
    """После истечения заказа диалог выходит из ожидания, чтобы AI снова отвечал."""
    customer_id, conversation_id = await _seed_conversation(clean_db, chat_id=7004)
    await _seed_order(
        clean_db,
        customer_id=customer_id,
        conversation_id=conversation_id,
        number="ORD-AWAIT",
        status=OrderStatus.PENDING_ADMIN_APPROVAL,
        reservation_expires_at=FIXED_NOW - timedelta(minutes=1),
        created_at=FIXED_NOW - timedelta(minutes=30),
        pickup=True,
    )
    async with clean_db.session_factory() as session:
        await ConversationRepository(session).save_flow(
            conversation_id,
            flow_state=FlowState.AWAITING_ADMIN_APPROVAL,
            context={},
        )
        await session.commit()

    async with clean_db.session_factory() as session:
        expired = await OrderRepository(session).expire_overdue(FIXED_NOW)
        await session.commit()
        assert len(expired) == 1

    async with clean_db.session_factory() as session:
        conversation = await session.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.flow_state is FlowState.IDLE


def test_internal_tick_endpoint_runs_service_and_hides_failures() -> None:
    secret = "tick-secret-for-endpoint-test"
    state: dict[str, Any] = {"fail": False}

    class StubService:
        async def run_tick(self) -> TickReport:
            if state["fail"]:
                raise RuntimeError("database exploded: secret-dsn")
            return TickReport(expired_orders=2)

    app = FastAPI()
    app.state.settings = SimpleNamespace(internal_tick_secret=secret)
    app.state.maintenance_service = StubService()
    app.include_router(internal_router)

    with TestClient(app) as client:
        assert client.post("/internal/tick").status_code == 403
        assert (
            client.post("/internal/tick", headers={"X-Internal-Tick-Secret": "nope"}).status_code
            == 403
        )
        response = client.post("/internal/tick", headers={"X-Internal-Tick-Secret": secret})
        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        actions = {item["action"]: item for item in body["actions"]}
        assert actions["expire_orders"]["count"] == 2
        assert actions["daily_summary"]["sent"] is False

        state["fail"] = True
        failed = client.post("/internal/tick", headers={"X-Internal-Tick-Secret": secret})
        assert failed.status_code == 503
        assert failed.json() == {"detail": "temporarily_unavailable"}
        assert "secret-dsn" not in failed.text


async def _seed_admin(
    db: Database,
    *,
    telegram_user_id: int,
    role_code: str,
    language_code: str,
    is_active: bool = True,
) -> None:
    async with db.session_factory() as session:
        role = (
            await session.execute(select(AdminRole).where(AdminRole.code == role_code))
        ).scalar_one()
        session.add(
            AdminUser(
                telegram_user_id=telegram_user_id,
                role_id=role.id,
                display_name=f"{role_code}-{telegram_user_id}",
                language_code=language_code,
                is_active=is_active,
            )
        )
        await session.commit()


async def test_tick_sends_daily_summary_once_per_business_day_and_locale(
    clean_db: Database,
) -> None:
    customer_id, conversation_id = await _seed_conversation(clean_db, chat_id=7100)
    await _seed_admin(
        clean_db,
        telegram_user_id=900000201,
        role_code="owner",
        language_code="ru",
    )
    await _seed_admin(
        clean_db,
        telegram_user_id=900000202,
        role_code="admin",
        language_code="en",
    )
    # Operator не имеет settings.manage и сводку не получает.
    await _seed_admin(
        clean_db,
        telegram_user_id=900000203,
        role_code="operator",
        language_code="uz",
    )
    # Деактивированный Owner тоже не получает.
    await _seed_admin(
        clean_db,
        telegram_user_id=900000204,
        role_code="owner",
        language_code="ar",
        is_active=False,
    )

    # 12:00 UTC 24.12 = 14:00 Cairo 24.12 — заказ бизнес-суток 24.12.
    await _seed_order(
        clean_db,
        customer_id=customer_id,
        conversation_id=conversation_id,
        number="ORD-DAY24",
        status=OrderStatus.CONFIRMED,
        reservation_expires_at=None,
        created_at=datetime(2026, 12, 24, 12, 0, tzinfo=UTC),
        pickup=True,
    )
    # 22:30 UTC 24.12 = 00:30 Cairo 25.12 — уже следующие бизнес-сутки.
    await _seed_order(
        clean_db,
        customer_id=customer_id,
        conversation_id=conversation_id,
        number="ORD-DAY25",
        status=OrderStatus.CONFIRMED,
        reservation_expires_at=None,
        created_at=datetime(2026, 12, 24, 22, 30, tzinfo=UTC),
        pickup=True,
    )

    bootstrap_chat = 900000299  # bootstrap-владелец не заведён в admin_users → ru

    def make_service(messaging: FakeMessaging) -> MaintenanceService:
        return MaintenanceService(
            clean_db.session_factory,
            messaging=messaging,
            clock=lambda: FIXED_NOW,
            bootstrap_owner_telegram_id=bootstrap_chat,
        )

    messaging = FakeMessaging()
    # Первый tick 24.12 13:00 Cairo: сводка за текущую дату.
    first = await make_service(messaging).run_tick()
    assert first.daily_summary is not None
    assert first.daily_summary.business_date == date(2026, 12, 24)
    assert first.daily_summary.metrics.orders_created == 1
    assert first.daily_summary_recipients == 3
    by_chat = {m.chat_id: m for m in messaging.sent}
    assert set(by_chat) == {900000201, 900000202, bootstrap_chat}
    assert "Дневная сводка за 24.12.2026 (Africa/Cairo)" in by_chat[900000201].text
    assert "Новых заказов: 1" in by_chat[900000201].text
    assert "Daily summary for 24.12.2026 (Africa/Cairo)" in by_chat[900000202].text
    assert "New orders: 1" in by_chat[900000202].text
    assert "Дневная сводка за 24.12.2026" in by_chat[bootstrap_chat].text
    for message in by_chat.values():
        assert message.dedup_key.startswith("maintenance:daily_summary:2026-12-24:")
        keyboard = message.reply_markup
        assert keyboard is not None
        buttons = keyboard["inline_keyboard"][0]
        assert buttons[0]["callback_data"] == "adm:health"
    assert by_chat[900000201].dedup_key.endswith(":900000201")

    # Повторный tick в те же бизнес-сутки не дублирует сводку.
    same_day = FakeMessaging()
    second = await make_service(same_day).run_tick()
    assert second.daily_summary is None
    assert second.daily_summary_recipients == 0
    assert same_day.sent == []
    assert second.actions()[-1]["sent"] is False

    # 22:30 UTC 24.12 = 00:30 Cairo 25.12: смена бизнес-даты → сводка за 24.12.
    next_day = FakeMessaging(fail_chats={900000202})
    third = await make_service(next_day).run_tick(
        now=datetime(2026, 12, 24, 22, 30, tzinfo=UTC)
    )
    assert third.daily_summary is not None
    assert third.daily_summary.business_date == date(2026, 12, 24)
    assert third.daily_summary.metrics.orders_created == 1
    # Сбой отправки одному админу не мешает остальным.
    assert third.daily_summary_recipients == 2
    assert {m.chat_id for m in next_day.sent} == {900000201, bootstrap_chat}
    assert all(
        m.dedup_key.startswith("maintenance:daily_summary:2026-12-24:")
        for m in next_day.sent
    )

    # В течение 25.12 сводка больше не отправляется.
    later = FakeMessaging()
    fourth = await make_service(later).run_tick(
        now=datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    )
    assert fourth.daily_summary is None
    assert later.sent == []

    # Сводка не раскрывает chat_id/ключи в actions.
    actions_text = str(third.actions())
    assert "900000201" not in actions_text
    assert "900000299" not in actions_text
