"""Проверка секрета webhook и передача события обработчику."""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable

from aiogram.types import Update

from app.channels.base import InboundEvent
from app.channels.telegram.normalize import normalize_update

# Геолокация приходит как message.location, отдельный тип update не нужен.
ALLOWED_UPDATES: tuple[str, ...] = ("message", "callback_query")

EventHandler = Callable[[InboundEvent], Awaitable[None]]


def verify_webhook_secret(provided: str | None, expected: str) -> bool:
    """Сравнение X-Telegram-Bot-Api-Secret-Token за постоянное время."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


class WebhookProcessor:
    """Нормализует update и передаёт событие обработчику.

    На шаге каркаса обработчик по умолчанию не задан: событие только
    нормализуется. Дедупликация через ``telegram_updates``, outbox и
    диспетчер сценариев подключаются на следующем шаге (этап 2).
    """

    def __init__(self, bot_id: int, on_event: EventHandler | None = None) -> None:
        self._bot_id = bot_id
        self._on_event = on_event

    async def process(self, update: Update) -> InboundEvent | None:
        event = normalize_update(update, bot_id=self._bot_id)
        if event is None:
            return None
        # Бот работает только в личных чатах; группы и каналы не обслуживаются.
        if not event.is_private_chat:
            return event
        if self._on_event is not None:
            await self._on_event(event)
        return event
