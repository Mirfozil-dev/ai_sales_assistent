from __future__ import annotations

import pytest

from app.ai.redaction import contains_price_terms, contains_sensitive_data


@pytest.mark.parametrize(
    "text",
    [
        "Мой телефон +20 100 123 4567",
        "позвоните 01001234567",
        "почта test.user@example.com",
        "ул. Ленина 5, кв. 3",
        "I live at 12 Main street, building 4",
        "Manzil: ko'cha 5 uy 2",
        "меня зовут Иван",
        "my name is John",
        "اسمي أحمد",
        "@some_user напиши мне",
        "заказ №12345",
        "order #98765",
        "карта 3009 1234 5678 9012",
        "IBAN EG380019000500000000263180002",
        "30.123456, 31.234567",
        "شارع النصر عمارة 5",
    ],
)
def test_sensitive_text_is_detected(text: str) -> None:
    assert contains_sensitive_data(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "добавь 2 упаковки самсы",
        "Сколько стоит доставка?",
        "Какие напитки есть?",
        "хочу 8 штук",
        "hello, I want samosa",
        "menu",
        "",
        "   ",
        None,
    ],
)
def test_clean_text_is_allowed(text: str | None) -> None:
    assert contains_sensitive_data(text) is False


@pytest.mark.parametrize(
    "text",
    [
        "Доставка 100 EGP",
        "цена 100",
        "стоимость доставки",
        "$5 за заказ",
        "price depends on the zone",
        "سعر التوصيل",
    ],
)
def test_price_terms_are_detected(text: str) -> None:
    assert contains_price_terms(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "Оплата наличными при получении.",
        "Где самовывоз?",
        "Как оплатить?",
        "Can I pay in cash?",
        "Самса с говядиной, упаковка 4 шт.",
        "",
        None,
    ],
)
def test_price_free_text_is_allowed(text: str | None) -> None:
    assert contains_price_terms(text) is False
