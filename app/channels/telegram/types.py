"""Общие типы Telegram-обработчиков: контекст, ответы, исходы.

Вынесены отдельно, чтобы клиентский ``BotHandler`` и админский
``AdminHandler`` не зависели друг от друга циклически.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from app.domain.conversations.states import FlowState, HandlingMode
from app.i18n.translator import FALLBACK_LOCALE, SUPPORTED_LOCALES
from app.services.ai import AiPendingRequest


@dataclass(frozen=True, slots=True)
class AdminContext:
    """Активный администратор, найденный по Telegram ID в ``admin_users``."""

    admin_id: uuid.UUID
    role_code: str
    language_code: str
    display_name: str

    @property
    def locale(self) -> str:
        return (
            self.language_code
            if self.language_code in SUPPORTED_LOCALES
            else FALLBACK_LOCALE
        )


@dataclass(frozen=True, slots=True)
class ContactContext:
    """Идентификаторы и состояние диалога, уже загруженные из БД."""

    customer_id: uuid.UUID
    conversation_id: uuid.UUID
    flow_state: FlowState
    handling_mode: HandlingMode
    language_code: str | None
    context: dict[str, Any] = field(default_factory=dict)
    admin: AdminContext | None = None

    @property
    def locale(self) -> str:
        return self.language_code if self.language_code in SUPPORTED_LOCALES else FALLBACK_LOCALE


@dataclass(frozen=True, slots=True)
class Reply:
    """Готовый текст исходящего сообщения и его клавиатура."""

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
    deferred_ai: AiPendingRequest | None = None
    # dedup_key уведомлений, уже поставленных в outbox обработчиком (например,
    # карточка заказа администратору или финальные условия клиенту). Webhook
    # доставляет их в фазе 2 вместе с ответами текущего update.
    outbox_keys: list[str] = field(default_factory=list)


__all__ = [
    "AdminContext",
    "CallbackAnswer",
    "ContactContext",
    "HandlerOutcome",
    "Reply",
]
