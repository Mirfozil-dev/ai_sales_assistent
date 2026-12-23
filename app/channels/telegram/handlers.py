"""Обработчики базовых клиентских команд и inline-кнопок Telegram-бота.

Сценарий этого шага: первый контакт → выбор языка → главное меню;
команды ``/start``, ``/menu``, ``/language``, ``/help``; callback
``lang:{uz|ru|en|ar}`` и ``menu:*``. Все ответы — ключи i18n,
язык берётся из сохранённого предпочтения клиента, а не из Telegram.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.channels.base import EventType, InboundEvent
from app.channels.telegram.keyboards import (
    language_inline_keyboard,
    main_menu_keyboard,
)
from app.db.models.customers import LanguageSource
from app.db.repositories.conversations import (
    ConversationMessageRepository,
    ConversationRepository,
)
from app.db.repositories.customers import CustomerRepository
from app.domain.conversations.states import FlowState, HandlingMode
from app.i18n.translator import FALLBACK_LOCALE, SUPPORTED_LOCALES, Translator

KNOWN_CLIENT_COMMANDS = frozenset({"start", "menu", "language", "help"})
MENU_SECTION_CALLBACKS = frozenset(
    {"menu:order", "menu:catalog", "menu:orders", "menu:support", "menu:about"}
)


@dataclass(frozen=True, slots=True)
class ContactContext:
    """Идентификаторы и состояние диалога, уже загруженные из БД."""

    customer_id: uuid.UUID
    conversation_id: uuid.UUID
    flow_state: FlowState
    handling_mode: HandlingMode
    language_code: str | None

    @property
    def locale(self) -> str:
        return self.language_code if self.language_code in SUPPORTED_LOCALES else FALLBACK_LOCALE


@dataclass(frozen=True, slots=True)
class Reply:
    """Готовый текст исходящего сообщения и его inline-клавиатура."""

    text: str
    reply_markup: dict[str, Any] | None = None
    kind: str = "text"


@dataclass(frozen=True, slots=True)
class CallbackAnswer:
    text: str | None = None
    show_alert: bool = False


@dataclass(slots=True)
class HandlerOutcome:
    replies: list[Reply] = field(default_factory=list)
    callback_answer: CallbackAnswer | None = None


def parse_command(text: str | None) -> str | None:
    """Выделить имя команды из ``/start@bot payload``; None для обычного текста."""
    if not text:
        return None
    stripped = text.strip()
    if not stripped.startswith("/"):
        return None
    head = stripped.split(maxsplit=1)[0][1:]
    name = head.split("@", 1)[0].lower()
    return name or None


class BotHandler:
    def __init__(self, translator: Translator) -> None:
        self._t = translator

    async def handle(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
    ) -> HandlerOutcome:
        if event.event_type is EventType.MESSAGE_EDITED:
            # Редактирование сообщений не запускает сценарии.
            return HandlerOutcome()
        if event.event_type is EventType.CALLBACK:
            return await self._handle_callback(session, event, contact)
        return await self._handle_message(session, event, contact)

    # ---------- Сообщения и команды ----------

    async def _handle_message(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
    ) -> HandlerOutcome:
        if contact.language_code is None:
            # До явного выбора языка — только экран выбора языка.
            await self._log_incoming(session, event, contact, None)
            return HandlerOutcome(replies=[self._language_chooser()])

        locale = contact.locale
        await self._log_incoming(session, event, contact, locale)

        if contact.handling_mode is HandlingMode.HUMAN:
            return HandlerOutcome()

        if event.event_type is EventType.UNSUPPORTED or event.text is None:
            # Медиа/стикеры/геолокация вне шага адреса не меняют заказ.
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "error.text_only"), self._menu(locale))]
            )

        command = parse_command(event.text)
        if command is not None:
            return await self._handle_command(session, command, contact, locale)

        # Свободный текст вне сценария (AI подключается отдельным этапом).
        return HandlerOutcome(
            replies=[Reply(self._t.t(locale, "error.open_menu"), self._menu(locale))]
        )

    async def _handle_command(
        self,
        session: AsyncSession,
        command: str,
        contact: ContactContext,
        locale: str,
    ) -> HandlerOutcome:
        if command in {"start", "menu"}:
            await self._go_idle(session, contact)
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "welcome"), self._menu(locale))]
            )
        if command == "language":
            return HandlerOutcome(
                replies=[
                    Reply(
                        self._t.t(locale, "language.choose"),
                        language_inline_keyboard(self._t, locale),
                    )
                ]
            )
        if command == "help":
            return HandlerOutcome(
                replies=[Reply(self._t.t(locale, "help.text"), self._menu(locale))]
            )
        return HandlerOutcome(
            replies=[
                Reply(self._t.t(locale, "error.unknown_command"), self._menu(locale))
            ]
        )

    async def _go_idle(self, session: AsyncSession, contact: ContactContext) -> None:
        if contact.flow_state is not FlowState.IDLE:
            await ConversationRepository(session).set_language_state(
                contact.conversation_id, flow_state=FlowState.IDLE
            )

    async def _log_incoming(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
        language_code: str | None,
    ) -> None:
        """Записать входящее сообщение в журнал; повтор по message_id — no-op."""
        if event.external_message_id is None:
            return
        await ConversationMessageRepository(session).log_incoming(
            conversation_id=contact.conversation_id,
            external_message_id=event.external_message_id,
            text_content=event.text,
            language_code=language_code,
        )

    # ---------- Callback-кнопки ----------

    async def _handle_callback(
        self,
        session: AsyncSession,
        event: InboundEvent,
        contact: ContactContext,
    ) -> HandlerOutcome:
        locale = contact.locale
        if contact.handling_mode is HandlingMode.HUMAN:
            return HandlerOutcome(
                callback_answer=CallbackAnswer(
                    text=self._t.t(locale, "support.human_mode"), show_alert=True
                )
            )

        token = event.callback_token or ""
        if token.startswith("lang:"):
            return await self._select_language(session, token[len("lang:") :], contact)

        if contact.language_code is None:
            return HandlerOutcome(callback_answer=self._stale(locale))

        if token == "menu:language":
            return HandlerOutcome(
                callback_answer=CallbackAnswer(),
                replies=[
                    Reply(
                        self._t.t(locale, "language.choose"),
                        language_inline_keyboard(self._t, locale),
                    )
                ],
            )
        if token in MENU_SECTION_CALLBACKS:
            return HandlerOutcome(
                callback_answer=CallbackAnswer(
                    text=self._t.t(locale, "error.section_unavailable"),
                    show_alert=True,
                )
            )
        return HandlerOutcome(callback_answer=self._stale(locale))

    async def _select_language(
        self,
        session: AsyncSession,
        code: str,
        contact: ContactContext,
    ) -> HandlerOutcome:
        if code not in SUPPORTED_LOCALES:
            return HandlerOutcome(callback_answer=self._stale(contact.locale))

        onboarding = contact.language_code is None
        source = LanguageSource.ONBOARDING if onboarding else LanguageSource.SETTINGS
        await CustomerRepository(session).set_language(
            contact.customer_id, code, source=source
        )
        await ConversationRepository(session).set_language_state(
            contact.conversation_id, flow_state=FlowState.IDLE
        )
        text_key = "welcome" if onboarding else "language.changed"
        return HandlerOutcome(
            callback_answer=CallbackAnswer(),
            replies=[
                Reply(
                    self._t.t(code, text_key),
                    main_menu_keyboard(self._t, code, include_about=True),
                )
            ],
        )

    # ---------- Помощники ----------

    def _language_chooser(self) -> Reply:
        locale = FALLBACK_LOCALE
        return Reply(
            self._t.t(locale, "language.choose"),
            language_inline_keyboard(self._t, locale),
        )

    def _menu(self, locale: str) -> dict[str, Any]:
        return main_menu_keyboard(self._t, locale, include_about=True)

    def _stale(self, locale: str) -> CallbackAnswer:
        return CallbackAnswer(
            text=self._t.t(locale, "error.stale_button"), show_alert=True
        )
