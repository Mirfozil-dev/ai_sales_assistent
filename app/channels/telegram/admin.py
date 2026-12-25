"""Административное меню в личном чате: RBAC, управление администраторами.

Обработчик не доверяет callback-данным: на каждое действие он проверяет
активного администратора и права роли, а изменения делает ``AdminService``
в транзакции webhook с записью в ``admin_audit_log``. Меню — только
отображение доступных роли разделов.
"""

from __future__ import annotations

import html
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.ext.asyncio import AsyncSession

from app.channels.base import InboundEvent
from app.channels.telegram.keyboards import (
    ADMIN_ADMINS_LIST,
    ADMIN_CALENDAR_CALLBACK,
    ADMIN_CALENDAR_NOOP,
    ADMIN_CALENDAR_PREFIX,
    ADMIN_CATALOG_CALLBACK,
    ADMIN_CATALOG_PREFIX,
    ADMIN_DELIVERY_CALLBACK,
    ADMIN_DELIVERY_PREFIX,
    ADMIN_HEALTH_CALLBACK,
    ADMIN_JUICE_CALLBACK,
    ADMIN_JUICE_PREFIX,
    ADMIN_KNOWLEDGE_CALLBACK,
    ADMIN_KNOWLEDGE_PREFIX,
    ADMIN_MENU_BACK,
    CALENDAR_PRODUCT_BY_CODE,
    LANGUAGE_BUTTON_ORDER,
    LANGUAGE_FLAGS,
    ORDER_CALLBACK_PREFIX,
    ORDERS_LIST_CALLBACK,
    TICKETS_LIST_CALLBACK,
    admin_admin_detail_keyboard,
    admin_admins_list_keyboard,
    admin_calendar_date_keyboard,
    admin_calendar_month_keyboard,
    admin_catalog_list_keyboard,
    admin_delivery_keyboard,
    admin_health_keyboard,
    admin_juice_keyboard,
    admin_knowledge_delete_keyboard,
    admin_knowledge_entry_keyboard,
    admin_knowledge_list_keyboard,
    admin_knowledge_locale_keyboard,
    admin_knowledge_translations_keyboard,
    admin_menu_keyboard,
    admin_options_keyboard,
    admin_order_delivery_keyboard,
    admin_orders_list_keyboard,
    admin_product_keyboard,
    admin_product_translations_keyboard,
    admin_ticket_keyboard,
    admin_tickets_list_keyboard,
    admin_translation_fields_keyboard,
)
from app.channels.telegram.order_cards import (
    DELIVERY_TARGET_BY_SHORT,
    notify_admin_assigned,
    notify_client_cancelled,
    notify_client_final_terms,
    notify_client_rejected,
    notify_client_status_changed,
    notify_client_terms_updated,
    render_admin_card,
    render_assign_picker,
)
from app.channels.telegram.support_cards import build_ticket_card_text
from app.channels.telegram.types import (
    AdminContext,
    CallbackAnswer,
    ContactContext,
    DeliveryFollowUp,
    HandlerOutcome,
    Reply,
)
from app.db.models.ordering import SupportTicketStatus
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.callback_tokens import CallbackTokenRepository
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.support import AdminReplySessionRepository
from app.domain.admins.permissions import Permission, permissions_for
from app.domain.calendar.month import month_title
from app.domain.common.timeutils import utc_now
from app.domain.conversations.states import FlowState, HandlingMode
from app.domain.delivery.rules import PricingMode
from app.domain.ordering.statuses import FulfillmentType, OrderStatus, PaymentStatus
from app.i18n.formatters import format_date, format_money
from app.i18n.translator import SUPPORTED_LOCALES, Translator
from app.services.admins import (
    ADMIN_ALREADY_EXISTS,
    ADMIN_FORBIDDEN,
    ADMIN_INVALID_LANGUAGE,
    ADMIN_INVALID_NAME,
    ADMIN_INVALID_ROLE,
    ADMIN_INVALID_TELEGRAM_ID,
    ADMIN_LANGUAGES,
    ADMIN_LAST_OWNER,
    ADMIN_NOT_FOUND,
    ALL_ROLES,
    CREATE_ROLES,
    MAX_TELEGRAM_ID,
    AdminError,
    AdminRecord,
    AdminService,
    validate_display_name,
)
from app.services.calendar_admin import (
    CALENDAR_ACTIVE_ORDERS,
    CALENDAR_FORBIDDEN,
    CALENDAR_INVALID_DATE,
    CALENDAR_INVALID_NUMBER,
    CALENDAR_INVALID_TEXT,
    CALENDAR_NOT_FOUND,
    CALENDAR_OUT_OF_HORIZON,
    CALENDAR_STALE,
    JUICE_CONFIRM_REQUIRED,
    JUICE_NEEDS_QTY,
    MAX_JUICE_QTY,
    CalendarAdminError,
    CalendarAdminService,
    CalendarDateView,
    JuiceTodayAdminService,
    JuiceTodayView,
    parse_calendar_int,
)
from app.services.config_admin import (
    CONFIG_FORBIDDEN,
    CONFIG_INVALID_NUMBER,
    CONFIG_INVALID_PRICE,
    CONFIG_INVALID_RULE,
    CONFIG_INVALID_TEXT,
    CONFIG_NOT_FOUND,
    CONFIG_TRANSLATIONS_REQUIRED,
    NUMBER_FIELDS,
    TRANSLATION_FIELDS,
    AdminProduct,
    CatalogAdminService,
    ConfigAdminError,
    DeliveryAdminService,
)
from app.services.health_admin import (
    HEALTH_FORBIDDEN,
    HealthAdminError,
    HealthAdminService,
    HealthConfig,
    HealthSnapshot,
)
from app.services.knowledge_admin import (
    KNOWLEDGE_FORBIDDEN,
    KNOWLEDGE_INVALID_KEY,
    KNOWLEDGE_INVALID_NUMBER,
    KNOWLEDGE_INVALID_TEXT,
    KNOWLEDGE_KEY_EXISTS,
    KNOWLEDGE_NOT_FOUND,
    KNOWLEDGE_PRICE_TERMS,
    KNOWLEDGE_TRANSLATION_EXISTS,
    KNOWLEDGE_TRANSLATION_MISSING,
    KNOWLEDGE_TRANSLATIONS_REQUIRED,
    AdminKnowledgeEntry,
    KnowledgeAdminError,
    KnowledgeAdminService,
    validate_key,
    validate_translation_text,
)
from app.services.order_admin import (
    ORDER_ALREADY_PAID,
    ORDER_ASSIGNEE_UNAVAILABLE,
    ORDER_DELIVERY_REQUIRES_LOCATION,
    ORDER_EXPIRED,
    ORDER_FORBIDDEN,
    ORDER_INVALID_FEE,
    ORDER_INVALID_NOTE,
    ORDER_INVALID_REASON,
    ORDER_NOT_FOUND,
    ORDER_NOT_PAID,
    ORDER_NOTHING_TO_CHANGE,
    ORDER_PAID_TOO_EARLY,
    ORDER_QUOTE_REQUIRED,
    ORDER_STALE,
    TAKEOVER_STATUSES,
    OrderAdminError,
    OrderAdminService,
    parse_delivery_fee,
    validate_note,
    validate_reason,
)
from app.services.support import (
    TICKET_CLOSED,
    TICKET_FORBIDDEN,
    TICKET_NOT_FOUND,
    TICKET_REPLY_CONFLICT,
    TICKET_REPLY_INVALID,
    TICKET_REPLY_SESSION_EXPIRED,
    TICKET_REPLY_SESSION_REQUIRED,
    TICKET_TAKEN,
    SupportError,
    SupportService,
)

ADMIN_STATE_KEY = "admin_state"
ADMIN_ORDER_ACTIONS: frozenset[str] = frozenset(
    {
        "order.approve",
        "order.reject",
        "order.revise",
        "order.takeover",
        "order.assign",
        "order.mark_paid",
        "order.refund",
        "order.cancel",
        "order.advance",
    }
)
ORDER_TEXT_STEPS: frozenset[str] = frozenset(
    {
        "delivery_fee",
        "delivery_reason",
        "delivery_change_reason",
        "reject_reason",
        "refund_reason",
        "cancel_reason",
        "note",
    }
)

# callback раздела → (ключ i18n, хотя бы одно из прав).
ADMIN_SECTIONS: tuple[tuple[str, str, frozenset[Permission]], ...] = (
    (
        "adm:orders",
        "admin.orders",
        frozenset({Permission.ORDERS_VIEW_ALL, Permission.ORDERS_VIEW_ASSIGNED}),
    ),
    ("adm:tickets", "admin.tickets", frozenset({Permission.SUPPORT_HANDLE})),
    ("adm:catalog", "admin.catalog", frozenset({Permission.CATALOG_MANAGE})),
    ("adm:delivery", "admin.delivery", frozenset({Permission.DELIVERY_MANAGE})),
    ("adm:calendar", "admin.calendar", frozenset({Permission.CALENDAR_MANAGE})),
    (
        "adm:juice_today",
        "admin.juice_today",
        frozenset({Permission.READY_STOCK_MANAGE}),
    ),
    ("adm:knowledge", "admin.knowledge", frozenset({Permission.KNOWLEDGE_MANAGE})),
    (
        ADMIN_HEALTH_CALLBACK,
        "admin.health",
        frozenset({Permission.SETTINGS_MANAGE}),
    ),
)
SECTION_REQUIREMENTS: dict[str, frozenset[Permission]] = {
    callback: required for callback, _key, required in ADMIN_SECTIONS
}
# Управление администраторами — отдельная кнопка только с правом admins.manage.
ADMINS_SECTION_CALLBACK = "adm:admins:list"
# Смена собственного языка интерфейса — доступна любой активной роли.
ADMIN_LANGUAGE_CALLBACK = "adm:language"
ADMIN_SETLANG_PREFIX = "adm:setlang:"

ERROR_KEYS: dict[str, str] = {
    ADMIN_ALREADY_EXISTS: "admin.admins.already_exists",
    ADMIN_FORBIDDEN: "admin.access_denied",
    ADMIN_INVALID_LANGUAGE: "error.stale_button",
    ADMIN_INVALID_NAME: "admin.admins.invalid_name",
    ADMIN_INVALID_ROLE: "error.stale_button",
    ADMIN_INVALID_TELEGRAM_ID: "admin.admins.invalid_telegram_id",
    ADMIN_LAST_OWNER: "admin.admins.last_owner",
    ADMIN_NOT_FOUND: "error.stale_button",
}
ORDER_VIEW_PERMISSIONS: frozenset[Permission] = frozenset(
    {Permission.ORDERS_VIEW_ALL, Permission.ORDERS_VIEW_ASSIGNED}
)
ORDER_ERROR_KEYS: dict[str, str] = {
    ORDER_FORBIDDEN: "admin.access_denied",
    ORDER_NOT_FOUND: "error.stale_button",
    ORDER_STALE: "error.stale_button",
    ORDER_EXPIRED: "final.expired",
    ORDER_QUOTE_REQUIRED: "admin.delivery.quote_required",
    ORDER_INVALID_FEE: "admin.order.invalid_fee",
    ORDER_INVALID_REASON: "admin.order.invalid_reason",
    ORDER_INVALID_NOTE: "admin.order.invalid_note",
    ORDER_PAID_TOO_EARLY: "admin.order.paid_too_early",
    ORDER_ALREADY_PAID: "admin.order.already_paid",
    ORDER_NOT_PAID: "admin.order.not_paid",
    ORDER_DELIVERY_REQUIRES_LOCATION: "admin.order.delivery_requires_location",
    ORDER_NOTHING_TO_CHANGE: "admin.order.nothing_to_change",
    ORDER_ASSIGNEE_UNAVAILABLE: "admin.order.assignee_unavailable",
}
SUPPORT_ERROR_KEYS: dict[str, str] = {
    TICKET_NOT_FOUND: "error.stale_button",
    TICKET_FORBIDDEN: "admin.access_denied",
    TICKET_CLOSED: "admin.tickets.closed",
    TICKET_TAKEN: "admin.tickets.taken_other",
    TICKET_REPLY_INVALID: "admin.tickets.reply_invalid",
    TICKET_REPLY_SESSION_REQUIRED: "admin.tickets.reply_session_expired",
    TICKET_REPLY_SESSION_EXPIRED: "admin.tickets.reply_session_expired",
    TICKET_REPLY_CONFLICT: "admin.tickets.reply_conflict",
}
ORDER_PROMPT_STEPS: dict[str, tuple[str, str, Permission]] = {
    "order.reject": ("reject_reason", "admin.order.reject_prompt", Permission.ORDERS_REVIEW),
    "order.refund": ("refund_reason", "admin.order.refund_prompt", Permission.ORDERS_REFUND),
    "order.cancel": ("cancel_reason", "admin.order.cancel_prompt", Permission.ORDERS_CANCEL),
}
ORDER_CANCELLABLE: frozenset[OrderStatus] = frozenset(
    {
        OrderStatus.PENDING_ADMIN_APPROVAL,
        OrderStatus.AWAITING_CUSTOMER_ACCEPTANCE,
        OrderStatus.CONFIRMED,
        OrderStatus.IN_PREPARATION,
        OrderStatus.READY,
    }
)
DELIVERY_TARGETS: frozenset[str] = frozenset(
    {"nasr_city", "outside_nasr_city", "pickup"}
)
CATALOG_EDIT_CODES: dict[str, str] = {
    "p": "price",
    "k": "pack_size",
    "m": "min_qty",
    "s": "qty_step",
    "l": "lead_time_days",
}
CATALOG_FIELD_PROMPTS: dict[str, str] = {
    "price": "admin.catalog.prompt_price",
    "pack_size": "admin.catalog.prompt_pack_size",
    "min_qty": "admin.catalog.prompt_min_qty",
    "qty_step": "admin.catalog.prompt_qty_step",
    "lead_time_days": "admin.catalog.prompt_lead_time",
}
CATALOG_FLAG_CODES: dict[str, str] = {
    "a": "is_active",
    "s": "same_day_ready_stock",
}
TRANSLATION_FIELD_CODES: dict[str, str] = {
    "n": "name",
    "s": "short_name",
    "d": "description",
    "u": "unit_label",
}
CONFIG_ERROR_KEYS: dict[str, str] = {
    CONFIG_FORBIDDEN: "admin.access_denied",
    CONFIG_NOT_FOUND: "error.stale_button",
    CONFIG_INVALID_PRICE: "admin.catalog.invalid_price",
    CONFIG_INVALID_NUMBER: "admin.catalog.invalid_number",
    CONFIG_INVALID_RULE: "admin.catalog.invalid_rule",
    CONFIG_INVALID_TEXT: "admin.catalog.invalid_text",
    CONFIG_TRANSLATIONS_REQUIRED: "admin.catalog.translations_required",
}
DELIVERY_PROMPT_STEPS: dict[str, tuple[str, str]] = {
    "est": ("delivery_estimate", "admin.delivery.estimate_prompt"),
    "addr": ("delivery_pickup_address", "admin.delivery.pickup_address_prompt"),
    "hours": ("delivery_pickup_hours", "admin.delivery.pickup_hours_prompt"),
}
CATALOG_TEXT_STEPS: frozenset[str] = frozenset(
    {"catalog_field", "catalog_translation"}
)
DELIVERY_TEXT_STEPS: frozenset[str] = frozenset(
    {"delivery_estimate", "delivery_pickup_address", "delivery_pickup_hours"}
)
CALENDAR_ERROR_KEYS: dict[str, str] = {
    CALENDAR_FORBIDDEN: "admin.access_denied",
    CALENDAR_NOT_FOUND: "admin.calendar.open_first",
    CALENDAR_INVALID_NUMBER: "admin.calendar.invalid_number",
    CALENDAR_INVALID_DATE: "admin.calendar.invalid_date",
    CALENDAR_INVALID_TEXT: "admin.calendar.invalid_text",
    CALENDAR_ACTIVE_ORDERS: "admin.calendar.active_orders_warning",
    CALENDAR_OUT_OF_HORIZON: "admin.calendar.out_of_horizon",
    CALENDAR_STALE: "error.stale_button",
}
JUICE_ERROR_KEYS: dict[str, str] = {
    CALENDAR_FORBIDDEN: "admin.access_denied",
    CALENDAR_NOT_FOUND: "error.stale_button",
    CALENDAR_INVALID_NUMBER: "admin.juice.invalid_number",
    JUICE_CONFIRM_REQUIRED: "admin.juice.confirm_lower",
    JUICE_NEEDS_QTY: "error.stale_button",
}
CALENDAR_FIELD_PROMPTS: dict[str, tuple[str, str]] = {
    "m": ("max_orders", "admin.calendar.prompt_max_orders"),
    "d": ("deadline", "admin.calendar.prompt_deadline"),
    "n": ("note", "admin.calendar.prompt_note"),
}
CALENDAR_TEXT_STEPS: frozenset[str] = frozenset(
    {
        "calendar_max_orders",
        "calendar_product_limit",
        "calendar_deadline",
        "calendar_note",
        "calendar_bulk",
    }
)
JUICE_TEXT_STEPS: frozenset[str] = frozenset({"juice_qty"})
KNOWLEDGE_EDIT_CODES: dict[str, str] = {
    "k": "key",
    "c": "category",
    "s": "sort_order",
}
KNOWLEDGE_FIELD_PROMPTS: dict[str, str] = {
    "key": "admin.knowledge.prompt_key",
    "category": "admin.knowledge.prompt_category",
    "sort_order": "admin.knowledge.prompt_sort_order",
}
KNOWLEDGE_TRANSLATION_FIELD_CODES: dict[str, str] = {
    "q": "question",
    "a": "answer",
}
KNOWLEDGE_ERROR_KEYS: dict[str, str] = {
    KNOWLEDGE_FORBIDDEN: "admin.access_denied",
    KNOWLEDGE_NOT_FOUND: "error.stale_button",
    KNOWLEDGE_INVALID_KEY: "admin.knowledge.invalid_key",
    KNOWLEDGE_INVALID_TEXT: "admin.knowledge.invalid_text",
    KNOWLEDGE_INVALID_NUMBER: "admin.knowledge.invalid_number",
    KNOWLEDGE_KEY_EXISTS: "admin.knowledge.key_exists",
    KNOWLEDGE_PRICE_TERMS: "admin.knowledge.price_terms",
    KNOWLEDGE_TRANSLATIONS_REQUIRED: "admin.knowledge.translations_required",
    KNOWLEDGE_TRANSLATION_MISSING: "error.stale_button",
    KNOWLEDGE_TRANSLATION_EXISTS: "admin.knowledge.translation_exists",
}
KNOWLEDGE_RETRYABLE: frozenset[str] = frozenset(
    {
        KNOWLEDGE_INVALID_KEY,
        KNOWLEDGE_INVALID_TEXT,
        KNOWLEDGE_INVALID_NUMBER,
        KNOWLEDGE_KEY_EXISTS,
        KNOWLEDGE_PRICE_TERMS,
    }
)
KNOWLEDGE_TEXT_STEPS: frozenset[str] = frozenset(
    {
        "knowledge_new",
        "knowledge_field",
        "knowledge_translation",
        "knowledge_translation_new",
    }
)


