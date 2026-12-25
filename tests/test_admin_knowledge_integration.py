"""Интеграционные тесты администрирования базы знаний (``adm:knowledge``).

Проверяют CRUD записей ``knowledge_entries`` и переводов
``knowledge_translations``, запрет цен/стоимости и включения записи без
переводов на все 4 языка, подтверждение удаления, права ролей (Owner/Admin —
можно, Operator — нельзя), аудит, устаревшие кнопки и то, что AI видит только
активные записи без цен. Таблицы базы знаний и админов восстанавливаются.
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
from sqlalchemy import delete, select, text

from app.channels.base import OutboundMessage, SentMessage
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.webhook import WebhookProcessor
from app.db.models.admins import AdminAuditLog, AdminUser
from app.db.models.catalog import KnowledgeEntry, KnowledgeTranslation
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.ai import KnowledgeRepository
from app.db.session import Database
from app.i18n.translator import get_translator
from app.services.admins import AdminService
from app.services.knowledge_admin import (
    KNOWLEDGE_FORBIDDEN,
    KNOWLEDGE_PRICE_TERMS,
    KNOWLEDGE_TRANSLATIONS_REQUIRED,
    KnowledgeAdminError,
    KnowledgeAdminService,
)

TEST_BOT_ID = 123456789
OWNER_ID = 900000001
ADMIN_CHAT_ID = 900000002
OPERATOR_CHAT_ID = 900000003
FIXED_NOW = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)
UPDATE_IDS = count(100_000, 1000)
LOCALES = ("uz", "ru", "en", "ar")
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
    update_id: int, *, data: str, callback_id: str, chat_id: int, message_id: int = 1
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

    def _next_update(self) -> int:
        return next(UPDATE_IDS)

    async def text(self, text_value: str) -> list[OutboundMessage]:
        update_id = self._next_update()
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


def buttons(reply_markup: dict[str, Any] | None) -> dict[str, str]:
    assert reply_markup is not None
    return {
        button["callback_data"]: button["text"]
        for row in reply_markup["inline_keyboard"]
        for button in row
    }


def assert_callback_limits(reply_markup: dict[str, Any] | None) -> None:
    for data in callbacks(reply_markup):
        assert 1 <= len(data.encode("utf-8")) <= 64


async def get_audit(db: Database) -> list[AdminAuditLog]:
    async with db.session_factory() as session:
        return list(
            (await session.execute(select(AdminAuditLog).order_by(AdminAuditLog.id)))
            .scalars()
            .all()
        )


async def get_admin(db: Database, telegram_user_id: int) -> tuple[AdminUser, str] | None:
    async with db.session_factory() as session:
        row = await AdminUserRepository(session).get_with_role_by_telegram_id(
            telegram_user_id
        )
        if row is None:
            return None
        return row[0], row[1].code


async def create_admin(
    db: Database,
    *,
    owner_id: uuid.UUID,
    telegram_user_id: int,
    role: str,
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


async def seed_entry(
    db: Database,
    owner_id: uuid.UUID,
    *,
    key: str,
    category: str = "general",
    with_translations: bool = True,
    active: bool = True,
) -> uuid.UUID:
    async with db.session_factory() as session:
        service = KnowledgeAdminService(session, clock=lambda: FIXED_NOW)
        item = await service.create_entry(
            actor_admin_id=owner_id,
            key=key,
            category=category,
            request_id="test:seed",
        )
        entry_id = item.entry.id
        if with_translations:
            for code in LOCALES:
                await service.create_translation(
                    actor_admin_id=owner_id,
                    entry_id=entry_id,
                    locale_code=code,
                    question=f"Question {code}?",
                    answer=f"Answer {code}.",
                    locale="ru",
                    request_id="test:seed",
                )
            if active:
                await service.set_active(
                    actor_admin_id=owner_id,
                    entry_id=entry_id,
                    value=True,
                    locale="ru",
                    request_id="test:seed",
                )
        await session.commit()
        return entry_id


async def get_entry(db: Database, entry_id: uuid.UUID) -> KnowledgeEntry | None:
    async with db.session_factory() as session:
        return await session.get(KnowledgeEntry, entry_id)


async def get_translations(
    db: Database, entry_id: uuid.UUID
) -> dict[str, KnowledgeTranslation]:
    async with db.session_factory() as session:
        rows = (
            await session.execute(
                select(KnowledgeTranslation).where(
                    KnowledgeTranslation.entry_id == entry_id
                )
            )
        ).scalars().all()
        return {row.locale: row for row in rows}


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


def _row_snapshot(row: Any) -> dict[str, Any]:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


async def _cleanup(db: Database) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    async with db.engine.begin() as connection:
        await connection.execute(
            text(
                f"TRUNCATE TABLE {', '.join(TABLES_TO_TRUNCATE)} "
                "RESTART IDENTITY CASCADE"
            )
        )
        await connection.execute(text("DELETE FROM admin_audit_log"))
        await connection.execute(text("DELETE FROM admin_users"))
    async with db.session_factory() as session:
        entries = [
            _row_snapshot(row)
            for row in (await session.execute(select(KnowledgeEntry))).scalars().all()
        ]
        translations = [
            _row_snapshot(row)
            for row in (await session.execute(select(KnowledgeTranslation)))
            .scalars()
            .all()
        ]
    return entries, translations


@pytest.fixture
async def knowledge_db(db: Database) -> AsyncIterator[Database]:
    """Очистить изменяемые таблицы и восстановить базу знаний после теста."""
    entries, translations = await _cleanup(db)
    try:
        yield db
    finally:
        async with db.engine.begin() as connection:
            await connection.execute(
                text(
                    f"TRUNCATE TABLE {', '.join(TABLES_TO_TRUNCATE)} "
                    "RESTART IDENTITY CASCADE"
                )
            )
            await connection.execute(text("DELETE FROM admin_audit_log"))
            await connection.execute(text("DELETE FROM admin_users"))
        async with db.session_factory() as session:
            await session.execute(delete(KnowledgeTranslation))
            await session.execute(delete(KnowledgeEntry))
            if entries:
                session.add_all([KnowledgeEntry(**row) for row in entries])
                await session.flush()
            if translations:
                session.add_all(
                    [KnowledgeTranslation(**row) for row in translations]
                )
            await session.commit()


# ---------- CRUD и переводы ----------


async def test_owner_creates_entry_fills_translations_and_activates(
    knowledge_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(knowledge_db, messaging)
    owner, _owner_id = await owner_driver(knowledge_db, processor, messaging)

    # Пустой список: кнопка «Добавить запись», «Меню» и подсказка.
    replies, answers = await owner.cb("adm:knowledge")
    assert answers[0]["text"] is None
    assert t.t("ru", "admin.knowledge.list_title") in replies[0].text
    assert t.t("ru", "admin.knowledge.list_empty") in replies[0].text
    list_callbacks = callbacks(replies[0].reply_markup)
    assert "adm:kn:new" in list_callbacks
    assert "adm:menu" in list_callbacks
    assert_callback_limits(replies[0].reply_markup)

    # Создание: ключ → категория. Некорректный ключ не выходит из формы.
    replies, answers = await owner.cb("adm:kn:new")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("ru", "admin.knowledge.prompt_new_key")
    assert callbacks(replies[0].reply_markup) == ["adm:knowledge"]
    replies = await owner.text("Bad Key!")
    assert replies[0].text == t.t("ru", "admin.knowledge.invalid_key")
    replies = await owner.text("hooks")
    assert replies[0].text == t.t("ru", "admin.knowledge.prompt_new_category")
    replies = await owner.text("   ")
    assert replies[0].text == t.t("ru", "admin.knowledge.invalid_text")
    replies = await owner.text("general")
    assert replies[0].text.startswith(t.t("ru", "admin.knowledge.created"))
    assert "hooks" in replies[0].text
    assert t.t("ru", "admin.knowledge.status_inactive") in replies[0].text
    assert (
        t.t("ru", "admin.knowledge.translations_missing", locales="uz, ru, en, ar")
        in replies[0].text
    )
    async with knowledge_db.session_factory() as session:
        entry = (
            await session.execute(
                select(KnowledgeEntry).where(KnowledgeEntry.key == "hooks")
            )
        ).scalar_one()
        entry_id = entry.id
        assert entry.is_active is False
        assert entry.category == "general"
        assert entry.sort_order == 0
    card_callbacks = callbacks(replies[0].reply_markup)
    assert f"adm:kn:e:{entry_id}:k" in card_callbacks
    assert f"adm:kn:e:{entry_id}:c" in card_callbacks
    assert f"adm:kn:e:{entry_id}:s" in card_callbacks
    assert f"adm:kn:t:{entry_id}" in card_callbacks
    assert f"adm:kn:tr:{entry_id}" in card_callbacks
    assert f"adm:kn:del:{entry_id}" in card_callbacks
    assert "adm:knowledge" in card_callbacks
    assert_callback_limits(replies[0].reply_markup)

    # Повторный ключ отклоняется на первом шаге.
    await owner.cb("adm:kn:new")
    replies = await owner.text("hooks")
    assert replies[0].text == t.t("ru", "admin.knowledge.key_exists")
    await owner.cb("adm:kn:new")

    # Включение без переводов запрещено.
    replies, answers = await owner.cb(f"adm:kn:t:{entry_id}")
    assert answers[0]["show_alert"] is True
    assert answers[0]["text"] == t.t("ru", "admin.knowledge.translations_required")
    assert (await get_entry(knowledge_db, entry_id)).is_active is False

    # Переводы: выбор языка, заполнение «вопрос → ответ».
    replies, answers = await owner.cb(f"adm:kn:tr:{entry_id}")
    assert answers[0]["text"] is None
    assert (
        t.t("ru", "admin.knowledge.translations_title", entry="hooks")
        in replies[0].text
    )
    lang_callbacks = callbacks(replies[0].reply_markup)
    for code in LOCALES:
        assert f"adm:kn:tr:{entry_id}:{code}" in lang_callbacks
    assert f"adm:kn:v:{entry_id}" in lang_callbacks
    replies, _ = await owner.cb(f"adm:kn:tr:{entry_id}:ru")
    assert (
        t.t(
            "ru",
            "admin.knowledge.translation_locale_title",
            entry="hooks",
            lang="Русский",
        )
        in replies[0].text
    )
    assert t.t("ru", "admin.knowledge.translation_missing") in replies[0].text
    assert f"adm:kn:tr:{entry_id}:ru:fill" in callbacks(replies[0].reply_markup)

    replies, answers = await owner.cb(f"adm:kn:tr:{entry_id}:ru:fill")
    assert answers[0]["text"] is None
    assert t.t("ru", "admin.knowledge.prompt_question", lang="Русский") == replies[0].text
    assert callbacks(replies[0].reply_markup) == [f"adm:kn:tr:{entry_id}:ru"]
    replies = await owner.text("Вы готовите?")
    assert replies[0].text == t.t("ru", "admin.knowledge.prompt_answer", lang="Русский")
    replies = await owner.text("Да, готовим каждый день.")
    assert replies[0].text.startswith(t.t("ru", "admin.knowledge.saved"))
    assert (
        t.t("ru", "admin.knowledge.question_line", value="Вы готовите?")
        in replies[0].text
    )
    assert (
        t.t(
            "ru",
            "admin.knowledge.answer_line",
            value="Да, готовим каждый день.",
        )
        in replies[0].text
    )
    locale_callbacks = callbacks(replies[0].reply_markup)
    assert f"adm:kn:tr:{entry_id}:ru:q" in locale_callbacks
    assert f"adm:kn:tr:{entry_id}:ru:a" in locale_callbacks
    assert f"adm:kn:tr:{entry_id}" in locale_callbacks
    translations = await get_translations(knowledge_db, entry_id)
    assert translations["ru"].question == "Вы готовите?"
    assert translations["ru"].answer == "Да, готовим каждый день."

    # Повторное заполнение уже существующего перевода — устаревшая кнопка.
    _replies, answers = await owner.cb(f"adm:kn:tr:{entry_id}:ru:fill")
    assert answers[0]["show_alert"] is True
    assert answers[0]["text"] == t.t("ru", "error.stale_button")

    # Редактирование вопроса: пустой текст и текст с ценой отклоняются.
    replies, answers = await owner.cb(f"adm:kn:tr:{entry_id}:ru:q")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t(
        "ru",
        "admin.knowledge.prompt_translation",
        field="Вопрос",
        lang="Русский",
    )
    replies = await owner.text("   ")
    assert replies[0].text == t.t("ru", "admin.knowledge.invalid_text")
    replies = await owner.text("Какая цена?")
    assert replies[0].text == t.t("ru", "admin.knowledge.price_terms")
    replies = await owner.text("Готовите ли вы?")
    assert replies[0].text.startswith(t.t("ru", "admin.knowledge.saved"))
    translations = await get_translations(knowledge_db, entry_id)
    assert translations["ru"].question == "Готовите ли вы?"

    # Английский перевод: вопрос с ценой и ответ с валютой отклоняются.
    await owner.cb(f"adm:kn:tr:{entry_id}:en:fill")
    replies = await owner.text("What is the price?")
    assert replies[0].text == t.t("ru", "admin.knowledge.price_terms")
    replies = await owner.text("Do you cook daily?")
    assert replies[0].text == t.t("ru", "admin.knowledge.prompt_answer", lang="English")
    replies = await owner.text("Yes, from 110 EGP.")
    assert replies[0].text == t.t("ru", "admin.knowledge.price_terms")
    replies = await owner.text("Yes, every day.")
    assert replies[0].text.startswith(t.t("ru", "admin.knowledge.saved"))
    translations = await get_translations(knowledge_db, entry_id)
    assert set(translations) == {"ru", "en"}

    # Оставшиеся языки добавляем сервисом; до полноты включение запрещено.
    async with knowledge_db.session_factory() as session:
        service = KnowledgeAdminService(session, clock=lambda: FIXED_NOW)
        for code in ("uz", "ar"):
            await service.create_translation(
                actor_admin_id=_owner_id,
                entry_id=entry_id,
                locale_code=code,
                question=f"Savol {code}?",
                answer=f"Javob {code}.",
                locale="ru",
            )
        await session.commit()
    replies, answers = await owner.cb(f"adm:kn:t:{entry_id}")
    assert answers[0]["text"] is None
    assert t.t("ru", "admin.knowledge.status_active") in replies[0].text
    assert t.t("ru", "admin.knowledge.translations_complete") in replies[0].text
    assert (await get_entry(knowledge_db, entry_id)).is_active is True

    # Список показывает запись и отметку активности.
    replies, _answers = await owner.cb("adm:knowledge")
    assert t.t("ru", "admin.knowledge.list_hint") in replies[0].text
    listing = buttons(replies[0].reply_markup)
    assert f"adm:kn:v:{entry_id}" in listing
    assert listing[f"adm:kn:v:{entry_id}"].endswith("✓")

    audit = await get_audit(knowledge_db)
    actions = [row.action for row in audit]
    assert "knowledge.entry.create" in actions
    assert "knowledge.entry.toggle" in actions
    assert actions.count("knowledge.translation.create") >= 2
    assert "knowledge.translation.update" in actions
    assert all(row.entity_type == "knowledge_entry" for row in audit)
    assert all(row.entity_id == str(entry_id) for row in audit)


async def test_edit_entry_fields_delete_requires_confirmation(
    knowledge_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(knowledge_db, messaging)
    owner, owner_id = await owner_driver(knowledge_db, processor, messaging)
    entry_id = await seed_entry(knowledge_db, owner_id, key="hours")
    await seed_entry(knowledge_db, owner_id, key="other", active=False, with_translations=False)

    # Карточка: поля, статус, переводы.
    replies, answers = await owner.cb(f"adm:kn:v:{entry_id}")
    assert answers[0]["text"] is None
    card = replies[0].text
    assert t.t("ru", "admin.knowledge.card_title", entry="hours") in card
    assert t.t("ru", "admin.knowledge.status_active") in card
    assert t.t("ru", "admin.knowledge.translations_complete") in card

    # Порядок: нечисловой и отрицательный ввод отклоняются.
    replies, _ = await owner.cb(f"adm:kn:e:{entry_id}:s")
    assert replies[0].text == t.t("ru", "admin.knowledge.prompt_sort_order")
    replies = await owner.text("-1")
    assert replies[0].text == t.t("ru", "admin.knowledge.invalid_number")
    replies = await owner.text("7")
    assert replies[0].text.startswith(t.t("ru", "admin.knowledge.saved"))
    assert (await get_entry(knowledge_db, entry_id)).sort_order == 7

    # Категория.
    await owner.cb(f"adm:kn:e:{entry_id}:c")
    replies = await owner.text("ordering")
    assert replies[0].text.startswith(t.t("ru", "admin.knowledge.saved"))
    assert (await get_entry(knowledge_db, entry_id)).category == "ordering"

    # Ключ: занятый и некорректный отклоняются, свободный сохраняется.
    await owner.cb(f"adm:kn:e:{entry_id}:k")
    replies = await owner.text("other")
    assert replies[0].text == t.t("ru", "admin.knowledge.key_exists")
    replies = await owner.text("UPPER KEY!")
    assert replies[0].text == t.t("ru", "admin.knowledge.invalid_key")
    replies = await owner.text("work_hours")
    assert replies[0].text.startswith(t.t("ru", "admin.knowledge.saved"))
    assert (await get_entry(knowledge_db, entry_id)).key == "work_hours"

    # Удаление: сначала подтверждение, запись и переводы остаются на месте.
    replies, answers = await owner.cb(f"adm:kn:del:{entry_id}")
    assert answers[0]["text"] is None
    assert (
        t.t("ru", "admin.knowledge.delete_confirm", entry="work_hours")
        in replies[0].text
    )
    delete_callbacks = callbacks(replies[0].reply_markup)
    assert f"adm:kn:delok:{entry_id}" in delete_callbacks
    assert f"adm:kn:v:{entry_id}" in delete_callbacks
    assert (await get_entry(knowledge_db, entry_id)) is not None
    assert len(await get_translations(knowledge_db, entry_id)) == 4

    # Отмена подтверждения ничего не удаляет.
    replies, answers = await owner.cb(f"adm:kn:v:{entry_id}")
    assert answers[0]["text"] is None
    assert (await get_entry(knowledge_db, entry_id)) is not None

    # Подтверждение удаляет запись и все переводы, возвращает список.
    replies, answers = await owner.cb(f"adm:kn:delok:{entry_id}")
    assert answers[0]["text"] is None
    assert replies[0].text.startswith(t.t("ru", "admin.knowledge.deleted"))
    assert t.t("ru", "admin.knowledge.list_title") in replies[0].text
    assert (await get_entry(knowledge_db, entry_id)) is None
    assert await get_translations(knowledge_db, entry_id) == {}
    assert f"adm:kn:v:{entry_id}" not in callbacks(replies[0].reply_markup)

    # Повторное удаление устаревшей кнопкой — alert.
    _replies, answers = await owner.cb(f"adm:kn:delok:{entry_id}")
    assert answers[0]["show_alert"] is True
    assert answers[0]["text"] == t.t("ru", "error.stale_button")

    audit = await get_audit(knowledge_db)
    delete_rows = [row for row in audit if row.action == "knowledge.entry.delete"]
    assert len(delete_rows) == 1
    assert delete_rows[0].entity_id == str(entry_id)
    assert delete_rows[0].before is not None
    assert delete_rows[0].before["key"] == "work_hours"
    assert delete_rows[0].after is None
    update_rows = [row for row in audit if row.action == "knowledge.entry.update"]
    assert len(update_rows) == 3


# ---------- Права, роли и устаревшие кнопки ----------


async def test_permissions_admin_can_operator_cannot_and_stale_callbacks(
    knowledge_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(knowledge_db, messaging)
    owner, owner_id = await owner_driver(knowledge_db, processor, messaging)
    entry_id = await seed_entry(knowledge_db, owner_id, key="delivery_info")
    operator_user = await create_admin(
        knowledge_db, owner_id=owner_id, telegram_user_id=OPERATOR_CHAT_ID, role="operator"
    )
    admin_user = await create_admin(
        knowledge_db, owner_id=owner_id, telegram_user_id=ADMIN_CHAT_ID, role="admin"
    )

    # Operator: раздел недоступен, все действия отклоняются, БД не меняется.
    operator = Driver(processor, messaging, OPERATOR_CHAT_ID)
    for token in (
        "adm:knowledge",
        "adm:kn:new",
        f"adm:kn:v:{entry_id}",
        f"adm:kn:t:{entry_id}",
        f"adm:kn:tr:{entry_id}",
        f"adm:kn:tr:{entry_id}:ru:q",
        f"adm:kn:del:{entry_id}",
        f"adm:kn:delok:{entry_id}",
    ):
        _replies, answers = await operator.cb(token)
        assert len(answers) == 1
        assert answers[0]["show_alert"] is True
        assert answers[0]["text"] == t.t("ru", "admin.access_denied")
    assert (await get_entry(knowledge_db, entry_id)) is not None
    assert len(await get_translations(knowledge_db, entry_id)) == 4

    # Admin (без admins.manage, но с knowledge.manage): список и правка доступны.
    admin = Driver(processor, messaging, ADMIN_CHAT_ID)
    replies, answers = await admin.cb("adm:knowledge")
    assert answers[0]["text"] is None
    assert f"adm:kn:v:{entry_id}" in callbacks(replies[0].reply_markup)
    replies, answers = await admin.cb(f"adm:kn:e:{entry_id}:c")
    assert answers[0]["text"] is None
    replies = await admin.text("shipping")
    assert replies[0].text.startswith(t.t("ru", "admin.knowledge.saved"))
    assert (await get_entry(knowledge_db, entry_id)).category == "shipping"

    # Устаревшие и некорректные токены: всегда alert, всегда ответ на callback.
    for token in (
        "adm:kn:v:not-a-uuid",
        "adm:kn:unknown",
        f"adm:kn:e:{entry_id}:x",
        f"adm:kn:tr:{entry_id}:de",
        f"adm:kn:tr:{entry_id}:ru:x",
    ):
        replies, answers = await admin.cb(token)
        assert replies == []
        assert len(answers) == 1
        assert answers[0]["show_alert"] is True
        assert answers[0]["text"] == t.t("ru", "error.stale_button")

    # Деактивированный администратор не может управлять базой знаний.
    async with knowledge_db.session_factory() as session:
        await AdminService(session, clock=lambda: FIXED_NOW).set_active(
            actor_admin_id=owner_id,
            target_admin_id=admin_user.id,
            active=False,
            request_id="test:deactivate",
        )
        await session.commit()
    async with knowledge_db.session_factory() as session:
        service = KnowledgeAdminService(session, clock=lambda: FIXED_NOW)
        with pytest.raises(KnowledgeAdminError) as exc_info:
            await service.list_entries(actor_admin_id=admin_user.id, locale="ru")
        assert exc_info.value.code == KNOWLEDGE_FORBIDDEN
        with pytest.raises(KnowledgeAdminError) as exc_info:
            await service.list_entries(actor_admin_id=operator_user.id, locale="ru")
        assert exc_info.value.code == KNOWLEDGE_FORBIDDEN


# ---------- Правила для AI ----------


async def test_ai_sees_only_active_entries_without_price_terms(
    knowledge_db: Database,
) -> None:
    messaging = FakeMessaging()
    processor = build_processor(knowledge_db, messaging)
    _owner, owner_id = await owner_driver(knowledge_db, processor, messaging)
    active_id = await seed_entry(knowledge_db, owner_id, key="active_faq")
    inactive_id = await seed_entry(
        knowledge_db,
        owner_id,
        key="inactive_faq",
        with_translations=True,
        active=False,
    )
    partial_id = await seed_entry(
        knowledge_db,
        owner_id,
        key="partial_faq",
        with_translations=False,
    )

    # Сервис запрещает сохранять текст с ценами/стоимостью.
    async with knowledge_db.session_factory() as session:
        service = KnowledgeAdminService(session, clock=lambda: FIXED_NOW)
        with pytest.raises(KnowledgeAdminError) as exc_info:
            await service.create_translation(
                actor_admin_id=owner_id,
                entry_id=partial_id,
                locale_code="ru",
                question="Цена?",
                answer="Уточняйте у оператора.",
                locale="ru",
            )
        assert exc_info.value.code == KNOWLEDGE_PRICE_TERMS
        await service.create_translation(
            actor_admin_id=owner_id,
            entry_id=partial_id,
            locale_code="ru",
            question="Когда вы работаете?",
            answer="Ежедневно.",
            locale="ru",
        )
        with pytest.raises(KnowledgeAdminError) as exc_info:
            await service.set_active(
                actor_admin_id=owner_id,
                entry_id=partial_id,
                value=True,
                locale="ru",
            )
        assert exc_info.value.code == KNOWLEDGE_TRANSLATIONS_REQUIRED
        await session.rollback()

    # Запись с ценами могла попасть в БД в обход админки (сид/старые данные):
    # AI-репозиторий такие записи и выключенные записи не отдаёт.
    async with knowledge_db.session_factory() as session:
        legacy = KnowledgeEntry(
            key="legacy_price",
            category="general",
            is_active=True,
            sort_order=0,
            created_at=FIXED_NOW,
            updated_at=FIXED_NOW,
        )
        session.add(legacy)
        await session.flush()
        session.add(
            KnowledgeTranslation(
                entry_id=legacy.id,
                locale="ru",
                question="Сколько стоит самса?",
                answer="Один EGP.",
            )
        )
        await session.commit()

    async with knowledge_db.session_factory() as session:
        snippets = await KnowledgeRepository(session).list_snippets("ru")
        ids = {snippet.knowledge_entry_id for snippet in snippets}
        assert str(active_id) in ids
        assert str(inactive_id) not in ids
        assert str(legacy.id) not in ids
        answer = await KnowledgeRepository(session).get_answer(str(active_id), "ru")
        assert answer is not None
        assert answer.question == "Question ru?"
        assert answer.answer == "Answer ru."
        assert await KnowledgeRepository(session).get_answer(str(inactive_id), "ru") is None
