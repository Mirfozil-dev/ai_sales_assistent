"""Форматирование денег/дат для 4 локалей и RTL-марки для арабского.

Деньги — только Decimal; в арабском используем западные цифры и арабскую
подпись валюты. Смешанные фрагменты (номер заказа, EGP, ссылки) в арабском
тексте оборачиваются изолятами направления LRI…PDI.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from babel.dates import format_date as babel_format_date

from app.domain.common.money import quantize_money

LRI = "\u2066"  # Left-to-Right Isolate
PDI = "\u2069"  # Pop Directional Isolate
LRM = "\u200e"  # Left-to-Right Mark

CURRENCY_LABELS: dict[str, str] = {
    "uz": "EGP",
    "ru": "EGP",
    "en": "EGP",
    "ar": "جنيه مصري",
}


def format_money(amount: Decimal, locale: str = "ru") -> str:
    """Decimal → «125.00 EGP» (для арабского — «125.00 جنيه مصري»)."""
    normalized = quantize_money(amount)
    label = CURRENCY_LABELS.get(locale, "EGP")
    return f"{normalized:.2f} {label}"


def format_date(value: date, locale: str = "ru") -> str:
    """Дата в локали (без времени и слотов; дата — локальная дата Каира)."""
    return babel_format_date(value, format="d MMMM y", locale=locale)


def isolate_ltr(text: str) -> str:
    """Изолировать LTR-фрагмент в арабском тексте (номер заказа, сумма, ссылка)."""
    return f"{LRI}{text}{PDI}"


def isolate_rtl(text: str) -> str:
    """Изолировать RTL-фрагмент (например, арабский текст внутри LTR-строки)."""
    return f"\u2067{text}{PDI}"


def apply_rtl_marks(text: str, locale: str) -> str:
    """Для арабского добавить LRM в начало строки, если она начинается с LTR-символа.

    Простая защита от «прыжка» знака препинания/валюты; визуальный RTL
    всё равно проверяется вручную на iOS/Android/Desktop.
    """
    if locale != "ar" or not text:
        return text
    first = text.lstrip()[:1]
    if first and (first.isascii() and (first.isalnum() or first in "([{")):
        return LRM + text
    return text
