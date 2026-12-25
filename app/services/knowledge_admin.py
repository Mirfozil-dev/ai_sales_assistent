"""Администрирование проверенной базы знаний (FAQ и сведения о бизнесе).

Права и активность администратора перепроверяются по БД на каждое действие.
Изменения выполняются в транзакции webhook с записью в ``admin_audit_log``.
Записи с ценами/стоимостью (``contains_price_terms``) не сохраняются и не
отправляются в AI: цены, наличие, даты и статусы всегда определяет backend.
Активная запись обязана иметь переводы на все 4 языка.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.redaction import contains_price_terms
from app.db.models.admins import AdminUser
from app.db.models.catalog import KnowledgeEntry, KnowledgeTranslation
from app.db.models.common import utc_now
from app.db.repositories.admin_users import AdminUserRepository
from app.domain.admins.permissions import Permission, has_permission
from app.i18n.translator import FALLBACK_LOCALE, SUPPORTED_LOCALES

KNOWLEDGE_FORBIDDEN = "knowledge_forbidden"
KNOWLEDGE_NOT_FOUND = "knowledge_not_found"
KNOWLEDGE_INVALID_KEY = "knowledge_invalid_key"
KNOWLEDGE_INVALID_TEXT = "knowledge_invalid_text"
KNOWLEDGE_INVALID_NUMBER = "knowledge_invalid_number"
KNOWLEDGE_KEY_EXISTS = "knowledge_key_exists"
KNOWLEDGE_PRICE_TERMS = "knowledge_price_terms"
KNOWLEDGE_TRANSLATIONS_REQUIRED = "knowledge_translations_required"
KNOWLEDGE_TRANSLATION_MISSING = "knowledge_translation_missing"
KNOWLEDGE_TRANSLATION_EXISTS = "knowledge_translation_exists"

KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_CATEGORY_LENGTH = 64
MAX_QUESTION_LENGTH = 500
MAX_ANSWER_LENGTH = 4000
MAX_SORT_ORDER = 100_000
ENTRY_FIELDS: tuple[str, ...] = ("key", "category", "sort_order")
TRANSLATION_FIELDS: tuple[str, ...] = ("question", "answer")

Clock = Callable[[], datetime]


class KnowledgeAdminError(ValueError):
    """Ошибка административного действия с базой знаний."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True, slots=True)
class AdminKnowledgeEntry:
    entry: KnowledgeEntry
    translations: dict[str, KnowledgeTranslation]
    title: str

    @property
    def missing_locales(self) -> list[str]:
        return [code for code in SUPPORTED_LOCALES if code not in self.translations]

    @property
    def has_price_terms(self) -> bool:
        return any(
            contains_price_terms(item.question) or contains_price_terms(item.answer)
            for item in self.translations.values()
        )


def validate_key(raw: str) -> str:
    """Ключ записи: латиница в нижнем регистре, цифры, «_» или «-», до 64."""
    text = (raw or "").strip().lower()
    if not KEY_PATTERN.fullmatch(text):
        raise KnowledgeAdminError(KNOWLEDGE_INVALID_KEY)
    return text


def validate_category(raw: str) -> str:
    text = (raw or "").strip()
    if not text or len(text) > MAX_CATEGORY_LENGTH:
        raise KnowledgeAdminError(KNOWLEDGE_INVALID_TEXT)
    return text


def validate_sort_order(raw: str) -> int:
    text = str(raw).strip()
    if not text or not text.isdigit():
        raise KnowledgeAdminError(KNOWLEDGE_INVALID_NUMBER)
    value = int(text)
    if value > MAX_SORT_ORDER:
        raise KnowledgeAdminError(KNOWLEDGE_INVALID_NUMBER)
    return value


