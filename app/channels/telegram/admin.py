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
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.channels.base import InboundEvent
from app.channels.telegram.keyboards import (
    ADMIN_ADMINS_LIST,
    ADMIN_MENU_BACK,
    LANGUAGE_BUTTON_ORDER,
    LANGUAGE_FLAGS,
    ORDER_CALLBACK_PREFIX,
    ORDERS_LIST_CALLBACK,
    admin_admin_detail_keyboard,
    admin_admins_list_keyboard,
    admin_menu_keyboard,
    admin_options_keyboard,
    admin_order_delivery_keyboard,
    admin_orders_list_keyboard,
)
from app.channels.telegram.order_cards import (
    DELIVERY_TARGET_BY_SHORT,
    notify_client_cancelled,
    notify_client_final_terms,
    notify_client_rejected,
    notify_client_status_changed,
    notify_client_terms_updated,
    render_admin_card,
)
from app.channels.telegram.types import (
    AdminContext,
    CallbackAnswer,
    ContactContext,
    HandlerOutcome,
    Reply,
)
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.callback_tokens import CallbackTokenRepository
from app.db.repositories.conversations import ConversationRepository
from app.domain.admins.permissions import Permission, permissions_for
from app.domain.common.timeutils import utc_now
from app.domain.conversations.states import FlowState
from app.domain.ordering.statuses import FulfillmentType, OrderStatus, PaymentStatus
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
from app.services.order_admin import (
    ORDER_ALREADY_PAID,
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
    OrderAdminError,
    OrderAdminService,
    parse_delivery_fee,
    validate_note,
    validate_reason,
)

ADMIN_STATE_KEY = "admin_state"
ADMIN_ORDER_ACTIONS: frozenset[str] = frozenset(
    {
        "order.approve",
        "order.reject",
        "order.revise",
        "order.takeover",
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
    ("adm:health", "admin.health", frozenset({Permission.SETTINGS_MANAGE})),
)
SECTION_REQUIREMENTS: dict[str, frozenset[Permission]] = {
    callback: required for callback, _key, required in ADMIN_SECTIONS
}
# Управление администраторами — отдельная кнопка только с правом admins.manage.
ADMINS_SECTION_CALLBACK = "adm:admins:list"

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


class AdminHandler:
    def __init__(self, translator: Translator, *, clock=utc_now) -> None:
        self._t = translator
        self._clock = clock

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

    async def _clear_state_save(
        self, session: AsyncSession, contact: ContactContext
    ) -> None:
        context = self._copy_context(contact)
        if ADMIN_STATE_KEY not in context:
            return
        context.pop(ADMIN_STATE_KEY, None)
        await self._save_context(session, contact, context)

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

        if step in ORDER_TEXT_STEPS:
            return await self._order_text(
                session, contact, admin, state, text, request_id=request_id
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
            return HandlerOutcome(
                callback_answer=CallbackAnswer(text=self._t.t(locale, "common.done"))
            )
        if token == ADMIN_MENU_BACK:
            await self._clear_state_save(session, contact)
            return self._as_callback(self._menu_outcome(admin))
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
        if action not in {"view", "quote", "delivery", "setff", "note"} or len(
            parts
        ) != expected_len:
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
            callback_answer=CallbackAnswer(),
        )
        outcome.outbox_keys.extend(outbox_keys)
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
