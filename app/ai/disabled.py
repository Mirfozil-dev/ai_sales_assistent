"""DisabledProvider — последний fallback: AI недоступен, работают кнопки."""

from __future__ import annotations

from collections.abc import Sequence

from app.ai.base import CatalogHint, ExtractionResult, FaqMatchResult, FaqSnippet


class DisabledProvider:
    name = "disabled"

    async def extract(
        self,
        text: str,
        locale: str,
        allowed_intents: Sequence[str],
        catalog_hints: Sequence[CatalogHint],
    ) -> ExtractionResult | None:
        return None

    async def match_faq(
        self,
        question: str,
        locale: str,
        verified_faq_snippets: Sequence[FaqSnippet],
    ) -> FaqMatchResult | None:
        return None
