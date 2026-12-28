"""Тесты стартового набора базы знаний и скрипта ``scripts/seed_knowledge.py``.

Проверяют правила админки для всех 22 записей (ключи, категории, 4 локали,
лимиты длины, запрет цен/стоимости и символов HTML), совпадение цитат
кнопок/команд с локалями, чистую логику планирования (идемпотентность,
обновление только изменённого) и вспомогательные функции скрипта. Без БД.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest

from app.ai.redaction import contains_price_terms
from app.config import Settings
from app.domain.knowledge.seed import (
    ExistingEntry,
    ExistingTranslation,
    SeedPlan,
    existing_from_seed,
    plan_seed,
    validate_seed,
)
from app.domain.knowledge.seed_data import (
    KNOWLEDGE_SEED,
    KnowledgeEntrySeed,
    KnowledgeTranslationSeed,
)
from app.i18n.translator import LOCALES_DIR, SUPPORTED_LOCALES
from app.services.knowledge_admin import (
    KEY_PATTERN,
    MAX_ANSWER_LENGTH,
    MAX_CATEGORY_LENGTH,
    MAX_QUESTION_LENGTH,
    MAX_SORT_ORDER,
)

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "seed_knowledge.py"

# Цитаты-примеры пользовательских фраз и слов, а не подписи кнопок/команд.
NON_LABEL_QUOTES = frozenset(
    {
        "Sizda nimalar bor?",
        "Mol go‘shtli samsadan 2 paket xohlayman",
        "Bugun qancha litr sharbat bor?",
        "Что у вас есть?",
        "Хочу 2 упаковки самсы с говядиной",
        "Сколько литров сока на сегодня?",
        "What do you have?",
        "I want 2 packs of beef samosa",
        "How much juice is available today?",
        "ماذا لديكم؟",
        "أريد عبوتين من السمبوسة باللحم البقري",
        "كم لترًا من العصير متاح اليوم؟",
        # Примеры фраз для самовывоза из свободного текста (how_to_order).
        "tovuqli samsa olib ketish uchun",
        "хочу самсу с курицей самовывоз",
        "I want chicken samosa for pickup",
        "أريد سمبوسة بالدجاج للاستلام من الفرع",
        "uyg‘onishi",
        "просыпаться",
        "waking up",
    }
)


def _load_script() -> Any:
    spec = importlib.util.spec_from_file_location("seed_knowledge_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _catalog_values(locale: str) -> list[str]:
    data = json.loads((LOCALES_DIR / f"{locale}.json").read_text(encoding="utf-8"))
    values: list[str] = []
    for value in data.values():
        if isinstance(value, str):
            values.append(value)
        elif isinstance(value, dict):
            values.extend(str(item) for item in value.values())
    return values


def _quoted(text: str) -> list[str]:
    found: list[str] = []
    for left, right in (("«", "»"), ("“", "”"), ("„", "“")):
        pattern = re.escape(left) + r"([^" + re.escape(left + right) + r"]+)" + re.escape(right)
        found.extend(re.findall(pattern, text))
    return found


# ---------- Содержимое стартового набора ----------


def test_seed_passes_admin_validation() -> None:
    assert validate_seed() == []


def test_seed_has_expected_core_entries() -> None:
    keys = [entry.key for entry in KNOWLEDGE_SEED]
    assert len(keys) == len(set(keys))
    assert len(keys) >= 22
    expected = {
        "how_to_order",
        "products",
        "bot_menu_and_commands",
        "change_language",
        "delivery",
        "delivery_time",
        "pickup",
        "working_hours_location",
        "payment",
        "order_dates",
        "date_unavailable",
        "samosa_pack",
        "ingredients_allergens",
        "order_statuses",
        "final_terms",
        "cancel_or_change_order",
        "contact_operator",
        "ai_assistant",
        "ai_privacy",
        "personal_data",
        "bot_not_responding",
        "orders_paused",
    }
    assert expected <= set(keys)


@pytest.mark.parametrize("entry", KNOWLEDGE_SEED, ids=lambda entry: entry.key)
def test_seed_entry_rules(entry: KnowledgeEntrySeed) -> None:
    assert KEY_PATTERN.fullmatch(entry.key)
    assert 0 < len(entry.category) <= MAX_CATEGORY_LENGTH
    assert 0 <= entry.sort_order <= MAX_SORT_ORDER
    assert set(entry.translations) == set(SUPPORTED_LOCALES)
    for locale, translation in entry.translations.items():
        assert translation.question.strip() == translation.question
        assert translation.answer.strip() == translation.answer
        assert 0 < len(translation.question) <= MAX_QUESTION_LENGTH, (entry.key, locale)
        assert 0 < len(translation.answer) <= MAX_ANSWER_LENGTH, (entry.key, locale)
        for text in (translation.question, translation.answer):
            assert not contains_price_terms(text), (entry.key, locale)
            for char in ("<", ">", "&"):
                assert char not in text, (entry.key, locale, char)


def test_seed_sort_orders_are_unique_and_ascending() -> None:
    orders = [entry.sort_order for entry in KNOWLEDGE_SEED]
    assert len(set(orders)) == len(orders)
    assert orders == sorted(orders)


def test_seed_quoted_button_labels_and_commands_match_locales() -> None:
    catalogs = {locale: _catalog_values(locale) for locale in SUPPORTED_LOCALES}
    missing: list[str] = []
    for entry in KNOWLEDGE_SEED:
        for locale, translation in entry.translations.items():
            values = catalogs[locale]
            for quote in _quoted(translation.question) + _quoted(translation.answer):
                if len(quote) <= 1 or "…" in quote or quote in NON_LABEL_QUOTES:
                    continue
                if not any(quote in value for value in values):
                    missing.append(f"{entry.key}/{locale}: {quote!r}")
    assert missing == []


def test_seed_mentions_real_labels_and_commands() -> None:
    by_key = {entry.key: entry for entry in KNOWLEDGE_SEED}
    expected = {
        "how_to_order": ("Buyurtma berish", "Заказать", "Order", "اطلب الآن"),
        "change_language": ("Til", "Язык", "Language", "اللغة"),
        "contact_operator": ("Yordam", "Помощь", "Help", "المساعدة"),
        "payment": ("naqd pul", "наличными", "cash", "نقدًا"),
        "ai_privacy": ("/privacy", "/privacy", "/privacy", "/privacy"),
    }
    for key, snippets in expected.items():
        for locale, snippet in zip(SUPPORTED_LOCALES, snippets, strict=True):
            text = by_key[key].translations[locale].question + "\n" + (
                by_key[key].translations[locale].answer
            )
            assert snippet in text, (key, locale, snippet)
    for command in ("/start", "/menu", "/order", "/language", "/help", "/cancel", "/support"):
        assert any(
            command in translation.answer
            for entry in KNOWLEDGE_SEED
            for translation in entry.translations.values()
        ), command


# ---------- Проверка правил (негативные случаи) ----------


def test_validate_seed_reports_rule_violations() -> None:
    bad = KnowledgeEntrySeed(
        key="Bad Key!",
        category="x" * (MAX_CATEGORY_LENGTH + 1),
        sort_order=MAX_SORT_ORDER + 1,
        translations={
            "uz": KnowledgeTranslationSeed(question="Savol", answer="Javob"),
            "ru": KnowledgeTranslationSeed(question="Какая цена?", answer="Просто <b>текст</b>"),
            "ar": KnowledgeTranslationSeed(question="سؤال", answer="ا" * (MAX_ANSWER_LENGTH + 1)),
        },
    )
    problems = validate_seed([bad])
    text = "\n".join(problems)
    assert "некорректный ключ" in text
    assert "некорректная категория" in text
    assert "sort_order" in text
    assert "локали" in text and "en" in text
    assert "knowledge_price_terms" in text
    assert "символы HTML" in text
    assert "knowledge_invalid_text" in text


def test_validate_seed_reports_duplicates_edges_and_placeholders() -> None:
    base = KNOWLEDGE_SEED[0]
    partial = KnowledgeEntrySeed(
        key=base.key,
        category=" " + base.category,
        sort_order=base.sort_order,
        translations={
            "ru": KnowledgeTranslationSeed(
                question=" " + base.translations["ru"].question,
                answer="Ответ с {number}",
            ),
        },
    )
    problems = validate_seed([base, partial])
    text = "\n".join(problems)
    assert "ключ повторяется" in text
    assert "лишними пробелами" in text
    assert "пробелы по краям" in text
    assert "фигурные скобки" in text
    assert "uz" in text and "en" in text


# ---------- Планирование (чистая логика, без БД) ----------


def test_plan_creates_everything_on_empty_database() -> None:
    plan = plan_seed({})
    assert plan.entries_create == tuple(entry.key for entry in KNOWLEDGE_SEED)
    assert plan.entries_update == ()
    assert len(plan.translations_create) == len(KNOWLEDGE_SEED) * len(SUPPORTED_LOCALES)
    assert plan.translations_update == ()
    assert plan.has_changes
    assert plan.counts()["entries_create"] == len(KNOWLEDGE_SEED)


def test_plan_is_idempotent_when_seed_already_applied() -> None:
    plan = plan_seed(existing_from_seed())
    assert plan == SeedPlan()
    assert not plan.has_changes
    assert plan.counts() == {
        "entries_create": 0,
        "entries_update": 0,
        "translations_create": 0,
        "translations_update": 0,
    }


def test_plan_updates_only_changed_entry_and_translation() -> None:
    existing = existing_from_seed()
    target = KNOWLEDGE_SEED[0]
    existing[target.key] = ExistingEntry(
        category="Старая категория",
        sort_order=999,
        is_active=False,
        translations={
            **existing[target.key].translations,
            "ru": ExistingTranslation(question="Старый вопрос", answer="Старый ответ"),
        },
    )
    plan = plan_seed(existing)
    assert plan.entries_create == ()
    assert plan.entries_update == (target.key,)
    assert plan.translations_create == ()
    assert plan.translations_update == ((target.key, "ru"),)


def test_plan_adds_missing_translation_without_touching_entry() -> None:
    existing = existing_from_seed()
    target = KNOWLEDGE_SEED[1]
    translations = dict(existing[target.key].translations)
    del translations["ar"]
    existing[target.key] = ExistingEntry(
        category=target.category,
        sort_order=target.sort_order,
        is_active=True,
        translations=translations,
    )
    plan = plan_seed(existing)
    assert plan.entries_create == ()
    assert plan.entries_update == ()
    assert plan.translations_create == ((target.key, "ar"),)
    assert plan.translations_update == ()


def test_plan_ignores_admin_entries_not_in_seed() -> None:
    existing = existing_from_seed()
    existing["custom_admin_faq"] = ExistingEntry(
        category="Своё",
        sort_order=5,
        is_active=True,
        translations={},
    )
    assert plan_seed(existing) == SeedPlan()


# ---------- Скрипт seed_knowledge.py ----------


def test_script_parser_defaults_and_flags() -> None:
    parser = _load_script().build_parser()
    defaults = parser.parse_args([])
    assert defaults.dry_run is False
    assert defaults.env_file is None
    assert defaults.database_url is None
    assert defaults.pooled is False
    assert defaults.timeout == 15.0
    flags = parser.parse_args(
        ["--dry-run", "--env-file", ".run/neon.env", "--pooled", "--timeout", "12"]
    )
    assert flags.dry_run is True
    assert flags.env_file == ".run/neon.env"
    assert flags.pooled is True
    assert flags.timeout == 12.0


def test_script_resolves_direct_pooled_and_override_urls() -> None:
    script = _load_script()
    settings = Settings(
        _env_file=None,
        database_url="postgresql://user:pass@pooled.example/db",
        database_direct_url="postgresql://user:pass@direct.example/db",
    )
    assert "@direct.example" in script.resolve_database_url(settings)
    assert "@pooled.example" in script.resolve_database_url(settings, pooled=True)
    override = script.resolve_database_url(
        settings, override="postgresql://user:pass@override.example/db"
    )
    assert override.startswith("postgresql+asyncpg://")
    assert "@override.example" in override
    assert script.resolve_database_url(
        settings, override="postgresql://user:pass@override.example/db", pooled=True
    ) == override
    with pytest.raises(script.SeedError):
        script.resolve_database_url(settings, override="sqlite:///tmp.db")


def test_script_redacts_password_in_error_text() -> None:
    script = _load_script()
    masked = script.redact("postgresql://user:very-secret@host:5432/db?ssl=require")
    assert "very-secret" not in masked
    assert "postgresql://user:***@host:5432/db?ssl=require" == masked
    assert script.redact("connection refused") == "connection refused"


def test_script_load_settings_rejects_missing_env_file(tmp_path: Path) -> None:
    script = _load_script()
    with pytest.raises(script.SeedError):
        script.load_settings(str(tmp_path / "missing.env"))
