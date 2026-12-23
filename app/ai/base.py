"""Интерфейс AI-провайдера и строгие схемы результата.

AI возвращает только данные (намерение, поля, ID записи FAQ); домен всегда
перепроверяет их по БД. Цены, наличие, даты, статусы и права AI не определяет.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


class CatalogHint(BaseModel):
    """Публичная подсказка о товаре для AI: без цен."""

    model_config = ConfigDict(frozen=True)

    product_id: str
    sku: str
    name: str
    pack_size: int


class FaqSnippet(BaseModel):
    """Проверенная запись базы знаний, переданная AI для выбора."""

    model_config = ConfigDict(frozen=True)

    knowledge_entry_id: str
    question: str
    answer: str


class ExtractionResult(BaseModel):
    """Результат извлечения намерения/полей из свободного текста."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    intent: str
    confidence: float = Field(ge=0.0, le=1.0)
    product_id: str | None = None
    quantity: int | None = Field(default=None, ge=1)
    # Способ получения, как его понял AI ("delivery"/"pickup");
    # домен проверяет значение и никогда не доверяет ему напрямую.
    fulfillment_mode: str | None = None
    requested_date: date | None = None
    language: str | None = None


class FaqMatchResult(BaseModel):
    """AI только выбирает запись FAQ; текст ответа берётся из БД."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    knowledge_entry_id: str
    confidence: float = Field(ge=0.0, le=1.0)


@runtime_checkable
class AIProvider(Protocol):
    name: str

    async def extract(
        self,
        text: str,
        locale: str,
        allowed_intents: Sequence[str],
        catalog_hints: Sequence[CatalogHint],
    ) -> ExtractionResult | None: ...

    async def match_faq(
        self,
        question: str,
        locale: str,
        verified_faq_snippets: Sequence[FaqSnippet],
    ) -> FaqMatchResult | None: ...
