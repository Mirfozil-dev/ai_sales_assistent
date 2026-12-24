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
    AIRequestContext,
    AIResponseInvalidError,
    AttemptGuard,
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


def _provider_usage(provider: AIProvider) -> tuple[int | None, int | None]:
    """Токены последнего ответа провайдера, если адаптер их отдаёт."""
    usage = getattr(provider, "last_usage", None)
    if isinstance(usage, tuple) and len(usage) == 2:
        input_tokens, output_tokens = usage
        safe_in = input_tokens if isinstance(input_tokens, int) and input_tokens >= 0 else None
        safe_out = output_tokens if isinstance(output_tokens, int) and output_tokens >= 0 else None
        return safe_in, safe_out
    return None, None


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
        guard: AttemptGuard | None = None,
    ) -> None:
        if total_timeout_ms <= 0:
            raise ValueError("total_timeout_ms должен быть больше нуля")
        if per_provider_timeout_ms <= 0:
            raise ValueError("per_provider_timeout_ms должен быть больше нуля")
        self._providers = tuple(providers)
        self._total_timeout = total_timeout_ms / 1000.0
        self._per_provider_timeout = per_provider_timeout_ms / 1000.0
        self._fallback: AIProvider = fallback or DisabledProvider()
        self._guard = guard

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

    async def _guard_before(
        self,
        provider: AIProvider,
        operation: str,
        context: AIRequestContext | None,
    ) -> bool:
        if self._guard is None or context is None:
            return True
        try:
            return await self._guard.before(provider.name, operation, context)
        except Exception as exc:  # noqa: BLE001 - сбой учёта не должен пропускать лимиты
            logger.warning(
                "ai_guard_before_failed",
                extra={"fields": [operation, provider.name], "error_type": type(exc).__name__},
            )
            return False

    async def _guard_after(
        self,
        provider: AIProvider,
        operation: str,
        context: AIRequestContext | None,
        *,
        status: str,
        latency_ms: int,
        error_code: str | None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        if self._guard is None or context is None:
            return
        model = str(getattr(provider, "model", None) or "unknown")
        try:
            await self._guard.after(
                provider.name,
                operation,
                context,
                model=model,
                status=status,
                latency_ms=latency_ms,
                error_code=error_code,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "ai_guard_after_failed",
                extra={"fields": [operation, provider.name], "error_type": type(exc).__name__},
            )

    async def _run(
        self,
        operation: str,
        call: Callable[[AIProvider], Awaitable[_T | None]],
        validate: Callable[[_T], bool],
        context: AIRequestContext | None = None,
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
            if not await self._guard_before(provider, operation, context):
                logger.info(
                    "ai_provider_skipped",
                    extra={"fields": [operation, provider.name]},
                )
                continue
            timeout = min(self._per_provider_timeout, remaining)
            started = loop.time()
            try:
                result = await asyncio.wait_for(call(provider), timeout=timeout)
            except AIResponseInvalidError as exc:
                # Структура ответа получена, но невалидна: не переспрашиваем
                # других провайдеров, сразу возвращаем None (кнопки/шаблон).
                latency_ms = int((loop.time() - started) * 1000)
                input_tokens, output_tokens = _provider_usage(provider)
                logger.warning(
                    "ai_result_rejected",
                    extra={"fields": [operation, provider.name]},
                )
                await self._guard_after(
                    provider,
                    operation,
                    context,
                    status="invalid",
                    latency_ms=latency_ms,
                    error_code=exc.code,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
                return None
            except TimeoutError:
                latency_ms = int((loop.time() - started) * 1000)
                logger.warning(
                    "ai_provider_timeout",
                    extra={
                        "fields": [operation, provider.name],
                        "error_code": "timeout",
                    },
                )
                await self._guard_after(
                    provider,
                    operation,
                    context,
                    status="error",
                    latency_ms=latency_ms,
                    error_code="timeout",
                )
                continue
            except Exception as exc:
                latency_ms = int((loop.time() - started) * 1000)
                raw_code = getattr(exc, "code", None)
                code = raw_code if isinstance(raw_code, str) and raw_code else "exception"
                raw_status = getattr(exc, "status_code", None)
                status_code = raw_status if isinstance(raw_status, int) else None
                logger.warning(
                    "ai_provider_failed",
                    extra={
                        "fields": [operation, provider.name],
                        "error_type": type(exc).__name__,
                        "error_code": code[:64],
                        "status_code": status_code,
                    },
                )
                await self._guard_after(
                    provider,
                    operation,
                    context,
                    status="error",
                    latency_ms=latency_ms,
                    error_code=code[:64],
                )
                continue

            latency_ms = int((loop.time() - started) * 1000)
            input_tokens, output_tokens = _provider_usage(provider)
            if result is None:
                logger.info(
                    "ai_provider_empty",
                    extra={"fields": [operation, provider.name]},
                )
                await self._guard_after(
                    provider,
                    operation,
                    context,
                    status="empty",
                    latency_ms=latency_ms,
                    error_code=None,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
                continue

            if not validate(result):
                logger.warning(
                    "ai_result_rejected",
                    extra={"fields": [operation, provider.name]},
                )
                await self._guard_after(
                    provider,
                    operation,
                    context,
                    status="invalid",
                    latency_ms=latency_ms,
                    error_code="invalid_result",
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
                return None

            await self._guard_after(
                provider,
                operation,
                context,
                status="ok",
                latency_ms=latency_ms,
                error_code=None,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
            return result

        # Последний fallback: при отказе всех провайдеров — DisabledProvider.
        return await call(self._fallback)

    async def extract(
        self,
        text: str,
        locale: str,
        allowed_intents: Sequence[str],
        catalog_hints: Sequence[CatalogHint],
        *,
        context: AIRequestContext | None = None,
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
            context,
        )

    async def match_faq(
        self,
        question: str,
        locale: str,
        verified_faq_snippets: Sequence[FaqSnippet],
        *,
        context: AIRequestContext | None = None,
    ) -> FaqMatchResult | None:
        snippets = tuple(verified_faq_snippets)
        entry_ids = frozenset(snippet.knowledge_entry_id for snippet in snippets)

        async def call(provider: AIProvider) -> FaqMatchResult | None:
            return await provider.match_faq(question, locale, snippets)

        return await self._run(
            "match_faq",
            call,
            lambda result: _is_valid_faq_match(result, entry_ids),
            context,
        )
