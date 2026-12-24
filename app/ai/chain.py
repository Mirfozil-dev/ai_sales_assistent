"""Цепочка AI-провайдеров: fallback, общий бюджет времени, проверка результата.

Порядок задаётся ``AI_PROVIDER_CHAIN``. Провайдер пропускается, если он не
настроен или вернул пустой ответ/ошибку/таймаут. Если структура ответа
получена, но не прошла валидацию (неизвестный intent, товар или запись FAQ),
цепочка не переспрашивает других провайдеров — безопаснее вернуть ``None`` и
предложить кнопки/оператора. Текст сообщения в логи не пишется.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable, Sequence
from typing import TypeVar

from app.ai.base import (
    AIProvider,
    CatalogHint,
    ExtractionResult,
    FaqMatchResult,
    FaqSnippet,
)
from app.ai.disabled import DisabledProvider

logger = logging.getLogger(__name__)

_T = TypeVar("_T")
_VALID_FULFILLMENT_MODES = frozenset({"delivery", "pickup"})
_VALID_LOCALES = frozenset({"uz", "ru", "en", "ar"})


def _is_valid_extraction(
    result: ExtractionResult,
    allowed_intents: frozenset[str],
    product_ids: frozenset[str],
) -> bool:
    if result.intent not in allowed_intents:
        return False
    if not math.isfinite(result.confidence):
        return False
    if result.product_id is not None and result.product_id not in product_ids:
        return False
    if (
        result.fulfillment_mode is not None
        and result.fulfillment_mode not in _VALID_FULFILLMENT_MODES
    ):
        return False
    if result.language is not None and result.language not in _VALID_LOCALES:
        return False
    return True


def _is_valid_faq_match(result: FaqMatchResult, entry_ids: frozenset[str]) -> bool:
    return (
        math.isfinite(result.confidence)
        and result.knowledge_entry_id in entry_ids
    )


class AIChain:
    """Последовательный вызов провайдеров в пределах общего таймаута.

    Последний fallback — ``DisabledProvider`` (возвращает ``None``).
    Общий бюджет времени отсчитывается от начала вызова цепочки и включает
    все переключения между провайдерами.
    """

    name = "chain"

    def __init__(
        self,
        providers: Sequence[AIProvider] = (),
        *,
        total_timeout_ms: int = 7000,
        per_provider_timeout_ms: int = 4000,
        fallback: AIProvider | None = None,
    ) -> None:
        if total_timeout_ms <= 0:
            raise ValueError("total_timeout_ms должен быть больше нуля")
        if per_provider_timeout_ms <= 0:
            raise ValueError("per_provider_timeout_ms должен быть больше нуля")
        self._providers = tuple(providers)
        self._total_timeout = total_timeout_ms / 1000.0
        self._per_provider_timeout = per_provider_timeout_ms / 1000.0
        self._fallback: AIProvider = fallback or DisabledProvider()

    @property
    def providers(self) -> tuple[AIProvider, ...]:
        return self._providers

    @property
    def active_provider_names(self) -> tuple[str, ...]:
        return tuple(provider.name for provider in self._providers)

    async def aclose(self) -> None:
        """Закрыть HTTP-клиенты провайдеров, если они их держат."""
        for provider in self._providers:
            close = getattr(provider, "close", None)
            if close is not None:
                await close()

    async def _run(
        self,
        operation: str,
        call: Callable[[AIProvider], Awaitable[_T | None]],
        validate: Callable[[_T], bool],
    ) -> _T | None:
        if not self._providers:
            return await call(self._fallback)

        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._total_timeout

        for provider in self._providers:
            remaining = deadline - loop.time()
            if remaining <= 0:
                logger.warning(
                    "ai_chain_budget_exhausted",
                    extra={"fields": [operation]},
                )
                break
            timeout = min(self._per_provider_timeout, remaining)
            try:
                result = await asyncio.wait_for(call(provider), timeout=timeout)
            except TimeoutError:
                logger.warning(
                    "ai_provider_timeout",
                    extra={"fields": [operation, provider.name]},
                )
                continue
            except Exception as exc:
                logger.warning(
                    "ai_provider_failed",
                    extra={
                        "fields": [operation, provider.name],
                        "error_type": type(exc).__name__,
                    },
                )
                continue

            if result is None:
                logger.info(
                    "ai_provider_empty",
                    extra={"fields": [operation, provider.name]},
                )
                continue

            if not validate(result):
                logger.warning(
                    "ai_result_rejected",
                    extra={"fields": [operation, provider.name]},
                )
                return None

            return result

        # Последний fallback: при отказе всех провайдеров — DisabledProvider.
        return await call(self._fallback)

    async def extract(
        self,
        text: str,
        locale: str,
        allowed_intents: Sequence[str],
        catalog_hints: Sequence[CatalogHint],
    ) -> ExtractionResult | None:
        intents = frozenset(allowed_intents)
        hints = tuple(catalog_hints)

        async def call(provider: AIProvider) -> ExtractionResult | None:
            return await provider.extract(text, locale, allowed_intents, hints)

        return await self._run(
            "extract",
            call,
            lambda result: _is_valid_extraction(
                result,
                intents,
                frozenset(hint.product_id for hint in hints),
            ),
        )

    async def match_faq(
        self,
        question: str,
        locale: str,
        verified_faq_snippets: Sequence[FaqSnippet],
    ) -> FaqMatchResult | None:
        snippets = tuple(verified_faq_snippets)
        entry_ids = frozenset(snippet.knowledge_entry_id for snippet in snippets)

        async def call(provider: AIProvider) -> FaqMatchResult | None:
            return await provider.match_faq(question, locale, snippets)

        return await self._run(
            "match_faq",
            call,
            lambda result: _is_valid_faq_match(result, entry_ids),
        )
