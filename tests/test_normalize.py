from __future__ import annotations

from typing import Any

from aiogram.types import Update

from app.channels.base import EventType
from app.channels.telegram.keyboards import (
    contact_request_keyboard,
    location_request_keyboard,
    remove_keyboard,
)
from app.channels.telegram.normalize import normalize_update

BOT_ID = 123456789


def _update(payload: dict[str, Any]) -> Update:
    return Update.model_validate(payload)


def _base_message(**extra: Any) -> dict[str, Any]:
    message: dict[str, Any] = {
        "message_id": 21,
        "date": 1766500000,
        "chat": {"id": 555, "type": "private"},
        "from": {"id": 555, "is_bot": False, "first_name": "Aziz"},
    }
    message.update(extra)
    return message


def test_text_message_normalized() -> None:
    update = _update({"update_id": 1, "message": _base_message(text="/start")})
    event = normalize_update(update, bot_id=BOT_ID)
    assert event is not None
    assert event.event_type is EventType.MESSAGE
    assert event.text == "/start"
    assert event.update_id == 1
    assert event.update_type == "message"
    assert event.conversation_key == ("telegram_bot", BOT_ID, 555)
    assert event.telegram_date is not None
    assert event.telegram_date.tzinfo is not None


def test_location_message_normalized_without_text() -> None:
    update = _update(
        {
            "update_id": 2,
            "message": _base_message(
                location={"latitude": 30.04442, "longitude": 31.235712}
            ),
        }
    )
    event = normalize_update(update, bot_id=BOT_ID)
    assert event is not None
    assert event.event_type is EventType.MESSAGE
    assert event.text is None
    assert event.location is not None
    assert event.location.latitude == 30.04442
    assert event.location.longitude == 31.235712
    assert event.location.horizontal_accuracy is None


def test_contact_message_normalized_without_text() -> None:
    update = _update(
        {
            "update_id": 2,
            "message": _base_message(
                contact={
                    "phone_number": "+201001234567",
                    "first_name": "Aziz",
                    "user_id": 555,
                }
            ),
        }
    )
    event = normalize_update(update, bot_id=BOT_ID)
    assert event is not None
    assert event.event_type is EventType.MESSAGE
    assert event.text is None
    assert event.location is None
    assert event.contact is not None
    assert event.contact.phone_number == "+201001234567"
    assert event.contact.first_name == "Aziz"
    assert event.contact.user_id == 555


def test_edited_contact_is_ignored() -> None:
    update = _update(
        {
            "update_id": 2,
            "edited_message": _base_message(
                edit_date=1766500100,
                contact={"phone_number": "+201001234567", "first_name": "Aziz"},
            ),
        }
    )
    event = normalize_update(update, bot_id=BOT_ID)
    assert event is not None
    assert event.event_type is EventType.MESSAGE_EDITED
    assert event.contact is None


def test_photo_is_unsupported() -> None:
    update = _update(
        {
            "update_id": 3,
            "message": _base_message(
                caption="look",
                photo=[
                    {
                        "file_id": "photo-1",
                        "file_unique_id": "uniq-1",
                        "width": 100,
                        "height": 100,
                    }
                ],
            ),
        }
    )
    event = normalize_update(update, bot_id=BOT_ID)
    assert event is not None
    assert event.event_type is EventType.UNSUPPORTED
    assert event.text is None
    assert event.location is None


def test_edited_message_is_marked_edited() -> None:
    update = _update(
        {
            "update_id": 4,
            "edited_message": _base_message(text="changed", edit_date=1766500100),
        }
    )
    event = normalize_update(update, bot_id=BOT_ID)
    assert event is not None
    assert event.event_type is EventType.MESSAGE_EDITED
    assert event.text == "changed"
    assert event.update_type == "edited_message"


def test_callback_token_prefix_is_stripped() -> None:
    update = _update(
        {
            "update_id": 5,
            "callback_query": {
                "id": "cb-55",
                "from": {"id": 555, "is_bot": False, "first_name": "Aziz"},
                "chat_instance": "ci",
                "data": "t:AbCdEf123456",
                "message": _base_message(text="menu"),
            },
        }
    )
    event = normalize_update(update, bot_id=BOT_ID)
    assert event is not None
    assert event.event_type is EventType.CALLBACK
    assert event.callback_id == "cb-55"
    assert event.callback_token == "AbCdEf123456"
    assert event.external_chat_id == 555
    assert event.external_message_id == 21
    assert event.text is None


def test_callback_without_prefix_keeps_data() -> None:
    update = _update(
        {
            "update_id": 6,
            "callback_query": {
                "id": "cb-56",
                "from": {"id": 555, "is_bot": False, "first_name": "Aziz"},
                "chat_instance": "ci",
                "data": "lang:ru",
                "message": _base_message(text="choose"),
            },
        }
    )
    event = normalize_update(update, bot_id=BOT_ID)
    assert event is not None
    assert event.callback_token == "lang:ru"


def test_group_chat_flagged_not_private() -> None:
    message = _base_message(text="hi", chat={"id": -100123, "type": "group"})
    event = normalize_update(_update({"update_id": 7, "message": message}), bot_id=BOT_ID)
    assert event is not None
    assert event.is_private_chat is False


def test_unhandled_update_returns_none() -> None:
    assert normalize_update(_update({"update_id": 8}), bot_id=BOT_ID) is None


def test_location_request_keyboard_shape() -> None:
    keyboard = location_request_keyboard("Отправить локацию")
    assert keyboard == {
        "keyboard": [[{"text": "Отправить локацию", "request_location": True}]],
        "one_time_keyboard": True,
        "resize_keyboard": True,
    }
    assert remove_keyboard() == {"remove_keyboard": True}


def test_contact_request_keyboard_shape() -> None:
    keyboard = contact_request_keyboard("Отправить контакт")
    assert keyboard == {
        "keyboard": [[{"text": "Отправить контакт", "request_contact": True}]],
        "one_time_keyboard": True,
        "resize_keyboard": True,
    }
