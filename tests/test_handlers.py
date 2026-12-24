from __future__ import annotations

from app.channels.base import EventType, InboundEvent
from app.channels.telegram.handlers import parse_command
from app.channels.telegram.keyboards import (
    LANGUAGE_BUTTON_ORDER,
    ai_add_options_inline_keyboard,
    cart_inline_keyboard,
    catalog_inline_keyboard,
    language_inline_keyboard,
    main_reply_keyboard,
    privacy_inline_keyboard,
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


def test_scenario_keyboards_do_not_embed_inline_main_menu() -> None:
    """Главное меню — только reply-клавиатура; в сценариях нет inline menu/nav:menu."""
    t = get_translator()
    for locale in ("uz", "ru", "en", "ar"):
        keyboards = [
            catalog_inline_keyboard(t, locale, [("samosa_beef", "Beef samosa")]),
            cart_inline_keyboard(t, locale, []),
            privacy_inline_keyboard(t, locale, has_consent=True),
            privacy_inline_keyboard(t, locale, has_consent=False),
            ai_add_options_inline_keyboard(
                t, locale, sku="samosa_beef", options=[(4, "4 pcs")]
            ),
        ]
        for keyboard in keyboards:
            data = [
                button.get("callback_data", "")
                for row in keyboard["inline_keyboard"]
                for button in row
            ]
            assert "nav:menu" not in data
            assert not any(item.startswith("menu:") for item in data)


def test_main_reply_keyboard_rows_and_labels() -> None:
    t = get_translator()
    for locale in ("uz", "ru", "en", "ar"):
        keyboard = main_reply_keyboard(t, locale)
        assert keyboard["resize_keyboard"] is True
        assert keyboard["is_persistent"] is True
        rows = [[button["text"] for button in row] for row in keyboard["keyboard"]]
        assert rows == [
            [t.t(locale, "menu.order"), t.t(locale, "menu.catalog")],
            [t.t(locale, "menu.orders"), t.t(locale, "menu.language")],
            [t.t(locale, "menu.support"), t.t(locale, "menu.about")],
        ]
        assert all(
            set(button) == {"text"}
            for row in keyboard["keyboard"]
            for button in row
        )


def _calendar_states() -> dict:
    from datetime import date

    from app.domain.calendar.availability import DateState

    return {
        date(2026, 12, 24): DateState.AVAILABLE,
        date(2026, 12, 25): DateState.FULL,
        date(2026, 12, 26): DateState.UNAVAILABLE,
    }


def _row_callbacks(keyboard: dict) -> list[list[str]]:
    return [
        [button["callback_data"] for button in row]
        for row in keyboard["inline_keyboard"]
    ]


def test_calendar_keyboard_states_navigation_and_quick_buttons() -> None:
    from datetime import date

    from app.channels.telegram.keyboards import calendar_inline_keyboard
    from app.domain.calendar.availability import DateState

    t = get_translator()
    today = date(2026, 12, 24)
    states = _calendar_states()
    keyboard = calendar_inline_keyboard(
        t,
        "en",
        year=2026,
        month=12,
        states=states,
        today=today,
        horizon_days=60,
    )
    callbacks = _row_callbacks(keyboard)
    # Заголовок недели, затем 5 недель декабря, навигация, «Сегодня», «Закрыть».
    assert len(callbacks[0]) == 7
    assert set(callbacks[0]) == {"cal:noop"}
    day_buttons = {
        button["callback_data"]: button["text"]
        for row in keyboard["inline_keyboard"][1:6]
        for button in row
        if button["callback_data"] != "cal:noop"
    }
    assert day_buttons["cal:pick:2026-12-24"] == "24"
    assert day_buttons["cal:full:2026-12-25"] == "25•"
    assert day_buttons["cal:unavail:2026-12-26"] == "26×"
    # Соседние месяцы пустые (календарные ячейки с cal:noop).
    assert any(
        button["callback_data"] == "cal:noop" and button["text"] == "—"
        for row in keyboard["inline_keyboard"][1:6]
        for button in row
    )
    # Навигация: декабрь 2026 — первый месяц горизонта, вперёд есть.
    nav_row = callbacks[-3]
    assert nav_row[0] == "cal:noop"
    assert nav_row[2] == "cal:nav:2027-01"
    # Завтра занято → кнопка «Завтра» не показывается, «Сегодня» есть.
    quick_row = callbacks[-2]
    assert quick_row == ["cal:pick:2026-12-24"]
    assert callbacks[-1] == ["cal:close"]
    assert t.t("en", "calendar.today") in keyboard["inline_keyboard"][-2][0]["text"]

    # Если доступны и сегодня, и завтра — обе кнопки.
    both = dict(states)
    both[date(2026, 12, 25)] = DateState.AVAILABLE
    keyboard_both = calendar_inline_keyboard(
        t, "en", year=2026, month=12, states=both, today=today, horizon_days=60
    )
    assert _row_callbacks(keyboard_both)[-2] == [
        "cal:pick:2026-12-24",
        "cal:pick:2026-12-25",
    ]

    # Последний месяц горизонта — «вперёд» недоступно.
    feb = calendar_inline_keyboard(
        t,
        "en",
        year=2027,
        month=2,
        states={},
        today=today,
        horizon_days=60,
    )
    feb_nav = next(
        row
        for row in feb["inline_keyboard"]
        if any(button["callback_data"].startswith("cal:nav:") for button in row)
    )
    assert [button["callback_data"] for button in feb_nav] == [
        "cal:nav:2027-01",
        "cal:noop",
        "cal:noop",
    ]


def test_calendar_keyboard_ar_mirrors_columns_and_navigation() -> None:
    from datetime import date

    from app.channels.telegram.keyboards import calendar_inline_keyboard

    t = get_translator()
    today = date(2026, 12, 24)
    states = _calendar_states()
    en = calendar_inline_keyboard(
        t, "en", year=2026, month=12, states=states, today=today, horizon_days=60
    )
    ar = calendar_inline_keyboard(
        t, "ar", year=2026, month=12, states=states, today=today, horizon_days=60
    )
    en_rows = _row_callbacks(en)
    ar_rows = _row_callbacks(ar)
    assert ar_rows[0] == list(reversed(en_rows[0]))
    # 5 недель декабря зеркалируются по колонкам.
    for index in range(1, 6):
        assert ar_rows[index] == list(reversed(en_rows[index]))
    # Навигация и быстрые кнопки развёрнуты.
    assert ar_rows[-3] == list(reversed(en_rows[-3]))
    assert ar_rows[-2] == list(reversed(en_rows[-2]))
    assert ar_rows[-3][0] == "cal:nav:2027-01"
