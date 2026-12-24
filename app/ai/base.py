"""Интерфейс AI-провайдера и строгие схемы результата.

AI возвращает только данные (намерение, поля, ID записи FAQ); домен всегда
перепроверяет их по БД. Цены, наличие, даты, статусы и права AI не определяет.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol, runtime_checkable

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


def normalize_model_names(
    primary: str, fallbacks: Sequence[str] = ()
) -> tuple[str, ...]:
    """Список моделей провайдера: основная, затем резервные без дублей."""
    names: list[str] = []
    for raw in (primary, *fallbacks):
        name = raw.strip()
        if name and name not in names:
            names.append(name)
    return tuple(names)


class AIResponseInvalidError(ValueError):
    """Ответ провайдера структурно невалиден (схема/запрещённые поля).

    Цепочка не переспрашивает других провайдеров после такого ответа:
    безопаснее сразу вернуть кнопки/шаблон.
    """

    code = "invalid_result"

    def __init__(self, reason: str = "invalid_schema") -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class AIRequestContext:
    """Контекст одного AI-вызова для учёта лимитов и журнала (без текста)."""

    consent_id: uuid.UUID
    customer_id: uuid.UUID
    conversation_id: uuid.UUID
    # Служебные флаги в пределах одного запроса (fallback между провайдерами
    # — один запрос клиента и не должен повторно упираться в cooldown/лимит).
    attempt_state: dict[str, Any] = field(
        default_factory=dict, compare=False, repr=False
    )


class AttemptGuard(Protocol):
    """Необязательный предохранитель/учёт попыток провайдеров в цепочке."""

    async def before(
        self, provider: str, operation: str, context: AIRequestContext
    ) -> bool: ...

    async def after(
        self,
        provider: str,
        operation: str,
        context: AIRequestContext,
        *,
        model: str,
        status: str,
        latency_ms: int,
        error_code: str | None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None: ...
