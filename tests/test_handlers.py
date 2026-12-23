from __future__ import annotations

from app.channels.base import EventType, InboundEvent
from app.channels.telegram.handlers import parse_command
from app.channels.telegram.keyboards import (
    LANGUAGE_BUTTON_ORDER,
    language_inline_keyboard,
    main_menu_keyboard,
)
from app.channels.telegram.webhook import event_dedup_key
from app.i18n.translator import get_translator


def _base_event(**overrides: object) -> InboundEvent:
    values: dict[str, object] = {
        "bot_id": 123456789,
        "external_chat_id": 777,
        "external_user_id": 777,
        "external_message_id": 10,
        "event_type": EventType.MESSAGE,
        "update_id": 1,
        "update_type": "message",
    }
    values.update(overrides)
    return InboundEvent(**values)  # type: ignore[arg-type]


def test_parse_command_variants() -> None:
    assert parse_command("/start") == "start"
    assert parse_command("  /START@SamsaBot payload") == "start"
    assert parse_command("/language@bot") == "language"
    assert parse_command("/") is None
    assert parse_command("hello /start") is None
    assert parse_command("") is None
    assert parse_command(None) is None


def test_event_dedup_key_for_message_callback_and_edited() -> None:
    message = _base_event()
    assert event_dedup_key(message) == "tg:123456789:msg:777:10"

    callback = _base_event(
        event_type=EventType.CALLBACK,
        callback_id="cb-42",
        external_message_id=10,
    )
    assert event_dedup_key(callback) == "tg:123456789:cb:cb-42"

    edited = _base_event(event_type=EventType.MESSAGE_EDITED, update_type="edited_message")
    assert event_dedup_key(edited) == "tg:123456789:edited:777:10"


def test_language_keyboard_has_four_native_buttons() -> None:
    t = get_translator()
    keyboard = language_inline_keyboard(t, "en")
    buttons = [button for row in keyboard["inline_keyboard"] for button in row]
    assert [button["callback_data"] for button in buttons] == [
        f"lang:{code}" for code in LANGUAGE_BUTTON_ORDER
    ]
    assert [button["text"].split(maxsplit=1)[1] for button in buttons] == [
        t.t("en", "language.uz"),
        t.t("en", "language.ru"),
        t.t("en", "language.en"),
        t.t("en", "language.ar"),
    ]
    assert all(len(button["callback_data"].encode("utf-8")) <= 64 for button in buttons)


def test_main_menu_keyboard_callbacks_and_labels() -> None:
    t = get_translator()
    for locale in ("uz", "ru", "en", "ar"):
        keyboard = main_menu_keyboard(t, locale, include_about=True)
        buttons = [button for row in keyboard["inline_keyboard"] for button in row]
        assert [button["callback_data"] for button in buttons] == [
            "menu:order",
            "menu:catalog",
            "menu:orders",
            "menu:language",
            "menu:support",
            "menu:about",
        ]
        assert buttons[0]["text"] == t.t(locale, "menu.order")
        assert buttons[4]["text"] == t.t(locale, "menu.support")
        assert buttons[5]["text"] == t.t(locale, "menu.about")
        for button in buttons:
            assert len(button["callback_data"].encode("utf-8")) <= 64
