"""Лучшая попытка распознать личные данные/адрес/номер до вызова AI.

Фильтр намеренно осторожный: при срабатывании AI не вызывается, клиенту
предлагаются кнопки. Полной гарантией redaction не является, поэтому в AI
не отправляются также Telegram ID, имя, состав заказа и переписка.
"""

from __future__ import annotations

import re

# Телефон/координаты/длинные номера (заказ, Telegram ID, карта) и e-mail.
_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b", re.UNICODE)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d\s\-().]{6,}\d)(?!\d)")
_LONG_NUMBERS_RE = re.compile(r"\d{5,}")
_COORDS_RE = re.compile(r"-?\d{1,3}\.\d{4,}\s*[,; ]\s*-?\d{1,3}\.\d{4,}")
_USERNAME_RE = re.compile(r"(?<![\w@])@[A-Za-z][A-Za-z0-9_]{3,}")
_ORDER_NUMBER_RE = re.compile(
    r"\b(?:заказ|заказа|order|buyurtma|طلب)\s*[№#]?\s*\d{2,}", re.IGNORECASE | re.UNICODE
)
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,}\b")
_NAME_INTRO_RE = re.compile(
    r"(?:\bменя\s+зовут\b|\bмо[её]\s+имя\b|\bmy\s+name\s+is\b|\bismim\b|"
    r"\bmening\s+ismim\b|اسمي)",
    re.IGNORECASE | re.UNICODE,
)
_ADDRESS_RE = re.compile(
    r"(?:"
    r"\b(?:ул\.?|улица|проспект|переулок|дом|кв\.?|квартира|корпус|строение|"
    r"этаж|подъезд|адрес|квартиры)\b"
    r"|\b(?:street|st\.?|avenue|ave\.?|road|rd\.?|building|bldg\.?|apartment|"
    r"apt\.?|flat|floor|address|house\s+number)\b"
    r"|\b(?:ko['‘’ʻ]?cha(?:si)?|mahalla(?:si)?|kvartira|manzil|uy\s+raqami|"
    r"tumani|uy\s*:)\b"
    r"|شارع|عنوان|عمارة|شقة|طابق|منزل|حي\s"
    r")",
    re.IGNORECASE | re.UNICODE,
)


def contains_sensitive_data(text: str | None) -> bool:
    """True, если в тексте есть признаки PII/адреса/номера — AI вызывать нельзя."""
    if not text:
        return False
    cleaned = text.strip()
    if not cleaned:
        return False
    return any(
        pattern.search(cleaned)
        for pattern in (
            _EMAIL_RE,
            _COORDS_RE,
            _PHONE_RE,
            _LONG_NUMBERS_RE,
            _USERNAME_RE,
            _ORDER_NUMBER_RE,
            _IBAN_RE,
            _NAME_INTRO_RE,
            _ADDRESS_RE,
        )
    )


# Признаки валют/сумм/цен: такие записи FAQ не отправляются в AI, а текст
# с ценами не считается «чистым» для AI-payload.
_PRICE_TERMS_RE = re.compile(
    r"(?:"
    r"\b(?:EGP|USD|EUR|SAR|AED|сум(?:ов|а)?|руб(?:лей|\.)?|доллар(?:ов|а)?|"
    r"фунт(?:ов|а)?|جنيه|ريال|درهم)\b"
    r"|[$€£]"
    r"|\b\d+(?:[.,]\d+)?\s*(?:EGP|USD|EUR|SAR|AED|сум|руб|جنيه|ريال|درهم)\b"
    r"|\b(?:стоимость|стоимости|цена|цены|цену|прайс|price|narx(?:i|lari)?|سعر|تكلفة)\b"
    r")",
    re.IGNORECASE | re.UNICODE,
)


def contains_price_terms(text: str | None) -> bool:
    """True, если в тексте есть валюта, сумма или упоминание цены/стоимости."""
    if not text:
        return False
    return bool(_PRICE_TERMS_RE.search(text))
