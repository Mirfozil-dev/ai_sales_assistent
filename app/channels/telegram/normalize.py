"""Нормализация update обычного Telegram-бота в ``InboundEvent``.

Типы aiogram используются только внутри канального адаптера.
"""

from __future__ import annotations

from datetime import datetime

from aiogram.types import CallbackQuery, Message, Update

from app.channels.base import (
    CALLBACK_TOKEN_PREFIX,
    ChannelType,
    ContactInfo,
    EventType,
    InboundEvent,
    Location,
)


def _extract_contact(message: Message) -> ContactInfo | None:
    contact = message.contact
    if contact is None or not contact.phone_number:
        return None
    return ContactInfo(
        phone_number=contact.phone_number,
        first_name=contact.first_name,
        user_id=contact.user_id,
    )


def _extract_location(message: Message) -> Location | None:
    location = message.location
    if location is None:
        return None
    return Location(
        latitude=float(location.latitude),
        longitude=float(location.longitude),
        horizontal_accuracy=(
            float(location.horizontal_accuracy)
            if location.horizontal_accuracy is not None
            else None
        ),
    )


def _strip_callback_token_prefix(data: str | None) -> str | None:
    if data is None:
        return None
    if data.startswith(CALLBACK_TOKEN_PREFIX):
        return data[len(CALLBACK_TOKEN_PREFIX) :]
    # Статический callback не по схеме токенов: оставляем как есть,
    # обработчик сам решит, отклонять его или нет.
    return data


def _message_event(update: Update, message: Message, *, edited: bool, bot_id: int) -> InboundEvent:
    location = _extract_location(message)
    contact = _extract_contact(message)
    text = message.text

    if edited:
        event_type = EventType.MESSAGE_EDITED
    elif location is not None or contact is not None or text is not None:
        event_type = EventType.MESSAGE
    else:
        # Стикеры, фото, голосовые, документы, опросы и т. п.
        event_type = EventType.UNSUPPORTED
        text = None

    user = message.from_user
    return InboundEvent(
        bot_id=bot_id,
        external_chat_id=message.chat.id,
        external_user_id=user.id if user is not None else message.chat.id,
        external_message_id=message.message_id,
        event_type=event_type,
        update_id=update.update_id,
        update_type="edited_message" if edited else "message",
        channel_type=ChannelType.TELEGRAM_BOT,
        text=text if event_type is not EventType.UNSUPPORTED else None,
        telegram_date=message.date,
        location=location if not edited else None,
        contact=contact if not edited else None,
        is_private_chat=message.chat.type == "private",
        username=user.username if user is not None else None,
        first_name=user.first_name if user is not None else None,
    )


def _callback_event(update: Update, callback: CallbackQuery, *, bot_id: int) -> InboundEvent:
    message = callback.message
    chat_id = message.chat.id if message is not None else callback.from_user.id
    is_private = message.chat.type == "private" if message is not None else True
    message_date = getattr(message, "date", None)
    return InboundEvent(
        bot_id=bot_id,
        external_chat_id=chat_id,
        external_user_id=callback.from_user.id,
        external_message_id=message.message_id if message is not None else None,
        event_type=EventType.CALLBACK,
        update_id=update.update_id,
        update_type="callback_query",
        channel_type=ChannelType.TELEGRAM_BOT,
        callback_id=callback.id,
        callback_token=_strip_callback_token_prefix(callback.data),
        telegram_date=message_date if isinstance(message_date, datetime) else None,
        location=None,
        is_private_chat=is_private,
        username=callback.from_user.username,
        first_name=callback.from_user.first_name,
    )


def normalize_update(update: Update, *, bot_id: int) -> InboundEvent | None:
    """Преобразовать ``Update`` в ``InboundEvent``.

    Возвращает ``None`` для типов update, которые бот не обслуживает
    (например, ``my_chat_member``). Геолокация приходит как ``message.location``
    и остаётся обычным событием ``message`` с заполненным ``location``.
    """
    if update.message is not None:
        return _message_event(update, update.message, edited=False, bot_id=bot_id)
    if update.edited_message is not None:
        return _message_event(update, update.edited_message, edited=True, bot_id=bot_id)
    if update.callback_query is not None:
        return _callback_event(update, update.callback_query, bot_id=bot_id)
    return None
