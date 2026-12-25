"""Интеграционные тесты админ-части: /admin, RBAC, управление администраторами.

Запускаются только при заданном ``TEST_DATABASE_URL``. Проверяют, что права
проверяются на сервере, последнего owner нельзя деактивировать/понизить, а все
изменения администраторов попадают в ``admin_audit_log``.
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
from app.db.models.admins import AdminAuditLog, AdminRole, AdminUser
from app.db.repositories.admin_users import AdminUserRepository
from app.db.session import Database
from app.domain.admins.permissions import RoleCode
from app.i18n.translator import get_translator
from app.services.admins import AdminService

TEST_BOT_ID = 123456789
OWNER_ID = 900000001
FIXED_NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
UPDATE_IDS = count(10_000, 1000)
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
    text: str,
    chat_id: int,
    first_name: str = "Test",
) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {
            "message_id": 10 + update_id,
            "date": 1766500000,
            "chat": {"id": chat_id, "type": "private"},
            "from": {
                "id": chat_id,
                "is_bot": False,
                "first_name": first_name,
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
                "message_id": 10,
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
        start_update_id: int | None = None,
    ) -> None:
        self.processor = processor
        self.messaging = messaging
        self.chat_id = chat_id
        self.update_id = start_update_id if start_update_id is not None else next(UPDATE_IDS)

    def _next_update(self) -> int:
        self.update_id += 1
        return self.update_id

    async def text(self, text: str) -> list[OutboundMessage]:
        before = len(self.messaging.sent)
        await self.processor.process(
            Update.model_validate(
                message_update(
                    self._next_update(), text=text, chat_id=self.chat_id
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
                    callback_id=f"cb-{self.chat_id}-{update_id}",
                    chat_id=self.chat_id,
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


def build_processor(db: Database, messaging: FakeMessaging) -> WebhookProcessor:
    return WebhookProcessor(
        bot_id=TEST_BOT_ID,
        session_factory=db.session_factory,
        messaging=messaging,
        handler=BotHandler(get_translator(), clock=lambda: FIXED_NOW),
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


async def create_admin(
    db: Database,
    *,
    owner_id: uuid.UUID,
    telegram_user_id: int,
    name: str = "Staff",
    role: str = "admin",
    language: str = "ru",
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


async def get_admin(db: Database, telegram_user_id: int) -> tuple[AdminUser, str] | None:
    async with db.session_factory() as session:
        row = await AdminUserRepository(session).get_with_role_by_telegram_id(
            telegram_user_id
        )
        if row is None:
            return None
        return row[0], row[1].code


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


async def owner_driver(
    db: Database, messaging: FakeMessaging
) -> tuple[Driver, uuid.UUID]:
    processor = build_processor(db, messaging)
    driver = Driver(processor, messaging, OWNER_ID)
    replies = await driver.text("/admin")
    assert replies and replies[0].reply_markup is not None
    owner = await get_admin(db, OWNER_ID)
    assert owner is not None
    return driver, owner[0].id


# ---------- /admin и RBAC ----------


async def test_admin_command_requires_active_admin_and_uses_admin_language(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(clean_db, messaging)

    # Обычный клиент: /admin — неизвестная команда, админ-меню не появляется.
    stranger = Driver(processor, messaging, 7001)
    await stranger.onboard("en")
    replies = await stranger.text("/admin")
    assert [reply.text for reply in replies] == [t.t("en", "error.unknown_command")]
    assert await get_admin(clean_db, 7001) is None
    replies, answers = await stranger.cb("adm:admins:list")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "error.stale_button")
    assert answers[0]["show_alert"] is True

    # Owner создаётся bootstrap-ом и получает меню на своём языке (ru) даже без
    # выбранного клиентского языка.
    owner = Driver(processor, messaging, OWNER_ID)
    replies = await owner.text("/admin")
    assert len(replies) == 1
    assert replies[0].text == t.t("ru", "admin.menu.title")
    owner_callbacks = callbacks(replies[0].reply_markup)
    assert owner_callbacks == [
        "adm:orders",
        "adm:tickets",
        "adm:catalog",
        "adm:delivery",
        "adm:calendar",
        "adm:juice_today",
        "adm:knowledge",
        "adm:health",
        "adm:admins:list",
        "adm:language",
        "adm:close",
    ]
    owner_row = await get_admin(clean_db, OWNER_ID)
    assert owner_row is not None and owner_row[1] == "owner"

    # Клиентский сценарий owner-а не запущен: без выбранного языка /start
    # показывает выбор языка.
    replies = await owner.text("/start")
    assert replies[0].text == t.t("en", "language.choose")

    # Owner меняет свой язык интерфейса администратора через управление админами.
    await owner.onboard("en")
    assert owner_row is not None
    _, answers = await owner.cb(f"adm:admins:setlang:{owner_row[0].id}:ar")
    assert answers[0]["text"] is None
    replies = await owner.text("/admin")
    assert replies[0].text == t.t("ar", "admin.menu.title")
    assert t.t("ar", "admin.admins") in [
        button["text"]
        for row in replies[0].reply_markup["inline_keyboard"]
        for button in row
    ]


async def test_admin_switches_own_language_to_uzbek(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    owner, owner_id = await owner_driver(clean_db, messaging)
    operator_row = await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=7111,
        role="operator",
        language="ru",
    )
    operator = Driver(owner.processor, messaging, 7111)

    # Кнопка «Язык» есть в меню любой активной роли, включая Operator.
    replies = await operator.text("/admin")
    assert callbacks(replies[0].reply_markup) == [
        "adm:orders",
        "adm:tickets",
        "adm:language",
        "adm:close",
    ]
    replies, answers = await operator.cb("adm:language")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("ru", "admin.admins.language")
    assert callbacks(replies[0].reply_markup) == [
        "adm:setlang:uz",
        "adm:setlang:ru",
        "adm:setlang:en",
        "adm:setlang:ar",
        "adm:menu",
    ]

    # Выбор узбекского сразу перерисовывает меню на узбекском и сохраняется.
    replies, answers = await operator.cb("adm:setlang:uz")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("uz", "admin.menu.title")
    button_texts = [
        button["text"]
        for row in replies[0].reply_markup["inline_keyboard"]
        for button in row
    ]
    assert t.t("uz", "admin.language") in button_texts
    row = await get_admin(clean_db, 7111)
    assert row is not None and row[0].language_code == "uz"
    replies = await operator.text("/admin")
    assert replies[0].text == t.t("uz", "admin.menu.title")

    audit = await get_audit(clean_db)
    language_audit = [
        entry for entry in audit if entry.action == "admin.update_language"
    ]
    assert len(language_audit) == 1
    assert language_audit[0].admin_user_id == operator_row.id
    assert language_audit[0].before is not None
    assert language_audit[0].before["language_code"] == "ru"
    assert language_audit[0].after is not None
    assert language_audit[0].after["language_code"] == "uz"

    # Неизвестный код языка отклоняется как устаревшая кнопка.
    replies, answers = await operator.cb("adm:setlang:xx")
    assert replies == []
    assert answers[0]["text"] == t.t("uz", "error.stale_button")
    assert answers[0]["show_alert"] is True

    # Смена своего языка не даёт прав на управление другими администраторами.
    replies, answers = await operator.cb(f"adm:admins:setlang:{operator_row.id}:ru")
    assert replies == []
    assert answers[0]["text"] == t.t("uz", "admin.access_denied")


async def test_admin_menu_and_actions_are_filtered_by_role(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    driver, owner_id = await owner_driver(clean_db, messaging)
    await create_admin(
        clean_db, owner_id=owner_id, telegram_user_id=7101, role="admin", language="en"
    )
    await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=7102,
        role="operator",
        language="en",
    )

    admin_driver = Driver(driver.processor, messaging, 7101)
    replies = await admin_driver.text("/admin")
    assert replies[0].text == t.t("en", "admin.menu.title")
    admin_callbacks = callbacks(replies[0].reply_markup)
    assert "adm:admins:list" not in admin_callbacks
    assert "adm:orders" in admin_callbacks and "adm:health" in admin_callbacks
    assert "adm:language" in admin_callbacks
    replies, answers = await admin_driver.cb("adm:admins:list")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "admin.access_denied")
    assert answers[0]["show_alert"] is True
    replies, answers = await admin_driver.cb("adm:admins:add")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "admin.access_denied")

    operator_driver = Driver(driver.processor, messaging, 7102)
    replies = await operator_driver.text("/admin")
    assert callbacks(replies[0].reply_markup) == [
        "adm:orders",
        "adm:tickets",
        "adm:language",
        "adm:close",
    ]
    for token in ("adm:catalog", "adm:delivery", "adm:health", "adm:admins:list"):
        replies, answers = await operator_driver.cb(token)
        assert replies == []
        assert answers[0]["show_alert"] is True
        assert answers[0]["text"] in {
            t.t("en", "admin.access_denied"),
            t.t("en", "error.stale_button"),
        }
    # Раздел «Заказы» реализован: operator видит пустой список назначенных.
    replies, answers = await operator_driver.cb("adm:orders")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("en", "admin.order.list_empty")
    # Раздел «Обращения» реализован: operator видит пустой список назначенных.
    replies, answers = await operator_driver.cb("adm:tickets")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("en", "admin.tickets.empty")

    # Неизвестный/чужой callback под adm: не даёт прав.
    replies, answers = await Driver(driver.processor, messaging, 7102).cb(
        "adm:admins:setrole:00000000-0000-0000-0000-000000000000:owner"
    )
    assert replies == []
    assert answers[0]["text"] == t.t("en", "admin.access_denied")


# ---------- Owner добавляет администратора ----------


async def test_owner_adds_admin_by_telegram_id_and_new_admin_gets_access(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    owner, owner_id = await owner_driver(clean_db, messaging)

    replies, _ = await owner.cb("adm:admins:list")
    assert replies[0].text == t.t("ru", "admin.admins.list_title")
    assert f"adm:admins:view:{owner_id}" in callbacks(replies[0].reply_markup)
    assert "adm:admins:add" in callbacks(replies[0].reply_markup)

    replies, _ = await owner.cb("adm:admins:add")
    assert replies[0].text == t.t("ru", "admin.admins.telegram_id")

    replies = await owner.text("not-a-number")
    assert replies[0].text == t.t("ru", "admin.admins.invalid_telegram_id")
    replies = await owner.text("12345")
    assert replies[0].text == t.t("ru", "admin.admins.name")

    replies = await owner.text("   ")
    assert replies[0].text == t.t("ru", "admin.admins.invalid_name")
    replies = await owner.text("  Ali   Admin  ")
    assert replies[0].text == t.t("ru", "admin.admins.role")
    role_callbacks = callbacks(replies[0].reply_markup)
    assert "adm:add:role:admin" in role_callbacks
    assert "adm:add:role:operator" in role_callbacks
    assert "adm:add:role:owner" not in role_callbacks

    replies, answers = await owner.cb("adm:add:role:admin")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("ru", "admin.admins.language")
    assert "adm:add:lang:en" in callbacks(replies[0].reply_markup)

    # Повторная/устаревшая кнопка роли без состояния → stale alert.
    replies, answers = await owner.cb("adm:add:role:operator")
    assert replies == []
    assert answers[0]["text"] == t.t("ru", "error.stale_button")

    replies, answers = await owner.cb("adm:add:lang:en")
    assert answers[0]["text"] is None
    added = t.t(
        "ru",
        "admin.admins.added",
        name="Ali Admin",
        role=t.t("ru", "admin.role.admin"),
    )
    assert replies[0].text.startswith(added)
    row = await get_admin(clean_db, 12345)
    assert row is not None
    new_admin, new_role = row
    assert new_role == RoleCode.ADMIN.value
    assert new_admin.display_name == "Ali Admin"
    assert new_admin.language_code == "en"
    assert new_admin.is_active is True
    assert new_admin.created_by_admin_id == owner_id
    assert f"adm:admins:toggle:{new_admin.id}" in callbacks(replies[0].reply_markup)
    assert "Telegram ID: 12345" in replies[0].text

    audit = await get_audit(clean_db)
    assert len(audit) == 1
    assert audit[0].action == "admin.create"
    assert audit[0].admin_user_id == owner_id
    assert audit[0].entity_type == "admin_user"
    assert audit[0].entity_id == str(new_admin.id)
    assert audit[0].before is None
    assert audit[0].after == {
        "telegram_user_id": 12345,
        "display_name": "Ali Admin",
        "role": "admin",
        "language_code": "en",
        "is_active": True,
    }
    assert audit[0].request_id is not None

    # Повторное добавление того же Telegram ID отклоняется.
    replies, _ = await owner.cb("adm:admins:add")
    replies = await owner.text("12345")
    assert replies[0].text == t.t("ru", "admin.admins.already_exists")

    # Новый администратор сразу получает /admin на своём языке (en), без
    # выбранного клиентского языка.
    new_driver = Driver(owner.processor, messaging, 12345)
    replies = await new_driver.text("/admin")
    assert replies[0].text == t.t("en", "admin.menu.title")
    assert "adm:admins:list" not in callbacks(replies[0].reply_markup)


# ---------- Изменение роли, имени, языка, деактивация ----------


async def test_owner_edits_and_deactivates_admin_with_audit(clean_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    owner, owner_id = await owner_driver(clean_db, messaging)
    target = await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=7201,
        name="Old Name",
        role="admin",
        language="ru",
    )
    target_driver = Driver(owner.processor, messaging, 7201)
    await target_driver.onboard("en")
    replies = await target_driver.text("/admin")
    assert replies[0].text == t.t("ru", "admin.menu.title")

    replies, answers = await owner.cb(f"adm:admins:view:{target.id}")
    assert answers[0]["text"] is None
    assert t.t("ru", "admin.role.admin") in replies[0].text
    assert "Old Name" in replies[0].text
    detail_callbacks = callbacks(replies[0].reply_markup)
    assert f"adm:admins:role:{target.id}" in detail_callbacks
    assert f"adm:admins:lang:{target.id}" in detail_callbacks
    assert f"adm:admins:name:{target.id}" in detail_callbacks
    assert f"adm:admins:toggle:{target.id}" in detail_callbacks

    # Роль admin → operator.
    replies, answers = await owner.cb(f"adm:admins:setrole:{target.id}:operator")
    assert answers[0]["text"] is None
    assert t.t("ru", "admin.role.operator") in replies[0].text
    row = await get_admin(clean_db, 7201)
    assert row is not None and row[1] == "operator"

    # Язык интерфейса ru → en.
    replies, answers = await owner.cb(f"adm:admins:setlang:{target.id}:en")
    assert answers[0]["text"] is None
    assert t.t("ru", "admin.role.operator") in replies[0].text
    assert "English" in replies[0].text
    row = await get_admin(clean_db, 7201)
    assert row is not None and row[0].language_code == "en"
    replies = await target_driver.text("/admin")
    assert replies[0].text == t.t("en", "admin.menu.title")
    assert callbacks(replies[0].reply_markup) == [
        "adm:orders",
        "adm:tickets",
        "adm:language",
        "adm:close",
    ]

    # Имя через текстовый ввод.
    replies, answers = await owner.cb(f"adm:admins:name:{target.id}")
    assert replies[0].text == t.t("ru", "admin.admins.name")
    replies = await owner.text("New Name")
    assert "New Name" in replies[0].text
    row = await get_admin(clean_db, 7201)
    assert row is not None and row[0].display_name == "New Name"

    # Деактивация: доступ к /admin теряется сразу, карточка предлагает активацию.
    replies, answers = await owner.cb(f"adm:admins:toggle:{target.id}")
    assert answers[0]["text"] is None
    assert t.t("ru", "admin.admins.status_inactive") in replies[0].text
    assert t.t("ru", "admin.admins.activate") in [
        button["text"]
        for row in replies[0].reply_markup["inline_keyboard"]
        for button in row
    ]
    row = await get_admin(clean_db, 7201)
    assert row is not None
    assert row[0].is_active is False
    assert row[0].deactivated_at == FIXED_NOW
    replies = await target_driver.text("/admin")
    assert replies[0].text == t.t("en", "error.unknown_command")

    # Деактивированный админ не может вызывать админские callback-и.
    replies, answers = await target_driver.cb("adm:orders")
    assert replies == []
    assert answers[0]["text"] == t.t("en", "error.stale_button")

    # Повторная активация возвращает доступ.
    replies, answers = await owner.cb(f"adm:admins:toggle:{target.id}")
    assert t.t("ru", "admin.admins.status_active") in replies[0].text
    row = await get_admin(clean_db, 7201)
    assert row is not None and row[0].is_active is True
    assert row[0].deactivated_at is None
    replies = await target_driver.text("/admin")
    assert replies[0].text == t.t("en", "admin.menu.title")

    audit = await get_audit(clean_db)
    actions = [entry.action for entry in audit]
    assert actions == [
        "admin.create",
        "admin.update_role",
        "admin.update_language",
        "admin.update_name",
        "admin.deactivate",
        "admin.activate",
    ]
    assert all(entry.entity_id == str(target.id) for entry in audit)
    assert all(entry.admin_user_id == owner_id for entry in audit)
    role_entry = next(e for e in audit if e.action == "admin.update_role")
    assert role_entry.before is not None and role_entry.before["role"] == "admin"
    assert role_entry.after is not None and role_entry.after["role"] == "operator"
    deactivate_entry = next(e for e in audit if e.action == "admin.deactivate")
    assert deactivate_entry.before is not None
    assert deactivate_entry.before["is_active"] is True
    assert deactivate_entry.after is not None
    assert deactivate_entry.after["is_active"] is False


# ---------- Защита последнего owner ----------


async def test_last_owner_cannot_be_deactivated_or_demoted(
    clean_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    owner, owner_id = await owner_driver(clean_db, messaging)

    replies, answers = await owner.cb(f"adm:admins:toggle:{owner_id}")
    assert replies == []
    assert answers[0]["text"] == t.t("ru", "admin.admins.last_owner")
    assert answers[0]["show_alert"] is True
    row = await get_admin(clean_db, OWNER_ID)
    assert row is not None and row[0].is_active is True and row[1] == "owner"

    replies, answers = await owner.cb(f"adm:admins:setrole:{owner_id}:admin")
    assert replies == []
    assert answers[0]["text"] == t.t("ru", "admin.admins.last_owner")
    row = await get_admin(clean_db, OWNER_ID)
    assert row is not None and row[1] == "owner"
    assert await get_audit(clean_db) == []

    # Второй активный owner снимает защиту с первого, но последний остаётся
    # защищённым.
    second = await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=7301,
        name="Second",
        role="admin",
        language="ru",
    )
    replies, answers = await owner.cb(f"adm:admins:setrole:{second.id}:owner")
    assert answers[0]["text"] is None
    row = await get_admin(clean_db, 7301)
    assert row is not None and row[1] == "owner"

    replies, answers = await owner.cb(f"adm:admins:toggle:{second.id}")
    assert answers[0]["text"] is None
    row = await get_admin(clean_db, 7301)
    assert row is not None and row[0].is_active is False
    replies, answers = await owner.cb(f"adm:admins:toggle:{owner_id}")
    assert replies == []
    assert answers[0]["text"] == t.t("ru", "admin.admins.last_owner")

    # Если active owner остался один (второй деактивирован), его понижение
    # заблокировано, а деактивация первого разрешена только пока активен второй.
    replies, answers = await owner.cb(f"adm:admins:setrole:{owner_id}:admin")
    assert replies == []
    assert answers[0]["text"] == t.t("ru", "admin.admins.last_owner")

    replies, answers = await owner.cb(f"adm:admins:toggle:{second.id}")
    row = await get_admin(clean_db, 7301)
    assert row is not None and row[0].is_active is True
    replies, answers = await owner.cb(f"adm:admins:setrole:{owner_id}:admin")
    assert answers[0]["text"] is None
    row = await get_admin(clean_db, OWNER_ID)
    assert row is not None and row[1] == "admin"
    # Демотированный owner больше не видит /admin-меню управления админами.
    replies = await owner.text("/admin")
    assert "adm:admins:list" not in callbacks(replies[0].reply_markup)


async def test_admin_form_state_clears_on_client_actions(clean_db: Database) -> None:
    messaging = FakeMessaging()
    owner, owner_id = await owner_driver(clean_db, messaging)
    target = await create_admin(
        clean_db,
        owner_id=owner_id,
        telegram_user_id=7501,
        name="Keep Me",
        role="admin",
        language="ru",
    )
    await owner.onboard("en")

    # Вход в форму смены имени, затем клиентская кнопка: форма сбрасывается,
    # и следующий свободный текст не меняет имя администратора.
    replies, answers = await owner.cb(f"adm:admins:name:{target.id}")
    assert answers[0]["text"] is None
    replies, answers = await owner.cb("menu:language")
    assert answers[0]["text"] is None
    await owner.text("Should Not Rename")
    row = await get_admin(clean_db, 7501)
    assert row is not None and row[0].display_name == "Keep Me"

    # Команда /start тоже выходит из админской формы.
    replies, answers = await owner.cb(f"adm:admins:name:{target.id}")
    assert answers[0]["text"] is None
    replies = await owner.text("/start")
    assert replies
    await owner.text("Also Not Rename")
    row = await get_admin(clean_db, 7501)
    assert row is not None and row[0].display_name == "Keep Me"
    assert [entry.action for entry in await get_audit(clean_db)] == ["admin.create"]


# ---------- Аудит и сервисные проверки ----------


async def test_admin_service_rejects_actor_without_permission(
    clean_db: Database,
) -> None:
    from app.services.admins import ADMIN_FORBIDDEN, AdminError

    messaging = FakeMessaging()
    owner, owner_id = await owner_driver(clean_db, messaging)
    admin_user = await create_admin(
        clean_db, owner_id=owner_id, telegram_user_id=7401, role="admin"
    )
    async with clean_db.session_factory() as session:
        service = AdminService(session, clock=lambda: FIXED_NOW)
        with pytest.raises(AdminError) as exc_info:
            await service.create_admin(
                actor_admin_id=admin_user.id,
                telegram_user_id=7402,
                display_name="Nope",
                role_code="operator",
                language_code="ru",
            )
        assert exc_info.value.code == ADMIN_FORBIDDEN
        await session.rollback()
    assert await get_admin(clean_db, 7402) is None


async def test_admin_roles_seeded_and_admin_context_uses_role_code(
    clean_db: Database,  # noqa: ARG001 - используем фикстуру очистки
) -> None:
    async with clean_db.session_factory() as session:
        roles = {
            role.code: role
            for role in (await session.execute(select(AdminRole))).scalars()
        }
        assert set(roles) == {"owner", "admin", "operator"}
