"""Клавиатуры Telegram. Reply-клавиатура геолокации используется только на шаге адреса."""

from __future__ import annotations

from typing import Any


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
