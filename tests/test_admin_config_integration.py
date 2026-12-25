"""Интеграционные тесты администрирования каталога и доставки.

Проверяют редактирование товаров (цена, упаковка, минимум, шаг, лид-тайм,
флаги), переводы, запрет включения товара без 4 переводов, изменение ориентира
Nasr City с историей тарифов, настройки самовывоза, права ролей и аудит.
Таблицы каталога/доставки/настроек после теста восстанавливаются.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from itertools import count
from typing import Any

import pytest
from aiogram.types import Update
from sqlalchemy import delete, select, text, update

from app.channels.base import OutboundMessage, SentMessage
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.webhook import WebhookProcessor
from app.db.models.admins import AdminAuditLog, AdminUser, BusinessSetting
from app.db.models.catalog import Product, ProductTranslation
from app.db.models.delivery import DeliveryTariff
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.delivery import DeliveryRepository
from app.db.repositories.settings import BusinessSettingsRepository
from app.db.session import Database
from app.i18n.translator import get_translator
from app.services.admins import AdminService

TEST_BOT_ID = 123456789
OWNER_ID = 900000001
OPERATOR_CHAT_ID = 900000003
FIXED_NOW = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)
UPDATE_IDS = count(70_000, 1000)
PICKUP_KEYS = ("pickup_address", "pickup_hours")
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
        self.message_id = 0

    def _next_update(self) -> int:
        return next(UPDATE_IDS)

    async def text(self, text_value: str) -> list[OutboundMessage]:
        update_id = self._next_update()
        self.message_id += 1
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
            language_code="en",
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


async def product_id_by_sku(db: Database, sku: str) -> uuid.UUID:
    async with db.session_factory() as session:
        product = (
            await session.execute(select(Product).where(Product.sku == sku))
        ).scalar_one()
        return product.id


async def get_product(db: Database, product_id: uuid.UUID) -> Product:
    async with db.session_factory() as session:
        product = await session.get(Product, product_id)
        assert product is not None
        return product


async def get_translation(
    db: Database, product_id: uuid.UUID, locale: str
) -> ProductTranslation | None:
    async with db.session_factory() as session:
        return await session.get(ProductTranslation, (product_id, locale))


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


def _product_row(product: Product) -> dict[str, Any]:
    return {
        "id": product.id,
        "sku": product.sku,
        "price": product.price,
        "currency": product.currency,
        "pack_size": product.pack_size,
        "min_qty": product.min_qty,
        "qty_step": product.qty_step,
        "lead_time_days": product.lead_time_days,
        "same_day_ready_stock": product.same_day_ready_stock,
        "is_active": product.is_active,
        "sort_order": product.sort_order,
        "image_file_id": product.image_file_id,
        "created_at": product.created_at,
        "updated_at": product.updated_at,
    }


def _translation_row(row: ProductTranslation) -> dict[str, Any]:
    return {
        "product_id": row.product_id,
        "locale": row.locale,
        "name": row.name,
        "short_name": row.short_name,
        "description": row.description,
        "unit_label": row.unit_label,
    }


def _tariff_row(row: DeliveryTariff) -> dict[str, Any]:
    return {
        "id": row.id,
        "zone_id": row.zone_id,
        "fee": row.fee,
        "currency": row.currency,
        "is_active": row.is_active,
        "valid_from": row.valid_from,
        "valid_to": row.valid_to,
        "notes": row.notes,
        "created_by_admin_id": row.created_by_admin_id,
        "updated_by_admin_id": row.updated_by_admin_id,
        "created_at": row.created_at,
    }


def _setting_row(row: BusinessSetting) -> dict[str, Any]:
    return {
        "key": row.key,
        "value": row.value,
        "updated_by_admin_id": row.updated_by_admin_id,
        "updated_at": row.updated_at,
    }


@pytest.fixture
async def config_db(db: Database) -> AsyncIterator[Database]:
    """Очистить изменяемые таблицы и восстановить каталог/доставку после теста."""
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
        product_snaps = [
            _product_row(row)
            for row in (await session.execute(select(Product))).scalars().all()
        ]
        translation_snaps = [
            _translation_row(row)
            for row in (await session.execute(select(ProductTranslation)))
            .scalars()
            .all()
        ]
        tariff_snaps = [
            _tariff_row(row)
            for row in (await session.execute(select(DeliveryTariff))).scalars().all()
        ]
        setting_snaps = [
            _setting_row(row)
            for row in (
                await session.execute(
                    select(BusinessSetting).where(BusinessSetting.key.in_(PICKUP_KEYS))
                )
            )
            .scalars()
            .all()
        ]
    try:
        yield db
    finally:
        async with db.session_factory() as session:
            for snap in product_snaps:
                values = {k: v for k, v in snap.items() if k != "id"}
                await session.execute(
                    update(Product).where(Product.id == snap["id"]).values(**values)
                )
            await session.execute(delete(ProductTranslation))
            session.add_all([ProductTranslation(**snap) for snap in translation_snaps])
            await session.execute(delete(DeliveryTariff))
            session.add_all([DeliveryTariff(**snap) for snap in tariff_snaps])
            await session.execute(
                delete(BusinessSetting).where(BusinessSetting.key.in_(PICKUP_KEYS))
            )
            session.add_all([BusinessSetting(**snap) for snap in setting_snaps])
            await session.commit()


# ---------- Каталог ----------


async def test_catalog_edit_rules_translations_and_audit(config_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(config_db, messaging)
    owner, _owner_id = await owner_driver(config_db, processor, messaging)
    beef_id = await product_id_by_sku(config_db, "samosa_beef")

    # Список товаров и карточка: цены и правила из БД.
    replies, answers = await owner.cb("adm:catalog")
    assert answers[0]["text"] is None
    assert replies[0].text == t.t("ru", "admin.catalog.list_title")
    list_callbacks = callbacks(replies[0].reply_markup)
    assert f"adm:cat:v:{beef_id}" in list_callbacks
    assert "adm:menu" in list_callbacks
    assert_callback_limits(replies[0].reply_markup)

    replies, answers = await owner.cb(f"adm:cat:v:{beef_id}")
    assert answers[0]["text"] is None
    card = replies[0].text
    assert "110.00 EGP" in card
    assert t.t("ru", "admin.catalog.pack_size", value="4") in card
    assert t.t("ru", "admin.catalog.status_active") in card
    assert t.t("ru", "admin.catalog.translations_complete") in card
    card_callbacks = callbacks(replies[0].reply_markup)
    assert f"adm:cat:e:{beef_id}:p" in card_callbacks
    assert f"adm:cat:tr:{beef_id}" in card_callbacks
    assert_callback_limits(replies[0].reply_markup)

    # Цена: некорректный ввод не меняет БД и оставляет форму открытой.
    replies, _ = await owner.cb(f"adm:cat:e:{beef_id}:p")
    assert replies[0].text == t.t("ru", "admin.catalog.prompt_price")
    replies = await owner.text("-5")
    assert replies[0].text == t.t("ru", "admin.catalog.invalid_price")
    assert (await get_product(config_db, beef_id)).price == Decimal("110.00")
    replies = await owner.text("125.505")
    assert replies[0].text == t.t("ru", "admin.catalog.invalid_price")
    replies = await owner.text("125.50")
    assert replies[0].text.startswith(t.t("ru", "admin.catalog.saved"))
    assert "125.50 EGP" in replies[0].text
    assert (await get_product(config_db, beef_id)).price == Decimal("125.50")

    # Упаковка/шаг/минимум: проверка совместимости правил.
    await owner.cb(f"adm:cat:e:{beef_id}:k")
    replies = await owner.text("3")
    assert replies[0].text == t.t("ru", "admin.catalog.invalid_rule")
    assert (await get_product(config_db, beef_id)).pack_size == 4
    replies = await owner.text("2")
    assert replies[0].text.startswith(t.t("ru", "admin.catalog.saved"))
    assert t.t("ru", "admin.catalog.pack_size", value="2") in replies[0].text
    assert (await get_product(config_db, beef_id)).pack_size == 2

    await owner.cb(f"adm:cat:e:{beef_id}:l")
    replies = await owner.text("-1")
    assert replies[0].text == t.t("ru", "admin.catalog.invalid_number")
    replies = await owner.text("2")
    assert (await get_product(config_db, beef_id)).lead_time_days == 2

    # Флаг «остаток на сегодня».
    replies, answers = await owner.cb(f"adm:cat:t:{beef_id}:s")
    assert answers[0]["text"] is None
    assert (await get_product(config_db, beef_id)).same_day_ready_stock is True

    # Перевод: выбор языка → поля → текст; пустой/длинный текст отклоняется.
    replies, answers = await owner.cb(f"adm:cat:tr:{beef_id}")
    assert answers[0]["text"] is None
    assert (
        t.t("ru", "admin.catalog.translations_title", name="Самса с говядиной")
        in replies[0].text
    )
    assert f"adm:cat:tr:{beef_id}:ru" in callbacks(replies[0].reply_markup)
    replies, _ = await owner.cb(f"adm:cat:tr:{beef_id}:ru")
    assert (
        t.t(
            "ru",
            "admin.catalog.translation_locale_title",
            name="Самса с говядиной",
            lang="Русский",
        )
        in replies[0].text
    )
    field_callbacks = callbacks(replies[0].reply_markup)
    assert f"adm:cat:f:{beef_id}:ru:n" in field_callbacks
    assert_callback_limits(replies[0].reply_markup)
    replies, _ = await owner.cb(f"adm:cat:f:{beef_id}:ru:n")
    assert (
        t.t(
            "ru",
            "admin.catalog.prompt_translation",
            field=t.t("ru", "admin.catalog.field.name"),
            lang="Русский",
        )
        in replies[0].text
    )
    replies = await owner.text("x" * 300)
    assert replies[0].text == t.t("ru", "admin.catalog.invalid_text")
    replies = await owner.text("Новая самса")
    assert replies[0].text.startswith(t.t("ru", "admin.catalog.saved"))
    translated = await get_translation(config_db, beef_id, "ru")
    assert translated is not None and translated.name == "Новая самса"

    # Товар без одного перевода нельзя включить; выключить можно.
    async with config_db.session_factory() as session:
        await session.execute(
            delete(ProductTranslation).where(
                ProductTranslation.product_id == beef_id,
                ProductTranslation.locale == "ar",
            )
        )
        await session.commit()
    replies, _ = await owner.cb(f"adm:cat:v:{beef_id}")
    assert t.t("ru", "admin.catalog.translations_missing", locales="ar") in replies[0].text
    replies, answers = await owner.cb(f"adm:cat:t:{beef_id}:a")
    assert answers[0]["text"] is None
    assert (await get_product(config_db, beef_id)).is_active is False
    replies, answers = await owner.cb(f"adm:cat:t:{beef_id}:a")
    assert replies == []
    assert answers[0]["show_alert"] is True
    assert answers[0]["text"] == t.t("ru", "admin.catalog.translations_required")
    assert (await get_product(config_db, beef_id)).is_active is False

    # Аудит всех изменений.
    audit = await get_audit(config_db)
    product_audit = [
        entry
        for entry in audit
        if entry.entity_type == "product" and entry.entity_id == str(beef_id)
    ]
    assert any(
        entry.action == "catalog.product.update"
        and entry.before is not None
        and entry.after is not None
        and entry.before["price"] == "110.00"
        and entry.after["price"] == "125.50"
        for entry in product_audit
    )
    assert any(
        entry.action == "catalog.product.update"
        and entry.after is not None
        and entry.after["is_active"] is False
        for entry in product_audit
    )
    assert any(
        entry.action == "catalog.translation.update"
        and entry.before is not None
        and entry.before["field"] == "name"
        and entry.before["value"] == "Самса с говядиной"
        and entry.after is not None
        and entry.after["value"] == "Новая самса"
        for entry in product_audit
    )


# ---------- Доставка ----------


async def test_delivery_estimate_pickup_settings_and_audit(config_db: Database) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(config_db, messaging)
    owner, _owner_id = await owner_driver(config_db, processor, messaging)

    replies, answers = await owner.cb("adm:delivery")
    assert answers[0]["text"] is None
    card = replies[0].text
    assert card.startswith(t.t("ru", "admin.delivery.title"))
    assert "Nasr City" in card
    assert "100.00 EGP" in card
    assert t.t("ru", "admin.delivery.not_set") in card
    delivery_callbacks = callbacks(replies[0].reply_markup)
    assert delivery_callbacks == [
        "adm:dlv:est",
        "adm:dlv:addr",
        "adm:dlv:hours",
        "adm:menu",
    ]

    # Ориентир Nasr City: валидация, новая активная строка, старая — в истории.
    replies, _ = await owner.cb("adm:dlv:est")
    assert replies[0].text == t.t("ru", "admin.delivery.estimate_prompt")
    replies = await owner.text("-10")
    assert replies[0].text == t.t("ru", "admin.delivery.invalid_fee")
    replies = await owner.text("120.00")
    assert replies[0].text.startswith(t.t("ru", "admin.delivery.saved"))
    assert "120.00 EGP" in replies[0].text
    async with config_db.session_factory() as session:
        tariffs = list(
            (await session.execute(select(DeliveryTariff).order_by(DeliveryTariff.created_at)))
            .scalars()
            .all()
        )
        active = [row for row in tariffs if row.is_active]
        inactive = [row for row in tariffs if not row.is_active]
    assert len(active) == 1 and active[0].fee == Decimal("120.00")
    assert len(inactive) == 1 and inactive[0].fee == Decimal("100.00")
    assert inactive[0].valid_to is not None
    async with config_db.session_factory() as session:
        zone = await DeliveryRepository(session).get_active_zone("nasr_city")
        assert zone is not None
        estimate = await DeliveryRepository(session).get_active_estimate(
            zone.id, now=FIXED_NOW
        )
        assert estimate == Decimal("120.00")

    # Самовывоз: адрес и часы, ошибки длины.
    replies, _ = await owner.cb("adm:dlv:addr")
    assert replies[0].text == t.t("ru", "admin.delivery.pickup_address_prompt")
    replies = await owner.text("x" * 501)
    assert replies[0].text == t.t("ru", "admin.delivery.invalid_text")
    replies = await owner.text("12 Main St, Nasr City")
    assert replies[0].text.startswith(t.t("ru", "admin.delivery.saved"))
    assert "12 Main St, Nasr City" in replies[0].text

    replies, _ = await owner.cb("adm:dlv:hours")
    replies = await owner.text("10:00-22:00")
    assert replies[0].text.startswith(t.t("ru", "admin.delivery.saved"))
    assert "10:00-22:00" in replies[0].text

    async with config_db.session_factory() as session:
        settings = await BusinessSettingsRepository(session).get_flow_settings()
        assert settings.pickup_address == "12 Main St, Nasr City"
        assert settings.pickup_hours == "10:00-22:00"

    audit = await get_audit(config_db)
    estimate_audit = [
        entry for entry in audit if entry.action == "delivery.estimate.update"
    ]
    assert len(estimate_audit) == 1
    assert estimate_audit[0].entity_type == "delivery_tariff"
    assert estimate_audit[0].before["fee"] == "100.00"
    assert estimate_audit[0].after["fee"] == "120.00"
    setting_audit = [entry for entry in audit if entry.action == "delivery.setting.update"]
    assert {entry.entity_id for entry in setting_audit} == {
        "pickup_address",
        "pickup_hours",
    }


# ---------- Права и устойчивость callback ----------


async def test_config_sections_require_permissions_and_stale_callbacks(
    config_db: Database,
) -> None:
    t = get_translator()
    messaging = FakeMessaging()
    processor = build_processor(config_db, messaging)
    owner, owner_id = await owner_driver(config_db, processor, messaging)
    await create_admin(
        config_db,
        owner_id=owner_id,
        telegram_user_id=OPERATOR_CHAT_ID,
        role="operator",
    )
    beef_id = await product_id_by_sku(config_db, "samosa_beef")
    operator = Driver(processor, messaging, OPERATOR_CHAT_ID)
    replies = await operator.text("/admin")
    assert replies and replies[0].reply_markup is not None
    assert callbacks(replies[0].reply_markup) == [
        "adm:orders",
        "adm:tickets",
        "adm:language",
        "adm:close",
    ]

    for token in (
        "adm:catalog",
        f"adm:cat:v:{beef_id}",
        f"adm:cat:e:{beef_id}:p",
        "adm:delivery",
        "adm:dlv:est",
    ):
        replies, answers = await operator.cb(token)
        assert replies == []
        assert answers[0]["show_alert"] is True
        assert answers[0]["text"] == t.t("en", "admin.access_denied")

    # Неизвестные/устаревшие действия владельца не меняют состояние.
    for token in (
        "adm:cat:v:not-a-uuid",
        f"adm:cat:e:{beef_id}:z",
        f"adm:cat:t:{beef_id}:z",
        f"adm:cat:tr:{beef_id}:xx",
        "adm:dlv:unknown",
        "adm:cat:other",
    ):
        replies, answers = await owner.cb(token)
        assert replies == []
        assert answers[0]["show_alert"] is True
        assert answers[0]["text"] == t.t("ru", "error.stale_button")
