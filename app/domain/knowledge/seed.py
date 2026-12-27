"""Проверка и планирование наполнения базы знаний стартовым набором FAQ.

Чистые функции без обращений к БД: ``validate_seed`` проверяет записи
``KNOWLEDGE_SEED`` по тем же правилам, что и админка, а ``plan_seed``
сравнивает желаемое состояние с текущим и возвращает список вставок и
обновлений. Скрипт ``scripts/seed_knowledge.py`` применяет план в транзакции.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from app.domain.knowledge.seed_data import (
    KNOWLEDGE_SEED,
    KnowledgeEntrySeed,
)
from app.i18n.translator import SUPPORTED_LOCALES
from app.services.knowledge_admin import (
    KnowledgeAdminError,
    validate_category,
    validate_key,
    validate_sort_order,
    validate_translation_text,
)

HTML_UNSAFE_CHARS: tuple[str, ...] = ("<", ">", "&")
_PLACEHOLDER_RE = re.compile(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}")


@dataclass(frozen=True, slots=True)
class ExistingTranslation:
    question: str
    answer: str


@dataclass(frozen=True, slots=True)
class ExistingEntry:
    category: str
    sort_order: int
    is_active: bool
    translations: Mapping[str, ExistingTranslation] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SeedPlan:
    """Разница между текущей БД и стартовым набором (только по key из seed)."""

    entries_create: tuple[str, ...] = ()
    entries_update: tuple[str, ...] = ()
    translations_create: tuple[tuple[str, str], ...] = ()
    translations_update: tuple[tuple[str, str], ...] = ()

    @property
    def has_changes(self) -> bool:
        return bool(
            self.entries_create
            or self.entries_update
            or self.translations_create
            or self.translations_update
        )

    def counts(self) -> dict[str, int]:
        return {
            "entries_create": len(self.entries_create),
            "entries_update": len(self.entries_update),
            "translations_create": len(self.translations_create),
            "translations_update": len(self.translations_update),
        }


def validate_seed(
    seed: Iterable[KnowledgeEntrySeed] = KNOWLEDGE_SEED,
) -> list[str]:
    """Вернуть список проблем стартового набора (пустой список — всё верно)."""
    problems: list[str] = []
    seen_keys: set[str] = set()
    expected_locales = set(SUPPORTED_LOCALES)

    for index, entry in enumerate(seed):
        label = entry.key or f"#{index}"
        try:
            normalized_key = validate_key(entry.key)
        except KnowledgeAdminError:
            problems.append(f"{label}: некорректный ключ")
        else:
            if normalized_key != entry.key:
                problems.append(f"{label}: ключ должен быть в нижнем регистре без пробелов")
            if normalized_key in seen_keys:
                problems.append(f"{label}: ключ повторяется")
            seen_keys.add(normalized_key)

        try:
            normalized_category = validate_category(entry.category)
        except KnowledgeAdminError:
            problems.append(f"{label}: некорректная категория")
        else:
            if normalized_category != entry.category:
                problems.append(f"{label}: категория с лишними пробелами по краям")

        try:
            validate_sort_order(str(entry.sort_order))
        except KnowledgeAdminError:
            problems.append(f"{label}: sort_order вне диапазона 0..100000")

        locales = set(entry.translations)
        if locales != expected_locales:
            missing = ", ".join(sorted(expected_locales - locales)) or "-"
            extra = ", ".join(sorted(locales - expected_locales)) or "-"
            problems.append(f"{label}: локали (нет: {missing}; лишние: {extra})")

        for locale in SUPPORTED_LOCALES:
            translation = entry.translations.get(locale)
            if translation is None:
                continue
            for field_name, value in (
                ("question", translation.question),
                ("answer", translation.answer),
            ):
                try:
                    normalized = validate_translation_text(field_name, value)
                except KnowledgeAdminError as exc:
                    problems.append(f"{label}/{locale}/{field_name}: {exc.code}")
                    continue
                if normalized != value:
                    problems.append(f"{label}/{locale}/{field_name}: пробелы по краям")
                unsafe = [char for char in HTML_UNSAFE_CHARS if char in value]
                if unsafe:
                    problems.append(
                        f"{label}/{locale}/{field_name}: символы HTML (parse_mode=HTML)"
                    )
                if _PLACEHOLDER_RE.search(value):
                    problems.append(
                        f"{label}/{locale}/{field_name}: фигурные скобки шаблона в тексте"
                    )

    return problems


def plan_seed(
    existing: Mapping[str, ExistingEntry],
    seed: Iterable[KnowledgeEntrySeed] = KNOWLEDGE_SEED,
) -> SeedPlan:
    """Сравнить текущие записи (по key) со стартовым набором.

    Записи БД, которых нет в seed, не трогаются. Существующие записи из seed
    обновляются до актуальной категории/порядка и включаются (``is_active``).
    """
    entries_create: list[str] = []
    entries_update: list[str] = []
    translations_create: list[tuple[str, str]] = []
    translations_update: list[tuple[str, str]] = []

    for entry in seed:
        current = existing.get(entry.key)
        if current is None:
            entries_create.append(entry.key)
        elif (
            current.category,
            current.sort_order,
            bool(current.is_active),
        ) != (entry.category, entry.sort_order, True):
            entries_update.append(entry.key)

        for locale in SUPPORTED_LOCALES:
            desired = entry.translations[locale]
            current_translation = None if current is None else current.translations.get(locale)
            if current_translation is None:
                translations_create.append((entry.key, locale))
            elif (
                current_translation.question,
                current_translation.answer,
            ) != (desired.question, desired.answer):
                translations_update.append((entry.key, locale))

    return SeedPlan(
        entries_create=tuple(entries_create),
        entries_update=tuple(entries_update),
        translations_create=tuple(translations_create),
        translations_update=tuple(translations_update),
    )


def existing_from_seed(
    seed: Iterable[KnowledgeEntrySeed] = KNOWLEDGE_SEED,
) -> dict[str, ExistingEntry]:
    """Снимок «как будто seed уже применён» — для проверки идемпотентности."""
    return {
        entry.key: ExistingEntry(
            category=entry.category,
            sort_order=entry.sort_order,
            is_active=True,
            translations={
                locale: ExistingTranslation(
                    question=translation.question,
                    answer=translation.answer,
                )
                for locale, translation in entry.translations.items()
            },
        )
        for entry in seed
    }
