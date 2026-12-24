"""Согласия на AI и проверенная база знаний для FAQ."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.base import FaqSnippet
from app.ai.redaction import contains_price_terms
from app.db.models.catalog import KnowledgeEntry, KnowledgeTranslation
from app.db.models.common import utc_now
from app.db.models.customers import ConsentType, CustomerConsent
from app.i18n.translator import FALLBACK_LOCALE


class ConsentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_active(
        self,
        customer_id: uuid.UUID,
        *,
        policy_version: str,
        provider_chain_version: str,
    ) -> CustomerConsent | None:
        return (
            await self.session.execute(
                select(CustomerConsent).where(
                    CustomerConsent.customer_id == customer_id,
                    CustomerConsent.consent_type == ConsentType.AI_PROCESSING,
                    CustomerConsent.policy_version == policy_version,
                    CustomerConsent.provider_chain_version == provider_chain_version,
                    CustomerConsent.revoked_at.is_(None),
                )
            )
        ).scalar_one_or_none()

    async def grant(
        self,
        *,
        customer_id: uuid.UUID,
        conversation_id: uuid.UUID,
        policy_version: str,
        provider_chain_version: str,
        source: str,
        now: datetime | None = None,
    ) -> CustomerConsent:
        moment = now or utc_now()
        stmt = (
            pg_insert(CustomerConsent)
            .values(
                id=uuid.uuid4(),
                customer_id=customer_id,
                consent_type=ConsentType.AI_PROCESSING,
                policy_version=policy_version,
                provider_chain_version=provider_chain_version,
                granted_at=moment,
                revoked_at=None,
                conversation_id=conversation_id,
                source=source,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    CustomerConsent.customer_id,
                    CustomerConsent.consent_type,
                    CustomerConsent.policy_version,
                    CustomerConsent.provider_chain_version,
                ],
                index_where=CustomerConsent.revoked_at.is_(None),
            )
        )
        await self.session.execute(stmt)
        active = await self.get_active(
            customer_id,
            policy_version=policy_version,
            provider_chain_version=provider_chain_version,
        )
        assert active is not None  # noqa: S101 - только что вставили или уже было
        return active

    async def revoke_all(
        self, customer_id: uuid.UUID, *, now: datetime | None = None
    ) -> int:
        moment = now or utc_now()
        rows = (
            await self.session.execute(
                update(CustomerConsent)
                .where(
                    CustomerConsent.customer_id == customer_id,
                    CustomerConsent.consent_type == ConsentType.AI_PROCESSING,
                    CustomerConsent.revoked_at.is_(None),
                )
                .values(revoked_at=moment)
                .returning(CustomerConsent.id)
            )
        ).scalars().all()
        return len(rows)


@dataclass(frozen=True, slots=True)
class KnowledgeAnswer:
    question: str
    answer: str


class KnowledgeRepository:
    """Активные записи базы знаний с переводом и fallback на английский."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _translations(
        self, entries: list[KnowledgeEntry]
    ) -> dict[uuid.UUID, dict[str, KnowledgeTranslation]]:
        if not entries:
            return {}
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
        return by_entry

    @staticmethod
    def _pick(
        translations: dict[str, KnowledgeTranslation], locale: str
    ) -> KnowledgeTranslation | None:
        return (
            translations.get(locale)
            or translations.get(FALLBACK_LOCALE)
            or next(iter(translations.values()), None)
        )

    async def list_snippets(self, locale: str) -> list[FaqSnippet]:
        entries = list(
            (
                await self.session.execute(
                    select(KnowledgeEntry)
                    .where(KnowledgeEntry.is_active.is_(True))
                    .order_by(KnowledgeEntry.sort_order, KnowledgeEntry.key)
                )
            )
            .scalars()
            .all()
        )
        by_entry = await self._translations(entries)
        snippets: list[FaqSnippet] = []
        for entry in entries:
            translation = self._pick(by_entry.get(entry.id, {}), locale)
            if translation is None:
                continue
            # В AI не отправляются записи с ценами/стоимостью доставки.
            if contains_price_terms(translation.question) or contains_price_terms(
                translation.answer
            ):
                continue
            snippets.append(
                FaqSnippet(
                    knowledge_entry_id=str(entry.id),
                    question=translation.question,
                    answer=translation.answer,
                )
            )
        return snippets

    async def get_answer(
        self, entry_id: str, locale: str
    ) -> KnowledgeAnswer | None:
        try:
            parsed = uuid.UUID(entry_id)
        except (TypeError, ValueError):
            return None
        entry = (
            await self.session.execute(
                select(KnowledgeEntry).where(
                    KnowledgeEntry.id == parsed,
                    KnowledgeEntry.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if entry is None:
            return None
        by_entry = await self._translations([entry])
        translation = self._pick(by_entry.get(entry.id, {}), locale)
        if translation is None:
            return None
        return KnowledgeAnswer(
            question=translation.question, answer=translation.answer
        )
