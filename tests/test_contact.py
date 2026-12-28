from __future__ import annotations

from app.domain.ordering.contact import (
    MAX_FIRST_NAME_LENGTH,
    normalize_first_name,
    normalize_phone,
    normalize_telegram_username,
)


def test_normalize_phone_accepts_formatted_numbers() -> None:
    assert normalize_phone("+20 100 123 4567") == "+201001234567"
    assert normalize_phone("+20 (100) 123-4567") == "+201001234567"
    assert normalize_phone("01001234567") == "01001234567"
    assert normalize_phone("  00201001234567 ") == "+201001234567"
    assert normalize_phone("1234567") == "1234567"
    assert normalize_phone("123456789012345") == "123456789012345"


def test_normalize_phone_rejects_invalid_values() -> None:
    assert normalize_phone(None) is None
    assert normalize_phone("") is None
    assert normalize_phone("   ") is None
    assert normalize_phone("123456") is None  # меньше 7 цифр
    assert normalize_phone("1234567890123456") is None  # больше 15 цифр
    assert normalize_phone("not a phone") is None
    assert normalize_phone("+20abc1001234567") is None
    assert normalize_phone("+20+1001234567") is None  # плюс не в начале
    assert normalize_phone("20+1001234567") is None
    assert normalize_phone("00") is None
    assert normalize_phone("1234567890123456789012345678901234") is None
    assert normalize_phone("١٢٣٤٥٦٧٨") is None  # только латинские цифры


def test_normalize_telegram_username() -> None:
    assert normalize_telegram_username("@tester") == "tester"
    assert normalize_telegram_username(" tester ") == "tester"
    assert normalize_telegram_username("User_123") == "User_123"
    assert normalize_telegram_username(None) is None
    assert normalize_telegram_username("") is None
    assert normalize_telegram_username("@") is None
    assert normalize_telegram_username("bad name") is None
    assert normalize_telegram_username("a" * 65) is None
    assert normalize_telegram_username("кириллица") is None


def test_normalize_first_name() -> None:
    assert normalize_first_name("  Aziz  ") == "Aziz"
    assert normalize_first_name("") is None
    assert normalize_first_name("   ") is None
    assert normalize_first_name(None) is None
    assert normalize_first_name("x" * 300) == "x" * MAX_FIRST_NAME_LENGTH
