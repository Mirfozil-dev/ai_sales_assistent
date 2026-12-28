"""Канально-независимые типы: входящее событие, порт отправки, клавиатуры."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

# Префикс callback_data для непрозрачных токенов из callback_tokens: 't:' + token.
CALLBACK_TOKEN_PREFIX = "t:"


class ChannelType(StrEnum):
    TELEGRAM_BOT = "telegram_bot"


class EventType(StrEnum):
    MESSAGE = "message"
    CALLBACK = "callback"
    MESSAGE_EDITED = "message_edited"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class Location:
    """Геолокация Telegram (только координаты, без геокодирования)."""

    latitude: float
    longitude: float
    horizontal_accuracy: float | None = None


@dataclass(frozen=True, slots=True)
class ContactInfo:
    """Контакт, отправленный через кнопку Telegram ``request_contact``."""

    phone_number: str
    first_name: str | None = None
    user_id: int | None = None


@dataclass(frozen=True, slots=True)
class InboundEvent:
    """Нормализованное входящее событие обычного Telegram-бота."""

    bot_id: int
    external_chat_id: int
    external_user_id: int
    external_message_id: int | None
    event_type: EventType
    update_id: int
    update_type: str
    channel_type: ChannelType = ChannelType.TELEGRAM_BOT
    callback_id: str | None = None
    callback_token: str | None = None
    text: str | None = None
    telegram_date: datetime | None = None
    location: Location | None = None
    contact: ContactInfo | None = None
    is_private_chat: bool = True
    username: str | None = None
    first_name: str | None = None

    @property
    def conversation_key(self) -> tuple[str, int, int]:
        """Ключ диалога: (channel_type, bot_id, external_chat_id)."""
        return (self.channel_type.value, self.bot_id, self.external_chat_id)


@dataclass(frozen=True, slots=True)
class OutboundMessage:
    """Исходящее сообщение, готовое к отправке в канал."""

    chat_id: int
    text: str
    kind: str = "text"
    reply_markup: dict[str, Any] | None = None
    parse_mode: str = "HTML"
    dedup_key: str | None = None


@dataclass(frozen=True, slots=True)
class SentMessage:
    message_id: int


class MessagingPort(Protocol):
    """Что домен/сценарии могут делать с каналом."""

    async def send_text(self, message: OutboundMessage) -> SentMessage: ...

    async def edit_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> None: ...

    async def delete_message(self, chat_id: int, message_id: int) -> None: ...

    async def remove_reply_keyboard(self, chat_id: int) -> None: ...

    async def answer_callback(
        self,
        callback_id: str,
        *,
        text: str | None = None,
        show_alert: bool = False,
    ) -> None: ...

    async def send_chat_action(self, chat_id: int, action: str = "typing") -> None: ...
