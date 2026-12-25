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


@dataclass(frozen=True, slots=True)
class DeliveryFollowUp:
    """Сообщение, текст которого зависит от результата доставки другого outbox-ключа.

    Например, администратору после relay-ответа клиенту нужно показать
    ``sent`` или ``undeliverable``. Webhook доставляет основной ключ, затем
    выбирает текст по фактическому статусу и ставит follow-up в outbox.
    """

    trigger_key: str
    conversation_id: uuid.UUID
    dedup_key: str
    sent_text: str
    undeliverable_text: str
    failed_text: str
    conversation_message_id: uuid.UUID | None = None
    reply_markup: dict[str, Any] | None = None


@dataclass(slots=True)
class HandlerOutcome:
    replies: list[Reply] = field(default_factory=list)
    callback_answer: CallbackAnswer | None = None
    deferred_ai: AiPendingRequest | None = None
    # dedup_key уведомлений, уже поставленных в outbox обработчиком (например,
    # карточка заказа администратору или финальные условия клиенту). Webhook
    # доставляет их в фазе 2 вместе с ответами текущего update.
    outbox_keys: list[str] = field(default_factory=list)
    # Follow-up сообщения, зависящие от результата доставки ключей outbox.
    delivery_followups: list[DeliveryFollowUp] = field(default_factory=list)
    # Удалить из чата сообщение, с inline-кнопки которого пришёл callback
    # (кнопка «Закрыть» в админ-меню): webhook вызывает deleteMessage после
    # ответа на callback и помечает строку outbox удалённой.
    delete_source_message: bool = False


__all__ = [
    "AdminContext",
    "CallbackAnswer",
    "ContactContext",
    "DeliveryFollowUp",
    "HandlerOutcome",
    "Reply",
]
