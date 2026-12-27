from __future__ import annotations

import logging
from copy import deepcopy
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.i18n.formatters import (
    LRI,
    LRM,
    PDI,
    apply_rtl_marks,
    format_date,
    format_money,
    isolate_ltr,
)
from app.i18n.translator import (
    SUPPORTED_LOCALES,
    CatalogError,
    Translator,
    get_translator,
    load_catalogs,
    validate_catalogs,
)

DOCS_TRANSLATIONS = Path(__file__).resolve().parents[1] / "docs" / "11-content-and-translations.md"


def test_catalogs_have_same_keys_and_no_validation_errors() -> None:
    catalogs = load_catalogs()
    assert tuple(catalogs) == SUPPORTED_LOCALES
    assert validate_catalogs(catalogs) == []
    sizes = {len(catalog) for catalog in catalogs.values()}
    assert sizes == {501}


def test_catalog_keys_match_docs_table() -> None:
    text = DOCS_TRANSLATIONS.read_text(encoding="utf-8")
    doc_keys = {
        line.split("|")[1].strip().strip("`").strip()
        for line in text.splitlines()
        if line.startswith("| `")
    }
    assert doc_keys == set(load_catalogs()["ru"])


def test_admin_calendar_date_keyboard_labels_are_translated() -> None:
    from app.channels.telegram.keyboards import admin_calendar_date_keyboard

    translator = get_translator()
    skus = ["samosa_beef", "samosa_chicken", "tomato_juice_1l"]
    for locale in SUPPORTED_LOCALES:
        for is_open in (False, True):
            keyboard = admin_calendar_date_keyboard(
                translator,
                locale,
                day=date(2026, 12, 28),
                is_open=is_open,
                product_skus=skus,
            )
            texts = [button["text"] for row in keyboard["inline_keyboard"] for button in row]
            assert all(text.strip() and not text.startswith("admin.") for text in texts), texts
            expected_key = "admin.calendar.close" if is_open else "admin.calendar.open"
            assert translator.t(locale, expected_key) in texts
            assert translator.t(locale, expected_key) != expected_key


def test_basic_translations_and_interpolation() -> None:
    translator = get_translator()
    assert translator.t("ru", "language.choose") == "Выберите язык"
    assert translator.t("uz", "language.choose") == "Tilni tanlang"
    assert translator.t("en", "language.choose") == "Choose a language"
    assert translator.t("ar", "language.choose") == "اختر اللغة"

    ru = translator.t("ru", "review.delivery_nasr_estimate", fee="100.00")
    assert ru == "Примерно по Nasr City: 100.00 EGP. Точную стоимость подтвердит администратор."
    assert "100.00 EGP" in translator.t("en", "review.delivery_nasr_estimate", fee="100.00")
    assert "100.00" in translator.t("ar", "review.delivery_nasr_estimate", fee="100.00")


def test_unknown_locale_and_missing_key_fall_back_to_english(
    caplog: pytest.LogCaptureFixture,
) -> None:
    translator = Translator()
    with caplog.at_level(logging.ERROR):
        assert translator.t("de", "language.choose") == "Choose a language"
    assert "i18n_unknown_locale" in caplog.text

    caplog.clear()
    # Имитируем отсутствие ключа в русском словаре (в реальных файлах его нет только при ошибке).
    del translator._catalogs["ru"]["menu.order"]  # noqa: SLF001
    with caplog.at_level(logging.ERROR):
        assert translator.t("ru", "menu.order") == "Order"
    assert "i18n_missing_key_fallback" in caplog.text

    assert translator.t("ru", "no.such.key") == "no.such.key"


def test_missing_placeholder_param_is_left_intact(caplog: pytest.LogCaptureFixture) -> None:
    translator = Translator()
    with caplog.at_level(logging.ERROR):
        text = translator.t("ru", "review.delivery_nasr_estimate")
    assert text == "Примерно по Nasr City: {fee} EGP. Точную стоимость подтвердит администратор."
    assert "i18n_missing_param" in caplog.text


def test_validation_detects_problems() -> None:
    catalogs = load_catalogs()

    broken = deepcopy(catalogs)
    broken["ru"]["review.delivery_nasr_estimate"] = "Без плейсхолдера"
    problems = validate_catalogs(broken)
    assert any("плейсхолдеры" in problem for problem in problems)
    with pytest.raises(CatalogError):
        Translator(broken)

    empty = deepcopy(catalogs)
    empty["en"]["language.choose"] = "   "
    assert any("пустое значение" in problem for problem in validate_catalogs(empty))

    extra = deepcopy(catalogs)
    extra["uz"]["only.en"] = "x"
    assert any("лишние ключи" in problem for problem in validate_catalogs(extra))

    missing = deepcopy(catalogs)
    del missing["ar"]["menu.order"]
    assert any("отсутствуют ключи" in problem for problem in validate_catalogs(missing))


def test_plural_forms_resolved_by_cldr() -> None:
    catalogs = {
        "en": {"items": {"one": "{count} item", "other": "{count} items"}},
        "ru": {
            "items": {
                "one": "{count} товар",
                "few": "{count} товара",
                "many": "{count} товаров",
                "other": "{count} товара",
            }
        },
        "uz": {"items": {"one": "{count} dona", "other": "{count} dona"}},
        "ar": {
            "items": {
                "zero": "zero {count}",
                "one": "one {count}",
                "two": "two {count}",
                "few": "few {count}",
                "many": "many {count}",
                "other": "other {count}",
            }
        },
    }
    translator = Translator(catalogs)
    assert translator.t("ru", "items", count=1) == "1 товар"
    assert translator.t("ru", "items", count=2) == "2 товара"
    assert translator.t("ru", "items", count=5) == "5 товаров"
    assert translator.t("ru", "items", count=21) == "21 товар"
    assert translator.t("en", "items", count=2) == "2 items"
    assert translator.t("ar", "items", count=0) == "zero 0"
    assert translator.t("ar", "items", count=2) == "two 2"
    assert translator.t("uz", "items", count=3) == "3 dona"


def test_money_formatting_uses_decimal_and_currency_label() -> None:
    assert format_money(Decimal("125"), "ru") == "125.00 EGP"
    assert format_money(Decimal("85.5"), "en") == "85.50 EGP"
    assert format_money(Decimal("100.00"), "uz") == "100.00 EGP"
    assert format_money(Decimal("100.00"), "ar") == "100.00 جنيه مصري"
    assert format_money(Decimal("100.00"), "de") == "100.00 EGP"


def test_date_formatting_per_locale() -> None:
    ru = format_date(date(2026, 12, 23), "ru")
    assert "23" in ru and "декабря" in ru
    assert "23" in format_date(date(2026, 12, 23), "en")
    assert format_date(date(2026, 12, 23), "ar")


def test_rtl_isolates() -> None:
    wrapped = isolate_ltr("125.00 EGP")
    assert wrapped == f"{LRI}125.00 EGP{PDI}"
    assert apply_rtl_marks("125.00 EGP", "ar") == LRM + "125.00 EGP"
    assert apply_rtl_marks("مرحبًا", "ar") == "مرحبًا"
    assert apply_rtl_marks("125.00 EGP", "ru") == "125.00 EGP"