HEALTH_ERROR_KEYS: dict[str, str] = {
    HEALTH_FORBIDDEN: "admin.access_denied",
}


class AdminHandler:
    def __init__(
        self,
        translator: Translator,
        *,
        clock=utc_now,
        health_config: HealthConfig | None = None,
    ) -> None:
        self._t = translator
        self._clock = clock
        self._health_config = health_config or HealthConfig()

    def _now(self) -> datetime:
        return self._clock()

    # ---------- Состояние админской формы в контексте диалога ----------

    @staticmethod
    def _copy_context(contact: ContactContext) -> dict[str, Any]:
        return dict(contact.context or {})

    @staticmethod
    def _clean_context(context: dict[str, Any]) -> dict[str, Any]:
        return {
            key: value
            for key, value in context.items()
            if value is not None and value != "" and value != [] and value != {}
        }

    async def _save_context(
        self,
        session: AsyncSession,
        contact: ContactContext,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        cleaned = self._clean_context(context)
        await ConversationRepository(session).save_flow(
            contact.conversation_id,
            flow_state=contact.flow_state,
            context=cleaned,
            now=self._now(),
        )
        return cleaned

    async def _save_state(
        self,
        session: AsyncSession,
        contact: ContactContext,
        state: dict[str, Any],
    ) -> None:
        context = self._copy_context(contact)
        context[ADMIN_STATE_KEY] = state
        await self._save_context(session, contact, context)

    async def _pop_state_save(
        self, session: AsyncSession, contact: ContactContext
    ) -> dict[str, Any] | None:
        """Убрать ``admin_state`` из контекста, вернув прежнее состояние."""
        context = self._copy_context(contact)
        if ADMIN_STATE_KEY not in context:
            return None
        state = context.pop(ADMIN_STATE_KEY, None)
        await self._save_context(session, contact, context)
        return dict(state) if isinstance(state, dict) else None

    async def _clear_state_save(
        self, session: AsyncSession, contact: ContactContext
    ) -> None:
        state = await self._pop_state_save(session, contact)
        if state is not None and state.get("step") == "ticket_reply":
            admin_id = self._parse_uuid(state.get("admin_id"))
            if admin_id is not None:
                await AdminReplySessionRepository(session).delete(admin_id)

    @staticmethod
    def has_state(contact: ContactContext) -> bool:
        return isinstance((contact.context or {}).get(ADMIN_STATE_KEY), dict)

    @staticmethod
    def _state(contact: ContactContext) -> dict[str, Any]:
        raw = (contact.context or {}).get(ADMIN_STATE_KEY)
        return dict(raw) if isinstance(raw, dict) else {}

    async def clear_state(
        self, session: AsyncSession, contact: ContactContext
    ) -> ContactContext:
        """Выйти из админской формы перед обычной командой клиента."""
        if not self.has_state(contact):
            return contact
        context = self._copy_context(contact)
        context.pop(ADMIN_STATE_KEY, None)
        cleaned = await self._save_context(session, contact, context)
        return replace(contact, context=cleaned)

    # ---------- Тексты и карточки ----------

    def _role_label(self, locale: str, role_code: str) -> str:
        if role_code in ALL_ROLES:
            return self._t.t(locale, f"admin.role.{role_code}")
        return role_code

    def _language_label(self, locale: str, code: str) -> str:
        if code in SUPPORTED_LOCALES:
            return self._t.t(locale, f"language.{code}")
        return code

    def _card_text(self, locale: str, record: AdminRecord) -> str:
        user = record.user
        status_key = (
            "admin.admins.status_active"
            if user.is_active
            else "admin.admins.status_inactive"
        )
        return self._t.t(
            locale,
            "admin.admins.card",
            name=html.escape(user.display_name, quote=False),
            telegram_id=str(user.telegram_user_id),
            role=self._role_label(locale, record.role_code),
            language=self._language_label(locale, user.language_code),
            status=self._t.t(locale, status_key),
        )

    def _detail_reply(self, admin: AdminContext, record: AdminRecord) -> Reply:
        locale = admin.locale
        return Reply(
            self._card_text(locale, record),
            admin_admin_detail_keyboard(
                self._t,
                locale,
                admin_id=str(record.user.id),
                is_active=record.user.is_active,
            ),
        )

    def _detail_outcome(
        self,
        admin: AdminContext,
        record: AdminRecord,
        *,
        prefix: str | None = None,
        callback_answer: CallbackAnswer | None = None,
    ) -> HandlerOutcome:
        reply = self._detail_reply(admin, record)
        if prefix:
            reply = Reply(f"{prefix}\n\n{reply.text}", reply.reply_markup)
        return HandlerOutcome(replies=[reply], callback_answer=callback_answer)

    def _cancel_keyboard(self, locale: str, cancel_callback: str) -> dict[str, Any]:
        return admin_options_keyboard(
            self._t, locale, options=[], cancel_callback=cancel_callback
        )

    def _error_key(self, code: str) -> str:
        return ERROR_KEYS.get(code, "error.stale_button")

    def _alert(self, locale: str, key: str) -> CallbackAnswer:
        return CallbackAnswer(text=self._t.t(locale, key), show_alert=True)

    # ---------- Команда /admin ----------

    async def handle_command(
        self,
        session: AsyncSession,
        contact: ContactContext,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        assert contact.admin is not None  # noqa: S101 - проверено вызывающим
        await self._clear_state_save(session, contact)
        return self._menu_outcome(contact.admin)

    async def handle_health_command(
        self, session: AsyncSession, contact: ContactContext
    ) -> HandlerOutcome:
        """Текстовая команда ``/admin health`` — тот же снимок, что ``adm:health``."""
        assert contact.admin is not None  # noqa: S101 - проверено вызывающим
        admin = contact.admin
        locale = admin.locale
        await self._clear_state_save(session, contact)
        if Permission.SETTINGS_MANAGE not in permissions_for(admin.role_code):
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "admin.access_denied"))]
            )
        service = HealthAdminService(session, self._health_config, clock=self._clock)
        try:
            snapshot = await service.snapshot(actor_admin_id=admin.admin_id)
        except HealthAdminError as exc:
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, self._health_error_key(exc.code)))]
            )
        return HandlerOutcome(
            replies=[
                Reply(
                    self._health_text(locale, snapshot),
                    admin_health_keyboard(self._t, locale),
                )
            ]
        )

    def _menu_outcome(self, admin: AdminContext) -> HandlerOutcome:
        locale = admin.locale
        perms = permissions_for(admin.role_code)
        sections: list[tuple[str, str]] = [
            (callback, key)
            for callback, key, required in ADMIN_SECTIONS
            if perms & required
        ]
        if Permission.ADMINS_MANAGE in perms:
            sections.append((ADMINS_SECTION_CALLBACK, "admin.admins"))
        sections.append((ADMIN_LANGUAGE_CALLBACK, "admin.language"))
        return HandlerOutcome(
            replies=[
                Reply(
                    self._t.t(locale, "admin.menu.title"),
                    admin_menu_keyboard(self._t, locale, sections),
                )
            ]
        )

    # ---------- Текстовый ввод админских форм ----------

    async def handle_text(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        assert contact.admin is not None  # noqa: S101 - проверено вызывающим
        admin = contact.admin
        locale = admin.locale
        state = self._state(contact)
        step = state.get("step")
        text = (event.text or "").strip()

        if step == "add_telegram_id":
            if not text.isdigit():
                return self._text_error(
                    locale, "admin.admins.invalid_telegram_id", ADMIN_ADMINS_LIST
                )
            telegram_user_id = int(text)
            if telegram_user_id <= 0 or telegram_user_id > MAX_TELEGRAM_ID:
                return self._text_error(
                    locale, "admin.admins.invalid_telegram_id", ADMIN_ADMINS_LIST
                )
            existing = await AdminUserRepository(session).get_by_telegram_id(
                telegram_user_id
            )
            if existing is not None:
                return self._text_error(locale, "admin.admins.already_exists", ADMIN_ADMINS_LIST)
            await self._save_state(
                session,
                contact,
                {"step": "add_name", "telegram_user_id": telegram_user_id},
            )
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._t.t(locale, "admin.admins.name"),
                        self._cancel_keyboard(locale, ADMIN_ADMINS_LIST),
                    )
                ]
            )

        if step == "add_name":
            try:
                name = validate_display_name(text)
            except AdminError:
                return self._text_error(locale, "admin.admins.invalid_name", ADMIN_ADMINS_LIST)
            await self._save_state(
                session,
                contact,
                {
                    "step": "add_role",
                    "telegram_user_id": state.get("telegram_user_id"),
                    "display_name": name,
                },
            )
            options = [
                (
                    self._role_label(locale, role),
                    f"adm:add:role:{role}",
                )
                for role in CREATE_ROLES
            ]
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._t.t(locale, "admin.admins.role"),
                        admin_options_keyboard(
                            self._t,
                            locale,
                            options=options,
                            cancel_callback=ADMIN_ADMINS_LIST,
                        ),
                    )
                ]
            )

        if step == "edit_name":
            target_raw = state.get("target_admin_id")
            target_id = self._parse_uuid(target_raw)
            if target_id is None:
                await self._clear_state_save(session, contact)
                return HandlerOutcome(
                    replies=[
                        Reply(
                            self._t.t(locale, "error.stale_button"),
                            admin_menu_keyboard(self._t, locale, []),
                        )
                    ]
                )
            service = AdminService(session, clock=self._clock)
            try:
                record = await service.set_name(
                    actor_admin_id=admin.admin_id,
                    target_admin_id=target_id,
                    display_name=text,
                    request_id=request_id,
                )
            except AdminError as exc:
                if exc.code == ADMIN_INVALID_NAME:
                    return self._text_error(
                        locale,
                        "admin.admins.invalid_name",
                        f"adm:admins:view:{target_id}",
                    )
                await self._clear_state_save(session, contact)
                return HandlerOutcome(
                    replies=[Reply(self._t.t(locale, self._error_key(exc.code)))]
                )
            await self._clear_state_save(session, contact)
            return self._detail_outcome(admin, record)

        if step in CATALOG_TEXT_STEPS:
            if step == "catalog_field":
                return await self._catalog_field_text(
                    session, contact, admin, state, text, request_id=request_id
                )
            return await self._catalog_translation_text(
                session, contact, admin, state, text, request_id=request_id
            )

        if step in DELIVERY_TEXT_STEPS:
            return await self._delivery_text(
                session, contact, admin, state, text, request_id=request_id
            )

        if step in CALENDAR_TEXT_STEPS:
            return await self._calendar_text(
                session, contact, admin, state, text, request_id=request_id
            )

        if step in JUICE_TEXT_STEPS:
            return await self._juice_text(
                session, contact, admin, state, text, request_id=request_id
            )

        if step in KNOWLEDGE_TEXT_STEPS:
            return await self._knowledge_text(
                session, contact, admin, state, text, request_id=request_id
            )

        if step in ORDER_TEXT_STEPS:
            return await self._order_text(
                session, contact, admin, state, text, request_id=request_id
            )

        if step == "ticket_reply":
            return await self._ticket_reply_text(
                session,
                event,
                contact,
                admin,
                state,
                text,
                request_id=request_id,
            )

        await self._clear_state_save(session, contact)
        return self._menu_outcome(admin)

    def _text_error(self, locale: str, key: str, cancel_callback: str) -> HandlerOutcome:
        return HandlerOutcome(
            replies=[
                Reply(
                    self._t.t(locale, key),
                    self._cancel_keyboard(locale, cancel_callback),
                )
            ]
        )

    # ---------- Callback-кнопки админ-чата ----------

    async def handle_callback(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        assert contact.admin is not None  # noqa: S101 - проверено вызывающим
        admin = contact.admin
        locale = admin.locale
        perms = permissions_for(admin.role_code)

        if token == "adm:close":
            # Закрытие админ-меню: выходим из незавершённой формы и удаляем
            # само сообщение с inline-кнопками (webhook вызовет deleteMessage).
            await self._clear_state_save(session, contact)
            return HandlerOutcome(
                callback_answer=CallbackAnswer(text=self._t.t(locale, "common.done")),
                delete_source_message=True,
            )
        if token == ADMIN_MENU_BACK:
            await self._clear_state_save(session, contact)
            return self._as_callback(self._menu_outcome(admin))
        if token == ADMIN_LANGUAGE_CALLBACK or token.startswith(ADMIN_SETLANG_PREFIX):
            return await self._language_callback(
                session, contact, admin, token, request_id=request_id
            )
        if token == TICKETS_LIST_CALLBACK or token.startswith("adm:ticket:"):
            if Permission.SUPPORT_HANDLE not in perms:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.access_denied")
                )
            return await self._tickets_callback(
                session, contact, admin, token, request_id=request_id
            )
        if token == ADMIN_CATALOG_CALLBACK or token.startswith(ADMIN_CATALOG_PREFIX):
            if Permission.CATALOG_MANAGE not in perms:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.access_denied")
                )
            return await self._catalog_callback(
                session, contact, admin, token, request_id=request_id
            )
        if token == ADMIN_DELIVERY_CALLBACK or token.startswith(ADMIN_DELIVERY_PREFIX):
            if Permission.DELIVERY_MANAGE not in perms:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.access_denied")
                )
            return await self._delivery_callback(
                session, contact, admin, token, request_id=request_id
            )
        if token == ADMIN_CALENDAR_CALLBACK or token.startswith(ADMIN_CALENDAR_PREFIX):
            if Permission.CALENDAR_MANAGE not in perms:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.access_denied")
                )
            return await self._calendar_callback(
                session, contact, admin, token, request_id=request_id
            )
        if token == ADMIN_JUICE_CALLBACK or token.startswith(ADMIN_JUICE_PREFIX):
            if Permission.READY_STOCK_MANAGE not in perms:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.access_denied")
                )
            return await self._juice_callback(
                session, contact, admin, token, request_id=request_id
            )
        if token == ADMIN_HEALTH_CALLBACK:
            if Permission.SETTINGS_MANAGE not in perms:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.access_denied")
                )
            return await self._health_callback(session, contact, admin)
        if token == ADMIN_KNOWLEDGE_CALLBACK or token.startswith(ADMIN_KNOWLEDGE_PREFIX):
            if Permission.KNOWLEDGE_MANAGE not in perms:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.access_denied")
                )
            return await self._knowledge_callback(
                session, contact, admin, token, request_id=request_id
            )
        if token in SECTION_REQUIREMENTS:
            if not (perms & SECTION_REQUIREMENTS[token]):
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.access_denied")
                )
            if token == ORDERS_LIST_CALLBACK:
                return await self._orders_callback(
                    session, contact, admin, token, request_id=request_id
                )
            return HandlerOutcome(
                callback_answer=self._alert(locale, "admin.section_unavailable")
            )
        if token.startswith(ORDER_CALLBACK_PREFIX):
            if not (perms & ORDER_VIEW_PERMISSIONS):
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.access_denied")
                )
            return await self._orders_callback(
                session, contact, admin, token, request_id=request_id
            )

        if token == ADMINS_SECTION_CALLBACK or token.startswith("adm:admins:"):
            if Permission.ADMINS_MANAGE not in perms:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.access_denied")
                )
            return await self._admins_callback(
                session, contact, admin, token, request_id=request_id
            )
        if token.startswith("adm:add:"):
            if Permission.ADMINS_MANAGE not in perms:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.access_denied")
                )
            return await self._add_flow_callback(
                session, contact, admin, token, request_id=request_id
            )

        return HandlerOutcome(callback_answer=self._alert(locale, "error.stale_button"))

    @staticmethod
    def _as_callback(outcome: HandlerOutcome) -> HandlerOutcome:
        outcome.callback_answer = CallbackAnswer()
        return outcome

    async def _language_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        """Выбор языка интерфейса администратора (``adm:language``).

        Любая активная роль может переключить собственный язык (``uz`` первым
        в списке); после выбора меню сразу перерисовывается на новом языке.
        """
        locale = admin.locale
        if token == ADMIN_LANGUAGE_CALLBACK:
            await self._clear_state_save(session, contact)
            options = [
                (
                    f"{LANGUAGE_FLAGS[code]} {self._language_label(locale, code)}",
                    f"{ADMIN_SETLANG_PREFIX}{code}",
                )
                for code in LANGUAGE_BUTTON_ORDER
            ]
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "admin.admins.language"),
                        admin_options_keyboard(
                            self._t,
                            locale,
                            options=options,
                            cancel_callback=ADMIN_MENU_BACK,
                            columns=2,
                        ),
                    )
                ],
            )
        code = token[len(ADMIN_SETLANG_PREFIX) :]
        if code not in ADMIN_LANGUAGES:
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        await self._clear_state_save(session, contact)
        service = AdminService(session, clock=self._clock)
        try:
            record = await service.set_own_language(
                actor_admin_id=admin.admin_id,
                language_code=code,
                request_id=request_id,
            )
        except AdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._error_key(exc.code))
            )
        updated = replace(admin, language_code=record.user.language_code)
        return self._as_callback(self._menu_outcome(updated))

    async def _admins_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        parts = token.split(":")
        # adm:admins:{action}[:{args}]
        if len(parts) < 3 or parts[0] != "adm" or parts[1] != "admins":
            return HandlerOutcome(callback_answer=self._alert(locale, "error.stale_button"))
        action = parts[2]
        # Навигация по списку/карточке выходит из незавершённой формы; шаги
        # добавления и смена имени ниже сами сохранят новое состояние.
        await self._clear_state_save(session, contact)

        if action == "list" and len(parts) == 3:
            return self._as_callback(await self._list_outcome(session, admin))

        if action == "add" and len(parts) == 3:
            await self._save_state(session, contact, {"step": "add_telegram_id"})
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "admin.admins.telegram_id"),
                        self._cancel_keyboard(locale, ADMIN_ADMINS_LIST),
                    )
                ],
            )

        if len(parts) < 4:
            return HandlerOutcome(callback_answer=self._alert(locale, "error.stale_button"))
        target_id = self._parse_uuid(parts[3])
        if target_id is None:
            return HandlerOutcome(callback_answer=self._alert(locale, "error.stale_button"))

        if action == "view" and len(parts) == 4:
            record = await self._load_record(session, target_id)
            if record is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            return self._detail_outcome(
                admin, record, callback_answer=CallbackAnswer()
            )

        if action == "role" and len(parts) == 4:
            record = await self._load_record(session, target_id)
            if record is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            options = [
                (
                    self._role_label(locale, role),
                    f"adm:admins:setrole:{target_id}:{role}",
                )
                for role in ALL_ROLES
            ]
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "admin.admins.role"),
                        admin_options_keyboard(
                            self._t,
                            locale,
                            options=options,
                            cancel_callback=f"adm:admins:view:{target_id}",
                        ),
                    )
                ],
            )

        if action == "setrole" and len(parts) == 5:
            service = AdminService(session, clock=self._clock)
            try:
                record = await service.set_role(
                    actor_admin_id=admin.admin_id,
                    target_admin_id=target_id,
                    role_code=parts[4],
                    request_id=request_id,
                )
            except AdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, self._error_key(exc.code))
                )
            return self._detail_outcome(
                admin, record, callback_answer=CallbackAnswer()
            )

        if action == "lang" and len(parts) == 4:
            record = await self._load_record(session, target_id)
            if record is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            options = [
                (
                    f"{LANGUAGE_FLAGS[code]} {self._language_label(locale, code)}",
                    f"adm:admins:setlang:{target_id}:{code}",
                )
                for code in LANGUAGE_BUTTON_ORDER
            ]
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "admin.admins.language"),
                        admin_options_keyboard(
                            self._t,
                            locale,
                            options=options,
                            cancel_callback=f"adm:admins:view:{target_id}",
                            columns=2,
                        ),
                    )
                ],
            )

        if action == "setlang" and len(parts) == 5:
            service = AdminService(session, clock=self._clock)
            try:
                record = await service.set_language(
                    actor_admin_id=admin.admin_id,
                    target_admin_id=target_id,
                    language_code=parts[4],
                    request_id=request_id,
                )
            except AdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, self._error_key(exc.code))
                )
            return self._detail_outcome(
                admin, record, callback_answer=CallbackAnswer()
            )

        if action == "name" and len(parts) == 4:
            record = await self._load_record(session, target_id)
            if record is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            await self._save_state(
                session,
                contact,
                {"step": "edit_name", "target_admin_id": str(target_id)},
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "admin.admins.name"),
                        self._cancel_keyboard(locale, f"adm:admins:view:{target_id}"),
                    )
                ],
            )

        if action == "toggle" and len(parts) == 4:
            record = await self._load_record(session, target_id)
            if record is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            service = AdminService(session, clock=self._clock)
            try:
                updated = await service.set_active(
                    actor_admin_id=admin.admin_id,
                    target_admin_id=target_id,
                    active=not record.user.is_active,
                    request_id=request_id,
                )
            except AdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, self._error_key(exc.code))
                )
            return self._detail_outcome(
                admin, updated, callback_answer=CallbackAnswer()
            )

        return HandlerOutcome(callback_answer=self._alert(locale, "error.stale_button"))

    async def _add_flow_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        state = self._state(contact)
        parts = token.split(":")

        if len(parts) == 4 and parts[1] == "add" and parts[2] == "role":
            role = parts[3]
            if (
                state.get("step") != "add_role"
                or role not in CREATE_ROLES
                or not state.get("telegram_user_id")
                or not state.get("display_name")
            ):
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            new_state = {
                "step": "add_lang",
                "telegram_user_id": state["telegram_user_id"],
                "display_name": state["display_name"],
                "role": role,
            }
            await self._save_state(session, contact, new_state)
            options = [
                (
                    f"{LANGUAGE_FLAGS[code]} {self._language_label(locale, code)}",
                    f"adm:add:lang:{code}",
                )
                for code in LANGUAGE_BUTTON_ORDER
            ]
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "admin.admins.language"),
                        admin_options_keyboard(
                            self._t,
                            locale,
                            options=options,
                            cancel_callback=ADMIN_ADMINS_LIST,
                            columns=2,
                        ),
                    )
                ],
            )

        if len(parts) == 4 and parts[1] == "add" and parts[2] == "lang":
            code = parts[3]
            if (
                state.get("step") != "add_lang"
                or code not in ADMIN_LANGUAGES
                or not state.get("telegram_user_id")
                or not state.get("display_name")
                or state.get("role") not in CREATE_ROLES
            ):
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            service = AdminService(session, clock=self._clock)
            try:
                record = await service.create_admin(
                    actor_admin_id=admin.admin_id,
                    telegram_user_id=int(state["telegram_user_id"]),
                    display_name=str(state["display_name"]),
                    role_code=str(state["role"]),
                    language_code=code,
                    request_id=request_id,
                )
            except AdminError as exc:
                await self._clear_state_save(session, contact)
                return HandlerOutcome(
                    callback_answer=self._alert(locale, self._error_key(exc.code))
                )
            await self._clear_state_save(session, contact)
            added = self._t.t(
                locale,
                "admin.admins.added",
                name=html.escape(record.user.display_name, quote=False),
                role=self._role_label(locale, record.role_code),
            )
            return self._detail_outcome(
                admin, record, prefix=added, callback_answer=CallbackAnswer()
            )

        return HandlerOutcome(callback_answer=self._alert(locale, "error.stale_button"))

    # ---------- Каталог: товары, правила, переводы ----------

    def _config_error_key(self, code: str) -> str:
        return CONFIG_ERROR_KEYS.get(code, "error.stale_button")

    def _delivery_error_key(self, code: str) -> str:
        if code == CONFIG_INVALID_PRICE:
            return "admin.delivery.invalid_fee"
        if code == CONFIG_INVALID_TEXT:
            return "admin.delivery.invalid_text"
        if code == CONFIG_FORBIDDEN:
            return "admin.access_denied"
        return "error.stale_button"

    def _product_text(self, locale: str, item: AdminProduct) -> str:
        product = item.product
        missing = item.missing_locales
        translations_value = (
            self._t.t(locale, "admin.catalog.translations_complete")
            if not missing
            else self._t.t(
                locale,
                "admin.catalog.translations_missing",
                locales=", ".join(missing),
            )
        )
        return "\n".join(
            [
                self._t.t(
                    locale,
                    "admin.catalog.card_title",
                    name=html.escape(item.name, quote=False),
                    sku=product.sku,
                ),
                self._t.t(
                    locale,
                    "admin.catalog.price",
                    price=format_money(product.price, locale),
                ),
                self._t.t(
                    locale,
                    "admin.catalog.pack_size",
                    value=str(product.pack_size),
                ),
                self._t.t(
                    locale,
                    "admin.catalog.min_qty",
                    value=str(product.min_qty),
                ),
                self._t.t(
                    locale,
                    "admin.catalog.qty_step",
                    value=str(product.qty_step),
                ),
                self._t.t(
                    locale,
                    "admin.catalog.lead_time_days",
                    value=str(product.lead_time_days),
                ),
                self._t.t(
                    locale,
                    "admin.catalog.same_day_ready_stock",
                    value=self._t.t(
                        locale,
                        "common.yes"
                        if product.same_day_ready_stock
                        else "common.no",
                    ),
                ),
                self._t.t(
                    locale,
                    "admin.catalog.active",
                    value=self._t.t(
                        locale,
                        "admin.catalog.status_active"
                        if product.is_active
                        else "admin.catalog.status_inactive",
                    ),
                ),
                self._t.t(
                    locale,
                    "admin.catalog.translations",
                    value=translations_value,
                ),
            ]
        )

    async def _catalog_list_outcome(
        self,
        session: AsyncSession,
        admin: AdminContext,
        *,
        prefix: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = CatalogAdminService(session, clock=self._clock)
        try:
            items = await service.list_products(
                actor_admin_id=admin.admin_id, locale=locale
            )
        except ConfigAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._config_error_key(exc.code))
            )
        buttons = [
            (
                f"{item.name} — {format_money(item.product.price, locale)} "
                f"{'✓' if item.product.is_active else '—'}",
                str(item.product.id),
            )
            for item in items
        ]
        text = self._t.t(locale, "admin.catalog.list_title")
        if prefix:
            text = f"{prefix}\n\n{text}"
        return HandlerOutcome(
            replies=[
                Reply(text, admin_catalog_list_keyboard(self._t, locale, buttons))
            ]
        )

    async def _product_card_outcome(
        self,
        session: AsyncSession,
        admin: AdminContext,
        product_id: uuid.UUID,
        *,
        prefix: str | None = None,
        callback_answer: CallbackAnswer | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = CatalogAdminService(session, clock=self._clock)
        try:
            item = await service.get_product(
                actor_admin_id=admin.admin_id,
                product_id=product_id,
                locale=locale,
            )
        except ConfigAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._config_error_key(exc.code))
            )
        text = self._product_text(locale, item)
        if prefix:
            text = f"{prefix}\n\n{text}"
        return HandlerOutcome(
            replies=[
                Reply(
                    text,
                    admin_product_keyboard(
                        self._t, locale, product_id=str(product_id)
                    ),
                )
            ],
            callback_answer=callback_answer,
        )

    async def _catalog_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        if token == ADMIN_CATALOG_CALLBACK:
            await self._clear_state_save(session, contact)
            outcome = await self._catalog_list_outcome(session, admin)
            return self._as_callback(outcome) if outcome.replies else outcome
        if not token.startswith(ADMIN_CATALOG_PREFIX):
            await self._clear_state_save(session, contact)
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        parts = token[len(ADMIN_CATALOG_PREFIX) :].split(":")
        kind = parts[0] if parts else ""
        service = CatalogAdminService(session, clock=self._clock)

        if kind == "v" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            product_id = self._parse_uuid(parts[1])
            if product_id is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            return await self._product_card_outcome(
                session, admin, product_id, callback_answer=CallbackAnswer()
            )

        if kind == "e" and len(parts) == 3:
            await self._clear_state_save(session, contact)
            product_id = self._parse_uuid(parts[1])
            field = CATALOG_EDIT_CODES.get(parts[2])
            if product_id is None or field is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                await service.get_product(
                    actor_admin_id=admin.admin_id,
                    product_id=product_id,
                    locale=locale,
                )
            except ConfigAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._config_error_key(exc.code)
                    )
                )
            await self._save_state(
                session,
                contact,
                {
                    "step": "catalog_field",
                    "product_id": str(product_id),
                    "field": field,
                },
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, CATALOG_FIELD_PROMPTS[field]),
                        self._cancel_keyboard(locale, f"{ADMIN_CATALOG_PREFIX}v:{product_id}"),
                    )
                ],
            )

        if kind == "t" and len(parts) == 3:
            await self._clear_state_save(session, contact)
            product_id = self._parse_uuid(parts[1])
            field = CATALOG_FLAG_CODES.get(parts[2])
            if product_id is None or field is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                current = await service.get_product(
                    actor_admin_id=admin.admin_id,
                    product_id=product_id,
                    locale=locale,
                )
                await service.set_flag(
                    actor_admin_id=admin.admin_id,
                    product_id=product_id,
                    field=field,
                    value=not bool(getattr(current.product, field)),
                    locale=locale,
                    request_id=request_id,
                )
            except ConfigAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._config_error_key(exc.code)
                    )
                )
            return await self._product_card_outcome(
                session, admin, product_id, callback_answer=CallbackAnswer()
            )

        if kind == "tr" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            product_id = self._parse_uuid(parts[1])
            if product_id is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                item = await service.get_product(
                    actor_admin_id=admin.admin_id,
                    product_id=product_id,
                    locale=locale,
                )
            except ConfigAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._config_error_key(exc.code)
                    )
                )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(
                            locale,
                            "admin.catalog.translations_title",
                            name=html.escape(item.name, quote=False),
                        ),
                        admin_product_translations_keyboard(
                            self._t,
                            locale,
                            product_id=str(product_id),
                            available=list(item.translations),
                            missing=item.missing_locales,
                        ),
                    )
                ],
            )

        if kind == "tr" and len(parts) == 3 and parts[2] in SUPPORTED_LOCALES:
            await self._clear_state_save(session, contact)
            product_id = self._parse_uuid(parts[1])
            code = parts[2]
            if product_id is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                item = await service.get_product(
                    actor_admin_id=admin.admin_id,
                    product_id=product_id,
                    locale=locale,
                )
            except ConfigAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._config_error_key(exc.code)
                    )
                )
            if code not in item.translations:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(
                            locale,
                            "admin.catalog.translation_locale_title",
                            name=html.escape(item.name, quote=False),
                            lang=self._language_label(locale, code),
                        ),
                        admin_translation_fields_keyboard(
                            self._t,
                            locale,
                            product_id=str(product_id),
                            locale_code=code,
                        ),
                    )
                ],
            )

        if kind == "f" and len(parts) == 4 and parts[2] in SUPPORTED_LOCALES:
            await self._clear_state_save(session, contact)
            product_id = self._parse_uuid(parts[1])
            field = TRANSLATION_FIELD_CODES.get(parts[3])
            code = parts[2]
            if product_id is None or field is None or field not in TRANSLATION_FIELDS:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                item = await service.get_product(
                    actor_admin_id=admin.admin_id,
                    product_id=product_id,
                    locale=locale,
                )
            except ConfigAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._config_error_key(exc.code)
                    )
                )
            if code not in item.translations:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            await self._save_state(
                session,
                contact,
                {
                    "step": "catalog_translation",
                    "product_id": str(product_id),
                    "locale_code": code,
                    "field": field,
                },
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(
                            locale,
                            "admin.catalog.prompt_translation",
                            field=self._t.t(locale, f"admin.catalog.field.{field}"),
                            lang=self._language_label(locale, code),
                        ),
                        self._cancel_keyboard(
                            locale, f"{ADMIN_CATALOG_PREFIX}tr:{product_id}:{code}"
                        ),
                    )
                ],
            )

        await self._clear_state_save(session, contact)
        return HandlerOutcome(
            callback_answer=self._alert(locale, "error.stale_button")
        )

    async def _catalog_field_text(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        product_id = self._parse_uuid(state.get("product_id"))
        field = state.get("field")
        if (
            product_id is None
            or not isinstance(field, str)
            or field not in NUMBER_FIELDS
            or field not in CATALOG_FIELD_PROMPTS
        ):
            await self._clear_state_save(session, contact)
            return self._menu_outcome(admin)
        service = CatalogAdminService(session, clock=self._clock)
        try:
            await service.update_number_field(
                actor_admin_id=admin.admin_id,
                product_id=product_id,
                field=field,
                raw=text,
                locale=locale,
                request_id=request_id,
            )
        except ConfigAdminError as exc:
            key = self._config_error_key(exc.code)
            if exc.code in {
                CONFIG_INVALID_PRICE,
                CONFIG_INVALID_NUMBER,
                CONFIG_INVALID_RULE,
                CONFIG_INVALID_TEXT,
            }:
                return self._text_error(
                    locale, key, f"{ADMIN_CATALOG_PREFIX}v:{product_id}"
                )
            await self._clear_state_save(session, contact)
            outcome = await self._product_card_outcome(
                session, admin, product_id, prefix=self._t.t(locale, key)
            )
            if outcome.replies:
                return HandlerOutcome(replies=outcome.replies)
            return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
        await self._clear_state_save(session, contact)
        outcome = await self._product_card_outcome(
            session,
            admin,
            product_id,
            prefix=self._t.t(locale, "admin.catalog.saved"),
        )
        if outcome.replies:
            return HandlerOutcome(replies=outcome.replies)
        return HandlerOutcome(
            replies=[Reply(self._t.t(locale, "admin.catalog.saved"))]
        )

    async def _catalog_translation_text(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        product_id = self._parse_uuid(state.get("product_id"))
        code = state.get("locale_code")
        field = state.get("field")
        if (
            product_id is None
            or not isinstance(code, str)
            or code not in SUPPORTED_LOCALES
            or not isinstance(field, str)
            or field not in TRANSLATION_FIELDS
        ):
            await self._clear_state_save(session, contact)
            return self._menu_outcome(admin)
        service = CatalogAdminService(session, clock=self._clock)
        try:
            await service.set_translation(
                actor_admin_id=admin.admin_id,
                product_id=product_id,
                locale_code=code,
                field=field,
                raw=text,
                locale=locale,
                request_id=request_id,
            )
        except ConfigAdminError as exc:
            key = self._config_error_key(exc.code)
            if exc.code == CONFIG_INVALID_TEXT:
                return self._text_error(
                    locale,
                    key,
                    f"{ADMIN_CATALOG_PREFIX}tr:{product_id}:{code}",
                )
            await self._clear_state_save(session, contact)
            outcome = await self._product_card_outcome(
                session, admin, product_id, prefix=self._t.t(locale, key)
            )
            if outcome.replies:
                return HandlerOutcome(replies=outcome.replies)
            return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
        await self._clear_state_save(session, contact)
        outcome = await self._product_card_outcome(
            session,
            admin,
            product_id,
            prefix=self._t.t(locale, "admin.catalog.saved"),
        )
        if outcome.replies:
            return HandlerOutcome(replies=outcome.replies)
        return HandlerOutcome(
            replies=[Reply(self._t.t(locale, "admin.catalog.saved"))]
        )

    # ---------- Доставка: ориентир Nasr City и самовывоз ----------

    async def _delivery_card_outcome(
        self,
        session: AsyncSession,
        admin: AdminContext,
        *,
        prefix: str | None = None,
        callback_answer: CallbackAnswer | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = DeliveryAdminService(session, clock=self._clock)
        try:
            overview = await service.overview(actor_admin_id=admin.admin_id)
        except ConfigAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._delivery_error_key(exc.code))
            )
        parts = [
            self._t.t(locale, "admin.delivery.title"),
            "",
            self._t.t(locale, "admin.delivery.zones_title"),
        ]
        for zone_view in overview.zones:
            zone = zone_view.zone
            if zone.pricing_mode is PricingMode.ESTIMATE and zone_view.estimate is not None:
                line = self._t.t(
                    locale,
                    "admin.delivery.zone_estimate",
                    name=zone.name,
                    fee=format_money(zone_view.estimate, locale),
                )
            else:
                line = self._t.t(
                    locale,
                    "admin.delivery.zone_negotiated",
                    name=zone.name,
                )
            if not zone.is_active:
                line += f" ({self._t.t(locale, 'admin.delivery.zone_disabled')})"
            parts.append(line)
        parts.extend(
            [
                "",
                self._t.t(locale, "admin.delivery.pickup_title"),
                self._t.t(
                    locale,
                    "admin.delivery.pickup_address_line",
                    value=overview.pickup_address
                    or self._t.t(locale, "admin.delivery.not_set"),
                ),
                self._t.t(
                    locale,
                    "admin.delivery.pickup_hours_line",
                    value=overview.pickup_hours
                    or self._t.t(locale, "admin.delivery.not_set"),
                ),
            ]
        )
        text = "\n".join(parts)
        if prefix:
            text = f"{prefix}\n\n{text}"
        return HandlerOutcome(
            replies=[Reply(text, admin_delivery_keyboard(self._t, locale))],
            callback_answer=callback_answer,
        )

    async def _delivery_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        if token == ADMIN_DELIVERY_CALLBACK:
            await self._clear_state_save(session, contact)
            outcome = await self._delivery_card_outcome(session, admin)
            return self._as_callback(outcome) if outcome.replies else outcome
        if not token.startswith(ADMIN_DELIVERY_PREFIX):
            await self._clear_state_save(session, contact)
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        action = token[len(ADMIN_DELIVERY_PREFIX) :]
        prompt = DELIVERY_PROMPT_STEPS.get(action)
        if prompt is None:
            await self._clear_state_save(session, contact)
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        step, prompt_key = prompt
        await self._save_state(session, contact, {"step": step})
        return HandlerOutcome(
            callback_answer=CallbackAnswer(),
            replies=[
                Reply(
                    self._t.t(locale, prompt_key),
                    self._cancel_keyboard(locale, ADMIN_DELIVERY_CALLBACK),
                )
            ],
        )

    async def _delivery_text(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        step = state.get("step")
        service = DeliveryAdminService(session, clock=self._clock)
        try:
            if step == "delivery_estimate":
                await service.set_estimate(
                    actor_admin_id=admin.admin_id, raw=text, request_id=request_id
                )
            elif step == "delivery_pickup_address":
                await service.set_pickup_setting(
                    actor_admin_id=admin.admin_id,
                    key="pickup_address",
                    raw=text,
                    request_id=request_id,
                )
            elif step == "delivery_pickup_hours":
                await service.set_pickup_setting(
                    actor_admin_id=admin.admin_id,
                    key="pickup_hours",
                    raw=text,
                    request_id=request_id,
                )
            else:
                await self._clear_state_save(session, contact)
                return self._menu_outcome(admin)
        except ConfigAdminError as exc:
            key = self._delivery_error_key(exc.code)
            if exc.code in {CONFIG_INVALID_PRICE, CONFIG_INVALID_TEXT}:
                return self._text_error(locale, key, ADMIN_DELIVERY_CALLBACK)
            await self._clear_state_save(session, contact)
            outcome = await self._delivery_card_outcome(
                session, admin, prefix=self._t.t(locale, key)
            )
            if outcome.replies:
                return HandlerOutcome(replies=outcome.replies)
            return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
        await self._clear_state_save(session, contact)
        outcome = await self._delivery_card_outcome(
            session,
            admin,
            prefix=self._t.t(locale, "admin.delivery.saved"),
        )
        if outcome.replies:
            return HandlerOutcome(replies=outcome.replies)
        return HandlerOutcome(
            replies=[Reply(self._t.t(locale, "admin.delivery.saved"))]
        )

    # ---------- Календарь предзаказов ----------

    def _calendar_error_key(self, code: str) -> str:
        return CALENDAR_ERROR_KEYS.get(code, "error.stale_button")

    def _juice_error_key(self, code: str) -> str:
        return JUICE_ERROR_KEYS.get(code, "error.stale_button")

    @staticmethod
    def _parse_iso_date(raw: Any) -> date | None:
        if not isinstance(raw, str):
            return None
        try:
            return date.fromisoformat(raw)
        except ValueError:
            return None

    @staticmethod
    def _parse_month(raw: str) -> tuple[int, int] | None:
        parts = raw.split("-")
        if len(parts) != 2 or not all(part.isdigit() for part in parts):
            return None
        year, month = int(parts[0]), int(parts[1])
        if year < 2000 or year > 2100 or month < 1 or month > 12:
            return None
        return year, month

    def _calendar_product_label(self, locale: str, sku: str) -> str:
        key = f"admin.calendar.product.{sku}"
        if self._t.has_key(key):
            return self._t.t(locale, key)
        return sku

    def _calendar_deadline_text(self, locale: str, view: CalendarDateView) -> str:
        if view.deadline_at is None:
            return self._t.t(locale, "admin.calendar.deadline_none")
        try:
            zone = ZoneInfo(view.timezone)
        except (ValueError, KeyError):
            zone = UTC
        local = view.deadline_at.astimezone(zone)
        return f"{local.strftime('%d.%m.%Y %H:%M')} ({view.timezone})"

    def _calendar_date_text(self, locale: str, view: CalendarDateView) -> str:
        if view.is_open:
            status_key = "admin.calendar.status_open"
        elif view.exists:
            status_key = "admin.calendar.status_closed"
        else:
            status_key = "admin.calendar.status_none"
        max_value = (
            str(view.max_orders)
            if view.max_orders is not None
            else self._t.t(locale, "admin.calendar.max_orders_unset")
        )
        lines = [
            self._t.t(
                locale,
                "admin.calendar.card_title",
                date=format_date(view.day, locale),
                tz=view.timezone,
            ),
            self._t.t(
                locale,
                "admin.calendar.status",
                status=self._t.t(locale, status_key),
            ),
            self._t.t(locale, "admin.calendar.max_orders_line", max=max_value),
            self._t.t(
                locale,
                "admin.calendar.active_orders_line",
                count=view.active_orders,
            ),
        ]
        if view.overbooked:
            lines.append(self._t.t(locale, "admin.calendar.overbooked_warning"))
        if view.products:
            lines.append(self._t.t(locale, "admin.calendar.product_limits_title"))
            for item in view.products:
                limit = (
                    str(item.limit)
                    if item.limit is not None
                    else self._t.t(locale, "admin.calendar.no_limit")
                )
                product_label = self._calendar_product_label(locale, item.sku)
                lines.append(
                    self._t.t(
                        locale,
                        "admin.calendar.product_limit_line",
                        product=product_label,
                        limit=limit,
                        used=item.used,
                    )
                )
                if item.limit is not None and item.used > item.limit:
                    lines.append(
                        self._t.t(
                            locale,
                            "admin.calendar.product_overbooked_warning",
                            product=product_label,
                            limit=str(item.limit),
                            used=str(item.used),
                        )
                    )
        lines.append(
            self._t.t(
                locale,
                "admin.calendar.deadline_line",
                value=self._calendar_deadline_text(locale, view),
            )
        )
        lines.append(
            self._t.t(
                locale,
                "admin.calendar.note_line",
                value=view.note or self._t.t(locale, "admin.calendar.note_none"),
            )
        )
        return "\n".join(lines)

    async def _calendar_month_outcome(
        self,
        session: AsyncSession,
        admin: AdminContext,
        *,
        year: int | None = None,
        month: int | None = None,
        prefix: str | None = None,
        callback_answer: CallbackAnswer | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = CalendarAdminService(session, clock=self._clock)
        try:
            view = await service.month_view(
                actor_admin_id=admin.admin_id, year=year, month=month
            )
        except CalendarAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._calendar_error_key(exc.code))
            )
        title = self._t.t(
            locale,
            "admin.calendar.month_title",
            month=month_title(view.year, view.month, locale),
        )
        text = f"{title}\n{self._t.t(locale, 'admin.calendar.month_card')}"
        if prefix:
            text = f"{prefix}\n\n{text}"
        keyboard = admin_calendar_month_keyboard(
            self._t,
            locale,
            year=view.year,
            month=view.month,
            marks=view.marks,
        )
        return HandlerOutcome(
            replies=[Reply(text, keyboard)], callback_answer=callback_answer
        )

    async def _calendar_date_outcome(
        self,
        session: AsyncSession,
        admin: AdminContext,
        day: date,
        *,
        prefix: str | None = None,
        callback_answer: CallbackAnswer | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = CalendarAdminService(session, clock=self._clock)
        try:
            view = await service.date_view(actor_admin_id=admin.admin_id, day=day)
        except CalendarAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._calendar_error_key(exc.code))
            )
        text = self._calendar_date_text(locale, view)
        if prefix:
            text = f"{prefix}\n\n{text}"
        keyboard = admin_calendar_date_keyboard(
            self._t,
            locale,
            day=day,
            is_open=view.is_open,
            product_skus=[item.sku for item in view.products],
        )
        return HandlerOutcome(
            replies=[Reply(text, keyboard)], callback_answer=callback_answer
        )

    async def _calendar_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = CalendarAdminService(session, clock=self._clock)
        if token == ADMIN_CALENDAR_CALLBACK:
            await self._clear_state_save(session, contact)
            outcome = await self._calendar_month_outcome(session, admin)
            return self._as_callback(outcome) if outcome.replies else outcome
        if token == ADMIN_CALENDAR_NOOP:
            return HandlerOutcome(callback_answer=CallbackAnswer())
        if not token.startswith(ADMIN_CALENDAR_PREFIX):
            await self._clear_state_save(session, contact)
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        parts = token[len(ADMIN_CALENDAR_PREFIX) :].split(":")
        kind = parts[0] if parts else ""

        if kind == "m" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            year_month = self._parse_month(parts[1])
            if year_month is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            return await self._calendar_month_outcome(
                session,
                admin,
                year=year_month[0],
                month=year_month[1],
                callback_answer=CallbackAnswer(),
            )

        if kind == "d" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            day = self._parse_iso_date(parts[1])
            if day is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            return await self._calendar_date_outcome(
                session, admin, day, callback_answer=CallbackAnswer()
            )

        if kind == "t" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            day = self._parse_iso_date(parts[1])
            if day is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                await service.toggle_enabled(
                    actor_admin_id=admin.admin_id,
                    day=day,
                    confirm=False,
                    request_id=request_id,
                )
            except CalendarAdminError as exc:
                if exc.code == CALENDAR_ACTIVE_ORDERS:
                    try:
                        view = await service.date_view(
                            actor_admin_id=admin.admin_id, day=day
                        )
                    except CalendarAdminError as view_exc:
                        return HandlerOutcome(
                            callback_answer=self._alert(
                                locale, self._calendar_error_key(view_exc.code)
                            )
                        )
                    text = self._t.t(
                        locale,
                        "admin.calendar.active_orders_warning",
                        count=view.active_orders,
                    )
                    keyboard = admin_options_keyboard(
                        self._t,
                        locale,
                        options=[
                            (
                                self._t.t(locale, "admin.calendar.confirm_close"),
                                f"{ADMIN_CALENDAR_PREFIX}tok:{day.isoformat()}",
                            )
                        ],
                        cancel_callback=f"{ADMIN_CALENDAR_PREFIX}d:{day.isoformat()}",
                    )
                    return HandlerOutcome(
                        callback_answer=CallbackAnswer(),
                        replies=[Reply(text, keyboard)],
                    )
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._calendar_error_key(exc.code)
                    )
                )
            return await self._calendar_date_outcome(
                session,
                admin,
                day,
                prefix=self._t.t(locale, "admin.calendar.saved"),
                callback_answer=CallbackAnswer(),
            )

        if kind == "tok" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            day = self._parse_iso_date(parts[1])
            if day is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                await service.toggle_enabled(
                    actor_admin_id=admin.admin_id,
                    day=day,
                    confirm=True,
                    close_only=True,
                    request_id=request_id,
                )
            except CalendarAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._calendar_error_key(exc.code)
                    )
                )
            return await self._calendar_date_outcome(
                session,
                admin,
                day,
                prefix=self._t.t(locale, "admin.calendar.saved"),
                callback_answer=CallbackAnswer(),
            )

        if kind == "e" and len(parts) == 3:
            await self._clear_state_save(session, contact)
            day = self._parse_iso_date(parts[1])
            prompt = CALENDAR_FIELD_PROMPTS.get(parts[2])
            if day is None or prompt is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                view = await service.date_view(actor_admin_id=admin.admin_id, day=day)
            except CalendarAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._calendar_error_key(exc.code)
                    )
                )
            if not view.exists:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.calendar.open_first")
                )
            field, prompt_key = prompt
            await self._save_state(
                session,
                contact,
                {"step": f"calendar_{field}", "date": day.isoformat()},
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(
                            locale,
                            prompt_key,
                            date=format_date(day, locale),
                        ),
                        self._cancel_keyboard(
                            locale, f"{ADMIN_CALENDAR_PREFIX}d:{day.isoformat()}"
                        ),
                    )
                ],
            )

        if kind == "e" and len(parts) == 4 and parts[2] == "p":
            await self._clear_state_save(session, contact)
            day = self._parse_iso_date(parts[1])
            sku = CALENDAR_PRODUCT_BY_CODE.get(parts[3])
            if day is None or sku is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                view = await service.date_view(actor_admin_id=admin.admin_id, day=day)
            except CalendarAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._calendar_error_key(exc.code)
                    )
                )
            if not view.exists:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.calendar.open_first")
                )
            product = next((item for item in view.products if item.sku == sku), None)
            if product is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            await self._save_state(
                session,
                contact,
                {
                    "step": "calendar_product_limit",
                    "date": day.isoformat(),
                    "product_id": str(product.product_id),
                    "sku": sku,
                },
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(
                            locale,
                            "admin.calendar.prompt_product_limit",
                            product=self._calendar_product_label(locale, sku),
                            date=format_date(day, locale),
                        ),
                        self._cancel_keyboard(
                            locale, f"{ADMIN_CALENDAR_PREFIX}d:{day.isoformat()}"
                        ),
                    )
                ],
            )

        if kind == "b" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            year_month = self._parse_month(parts[1])
            if year_month is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            year, month = year_month
            await self._save_state(
                session,
                contact,
                {"step": "calendar_bulk", "year": year, "month": month},
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(
                            locale,
                            "admin.calendar.prompt_bulk",
                            month=month_title(year, month, locale),
                        ),
                        self._cancel_keyboard(
                            locale, f"{ADMIN_CALENDAR_PREFIX}m:{year:04d}-{month:02d}"
                        ),
                    )
                ],
            )

        await self._clear_state_save(session, contact)
        return HandlerOutcome(
            callback_answer=self._alert(locale, "error.stale_button")
        )

    async def _calendar_text(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        step = state.get("step")
        service = CalendarAdminService(session, clock=self._clock)

        if step == "calendar_bulk":
            year = state.get("year")
            month = state.get("month")
            if (
                isinstance(year, bool)
                or not isinstance(year, int)
                or isinstance(month, bool)
                or not isinstance(month, int)
            ):
                await self._clear_state_save(session, contact)
                return self._menu_outcome(admin)
            month_key = f"{year:04d}-{month:02d}"
            try:
                _view, days_total = await service.bulk_open_month(
                    actor_admin_id=admin.admin_id,
                    year=year,
                    month=month,
                    raw=text,
                    request_id=request_id,
                )
            except CalendarAdminError as exc:
                key = self._calendar_error_key(exc.code)
                if exc.code == CALENDAR_INVALID_NUMBER:
                    return self._text_error(
                        locale,
                        key,
                        f"{ADMIN_CALENDAR_PREFIX}m:{month_key}",
                    )
                await self._clear_state_save(session, contact)
                outcome = await self._calendar_month_outcome(
                    session, admin, year=year, month=month, prefix=self._t.t(locale, key)
                )
                if outcome.replies:
                    return outcome
                return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
            await self._clear_state_save(session, contact)
            outcome = await self._calendar_month_outcome(
                session,
                admin,
                year=year,
                month=month,
                prefix=self._t.t(
                    locale, "admin.calendar.bulk_saved", count=days_total
                ),
            )
            if outcome.replies:
                return outcome
            return HandlerOutcome(replies=[Reply(self._t.t(locale, "admin.calendar.saved"))])

        day = self._parse_iso_date(state.get("date"))
        if day is None:
            await self._clear_state_save(session, contact)
            return self._menu_outcome(admin)
        cancel_callback = f"{ADMIN_CALENDAR_PREFIX}d:{day.isoformat()}"
        try:
            if step == "calendar_max_orders":
                await service.set_max_orders(
                    actor_admin_id=admin.admin_id,
                    day=day,
                    raw=text,
                    request_id=request_id,
                )
            elif step == "calendar_deadline":
                await service.set_deadline(
                    actor_admin_id=admin.admin_id,
                    day=day,
                    raw=text,
                    request_id=request_id,
                )
            elif step == "calendar_note":
                await service.set_note(
                    actor_admin_id=admin.admin_id,
                    day=day,
                    raw=text,
                    request_id=request_id,
                )
            elif step == "calendar_product_limit":
                product_id = self._parse_uuid(state.get("product_id"))
                if product_id is None:
                    await self._clear_state_save(session, contact)
                    return self._menu_outcome(admin)
                await service.set_product_limit(
                    actor_admin_id=admin.admin_id,
                    day=day,
                    product_id=product_id,
                    raw=text,
                    request_id=request_id,
                )
            else:
                await self._clear_state_save(session, contact)
                return self._menu_outcome(admin)
        except CalendarAdminError as exc:
            key = self._calendar_error_key(exc.code)
            validation_codes = {
                CALENDAR_INVALID_NUMBER,
                CALENDAR_INVALID_DATE,
                CALENDAR_INVALID_TEXT,
            }
            if exc.code in validation_codes:
                return self._text_error(locale, key, cancel_callback)
            await self._clear_state_save(session, contact)
            outcome = await self._calendar_date_outcome(
                session, admin, day, prefix=self._t.t(locale, key)
            )
            if outcome.replies:
                return HandlerOutcome(replies=outcome.replies)
            return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
        await self._clear_state_save(session, contact)
        outcome = await self._calendar_date_outcome(
            session,
            admin,
            day,
            prefix=self._t.t(locale, "admin.calendar.saved"),
        )
        if outcome.replies:
            return outcome
        return HandlerOutcome(replies=[Reply(self._t.t(locale, "admin.calendar.saved"))])

    # ---------- Сок на сегодня ----------

    def _juice_card_text(self, locale: str, view: JuiceTodayView) -> str:
        effective_open = view.has_row and view.is_available and view.available_qty > 0
        status_value = self._t.t(
            locale,
            "admin.juice.status_open" if effective_open else "admin.juice.status_closed",
        )
        qty_value = (
            str(view.available_qty)
            if view.has_row
            else self._t.t(locale, "admin.juice.qty_none")
        )
        lines = [
            self._t.t(
                locale,
                "admin.juice.title",
                date=format_date(view.day, locale),
                tz=view.timezone,
            ),
            self._t.t(locale, "admin.juice.status_line", value=status_value),
            self._t.t(locale, "admin.juice.qty_line", value=qty_value),
            self._t.t(
                locale, "admin.juice.occupied_line", value=str(view.occupied)
            ),
            self._t.t(locale, "admin.juice.free_line", value=str(view.free)),
        ]
        if view.has_row and view.occupied > view.available_qty:
            lines.append(self._t.t(locale, "admin.juice.overbooked_warning"))
        return "\n".join(lines)

    async def _juice_card_outcome(
        self,
        session: AsyncSession,
        admin: AdminContext,
        *,
        prefix: str | None = None,
        callback_answer: CallbackAnswer | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = JuiceTodayAdminService(session, clock=self._clock)
        try:
            view = await service.today_view(actor_admin_id=admin.admin_id)
        except CalendarAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._juice_error_key(exc.code))
            )
        text = self._juice_card_text(locale, view)
        if prefix:
            text = f"{prefix}\n\n{text}"
        keyboard = admin_juice_keyboard(
            self._t,
            locale,
            has_row=view.has_row,
            is_available=view.is_available,
        )
        return HandlerOutcome(
            replies=[Reply(text, keyboard)], callback_answer=callback_answer
        )

    async def _juice_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = JuiceTodayAdminService(session, clock=self._clock)
        if token == ADMIN_JUICE_CALLBACK:
            await self._clear_state_save(session, contact)
            outcome = await self._juice_card_outcome(session, admin)
            return self._as_callback(outcome) if outcome.replies else outcome
        if not token.startswith(ADMIN_JUICE_PREFIX):
            await self._clear_state_save(session, contact)
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        parts = token[len(ADMIN_JUICE_PREFIX) :].split(":")
        action = parts[0] if parts else ""

        if action == "toggle" and len(parts) == 1:
            await self._clear_state_save(session, contact)
            try:
                await service.toggle_available(
                    actor_admin_id=admin.admin_id, request_id=request_id
                )
            except CalendarAdminError as exc:
                if exc.code == JUICE_NEEDS_QTY:
                    await self._save_state(
                        session,
                        contact,
                        {"step": "juice_qty", "action": "open"},
                    )
                    return HandlerOutcome(
                        callback_answer=CallbackAnswer(),
                        replies=[
                            Reply(
                                self._t.t(locale, "admin.juice.prompt_open_qty"),
                                self._cancel_keyboard(locale, ADMIN_JUICE_CALLBACK),
                            )
                        ],
                    )
                return HandlerOutcome(
                    callback_answer=self._alert(locale, self._juice_error_key(exc.code))
                )
            return await self._juice_card_outcome(
                session,
                admin,
                prefix=self._t.t(locale, "admin.juice.saved"),
                callback_answer=CallbackAnswer(),
            )

        if action == "qty" and len(parts) == 1:
            await self._clear_state_save(session, contact)
            await self._save_state(
                session,
                contact,
                {"step": "juice_qty", "action": "set"},
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "admin.juice.prompt_qty"),
                        self._cancel_keyboard(locale, ADMIN_JUICE_CALLBACK),
                    )
                ],
            )

        if action == "c" and len(parts) == 3:
            await self._clear_state_save(session, contact)
            if not parts[1].isdigit() or parts[2] not in {"0", "1"}:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            quantity = int(parts[1])
            if quantity < 0 or quantity > MAX_JUICE_QTY:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            make_available = parts[2] == "1"
            try:
                await service.set_quantity(
                    actor_admin_id=admin.admin_id,
                    quantity=quantity,
                    confirm=True,
                    is_available=True if make_available else None,
                    request_id=request_id,
                )
            except CalendarAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, self._juice_error_key(exc.code))
                )
            return await self._juice_card_outcome(
                session,
                admin,
                prefix=self._t.t(locale, "admin.juice.saved"),
                callback_answer=CallbackAnswer(),
            )

        await self._clear_state_save(session, contact)
        return HandlerOutcome(
            callback_answer=self._alert(locale, "error.stale_button")
        )

    async def _juice_text(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        action = state.get("action")
        if action not in {"set", "open"}:
            action = "set"
        try:
            quantity = parse_calendar_int(
                text,
                min_value=1 if action == "open" else 0,
                max_value=MAX_JUICE_QTY,
            )
        except CalendarAdminError:
            return self._text_error(
                locale, "admin.juice.invalid_number", ADMIN_JUICE_CALLBACK
            )
        service = JuiceTodayAdminService(session, clock=self._clock)
        make_available = True if action == "open" else None
        try:
            await service.set_quantity(
                actor_admin_id=admin.admin_id,
                quantity=quantity,
                confirm=False,
                is_available=make_available,
                request_id=request_id,
            )
        except CalendarAdminError as exc:
            if exc.code == JUICE_CONFIRM_REQUIRED:
                try:
                    view = await service.today_view(actor_admin_id=admin.admin_id)
                except CalendarAdminError as view_exc:
                    await self._clear_state_save(session, contact)
                    return HandlerOutcome(
                        replies=[
                            Reply(
                                self._t.t(
                                    locale, self._juice_error_key(view_exc.code)
                                )
                            )
                        ]
                    )
                await self._clear_state_save(session, contact)
                make_flag = action == "open" or (
                    not view.has_row and quantity > 0
                )
                text_out = self._t.t(
                    locale,
                    "admin.juice.confirm_lower",
                    qty=str(quantity),
                    occupied=str(view.occupied),
                )
                keyboard = admin_options_keyboard(
                    self._t,
                    locale,
                    options=[
                        (
                            self._t.t(locale, "admin.juice.confirm"),
                            f"{ADMIN_JUICE_PREFIX}c:{quantity}:{1 if make_flag else 0}",
                        )
                    ],
                    cancel_callback=ADMIN_JUICE_CALLBACK,
                )
                return HandlerOutcome(replies=[Reply(text_out, keyboard)])
            if exc.code == CALENDAR_INVALID_NUMBER:
                return self._text_error(
                    locale, "admin.juice.invalid_number", ADMIN_JUICE_CALLBACK
                )
            await self._clear_state_save(session, contact)
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, self._juice_error_key(exc.code)))]
            )
        await self._clear_state_save(session, contact)
        outcome = await self._juice_card_outcome(
            session,
            admin,
            prefix=self._t.t(locale, "admin.juice.saved"),
        )
        if outcome.replies:
            return outcome
        return HandlerOutcome(replies=[Reply(self._t.t(locale, "admin.juice.saved"))])

    # ---------- Состояние системы (только чтение) ----------

    @staticmethod
    def _health_error_key(code: str) -> str:
        return HEALTH_ERROR_KEYS.get(code, "error.stale_button")

    @staticmethod
    def _health_escape(value: str) -> str:
        return html.escape(value, quote=False)

    def _health_time(self, moment: datetime, tz_name: str) -> str:
        try:
            zone = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            tz_name = "Africa/Cairo"
            zone = ZoneInfo(tz_name)
        local = moment.astimezone(zone)
        return f"{local.strftime('%d.%m.%Y %H:%M')} ({tz_name})"

    def _health_text(self, locale: str, snapshot: HealthSnapshot) -> str:
        t = self._t
        escape = self._health_escape
        tz = snapshot.timezone
        lines: list[str] = [
            t.t(locale, "admin.health.title"),
            t.t(
                locale,
                "admin.health.generated_at",
                at=self._health_time(snapshot.generated_at, tz),
            ),
            "",
            t.t(locale, "admin.health.section_orders"),
            t.t(
                locale,
                "admin.health.orders_paused_on"
                if snapshot.orders_paused
                else "admin.health.orders_paused_off",
            ),
            t.t(locale, "admin.health.active_bookings", count=str(snapshot.active_bookings)),
            t.t(
                locale,
                "admin.health.orders_today",
                count=str(snapshot.orders_today),
                tz=escape(tz),
            ),
            "",
            t.t(locale, "admin.health.section_db"),
        ]
        used_mb = snapshot.db_size_bytes / (1024 * 1024)
        limit_mb = max(1, snapshot.db_limit_bytes // (1024 * 1024))
        percent = used_mb / limit_mb * 100
        lines.append(
            t.t(
                locale,
                "admin.health.db_size",
                used=f"{used_mb:.1f}",
                limit=str(limit_mb),
                percent=f"{percent:.1f}",
            )
        )
        lines.append(
            t.t(
                locale,
                "admin.health.outbox_errors",
                failed=str(snapshot.outbox_failed),
                undeliverable=str(snapshot.outbox_undeliverable),
                uncertain=str(snapshot.outbox_uncertain),
            )
        )
        lines.extend(
            [
                "",
                t.t(locale, "admin.health.section_limits"),
                t.t(
                    locale,
                    "admin.health.limits_ai",
                    daily=str(self._health_config.ai_daily_request_limit),
                    rpm=str(snapshot.ai_rpm_limit),
                    timeout=str(snapshot.ai_total_timeout_ms),
                    customer_daily=str(snapshot.ai_customer_daily_limit),
                    cooldown=str(snapshot.ai_customer_cooldown_seconds),
                    alert=str(snapshot.ai_alert_window_seconds),
                ),
                "",
                t.t(locale, "admin.health.section_ai"),
                t.t(
                    locale,
                    "admin.health.ai_enabled"
                    if snapshot.ai_enabled
                    else "admin.health.ai_disabled",
                ),
                t.t(
                    locale,
                    "admin.health.chain_version",
                    version=escape(snapshot.chain_version),
                ),
            ]
        )
        if snapshot.active_providers:
            lines.append(
                t.t(
                    locale,
                    "admin.health.providers_active",
                    providers=escape(", ".join(snapshot.active_providers)),
                )
            )
        else:
            lines.append(t.t(locale, "admin.health.providers_none"))
        for item in snapshot.providers:
            provider = escape(item.provider)
            if item.configured:
                lines.append(
                    t.t(
                        locale,
                        "admin.health.provider_usage",
                        provider=provider,
                        used=str(item.requests),
                        limit=str(item.daily_limit),
                        remaining=str(item.remaining),
                        failures=str(item.failures),
                    )
                )
            else:
                lines.append(
                    t.t(
                        locale,
                        "admin.health.provider_not_configured",
                        provider=provider,
                    )
                )
        if snapshot.open_breakers:
            breakers = "; ".join(
                t.t(
                    locale,
                    "admin.health.breaker_item",
                    provider=escape(item.provider),
                    until=self._health_time(item.open_until, tz),
                    reason=escape(item.reason or "—"),
                )
                for item in snapshot.open_breakers
            )
            lines.append(t.t(locale, "admin.health.breakers_open", items=breakers))
        else:
            lines.append(t.t(locale, "admin.health.breakers_none"))
        if snapshot.recent_errors:
            lines.append(t.t(locale, "admin.health.recent_errors_title"))
            for error in snapshot.recent_errors:
                lines.append(
                    t.t(
                        locale,
                        "admin.health.error_item",
                        provider=escape(error.provider),
                        model=escape(error.model),
                        status=escape(error.status),
                        code=escape(error.error_code or "—"),
                        at=self._health_time(error.created_at, tz),
                    )
                )
        else:
            lines.append(t.t(locale, "admin.health.recent_errors_none"))
        return "\n".join(lines)

    async def _health_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
    ) -> HandlerOutcome:
        locale = admin.locale
        await self._clear_state_save(session, contact)
        service = HealthAdminService(session, self._health_config, clock=self._clock)
        try:
            snapshot = await service.snapshot(actor_admin_id=admin.admin_id)
        except HealthAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._health_error_key(exc.code))
            )
        return HandlerOutcome(
            replies=[
                Reply(
                    self._health_text(locale, snapshot),
                    admin_health_keyboard(self._t, locale),
                )
            ],
            callback_answer=CallbackAnswer(),
        )

    # ---------- База знаний: записи, переводы, активность ----------

    def _knowledge_error_key(self, code: str) -> str:
        return KNOWLEDGE_ERROR_KEYS.get(code, "error.stale_button")

    def _knowledge_card_text(self, locale: str, item: AdminKnowledgeEntry) -> str:
        entry = item.entry
        missing = item.missing_locales
        translations_value = (
            self._t.t(locale, "admin.knowledge.translations_complete")
            if not missing
            else self._t.t(
                locale,
                "admin.knowledge.translations_missing",
                locales=", ".join(missing),
            )
        )
        return "\n".join(
            [
                self._t.t(
                    locale,
                    "admin.knowledge.card_title",
                    entry=html.escape(entry.key, quote=False),
                ),
                self._t.t(
                    locale,
                    "admin.knowledge.category_line",
                    value=html.escape(entry.category, quote=False),
                ),
                self._t.t(
                    locale,
                    "admin.knowledge.sort_order_line",
                    value=str(entry.sort_order),
                ),
                self._t.t(
                    locale,
                    "admin.knowledge.status_line",
                    value=self._t.t(
                        locale,
                        "admin.knowledge.status_active"
                        if entry.is_active
                        else "admin.knowledge.status_inactive",
                    ),
                ),
                self._t.t(
                    locale,
                    "admin.knowledge.translations_line",
                    value=translations_value,
                ),
            ]
        )

    async def _knowledge_list_outcome(
        self,
        session: AsyncSession,
        admin: AdminContext,
        *,
        prefix: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = KnowledgeAdminService(session, clock=self._clock)
        try:
            items = await service.list_entries(
                actor_admin_id=admin.admin_id, locale=locale
            )
        except KnowledgeAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(
                    locale, self._knowledge_error_key(exc.code)
                )
            )
        buttons = [
            (
                f"{item.title[:60]} — {item.entry.key} "
                f"{'✓' if item.entry.is_active else '—'}",
                str(item.entry.id),
            )
            for item in items
        ]
        hint_key = (
            "admin.knowledge.list_empty" if not items else "admin.knowledge.list_hint"
        )
        text = (
            f"{self._t.t(locale, 'admin.knowledge.list_title')}\n\n"
            f"{self._t.t(locale, hint_key)}"
        )
        if prefix:
            text = f"{prefix}\n\n{text}"
        return HandlerOutcome(
            replies=[
                Reply(text, admin_knowledge_list_keyboard(self._t, locale, buttons))
            ]
        )

    async def _knowledge_entry_outcome(
        self,
        session: AsyncSession,
        admin: AdminContext,
        entry_id: uuid.UUID,
        *,
        prefix: str | None = None,
        callback_answer: CallbackAnswer | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = KnowledgeAdminService(session, clock=self._clock)
        try:
            item = await service.get_entry(
                actor_admin_id=admin.admin_id, entry_id=entry_id, locale=locale
            )
        except KnowledgeAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(
                    locale, self._knowledge_error_key(exc.code)
                )
            )
        text = self._knowledge_card_text(locale, item)
        if prefix:
            text = f"{prefix}\n\n{text}"
        return HandlerOutcome(
            replies=[
                Reply(
                    text,
                    admin_knowledge_entry_keyboard(
                        self._t, locale, entry_id=str(entry_id)
                    ),
                )
            ],
            callback_answer=callback_answer,
        )

    async def _knowledge_locale_outcome(
        self,
        session: AsyncSession,
        admin: AdminContext,
        entry_id: uuid.UUID,
        locale_code: str,
        *,
        prefix: str | None = None,
        callback_answer: CallbackAnswer | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = KnowledgeAdminService(session, clock=self._clock)
        try:
            item = await service.get_entry(
                actor_admin_id=admin.admin_id, entry_id=entry_id, locale=locale
            )
        except KnowledgeAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(
                    locale, self._knowledge_error_key(exc.code)
                )
            )
        translation = item.translations.get(locale_code)
        lines = [
            self._t.t(
                locale,
                "admin.knowledge.translation_locale_title",
                entry=html.escape(item.entry.key, quote=False),
                lang=self._language_label(locale, locale_code),
            )
        ]
        if translation is None:
            lines.extend(
                ["", self._t.t(locale, "admin.knowledge.translation_missing")]
            )
        else:
            lines.extend(
                [
                    "",
                    self._t.t(
                        locale,
                        "admin.knowledge.question_line",
                        value=html.escape(translation.question, quote=False),
                    ),
                    self._t.t(
                        locale,
                        "admin.knowledge.answer_line",
                        value=html.escape(translation.answer, quote=False),
                    ),
                ]
            )
        text = "\n".join(lines)
        if prefix:
            text = f"{prefix}\n\n{text}"
        return HandlerOutcome(
            replies=[
                Reply(
                    text,
                    admin_knowledge_locale_keyboard(
                        self._t,
                        locale,
                        entry_id=str(entry_id),
                        locale_code=locale_code,
                        exists=translation is not None,
                    ),
                )
            ],
            callback_answer=callback_answer,
        )

    async def _knowledge_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        if token == ADMIN_KNOWLEDGE_CALLBACK:
            await self._clear_state_save(session, contact)
            outcome = await self._knowledge_list_outcome(session, admin)
            return self._as_callback(outcome) if outcome.replies else outcome
        if not token.startswith(ADMIN_KNOWLEDGE_PREFIX):
            await self._clear_state_save(session, contact)
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        parts = token[len(ADMIN_KNOWLEDGE_PREFIX) :].split(":")
        kind = parts[0] if parts else ""
        service = KnowledgeAdminService(session, clock=self._clock)

        if kind == "new" and len(parts) == 1:
            await self._clear_state_save(session, contact)
            await self._save_state(
                session,
                contact,
                {"step": "knowledge_new", "field": "key"},
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "admin.knowledge.prompt_new_key"),
                        self._cancel_keyboard(locale, ADMIN_KNOWLEDGE_CALLBACK),
                    )
                ],
            )

        if kind == "v" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            entry_id = self._parse_uuid(parts[1])
            if entry_id is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            return await self._knowledge_entry_outcome(
                session, admin, entry_id, callback_answer=CallbackAnswer()
            )

        if kind == "e" and len(parts) == 3:
            await self._clear_state_save(session, contact)
            entry_id = self._parse_uuid(parts[1])
            field = KNOWLEDGE_EDIT_CODES.get(parts[2])
            if entry_id is None or field is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                await service.get_entry(
                    actor_admin_id=admin.admin_id, entry_id=entry_id, locale=locale
                )
            except KnowledgeAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._knowledge_error_key(exc.code)
                    )
                )
            await self._save_state(
                session,
                contact,
                {
                    "step": "knowledge_field",
                    "entry_id": str(entry_id),
                    "field": field,
                },
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, KNOWLEDGE_FIELD_PROMPTS[field]),
                        self._cancel_keyboard(
                            locale, f"{ADMIN_KNOWLEDGE_PREFIX}v:{entry_id}"
                        ),
                    )
                ],
            )

        if kind == "t" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            entry_id = self._parse_uuid(parts[1])
            if entry_id is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                current = await service.get_entry(
                    actor_admin_id=admin.admin_id, entry_id=entry_id, locale=locale
                )
                await service.set_active(
                    actor_admin_id=admin.admin_id,
                    entry_id=entry_id,
                    value=not current.entry.is_active,
                    locale=locale,
                    request_id=request_id,
                )
            except KnowledgeAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._knowledge_error_key(exc.code)
                    )
                )
            return await self._knowledge_entry_outcome(
                session, admin, entry_id, callback_answer=CallbackAnswer()
            )

        if kind == "del" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            entry_id = self._parse_uuid(parts[1])
            if entry_id is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                item = await service.get_entry(
                    actor_admin_id=admin.admin_id, entry_id=entry_id, locale=locale
                )
            except KnowledgeAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._knowledge_error_key(exc.code)
                    )
                )
            text = self._t.t(
                locale,
                "admin.knowledge.delete_confirm",
                entry=html.escape(item.entry.key, quote=False),
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        text,
                        admin_knowledge_delete_keyboard(
                            self._t, locale, entry_id=str(entry_id)
                        ),
                    )
                ],
            )

        if kind == "delok" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            entry_id = self._parse_uuid(parts[1])
            if entry_id is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                await service.delete_entry(
                    actor_admin_id=admin.admin_id,
                    entry_id=entry_id,
                    request_id=request_id,
                )
            except KnowledgeAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._knowledge_error_key(exc.code)
                    )
                )
            outcome = await self._knowledge_list_outcome(
                session,
                admin,
                prefix=self._t.t(locale, "admin.knowledge.deleted"),
            )
            if outcome.replies:
                outcome.callback_answer = CallbackAnswer()
                return outcome
            return HandlerOutcome(callback_answer=CallbackAnswer())

        if kind == "tr" and len(parts) == 2:
            await self._clear_state_save(session, contact)
            entry_id = self._parse_uuid(parts[1])
            if entry_id is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                item = await service.get_entry(
                    actor_admin_id=admin.admin_id, entry_id=entry_id, locale=locale
                )
            except KnowledgeAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._knowledge_error_key(exc.code)
                    )
                )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(
                            locale,
                            "admin.knowledge.translations_title",
                            entry=html.escape(item.entry.key, quote=False),
                        ),
                        admin_knowledge_translations_keyboard(
                            self._t,
                            locale,
                            entry_id=str(entry_id),
                            available=list(item.translations),
                        ),
                    )
                ],
            )

        if (
            kind == "tr"
            and len(parts) == 3
            and parts[2] in SUPPORTED_LOCALES
        ):
            await self._clear_state_save(session, contact)
            entry_id = self._parse_uuid(parts[1])
            if entry_id is None:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            return await self._knowledge_locale_outcome(
                session,
                admin,
                entry_id,
                parts[2],
                callback_answer=CallbackAnswer(),
            )

        if (
            kind == "tr"
            and len(parts) == 4
            and parts[2] in SUPPORTED_LOCALES
        ):
            await self._clear_state_save(session, contact)
            entry_id = self._parse_uuid(parts[1])
            code = parts[2]
            action = parts[3]
            if entry_id is None or (
                action not in KNOWLEDGE_TRANSLATION_FIELD_CODES and action != "fill"
            ):
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                item = await service.get_entry(
                    actor_admin_id=admin.admin_id, entry_id=entry_id, locale=locale
                )
            except KnowledgeAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._knowledge_error_key(exc.code)
                    )
                )
            cancel_callback = f"{ADMIN_KNOWLEDGE_PREFIX}tr:{entry_id}:{code}"
            lang = self._language_label(locale, code)
            if action == "fill":
                if code in item.translations:
                    return HandlerOutcome(
                        callback_answer=self._alert(locale, "error.stale_button")
                    )
                await self._save_state(
                    session,
                    contact,
                    {
                        "step": "knowledge_translation_new",
                        "entry_id": str(entry_id),
                        "locale_code": code,
                        "field": "question",
                    },
                )
                return HandlerOutcome(
                    callback_answer=CallbackAnswer(),
                    replies=[
                        Reply(
                            self._t.t(
                                locale,
                                "admin.knowledge.prompt_question",
                                lang=lang,
                            ),
                            self._cancel_keyboard(locale, cancel_callback),
                        )
                    ],
                )
            field = KNOWLEDGE_TRANSLATION_FIELD_CODES[action]
            if code not in item.translations:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            await self._save_state(
                session,
                contact,
                {
                    "step": "knowledge_translation",
                    "entry_id": str(entry_id),
                    "locale_code": code,
                    "field": field,
                },
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(
                            locale,
                            "admin.knowledge.prompt_translation",
                            field=self._t.t(
                                locale, f"admin.knowledge.field.{field}"
                            ),
                            lang=lang,
                        ),
                        self._cancel_keyboard(locale, cancel_callback),
                    )
                ],
            )

        await self._clear_state_save(session, contact)
        return HandlerOutcome(
            callback_answer=self._alert(locale, "error.stale_button")
        )

    async def _knowledge_text(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        step = state.get("step")
        if step == "knowledge_new":
            return await self._knowledge_new_text(
                session, contact, admin, state, text, request_id=request_id
            )
        if step == "knowledge_field":
            return await self._knowledge_field_text(
                session, contact, admin, state, text, request_id=request_id
            )
        if step == "knowledge_translation":
            return await self._knowledge_translation_text(
                session, contact, admin, state, text, request_id=request_id
            )
        return await self._knowledge_new_translation_text(
            session, contact, admin, state, text, request_id=request_id
        )

    async def _knowledge_new_text(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        field = state.get("field")
        service = KnowledgeAdminService(session, clock=self._clock)
        if field == "key":
            try:
                clean_key = validate_key(text)
                exists = await service.key_exists(
                    actor_admin_id=admin.admin_id, key=clean_key
                )
            except KnowledgeAdminError as exc:
                key = self._knowledge_error_key(exc.code)
                if exc.code in KNOWLEDGE_RETRYABLE:
                    return self._text_error(locale, key, ADMIN_KNOWLEDGE_CALLBACK)
                await self._clear_state_save(session, contact)
                return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
            if exists:
                return self._text_error(
                    locale, "admin.knowledge.key_exists", ADMIN_KNOWLEDGE_CALLBACK
                )
            await self._save_state(
                session,
                contact,
                {"step": "knowledge_new", "field": "category", "key": clean_key},
            )
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._t.t(locale, "admin.knowledge.prompt_new_category"),
                        self._cancel_keyboard(locale, ADMIN_KNOWLEDGE_CALLBACK),
                    )
                ]
            )
        raw_key = state.get("key")
        if not isinstance(raw_key, str):
            await self._clear_state_save(session, contact)
            return self._menu_outcome(admin)
        try:
            item = await service.create_entry(
                actor_admin_id=admin.admin_id,
                key=raw_key,
                category=text,
                request_id=request_id,
            )
        except KnowledgeAdminError as exc:
            key = self._knowledge_error_key(exc.code)
            if exc.code in {KNOWLEDGE_INVALID_TEXT, KNOWLEDGE_PRICE_TERMS}:
                return self._text_error(locale, key, ADMIN_KNOWLEDGE_CALLBACK)
            await self._clear_state_save(session, contact)
            outcome = await self._knowledge_list_outcome(
                session, admin, prefix=self._t.t(locale, key)
            )
            if outcome.replies:
                return HandlerOutcome(replies=outcome.replies)
            return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
        await self._clear_state_save(session, contact)
        outcome = await self._knowledge_entry_outcome(
            session,
            admin,
            item.entry.id,
            prefix=self._t.t(locale, "admin.knowledge.created"),
        )
        if outcome.replies:
            return HandlerOutcome(replies=outcome.replies)
        return HandlerOutcome(
            replies=[Reply(self._t.t(locale, "admin.knowledge.created"))]
        )

    async def _knowledge_field_text(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        entry_id = self._parse_uuid(state.get("entry_id"))
        field = state.get("field")
        if (
            entry_id is None
            or not isinstance(field, str)
            or field not in KNOWLEDGE_FIELD_PROMPTS
        ):
            await self._clear_state_save(session, contact)
            return self._menu_outcome(admin)
        service = KnowledgeAdminService(session, clock=self._clock)
        try:
            await service.update_field(
                actor_admin_id=admin.admin_id,
                entry_id=entry_id,
                field=field,
                raw=text,
                locale=locale,
                request_id=request_id,
            )
        except KnowledgeAdminError as exc:
            key = self._knowledge_error_key(exc.code)
            if exc.code in KNOWLEDGE_RETRYABLE:
                return self._text_error(
                    locale, key, f"{ADMIN_KNOWLEDGE_PREFIX}v:{entry_id}"
                )
            await self._clear_state_save(session, contact)
            outcome = await self._knowledge_entry_outcome(
                session, admin, entry_id, prefix=self._t.t(locale, key)
            )
            if outcome.replies:
                return HandlerOutcome(replies=outcome.replies)
            return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
        await self._clear_state_save(session, contact)
        outcome = await self._knowledge_entry_outcome(
            session,
            admin,
            entry_id,
            prefix=self._t.t(locale, "admin.knowledge.saved"),
        )
        if outcome.replies:
            return HandlerOutcome(replies=outcome.replies)
        return HandlerOutcome(
            replies=[Reply(self._t.t(locale, "error.stale_button"))]
        )

    async def _knowledge_translation_text(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        entry_id = self._parse_uuid(state.get("entry_id"))
        code = state.get("locale_code")
        field = state.get("field")
        if (
            entry_id is None
            or not isinstance(code, str)
            or code not in SUPPORTED_LOCALES
            or not isinstance(field, str)
            or field not in KNOWLEDGE_TRANSLATION_FIELD_CODES.values()
        ):
            await self._clear_state_save(session, contact)
            return self._menu_outcome(admin)
        service = KnowledgeAdminService(session, clock=self._clock)
        try:
            await service.set_translation_field(
                actor_admin_id=admin.admin_id,
                entry_id=entry_id,
                locale_code=code,
                field=field,
                raw=text,
                locale=locale,
                request_id=request_id,
            )
        except KnowledgeAdminError as exc:
            key = self._knowledge_error_key(exc.code)
            if exc.code in KNOWLEDGE_RETRYABLE:
                return self._text_error(
                    locale, key, f"{ADMIN_KNOWLEDGE_PREFIX}tr:{entry_id}:{code}"
                )
            await self._clear_state_save(session, contact)
            outcome = await self._knowledge_locale_outcome(
                session, admin, entry_id, code, prefix=self._t.t(locale, key)
            )
            if outcome.replies:
                return HandlerOutcome(replies=outcome.replies)
            return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
        await self._clear_state_save(session, contact)
        outcome = await self._knowledge_locale_outcome(
            session,
            admin,
            entry_id,
            code,
            prefix=self._t.t(locale, "admin.knowledge.saved"),
        )
        if outcome.replies:
            return HandlerOutcome(replies=outcome.replies)
        return HandlerOutcome(
            replies=[Reply(self._t.t(locale, "error.stale_button"))]
        )

    async def _knowledge_new_translation_text(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        entry_id = self._parse_uuid(state.get("entry_id"))
        code = state.get("locale_code")
        field = state.get("field")
        if (
            entry_id is None
            or not isinstance(code, str)
            or code not in SUPPORTED_LOCALES
            or field not in {"question", "answer"}
        ):
            await self._clear_state_save(session, contact)
            return self._menu_outcome(admin)
        cancel = f"{ADMIN_KNOWLEDGE_PREFIX}tr:{entry_id}:{code}"
        lang = self._language_label(locale, code)
        if field == "question":
            try:
                question = validate_translation_text("question", text)
            except KnowledgeAdminError as exc:
                key = self._knowledge_error_key(exc.code)
                if exc.code in {KNOWLEDGE_INVALID_TEXT, KNOWLEDGE_PRICE_TERMS}:
                    return self._text_error(locale, key, cancel)
                await self._clear_state_save(session, contact)
                return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
            await self._save_state(
                session,
                contact,
                {
                    "step": "knowledge_translation_new",
                    "entry_id": str(entry_id),
                    "locale_code": code,
                    "field": "answer",
                    "question": question,
                },
            )
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._t.t(locale, "admin.knowledge.prompt_answer", lang=lang),
                        self._cancel_keyboard(locale, cancel),
                    )
                ]
            )
        question = state.get("question")
        if not isinstance(question, str) or not question:
            await self._clear_state_save(session, contact)
            return self._menu_outcome(admin)
        service = KnowledgeAdminService(session, clock=self._clock)
        try:
            await service.create_translation(
                actor_admin_id=admin.admin_id,
                entry_id=entry_id,
                locale_code=code,
                question=question,
                answer=text,
                locale=locale,
                request_id=request_id,
            )
        except KnowledgeAdminError as exc:
            key = self._knowledge_error_key(exc.code)
            if exc.code in {KNOWLEDGE_INVALID_TEXT, KNOWLEDGE_PRICE_TERMS}:
                return self._text_error(locale, key, cancel)
            await self._clear_state_save(session, contact)
            outcome = await self._knowledge_locale_outcome(
                session, admin, entry_id, code, prefix=self._t.t(locale, key)
            )
            if outcome.replies:
                return HandlerOutcome(replies=outcome.replies)
            return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
        await self._clear_state_save(session, contact)
        outcome = await self._knowledge_locale_outcome(
            session,
            admin,
            entry_id,
            code,
            prefix=self._t.t(locale, "admin.knowledge.saved"),
        )
        if outcome.replies:
            return HandlerOutcome(replies=outcome.replies)
        return HandlerOutcome(
            replies=[Reply(self._t.t(locale, "error.stale_button"))]
        )

    # ---------- Заказы: карточка, действия, токены ----------

    def _order_error_key(self, code: str) -> str:
        return ORDER_ERROR_KEYS.get(code, "error.stale_button")

    @staticmethod
    def _payload_version(raw: Any) -> int | None:
        if isinstance(raw, bool) or not isinstance(raw, int):
            return None
        return raw

    @staticmethod
    def _clean_reason(text: str) -> str | None:
        try:
            return validate_reason(text)
        except OrderAdminError:
            return None

    async def _reset_client_flow(
        self, session: AsyncSession, conversation_id: uuid.UUID
    ) -> None:
        """Завершённый администратором заказ возвращает клиента в обычное меню."""
        await ConversationRepository(session).save_flow(
            conversation_id,
            flow_state=FlowState.IDLE,
            context={},
            now=self._now(),
        )

    async def _order_card_outcome(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        order_id: uuid.UUID,
        *,
        prefix: str | None = None,
        callback_answer: CallbackAnswer | None = None,
    ) -> HandlerOutcome:
        service = OrderAdminService(session, clock=self._clock)
        try:
            card = await service.get_card(
                actor_admin_id=admin.admin_id, order_id=order_id
            )
        except OrderAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(
                    admin.locale, self._order_error_key(exc.code)
                )
            )
        text, keyboard = await render_admin_card(
            session,
            self._t,
            card=card,
            actor_admin_id=admin.admin_id,
            role_code=admin.role_code,
            locale=admin.locale,
            conversation_id=contact.conversation_id,
            customer_id=contact.customer_id,
            now=self._now(),
            prefix=prefix,
        )
        return HandlerOutcome(
            replies=[Reply(text, keyboard)], callback_answer=callback_answer
        )

    async def _orders_list_outcome(
        self, session: AsyncSession, admin: AdminContext
    ) -> HandlerOutcome:
        locale = admin.locale
        service = OrderAdminService(session, clock=self._clock)
        try:
            orders = await service.list_orders(actor_admin_id=admin.admin_id)
        except OrderAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._order_error_key(exc.code))
            )
        buttons = [
            (
                f"{order.public_number} — "
                f"{self._t.t(locale, f'order.status.{order.status.value}')}",
                f"adm:order:view:{order.id}",
            )
            for order in orders
        ]
        title_key = "admin.order.list_title" if orders else "admin.order.list_empty"
        return HandlerOutcome(
            replies=[
                Reply(
                    self._t.t(locale, title_key),
                    admin_orders_list_keyboard(self._t, locale, buttons),
                )
            ]
        )

    async def _orders_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        if token == ORDERS_LIST_CALLBACK:
            await self._clear_state_save(session, contact)
            return self._as_callback(await self._orders_list_outcome(session, admin))
        parts = token.split(":")
        if len(parts) < 4 or parts[0] != "adm" or parts[1] != "order":
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        action = parts[2]
        order_id = self._parse_uuid(parts[3])
        if order_id is None:
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        expected_len = 5 if action == "setff" else 4
        if action not in {
            "view",
            "quote",
            "delivery",
            "setff",
            "note",
            "assign",
        } or len(parts) != expected_len:
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        perms = permissions_for(admin.role_code)
        if (
            action in {"quote", "delivery", "setff"}
            and Permission.ORDERS_OVERRIDE_DELIVERY not in perms
        ):
            return HandlerOutcome(
                callback_answer=self._alert(locale, "admin.access_denied")
            )
        if action == "assign" and Permission.ORDERS_ASSIGN not in perms:
            return HandlerOutcome(
                callback_answer=self._alert(locale, "admin.access_denied")
            )
        if action == "view":
            await self._clear_state_save(session, contact)
            return await self._order_card_outcome(
                session, contact, admin, order_id, callback_answer=CallbackAnswer()
            )
        await self._clear_state_save(session, contact)
        service = OrderAdminService(session, clock=self._clock)
        try:
            card = await service.get_card(
                actor_admin_id=admin.admin_id, order_id=order_id
            )
        except OrderAdminError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._order_error_key(exc.code))
            )
        order = card.order
        view_callback = f"adm:order:view:{order.id}"
        if action == "note":
            await self._save_state(
                session, contact, {"step": "note", "order_id": str(order.id)}
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "admin.order.note_prompt"),
                        self._cancel_keyboard(locale, view_callback),
                    )
                ],
            )
        if action == "assign":
            if order.status not in TAKEOVER_STATUSES:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
            try:
                candidates = await service.list_assignees(
                    actor_admin_id=admin.admin_id
                )
            except OrderAdminError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._order_error_key(exc.code)
                    )
                )
            # Себя и текущего исполнителя не предлагаем: «взять себе» —
            # кнопка «Взять в работу», а переназначить тому же некого.
            options = [
                candidate
                for candidate in candidates
                if candidate.admin_id != admin.admin_id
                and candidate.admin_id != order.assigned_admin_id
            ]
            if not options:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.order.assign_empty")
                )
            text, keyboard = await render_assign_picker(
                session,
                self._t,
                card=card,
                locale=locale,
                options=options,
                conversation_id=contact.conversation_id,
                customer_id=contact.customer_id,
                now=self._now(),
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[Reply(text, keyboard)],
            )
        if order.status is not OrderStatus.PENDING_ADMIN_APPROVAL:
            # После отправки финальных условий изменение — только через «Пересмотреть».
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        if action in {"quote", "delivery"} and (
            order.fulfillment_type is not FulfillmentType.DELIVERY
        ):
            key = (
                "error.stale_button"
                if action == "quote"
                else "admin.order.delivery_requires_location"
            )
            return HandlerOutcome(callback_answer=self._alert(locale, key))
        if action == "quote":
            await self._save_state(
                session,
                contact,
                {
                    "step": "delivery_fee",
                    "order_id": str(order.id),
                    "version": order.version,
                },
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "admin.order.fee_prompt"),
                        self._cancel_keyboard(locale, view_callback),
                    )
                ],
            )
        if action == "delivery":
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "admin.order.change_delivery_title"),
                        admin_order_delivery_keyboard(
                            self._t, locale, order_id=str(order.id)
                        ),
                    )
                ],
            )
        # setff: adm:order:setff:{order_id}:{nasr|outside|pickup}
        target = DELIVERY_TARGET_BY_SHORT.get(parts[4])
        if target is None or target not in DELIVERY_TARGETS:
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        if target == "pickup":
            if order.fulfillment_type is FulfillmentType.PICKUP:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, "admin.order.nothing_to_change"
                    )
                )
        elif order.fulfillment_type is FulfillmentType.PICKUP:
            return HandlerOutcome(
                callback_answer=self._alert(
                    locale, "admin.order.delivery_requires_location"
                )
            )
        elif card.zone_code == target:
            return HandlerOutcome(
                callback_answer=self._alert(locale, "admin.order.nothing_to_change")
            )
        await self._save_state(
            session,
            contact,
            {
                "step": "delivery_change_reason",
                "order_id": str(order.id),
                "version": order.version,
                "target": target,
            },
        )
        return HandlerOutcome(
            callback_answer=CallbackAnswer(),
            replies=[
                Reply(
                    self._t.t(locale, "admin.order.change_delivery_reason_prompt"),
                    self._cancel_keyboard(locale, view_callback),
                )
            ],
        )

    async def _order_text(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        order_id = self._parse_uuid(state.get("order_id"))
        if order_id is None:
            await self._clear_state_save(session, contact)
            return self._menu_outcome(admin)
        step = state.get("step")
        expected_version = self._payload_version(state.get("version"))
        view_callback = f"adm:order:view:{order_id}"
        service = OrderAdminService(session, clock=self._clock)

        if step == "delivery_fee":
            try:
                fee = parse_delivery_fee(text)
            except OrderAdminError:
                return self._text_error(
                    locale, "admin.order.invalid_fee", view_callback
                )
            await self._save_state(
                session,
                contact,
                {
                    "step": "delivery_reason",
                    "order_id": str(order_id),
                    "version": expected_version,
                    "fee": f"{fee:.2f}",
                },
            )
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._t.t(locale, "admin.order.fee_reason_prompt"),
                        self._cancel_keyboard(locale, view_callback),
                    )
                ]
            )

        if step == "delivery_reason":
            clean_reason = self._clean_reason(text)
            if clean_reason is None:
                return self._text_error(
                    locale, "admin.order.invalid_reason", view_callback
                )
            raw_fee = state.get("fee")
            try:
                fee = parse_delivery_fee(str(raw_fee))
            except OrderAdminError:
                await self._clear_state_save(session, contact)
                return HandlerOutcome(
                    replies=[Reply(self._t.t(locale, "admin.order.invalid_fee"))]
                )
            try:
                await service.set_delivery_quote(
                    actor_admin_id=admin.admin_id,
                    order_id=order_id,
                    fee=fee,
                    reason=clean_reason,
                    expected_version=expected_version,
                    request_id=request_id,
                )
            except OrderAdminError as exc:
                return await self._order_text_failure(
                    session, contact, admin, order_id, exc.code
                )
            await self._clear_state_save(session, contact)
            return await self._order_card_outcome(session, contact, admin, order_id)

        if step == "delivery_change_reason":
            clean_reason = self._clean_reason(text)
            if clean_reason is None:
                return self._text_error(
                    locale, "admin.order.invalid_reason", view_callback
                )
            target = state.get("target")
            if not isinstance(target, str) or target not in DELIVERY_TARGETS:
                await self._clear_state_save(session, contact)
                return HandlerOutcome(
                    replies=[Reply(self._t.t(locale, "error.stale_button"))]
                )
            try:
                await service.change_delivery(
                    actor_admin_id=admin.admin_id,
                    order_id=order_id,
                    target=target,
                    reason=clean_reason,
                    expected_version=expected_version,
                    request_id=request_id,
                )
            except OrderAdminError as exc:
                return await self._order_text_failure(
                    session, contact, admin, order_id, exc.code
                )
            await self._clear_state_save(session, contact)
            return await self._order_card_outcome(session, contact, admin, order_id)

        if step in {"reject_reason", "refund_reason", "cancel_reason"}:
            clean_reason = self._clean_reason(text)
            if clean_reason is None:
                return self._text_error(
                    locale, "admin.order.invalid_reason", view_callback
                )
            outbox_keys: list[str] = []
            try:
                if step == "reject_reason":
                    order = await service.reject(
                        actor_admin_id=admin.admin_id,
                        order_id=order_id,
                        reason=clean_reason,
                        expected_version=expected_version,
                        request_id=request_id,
                    )
                elif step == "cancel_reason":
                    order = await service.cancel(
                        actor_admin_id=admin.admin_id,
                        order_id=order_id,
                        reason=clean_reason,
                        expected_version=expected_version,
                        request_id=request_id,
                    )
                else:
                    order = await service.refund(
                        actor_admin_id=admin.admin_id,
                        order_id=order_id,
                        reason=clean_reason,
                        expected_version=expected_version,
                        request_id=request_id,
                    )
            except OrderAdminError as exc:
                return await self._order_text_failure(
                    session, contact, admin, order_id, exc.code
                )
            await self._clear_state_save(session, contact)
            if step in {"reject_reason", "cancel_reason"}:
                await self._reset_client_flow(session, order.conversation_id)
            if step == "reject_reason":
                outbox_keys = await notify_client_rejected(
                    session, self._t, order=order, reason=clean_reason
                )
            elif step == "cancel_reason":
                outbox_keys = await notify_client_cancelled(
                    session, self._t, order=order, reason=clean_reason
                )
            outcome = await self._order_card_outcome(
                session, contact, admin, order_id
            )
            outcome.outbox_keys.extend(outbox_keys)
            return outcome

        # note
        try:
            body = validate_note(text)
        except OrderAdminError:
            return self._text_error(
                locale, "admin.order.invalid_note", view_callback
            )
        try:
            await service.add_note(
                actor_admin_id=admin.admin_id,
                order_id=order_id,
                body=body,
                request_id=request_id,
            )
        except OrderAdminError as exc:
            return await self._order_text_failure(
                session, contact, admin, order_id, exc.code
            )
        await self._clear_state_save(session, contact)
        return await self._order_card_outcome(session, contact, admin, order_id)

    async def _order_text_failure(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        order_id: uuid.UUID,
        code: str,
    ) -> HandlerOutcome:
        locale = admin.locale
        await self._clear_state_save(session, contact)
        key = self._order_error_key(code)
        outcome = await self._order_card_outcome(
            session, contact, admin, order_id, prefix=self._t.t(locale, key)
        )
        if outcome.replies:
            return outcome
        return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])

    async def _order_prompt(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        order_id: uuid.UUID,
        action: str,
        expected_version: int | None,
    ) -> HandlerOutcome:
        locale = admin.locale
        step, prompt_key, permission = ORDER_PROMPT_STEPS[action]
        if permission not in permissions_for(admin.role_code):
            return HandlerOutcome(
                callback_answer=self._alert(locale, "admin.access_denied")
            )
        service = OrderAdminService(session, clock=self._clock)
        try:
            card = await service.get_card(
                actor_admin_id=admin.admin_id, order_id=order_id
            )
        except OrderAdminError as exc:
            await self._clear_state_save(session, contact)
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._order_error_key(exc.code))
            )
        order = card.order
        if expected_version is not None and order.version != expected_version:
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        if action == "order.refund":
            if order.payment_status is not PaymentStatus.PAID:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "admin.order.not_paid")
                )
        elif action == "order.reject":
            if order.status is not OrderStatus.PENDING_ADMIN_APPROVAL:
                return HandlerOutcome(
                    callback_answer=self._alert(locale, "error.stale_button")
                )
        elif order.status not in ORDER_CANCELLABLE:
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        await self._save_state(
            session,
            contact,
            {
                "step": step,
                "order_id": str(order_id),
                "version": expected_version,
            },
        )
        return HandlerOutcome(
            callback_answer=CallbackAnswer(),
            replies=[
                Reply(
                    self._t.t(locale, prompt_key),
                    self._cancel_keyboard(locale, f"adm:order:view:{order_id}"),
                )
            ],
        )

    async def handle_token(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        """Одноразовый токен критичного действия из карточки заказа."""
        assert contact.admin is not None  # noqa: S101 - проверено вызывающим
        admin = contact.admin
        locale = admin.locale
        consumed = await CallbackTokenRepository(session).consume(
            token,
            customer_id=contact.customer_id,
            conversation_id=contact.conversation_id,
            now=self._now(),
        )
        if (
            consumed is None
            or consumed.action not in ADMIN_ORDER_ACTIONS
        ):
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        payload = consumed.payload
        order_id = self._parse_uuid(payload.get("order_id"))
        if order_id is None:
            await self._clear_state_save(session, contact)
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        expected_version = self._payload_version(payload.get("version"))
        action = consumed.action
        if action in ORDER_PROMPT_STEPS:
            return await self._order_prompt(
                session, contact, admin, order_id, action, expected_version
            )
        service = OrderAdminService(session, clock=self._clock)
        outbox_keys: list[str] = []
        toast: str | None = None
        try:
            if action == "order.approve":
                order = await service.approve(
                    actor_admin_id=admin.admin_id,
                    order_id=order_id,
                    expected_version=expected_version,
                    request_id=request_id,
                )
                outbox_keys = await notify_client_final_terms(
                    session, self._t, order=order, now=self._now()
                )
            elif action == "order.revise":
                order = await service.revise(
                    actor_admin_id=admin.admin_id,
                    order_id=order_id,
                    expected_version=expected_version,
                    request_id=request_id,
                )
                outbox_keys = await notify_client_terms_updated(
                    session, self._t, order=order
                )
            elif action == "order.takeover":
                await service.take_order(
                    actor_admin_id=admin.admin_id,
                    order_id=order_id,
                    expected_version=expected_version,
                    request_id=request_id,
                )
            elif action == "order.assign":
                assignee_id = self._parse_uuid(payload.get("assignee_admin_id"))
                if assignee_id is None:
                    raise OrderAdminError(ORDER_STALE)
                assignment = await service.assign_order(
                    actor_admin_id=admin.admin_id,
                    order_id=order_id,
                    assignee_admin_id=assignee_id,
                    expected_version=expected_version,
                    request_id=request_id,
                )
                order = assignment.order
                if assignment.changed and assignment.assignee.id != admin.admin_id:
                    outbox_keys = await notify_admin_assigned(
                        session,
                        self._t,
                        order=order,
                        assignee=assignment.assignee,
                        role_code=assignment.role_code,
                        bot_id=event.bot_id,
                        now=self._now(),
                    )
                toast = self._t.t(
                    locale,
                    "admin.order.assigned_done",
                    name=assignment.assignee.display_name,
                )
            elif action == "order.mark_paid":
                await service.mark_paid(
                    actor_admin_id=admin.admin_id,
                    order_id=order_id,
                    expected_version=expected_version,
                    request_id=request_id,
                )
            elif action == "order.advance":
                target = payload.get("target")
                if not isinstance(target, str):
                    raise OrderAdminError(ORDER_STALE)
                order = await service.advance_status(
                    actor_admin_id=admin.admin_id,
                    order_id=order_id,
                    target=target,
                    expected_version=expected_version,
                    request_id=request_id,
                )
                outbox_keys = await notify_client_status_changed(
                    session, self._t, order=order
                )
            else:
                raise OrderAdminError(ORDER_STALE)
        except OrderAdminError as exc:
            await self._clear_state_save(session, contact)
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._order_error_key(exc.code))
            )
        await self._clear_state_save(session, contact)
        outcome = await self._order_card_outcome(
            session,
            contact,
            admin,
            order_id,
            callback_answer=(
                CallbackAnswer(text=toast) if toast is not None else CallbackAnswer()
            ),
        )
        outcome.outbox_keys.extend(outbox_keys)
        return outcome

    # ---------- Поддержка: тикеты и relay-ответы ----------

    def _ticket_error_key(self, code: str) -> str:
        return SUPPORT_ERROR_KEYS.get(code, "error.stale_button")

    async def _ticket_list_outcome(
        self,
        session: AsyncSession,
        admin: AdminContext,
        *,
        callback_answer: CallbackAnswer | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = SupportService(session, clock=self._clock)
        try:
            rows = await service.list_tickets(actor_admin_id=admin.admin_id)
        except SupportError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._ticket_error_key(exc.code))
            )
        buttons = [
            (
                f"{row.ticket.public_number} — "
                f"{self._t.t(locale, f'admin.tickets.status.{row.ticket.status.value}')}",
                f"adm:ticket:view:{row.ticket.id}",
            )
            for row in rows
        ]
        title_key = "admin.tickets.list_title" if rows else "admin.tickets.empty"
        return HandlerOutcome(
            replies=[
                Reply(
                    self._t.t(locale, title_key),
                    admin_tickets_list_keyboard(self._t, locale, buttons),
                )
            ],
            callback_answer=callback_answer,
        )

    async def _ticket_card_outcome(
        self,
        session: AsyncSession,
        admin: AdminContext,
        ticket_id: uuid.UUID,
        *,
        prefix: str | None = None,
        callback_answer: CallbackAnswer | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = SupportService(session, clock=self._clock)
        try:
            card = await service.get_card(
                actor_admin_id=admin.admin_id, ticket_id=ticket_id
            )
        except SupportError as exc:
            return HandlerOutcome(
                callback_answer=self._alert(locale, self._ticket_error_key(exc.code))
            )
        text = build_ticket_card_text(self._t, locale, card)
        if prefix:
            text = f"{prefix}\n\n{text}"
        ticket = card.ticket
        conversation = card.conversation
        perms = permissions_for(admin.role_code)
        is_open = ticket.status is not SupportTicketStatus.CLOSED
        is_human = conversation.handling_mode is HandlingMode.HUMAN
        assigned = ticket.assigned_admin_id
        mine = assigned is None or assigned == admin.admin_id
        supervisor = Permission.ORDERS_VIEW_ALL in perms
        keyboard = admin_ticket_keyboard(
            self._t,
            locale,
            ticket_id=str(ticket.id),
            can_reply=is_open and is_human and mine,
            can_take=is_open and assigned is None,
            can_return_bot=is_open and is_human and (mine or supervisor),
            can_close=is_open,
        )
        return HandlerOutcome(
            replies=[Reply(text, keyboard)], callback_answer=callback_answer
        )

    async def _tickets_callback(
        self,
        session: AsyncSession,
        contact: ContactContext,
        admin: AdminContext,
        token: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        service = SupportService(session, clock=self._clock)
        if token == TICKETS_LIST_CALLBACK:
            await self._clear_state_save(session, contact)
            return await self._ticket_list_outcome(
                session, admin, callback_answer=CallbackAnswer()
            )
        parts = token.split(":")
        if len(parts) < 3 or parts[0] != "adm" or parts[1] != "ticket":
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        action = parts[2]
        if action == "cancel_reply":
            state = self._state(contact)
            ticket_id = self._parse_uuid(state.get("ticket_id"))
            await self._clear_state_save(session, contact)
            try:
                await service.cancel_reply_session(actor_admin_id=admin.admin_id)
            except SupportError as exc:
                return HandlerOutcome(
                    callback_answer=self._alert(
                        locale, self._ticket_error_key(exc.code)
                    )
                )
            cancelled = self._t.t(locale, "admin.tickets.reply_cancelled")
            if ticket_id is None:
                return await self._ticket_list_outcome(
                    session,
                    admin,
                    callback_answer=CallbackAnswer(
                        text=cancelled, show_alert=True
                    ),
                )
            return await self._ticket_card_outcome(
                session,
                admin,
                ticket_id,
                prefix=cancelled,
                callback_answer=CallbackAnswer(text=cancelled),
            )
        if len(parts) != 4 or action not in {
            "view",
            "reply",
            "reply_force",
            "takeover",
            "bot",
            "close",
        }:
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        ticket_id = self._parse_uuid(parts[3])
        if ticket_id is None:
            return HandlerOutcome(
                callback_answer=self._alert(locale, "error.stale_button")
            )
        if action == "view":
            await self._clear_state_save(session, contact)
            return await self._ticket_card_outcome(
                session, admin, ticket_id, callback_answer=CallbackAnswer()
            )
        if action in {"reply", "reply_force"}:
            # Состояние формы убираем, не трогая активную сессию ответа:
            # конфликт с другой сессией должен требовать подтверждения.
            await self._pop_state_save(session, contact)
            try:
                if action == "reply":
                    conflict = await service.get_pending_conflict(
                        actor_admin_id=admin.admin_id, ticket_id=ticket_id
                    )
                    if conflict is not None:
                        text = self._t.t(
                            locale,
                            "admin.tickets.reply_conflict",
                            number=html.escape(conflict.ticket_number, quote=False),
                        )
                        keyboard = admin_options_keyboard(
                            self._t,
                            locale,
                            options=[
                                (
                                    self._t.t(locale, "admin.tickets.reply_replace"),
                                    f"adm:ticket:reply_force:{ticket_id}",
                                )
                            ],
                            cancel_callback=f"adm:ticket:view:{ticket_id}",
                        )
                        return HandlerOutcome(
                            callback_answer=CallbackAnswer(),
                            replies=[Reply(text, keyboard)],
                        )
                await service.start_reply_session(
                    actor_admin_id=admin.admin_id,
                    ticket_id=ticket_id,
                    force=action == "reply_force",
                )
                card = await service.get_card(
                    actor_admin_id=admin.admin_id, ticket_id=ticket_id
                )
            except SupportError as exc:
                key = self._ticket_error_key(exc.code)
                return await self._ticket_action_failure(
                    session, admin, ticket_id, key
                )
            await self._save_state(
                session,
                contact,
                {
                    "step": "ticket_reply",
                    "ticket_id": str(ticket_id),
                    "admin_id": str(admin.admin_id),
                },
            )
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(
                            locale,
                            "admin.tickets.reply_prompt",
                            number=html.escape(card.ticket.public_number, quote=False),
                        ),
                        self._cancel_keyboard(locale, "adm:ticket:cancel_reply"),
                    )
                ],
            )
        await self._clear_state_save(session, contact)
        number = html.escape(parts[3], quote=False)
        try:
            if action == "takeover":
                ticket = await service.take_dialog(
                    actor_admin_id=admin.admin_id,
                    ticket_id=ticket_id,
                    request_id=request_id,
                )
                number = html.escape(ticket.public_number, quote=False)
                message = self._t.t(locale, "admin.tickets.taken", number=number)
            elif action == "bot":
                ticket = await service.return_to_bot(
                    actor_admin_id=admin.admin_id,
                    ticket_id=ticket_id,
                    request_id=request_id,
                )
                number = html.escape(ticket.public_number, quote=False)
                message = self._t.t(locale, "admin.tickets.returned_bot", number=number)
            else:
                ticket = await service.close_ticket(
                    actor_admin_id=admin.admin_id,
                    ticket_id=ticket_id,
                    request_id=request_id,
                )
                number = html.escape(ticket.public_number, quote=False)
                message = self._t.t(locale, "admin.tickets.closed_done", number=number)
        except SupportError as exc:
            return await self._ticket_action_failure(
                session, admin, ticket_id, self._ticket_error_key(exc.code)
            )
        return await self._ticket_card_outcome(
            session,
            admin,
            ticket_id,
            callback_answer=CallbackAnswer(text=message),
        )

    async def _ticket_action_failure(
        self,
        session: AsyncSession,
        admin: AdminContext,
        ticket_id: uuid.UUID,
        key: str,
    ) -> HandlerOutcome:
        """Показать актуальную карточку и alert об ошибке действия."""
        outcome = await self._ticket_card_outcome(
            session,
            admin,
            ticket_id,
            callback_answer=self._alert(admin.locale, key),
        )
        if outcome.replies:
            return outcome
        return HandlerOutcome(callback_answer=self._alert(admin.locale, key))

    async def _ticket_reply_text(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        admin: AdminContext,
        state: dict[str, Any],
        text: str,
        *,
        request_id: str | None = None,
    ) -> HandlerOutcome:
        locale = admin.locale
        ticket_id = self._parse_uuid(state.get("ticket_id"))
        if ticket_id is None:
            await self._clear_state_save(session, contact)
            return self._menu_outcome(admin)
        service = SupportService(session, clock=self._clock)
        dedup_seed = (
            str(event.external_message_id)
            if event.external_message_id is not None
            else (request_id or "manual")
        )
        try:
            sent = await service.send_reply(
                actor_admin_id=admin.admin_id,
                ticket_id=ticket_id,
                text=text,
                dedup_seed=dedup_seed,
                request_id=request_id,
            )
        except SupportError as exc:
            key = self._ticket_error_key(exc.code)
            if exc.code == TICKET_REPLY_INVALID:
                # Сессия ответа ещё активна: можно сразу прислать другой текст.
                return HandlerOutcome(
                    replies=[
                        Reply(
                            self._t.t(locale, key),
                            self._cancel_keyboard(locale, "adm:ticket:cancel_reply"),
                        )
                    ]
                )
            await self._clear_state_save(session, contact)
            outcome = await self._ticket_card_outcome(
                session, admin, ticket_id, prefix=self._t.t(locale, key)
            )
            if outcome.replies:
                return outcome
            return HandlerOutcome(replies=[Reply(self._t.t(locale, key))])
        await self._clear_state_save(session, contact)
        outcome = await self._ticket_card_outcome(session, admin, ticket_id)
        number = html.escape(sent.ticket.public_number, quote=False)
        outcome.outbox_keys.append(sent.outbox_key)
        outcome.delivery_followups.append(
            DeliveryFollowUp(
                trigger_key=sent.outbox_key,
                conversation_id=contact.conversation_id,
                dedup_key=(
                    f"support:reply-result:{sent.message.id}:{admin.admin_id}"
                ),
                sent_text=self._t.t(
                    locale, "admin.tickets.reply_sent", number=number
                ),
                undeliverable_text=self._t.t(
                    locale, "admin.tickets.reply_undeliverable", number=number
                ),
                failed_text=self._t.t(
                    locale, "admin.tickets.reply_failed", number=number
                ),
                conversation_message_id=sent.message.id,
            )
        )
        return outcome

    async def _list_outcome(
        self, session: AsyncSession, admin: AdminContext
    ) -> HandlerOutcome:
        locale = admin.locale
        rows = await AdminUserRepository(session).list_with_roles()
        buttons: list[tuple[dict[str, str], str]] = []
        for user, role in rows:
            label = f"{user.display_name} — {self._role_label(locale, role.code)}"
            if not user.is_active:
                label += f" ({self._t.t(locale, 'admin.admins.status_inactive')})"
            buttons.append(
                ({"text": label}, f"adm:admins:view:{user.id}")
            )
        return HandlerOutcome(
            replies=[
                Reply(
                    self._t.t(locale, "admin.admins.list_title"),
                    admin_admins_list_keyboard(self._t, locale, buttons),
                )
            ]
        )

    async def _load_record(
        self, session: AsyncSession, admin_id: uuid.UUID
    ) -> AdminRecord | None:
        row = await AdminUserRepository(session).get_with_role(admin_id)
        if row is None:
            return None
        return AdminRecord(user=row[0], role_code=row[1].code)

    @staticmethod
    def _parse_uuid(raw: Any) -> uuid.UUID | None:
        if not raw:
            return None
        try:
            return uuid.UUID(str(raw))
        except (TypeError, ValueError):
            return None
