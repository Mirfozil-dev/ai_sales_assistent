#!/usr/bin/env python3
"""Идемпотентно наполнить базу знаний (FAQ) стартовым набором на 4 языках.

Запуск:
    python scripts/seed_knowledge.py --dry-run
    python scripts/seed_knowledge.py
    python scripts/seed_knowledge.py --env-file .run/neon.env --dry-run
    python scripts/seed_knowledge.py --env-file .run/neon.env
    python scripts/seed_knowledge.py --pooled
    python scripts/seed_knowledge.py --database-url postgresql://user:pass@host/db

По умолчанию берётся ``DATABASE_DIRECT_URL`` (если задан, иначе ``DATABASE_URL``)
из ``.env``; флаг ``--env-file`` подключает дополнительный файл с приоритетом
над ``.env`` (например, ``.run/neon.env`` для Neon), ``--pooled`` использует
``DATABASE_URL``. Записи обновляются по ``key``, переводы — по ``(key, locale)``,
записи включаются (``is_active=true``). Записи, созданные в админке и
отсутствующие в seed, не удаляются и не отключаются. URL и пароли не печатаются.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import Settings, get_settings, to_asyncpg_url
from app.db.models.catalog import KnowledgeEntry, KnowledgeTranslation
from app.domain.knowledge.seed import (
    ExistingEntry,
    ExistingTranslation,
    SeedPlan,
    plan_seed,
    validate_seed,
)
from app.domain.knowledge.seed_data import KNOWLEDGE_SEED

_PASSWORD_RE = re.compile(r"(://[^:/@\s]+:)[^@\s]+(@)")


class SeedError(RuntimeError):
    """Ошибка запуска seed (без секретов в тексте)."""


def redact(text: str) -> str:
    """Скрыть пароль в строке подключения перед выводом."""
    return _PASSWORD_RE.sub(r"\1***\2", text)


def load_settings(env_file: str | None) -> Settings:
    if not env_file:
        return get_settings()
    path = Path(env_file)
    if not path.is_file():
        raise SeedError(f"Файл env не найден: {path}")
    # Дополнительный файл читается после .env и переопределяет его значения.
    return Settings(_env_file=(".env", str(path)))


def resolve_database_url(
    settings: Settings, *, override: str | None = None, pooled: bool = False
) -> str:
    """Выбрать URL: --database-url > --pooled (DATABASE_URL) > direct."""
    if override and override.strip():
        url = to_asyncpg_url(override.strip())
    elif pooled:
        url = settings.sqlalchemy_database_url
    else:
        url = settings.sqlalchemy_direct_url
    if not url.startswith("postgresql+asyncpg://"):
        raise SeedError("Нужен PostgreSQL URL (postgresql://... или postgresql+asyncpg://...).")
    return url


def format_plan(plan: SeedPlan) -> str:
    return (
        f"записей: создать {len(plan.entries_create)}, обновить {len(plan.entries_update)}; "
        f"переводов: создать {len(plan.translations_create)}, "
        f"обновить {len(plan.translations_update)}"
    )


async def load_existing(session: AsyncSession) -> dict[str, ExistingEntry]:
    entries = (await session.execute(select(KnowledgeEntry))).scalars().all()
    translations = (await session.execute(select(KnowledgeTranslation))).scalars().all()
    by_entry: dict[uuid.UUID, dict[str, ExistingTranslation]] = {}
    for translation in translations:
        by_entry.setdefault(translation.entry_id, {})[translation.locale] = ExistingTranslation(
            question=translation.question,
            answer=translation.answer,
        )
    return {
        entry.key: ExistingEntry(
            category=entry.category,
            sort_order=entry.sort_order,
            is_active=bool(entry.is_active),
            translations=by_entry.get(entry.id, {}),
        )
        for entry in entries
    }


async def apply_plan(session: AsyncSession, plan: SeedPlan) -> None:
    seed_by_key = {entry.key: entry for entry in KNOWLEDGE_SEED}
    entries = {
        entry.key: entry
        for entry in (await session.execute(select(KnowledgeEntry))).scalars().all()
    }

    for key in plan.entries_create:
        source = seed_by_key[key]
        created = KnowledgeEntry(
            key=source.key,
            category=source.category,
            sort_order=source.sort_order,
            is_active=True,
        )
        session.add(created)
        entries[key] = created

    for key in plan.entries_update:
        source = seed_by_key[key]
        current = entries[key]
        current.category = source.category
        current.sort_order = source.sort_order
        current.is_active = True

    await session.flush()

    translations = {
        (row.entry_id, row.locale): row
        for row in (await session.execute(select(KnowledgeTranslation))).scalars().all()
    }
    for key, locale in plan.translations_create:
        source = seed_by_key[key].translations[locale]
        session.add(
            KnowledgeTranslation(
                entry_id=entries[key].id,
                locale=locale,
                question=source.question,
                answer=source.answer,
            )
        )
    for key, locale in plan.translations_update:
        source = seed_by_key[key].translations[locale]
        row = translations[(entries[key].id, locale)]
        row.question = source.question
        row.answer = source.answer

    await session.flush()


async def run(args: argparse.Namespace) -> int:
    problems = validate_seed()
    if problems:
        print("Стартовый набор не прошёл проверку:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    total_translations = sum(len(entry.translations) for entry in KNOWLEDGE_SEED)
    print(f"Проверка seed: OK ({len(KNOWLEDGE_SEED)} записей, {total_translations} переводов)")

    try:
        settings = load_settings(args.env_file)
        url = resolve_database_url(settings, override=args.database_url, pooled=args.pooled)
    except (SeedError, ValueError) as exc:
        print(f"Ошибка конфигурации: {redact(str(exc))}", file=sys.stderr)
        return 1

    connect_args: dict[str, Any] = {"timeout": args.timeout}
    if args.pooled and not args.database_url:
        # PgBouncer в transaction mode не поддерживает prepared statements asyncpg.
        connect_args["statement_cache_size"] = 0

    engine = create_async_engine(url, connect_args=connect_args, pool_pre_ping=True)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            async with session.begin():
                existing = await load_existing(session)
                plan = plan_seed(existing)
                if not plan.has_changes:
                    print("Изменений нет: база знаний уже соответствует seed.")
                    return 0
                if args.dry_run:
                    print(f"[dry-run] {format_plan(plan)}; изменения не записаны.")
                    return 0
                await apply_plan(session, plan)
        print(f"Готово: {format_plan(plan)}.")
        return 0
    except (SQLAlchemyError, OSError) as exc:
        print(f"Ошибка БД: {type(exc).__name__}: {redact(str(exc))}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Идемпотентно наполнить базу знаний стартовым набором FAQ (4 языка)."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="только показать, что будет создано/обновлено, без записи в БД",
    )
    parser.add_argument(
        "--env-file",
        default=None,
        help="дополнительный env-файл с приоритетом над .env (например, .run/neon.env)",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="URL PostgreSQL явно (переопределяет .env и --env-file; не печатается)",
    )
    parser.add_argument(
        "--pooled",
        action="store_true",
        help="использовать DATABASE_URL (pooled) вместо DATABASE_DIRECT_URL",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="таймаут подключения к БД в секундах (по умолчанию 15)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
