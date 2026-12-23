"""Клавиатуры Telegram: inline-меню/язык и reply-кнопка геолокации.

Callback-данные статических кнопок языка и главного меню короткие и не зависят
от языка интерфейса: ``lang:{uz|ru|en|ar}`` и ``menu:{order|catalog|orders|
language|support|about}``. Reply-клавиатура геолокации используется только на
шаге адреса (``entering_location``).
"""

from __future__ import annotations

from typing import Any

from app.i18n.translator import Translator

LANGUAGE_BUTTON_ORDER: tuple[str, ...] = ("uz", "ru", "en", "ar")
LANGUAGE_FLAGS: dict[str, str] = {
    "uz": "🇺🇿",
    "ru": "🇷🇺",
    "en": "🇬🇧",
    "ar": "🇪🇬",
}
MAIN_MENU_CALLBACKS: dict[str, str] = {
    "order": "menu:order",
    "catalog": "menu:catalog",
    "orders": "menu:orders",
    "language": "menu:language",
    "support": "menu:support",
    "about": "menu:about",
}


def language_inline_keyboard(translator: Translator, locale: str) -> dict[str, Any]:
    """Четыре кнопки выбора языка; названия всегда на самом языке."""
    buttons = [
        {
            "text": f"{LANGUAGE_FLAGS[code]} {translator.t(locale, f'language.{code}')}",
            "callback_data": f"lang:{code}",
        }
        for code in LANGUAGE_BUTTON_ORDER
    ]
    return {"inline_keyboard": [buttons[0:2], buttons[2:4]]}


def main_menu_keyboard(
    translator: Translator,
    locale: str,
    *,
    include_about: bool = False,
) -> dict[str, Any]:
    """Главное меню: «Заказать», «Меню», «Мои заказы», «Язык», «Помощь» (+ «О нас»)."""
    order = {"text": translator.t(locale, "menu.order"), "callback_data": "menu:order"}
    catalog = {"text": translator.t(locale, "menu.catalog"), "callback_data": "menu:catalog"}
    orders = {"text": translator.t(locale, "menu.orders"), "callback_data": "menu:orders"}
    language = {
        "text": translator.t(locale, "menu.language"),
        "callback_data": "menu:language",
    }
    support = {"text": translator.t(locale, "menu.support"), "callback_data": "menu:support"}

    rows: list[list[dict[str, str]]] = [
        [order, catalog],
        [orders, language],
        [support],
    ]
    if include_about:
        rows[2].append(
            {"text": translator.t(locale, "menu.about"), "callback_data": "menu:about"}
        )
    return {"inline_keyboard": rows}


def location_request_keyboard(button_text: str) -> dict[str, Any]:
    """Временная reply-клавиатура с одной кнопкой «Отправить локацию».

    ``request_location=True``, ``one_time_keyboard=True``, ``resize_keyboard=True``.
    После получения координат клавиатура убирается через ``remove_keyboard()``.
    """
    return {
        "keyboard": [[{"text": button_text, "request_location": True}]],
        "one_time_keyboard": True,
        "resize_keyboard": True,
    }


def remove_keyboard() -> dict[str, Any]:
    """Убрать reply-клавиатуру у клиента."""
    return {"remove_keyboard": True}