def validate_translation_text(field: str, raw: str) -> str:
    if field not in TRANSLATION_FIELDS:
        raise KnowledgeAdminError(KNOWLEDGE_INVALID_TEXT)
    limit = MAX_QUESTION_LENGTH if field == "question" else MAX_ANSWER_LENGTH
    text = (raw or "").strip()
    if not text or len(text) > limit:
        raise KnowledgeAdminError(KNOWLEDGE_INVALID_TEXT)
    if contains_price_terms(text):
        raise KnowledgeAdminError(KNOWLEDGE_PRICE_TERMS)
    return text


def entry_snapshot(entry: KnowledgeEntry) -> dict[str, Any]:
    return {
        "key": entry.key,
        "category": entry.category,
        "is_active": entry.is_active,
        "sort_order": entry.sort_order,
    }


class KnowledgeAdminService:
    def __init__(self, session: AsyncSession, *, clock: Clock = utc_now) -> None:
        self.session = session
        self._clock = clock

    async def _require_actor(self, actor_admin_id: uuid.UUID) -> AdminUser:
        record = await AdminUserRepository(self.session).get_with_role(actor_admin_id)
        if (
            record is None
            or not record[0].is_active
            or not has_permission(record[1].code, Permission.KNOWLEDGE_MANAGE)
        ):
            raise KnowledgeAdminError(KNOWLEDGE_FORBIDDEN)
        return record[0]

    async def _audit(
        self,
        *,
        actor_id: uuid.UUID,
        action: str,
        entity_id: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        request_id: str | None,
    ) -> None:
        await AdminUserRepository(self.session).add_audit(
            admin_user_id=actor_id,
            action=action,
            entity_type="knowledge_entry",
            entity_id=entity_id,
            before=before,
            after=after,
            request_id=request_id,
            now=self._clock(),
        )

    async def _load_entry(
        self, entry_id: uuid.UUID, *, for_update: bool = False
    ) -> tuple[KnowledgeEntry, dict[str, KnowledgeTranslation]]:
        query = select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
        if for_update:
            query = query.with_for_update()
        entry = (await self.session.execute(query)).scalar_one_or_none()
        if entry is None:
            raise KnowledgeAdminError(KNOWLEDGE_NOT_FOUND)
        rows = (
            await self.session.execute(
                select(KnowledgeTranslation).where(
                    KnowledgeTranslation.entry_id == entry.id
                )
            )
        ).scalars().all()
        return entry, {row.locale: row for row in rows}

    @staticmethod
    def _view_title(
        entry: KnowledgeEntry,
        translations: dict[str, KnowledgeTranslation],
        locale: str,
    ) -> str:
        translation = (
            translations.get(locale)
            or translations.get(FALLBACK_LOCALE)
            or next(iter(translations.values()), None)
        )
        return translation.question if translation is not None else entry.key

    @staticmethod
    def _admin_entry(
        entry: KnowledgeEntry,
        translations: dict[str, KnowledgeTranslation],
        locale: str,
    ) -> AdminKnowledgeEntry:
        return AdminKnowledgeEntry(
            entry=entry,
            translations=translations,
            title=KnowledgeAdminService._view_title(entry, translations, locale),
        )

    async def list_entries(
        self, *, actor_admin_id: uuid.UUID, locale: str
    ) -> list[AdminKnowledgeEntry]:
        await self._require_actor(actor_admin_id)
        entries = list(
            (
                await self.session.execute(
                    select(KnowledgeEntry).order_by(
                        KnowledgeEntry.sort_order, KnowledgeEntry.key
                    )
                )
            )
            .scalars()
            .all()
        )
        if not entries:
            return []
        rows = (
            await self.session.execute(
                select(KnowledgeTranslation).where(
                    KnowledgeTranslation.entry_id.in_([entry.id for entry in entries])
                )
            )
        ).scalars().all()
        by_entry: dict[uuid.UUID, dict[str, KnowledgeTranslation]] = {}
        for row in rows:
            by_entry.setdefault(row.entry_id, {})[row.locale] = row
        return [
            self._admin_entry(entry, by_entry.get(entry.id, {}), locale)
            for entry in entries
        ]

    async def get_entry(
        self, *, actor_admin_id: uuid.UUID, entry_id: uuid.UUID, locale: str
    ) -> AdminKnowledgeEntry:
        await self._require_actor(actor_admin_id)
        entry, translations = await self._load_entry(entry_id)
        return self._admin_entry(entry, translations, locale)

    async def key_exists(self, *, actor_admin_id: uuid.UUID, key: str) -> bool:
        await self._require_actor(actor_admin_id)
        clean_key = validate_key(key)
        found = await self.session.scalar(
            select(KnowledgeEntry.id).where(KnowledgeEntry.key == clean_key)
        )
        return found is not None

    async def create_entry(
        self,
        *,
        actor_admin_id: uuid.UUID,
        key: str,
        category: str,
        request_id: str | None = None,
    ) -> AdminKnowledgeEntry:
        actor = await self._require_actor(actor_admin_id)
        clean_key = validate_key(key)
        clean_category = validate_category(category)
        existing = await self.session.scalar(
            select(KnowledgeEntry.id).where(KnowledgeEntry.key == clean_key)
        )
        if existing is not None:
            raise KnowledgeAdminError(KNOWLEDGE_KEY_EXISTS)
        now = self._clock()
        entry = KnowledgeEntry(
            key=clean_key,
            category=clean_category,
            is_active=False,
            sort_order=0,
            created_at=now,
            updated_at=now,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(entry)
                await self.session.flush()
        except IntegrityError as exc:
            raise KnowledgeAdminError(KNOWLEDGE_KEY_EXISTS) from exc
        await self._audit(
            actor_id=actor.id,
            action="knowledge.entry.create",
            entity_id=str(entry.id),
            before=None,
            after=entry_snapshot(entry),
            request_id=request_id,
        )
        return self._admin_entry(entry, {}, clean_key)

    async def update_field(
        self,
        *,
        actor_admin_id: uuid.UUID,
        entry_id: uuid.UUID,
        field: str,
        raw: str,
        locale: str,
        request_id: str | None = None,
    ) -> AdminKnowledgeEntry:
        actor = await self._require_actor(actor_admin_id)
        if field not in ENTRY_FIELDS:
            raise KnowledgeAdminError(KNOWLEDGE_NOT_FOUND)
        entry, translations = await self._load_entry(entry_id, for_update=True)
        before = entry_snapshot(entry)
        if field == "key":
            value: Any = validate_key(raw)
            if value != entry.key:
                duplicate = await self.session.scalar(
                    select(KnowledgeEntry.id).where(
                        KnowledgeEntry.key == value, KnowledgeEntry.id != entry.id
                    )
                )
                if duplicate is not None:
                    raise KnowledgeAdminError(KNOWLEDGE_KEY_EXISTS)
            entry.key = value
        elif field == "category":
            entry.category = validate_category(raw)
        else:
            entry.sort_order = validate_sort_order(raw)
        after = entry_snapshot(entry)
        if before == after:
            return self._admin_entry(entry, translations, locale)
        entry.updated_at = self._clock()
        try:
            async with self.session.begin_nested():
                await self.session.flush()
        except IntegrityError as exc:
            await self.session.refresh(entry)
            raise KnowledgeAdminError(KNOWLEDGE_KEY_EXISTS) from exc
        await self._audit(
            actor_id=actor.id,
            action="knowledge.entry.update",
            entity_id=str(entry.id),
            before=before,
            after=after,
            request_id=request_id,
        )
        return self._admin_entry(entry, translations, locale)

    async def set_active(
        self,
        *,
        actor_admin_id: uuid.UUID,
        entry_id: uuid.UUID,
        value: bool,
        locale: str,
        request_id: str | None = None,
    ) -> AdminKnowledgeEntry:
        actor = await self._require_actor(actor_admin_id)
        entry, translations = await self._load_entry(entry_id, for_update=True)
        if entry.is_active == value:
            return self._admin_entry(entry, translations, locale)
        if value and any(code not in translations for code in SUPPORTED_LOCALES):
            raise KnowledgeAdminError(KNOWLEDGE_TRANSLATIONS_REQUIRED)
        if value and self._admin_entry(entry, translations, locale).has_price_terms:
            raise KnowledgeAdminError(KNOWLEDGE_PRICE_TERMS)
        before = entry_snapshot(entry)
        entry.is_active = value
        entry.updated_at = self._clock()
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="knowledge.entry.toggle",
            entity_id=str(entry.id),
            before=before,
            after=entry_snapshot(entry),
            request_id=request_id,
        )
        return self._admin_entry(entry, translations, locale)

    async def delete_entry(
        self,
        *,
        actor_admin_id: uuid.UUID,
        entry_id: uuid.UUID,
        request_id: str | None = None,
    ) -> None:
        actor = await self._require_actor(actor_admin_id)
        entry, translations = await self._load_entry(entry_id, for_update=True)
        before = entry_snapshot(entry)
        before["translations"] = {
            code: {"question": item.question, "answer": item.answer}
            for code, item in translations.items()
        }
        entity_id = str(entry.id)
        await self.session.delete(entry)
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="knowledge.entry.delete",
            entity_id=entity_id,
            before=before,
            after=None,
            request_id=request_id,
        )

    async def create_translation(
        self,
        *,
        actor_admin_id: uuid.UUID,
        entry_id: uuid.UUID,
        locale_code: str,
        question: str,
        answer: str,
        locale: str,
        request_id: str | None = None,
    ) -> AdminKnowledgeEntry:
        actor = await self._require_actor(actor_admin_id)
        if locale_code not in SUPPORTED_LOCALES:
            raise KnowledgeAdminError(KNOWLEDGE_NOT_FOUND)
        clean_question = validate_translation_text("question", question)
        clean_answer = validate_translation_text("answer", answer)
        entry, translations = await self._load_entry(entry_id, for_update=True)
        if locale_code in translations:
            raise KnowledgeAdminError(KNOWLEDGE_TRANSLATION_EXISTS)
        translation = KnowledgeTranslation(
            entry_id=entry.id,
            locale=locale_code,
            question=clean_question,
            answer=clean_answer,
        )
        self.session.add(translation)
        entry.updated_at = self._clock()
        await self.session.flush()
        translations[locale_code] = translation
        await self._audit(
            actor_id=actor.id,
            action="knowledge.translation.create",
            entity_id=str(entry.id),
            before=None,
            after={
                "locale": locale_code,
                "question": clean_question,
                "answer": clean_answer,
            },
            request_id=request_id,
        )
        return self._admin_entry(entry, translations, locale)

    async def set_translation_field(
        self,
        *,
        actor_admin_id: uuid.UUID,
        entry_id: uuid.UUID,
        locale_code: str,
        field: str,
        raw: str,
        locale: str,
        request_id: str | None = None,
    ) -> AdminKnowledgeEntry:
        actor = await self._require_actor(actor_admin_id)
        if locale_code not in SUPPORTED_LOCALES or field not in TRANSLATION_FIELDS:
            raise KnowledgeAdminError(KNOWLEDGE_NOT_FOUND)
        clean = validate_translation_text(field, raw)
        entry, translations = await self._load_entry(entry_id, for_update=True)
        translation = translations.get(locale_code)
        if translation is None:
            raise KnowledgeAdminError(KNOWLEDGE_TRANSLATION_MISSING)
        old_value = getattr(translation, field)
        if old_value == clean:
            return self._admin_entry(entry, translations, locale)
        setattr(translation, field, clean)
        entry.updated_at = self._clock()
        await self.session.flush()
        await self._audit(
            actor_id=actor.id,
            action="knowledge.translation.update",
            entity_id=str(entry.id),
            before={"locale": locale_code, "field": field, "value": old_value},
            after={"locale": locale_code, "field": field, "value": clean},
            request_id=request_id,
        )
        return self._admin_entry(entry, translations, locale)
