"""Контакт клиента для заказа: нормализация телефона и Telegram-профиля.

Телефон нужен менеджеру для связи по заказу, а Telegram-профиль (ID,
username, имя) сохраняется снимком в заказе, чтобы администратор видел,
кто именно оформил заказ, и мог открыть чат с клиентом. Значения проверяются
на границе канального слоя и в ``BookingService``.
"""

from __future__ import annotations

import re

MIN_PHONE_DIGITS = 7
MAX_PHONE_DIGITS = 15
MAX_PHONE_LENGTH = 32
MAX_USERNAME_LENGTH = 64
MAX_FIRST_NAME_LENGTH = 255

_ALLOWED_PHONE_CHARS = re.compile(r"^[0-9+\-()\s]+$")
_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{1,64}$")


def normalize_phone(raw: str | None) -> str | None:
    """Нормализовать телефон (7–15 цифр) или вернуть ``None``.

    Допускаются цифры, пробелы, дефисы, скобки и международный префикс
    ``+`` (или ``00``) в начале. В БД номер хранится без форматирования:
    ``+<digits>`` для международной записи или просто ``<digits>``.
    """
    if raw is None:
        return None
    text = raw.strip()
    if not text or len(text) > MAX_PHONE_LENGTH:
        return None
    if not _ALLOWED_PHONE_CHARS.match(text):
        return None
    international = text.startswith("+")
    digits = re.sub(r"\D", "", text)
    if not international and digits.startswith("00"):
        international = True
        digits = digits[2:]
    if not (MIN_PHONE_DIGITS <= len(digits) <= MAX_PHONE_DIGITS):
        return None
    allowed_plus = 1 if international else 0
    if text.count("+") > allowed_plus:
        return None
    return f"+{digits}" if international else digits


def normalize_telegram_username(raw: str | None) -> str | None:
    """Вернуть username без ``@`` (латиница, цифры, ``_``) или ``None``."""
    if raw is None:
        return None
    text = raw.strip().lstrip("@")
    if not text or len(text) > MAX_USERNAME_LENGTH:
        return None
    if not _USERNAME_PATTERN.fullmatch(text):
        return None
    return text


def normalize_first_name(raw: str | None) -> str | None:
    """Имя из Telegram-профиля: обрезать пробелы и ограничить длину."""
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    return text[:MAX_FIRST_NAME_LENGTH]
