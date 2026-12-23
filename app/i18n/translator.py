"""Переводы интерфейса: ключи, плюрализация (Babel/CLDR), fallback на английский.

Все строки — в ``app/i18n/locales/{uz,ru,en,ar}.json``. При старте приложения
выполняется строгая проверка словарей: одинаковый набор ключей, одинаковые
плейсхолдеры, непустые строки, корректные формы множественного числа.
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from babel import Locale

logger = logging.getLogger(__name__)

SUPPORTED_LOCALES: tuple[str, ...] = ("uz", "ru", "en", "ar")
FALLBACK_LOCALE = "en"
LOCALES_DIR = Path(__file__).resolve().parent / "locales"

PLACEHOLDER_PATTERN = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
PLURAL_FORMS = frozenset({"zero", "one", "two", "few", "many", "other"})

TranslationValue = str | dict[str, str]
Catalog = dict[str, TranslationValue]


class CatalogError(RuntimeError):
    """Ошибка в файлах локалей (пустой ключ, расхождение ключей/плейсхолдеров)."""


def _placeholders(text: str) -> frozenset[str]:
    return frozenset(PLACEHOLDER_PATTERN.findall(text))


def _value_placeholders(value: TranslationValue) -> frozenset[str]:
    if isinstance(value, str):
        return _placeholders(value)
    result: set[str] = set()
    for form in value.values():
        result |= _placeholders(form)
    return frozenset(result)


def _load_catalog(path: Path) -> Catalog:
    with path.open(encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict):
        raise CatalogError(f"{path.name}: ожидается JSON-объект")
    return raw


def load_catalogs(locales_dir: Path = LOCALES_DIR) -> dict[str, Catalog]:
    catalogs: dict[str, Catalog] = {}
    for locale in SUPPORTED_LOCALES:
        path = locales_dir / f"{locale}.json"
        if not path.is_file():
            raise CatalogError(f"Нет файла локали: {path}")
        catalogs[locale] = _load_catalog(path)
    return catalogs


def validate_catalogs(catalogs: dict[str, Catalog]) -> list[str]:
    """Вернуть список проблем; пустой список — словари корректны."""
    problems: list[str] = []
    reference = catalogs.get(FALLBACK_LOCALE, {})
    reference_keys = set(reference)

    for locale, catalog in catalogs.items():
        keys = set(catalog)
        if keys != reference_keys:
            missing = sorted(reference_keys - keys)
            extra = sorted(keys - reference_keys)
            if missing:
                problems.append(f"{locale}: отсутствуют ключи {missing[:10]}")
            if extra:
                problems.append(f"{locale}: лишние ключи {extra[:10]}")

        babel_locale = Locale.parse(locale)
        for key, value in catalog.items():
            if isinstance(value, str):
                if not value.strip():
                    problems.append(f"{locale}: пустое значение {key}")
                continue
            if not isinstance(value, dict) or not value:
                problems.append(f"{locale}: {key}: значение должно быть строкой или формами")
                continue
            unknown_forms = set(value) - PLURAL_FORMS
            if unknown_forms:
                problems.append(f"{locale}: {key}: неизвестные формы {sorted(unknown_forms)}")
            if "other" not in value:
                problems.append(f"{locale}: {key}: нет формы 'other'")
            for form, text in value.items():
                if not isinstance(text, str) or not text.strip():
                    problems.append(f"{locale}: {key}.{form}: пустая форма")
            for count in range(0, 101):
                category = babel_locale.plural_form(count)
                if category not in value and "other" not in value:
                    problems.append(f"{locale}: {key}: нет формы для count={count}")
                    break

    # Плейсхолдеры должны совпадать во всех локалях.
    for key in sorted(reference_keys):
        expected = _value_placeholders(reference[key])
        for locale, catalog in catalogs.items():
            if locale == FALLBACK_LOCALE or key not in catalog:
                continue
            actual = _value_placeholders(catalog[key])
            if actual != expected:
                problems.append(
                    f"{key}: {locale} плейсхолдеры {sorted(actual)} != en {sorted(expected)}"
                )
    return problems


class _SafeParams(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        logger.error("i18n_missing_param", extra={"fields": [key]})
        return "{" + key + "}"


class Translator:
    """t(locale, key, **params) с плюрализацией по CLDR и fallback на английский."""

    def __init__(self, catalogs: dict[str, Catalog] | None = None) -> None:
        self._catalogs = catalogs if catalogs is not None else load_catalogs()
        problems = validate_catalogs(self._catalogs)
        if problems:
            raise CatalogError("Ошибки в локалях: " + "; ".join(problems))
        self._babel_locales = {locale: Locale.parse(locale) for locale in SUPPORTED_LOCALES}

    @property
    def locales(self) -> tuple[str, ...]:
        return SUPPORTED_LOCALES

    def has_key(self, key: str, locale: str = FALLBACK_LOCALE) -> bool:
        return key in self._catalogs.get(locale, {})

    def keys(self, locale: str = FALLBACK_LOCALE) -> frozenset[str]:
        return frozenset(self._catalogs.get(locale, {}))

    def _lookup(self, locale: str, key: str) -> TranslationValue | None:
        value = self._catalogs.get(locale, {}).get(key)
        if value is not None:
            return value
        if locale != FALLBACK_LOCALE:
            logger.error("i18n_missing_key_fallback", extra={"fields": [key]})
            return self._catalogs.get(FALLBACK_LOCALE, {}).get(key)
        logger.error("i18n_missing_key", extra={"fields": [key]})
        return None

    def _select_form(
        self,
        locale: str,
        key: str,
        value: TranslationValue,
        count: int | float | None,
    ) -> str:
        if isinstance(value, str):
            return value
        effective_count = 0 if count is None else count
        category = self._babel_locales[locale].plural_form(effective_count)
        text = value.get(category) or value.get("other")
        if text is None:  # защищено validate_catalogs, но не падаем в runtime
            logger.error("i18n_missing_plural_form", extra={"fields": [f"{key}.{category}"]})
            return key
        return text

    def t(
        self,
        locale: str,
        key: str,
        *,
        count: int | float | None = None,
        **params: Any,
    ) -> str:
        target_locale = locale if locale in self._catalogs else FALLBACK_LOCALE
        if target_locale != locale:
            logger.error("i18n_unknown_locale", extra={"fields": [str(locale)]})
        value = self._lookup(target_locale, key)
        if value is None:
            return key
        template = self._select_form(target_locale, key, value, count)
        values: dict[str, Any] = dict(params)
        if count is not None:
            values.setdefault("count", count)
        try:
            return template.format_map(_SafeParams(values))
        except (ValueError, IndexError, KeyError):
            logger.error("i18n_format_error", extra={"fields": [key]})
            return template


@lru_cache(maxsize=1)
def get_translator() -> Translator:
    return Translator()
