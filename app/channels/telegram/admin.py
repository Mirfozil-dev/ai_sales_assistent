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
    admin_admin_detail_keyboard,
    admin_admins_list_keyboard,
    admin_menu_keyboard,
    admin_options_keyboard,
)
from app.channels.telegram.types import (
    AdminContext,
    CallbackAnswer,
    ContactContext,
    HandlerOutcome,
    Reply,
)
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.conversations import ConversationRepository
from app.domain.admins.permissions import Permission, permissions_for
from app.domain.common.timeutils import utc_now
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

ADMIN_STATE_KEY = "admin_state"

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
            return HandlerOutcome(
                callback_answer=self._alert(locale, "admin.section_unavailable")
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
