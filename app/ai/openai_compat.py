"""OpenAI-совместимые AI-провайдеры (OpenRouter, Cloudflare Workers AI, Groq).

Провайдеры только отправляют очищенный текст и публичные подсказки (SKU,
названия, упаковка без цен) через Chat Completions с JSON-режимом и возвращают
провалидированную Pydantic-модель. Все цены, наличие, даты, лимиты и переходы
статусов проверяет backend/домен.

У провайдера может быть список моделей: основная и резервные
(``fallback_models``). При ошибке, таймауте или пустом ответе одной модели
вызывается следующая; структурно невалидная схема ответа назад не
переспрашивается (``AIResponseInvalidError``).

Ключ передаётся только в заголовке ``Authorization: Bearer`` и никогда не
попадает в сообщения исключений и логи.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import Any

import httpx
from pydantic import ValidationError

from app.ai.base import (
    AIResponseInvalidError,
    CatalogHint,
    ExtractionResult,
    FaqMatchResult,
    FaqSnippet,
    normalize_model_names,
)
from app.ai.json_utils import parse_json_object
from app.ai.prompts import EXTRACT_SYSTEM_PROMPT, FAQ_SYSTEM_PROMPT

RETRYABLE_STATUS_CODES = frozenset({500, 502, 503, 504})


class OpenAICompatibleError(RuntimeError):
    """Ошибка OpenAI-совместимого провайдера (без ключа и текста запроса)."""

    def __init__(
        self, provider: str, code: str, *, status_code: int | None = None
    ) -> None:
        super().__init__(f"{provider} request failed: {code}")
        self.provider = provider
        self.code = code
        self.status_code = status_code


class OpenAICompatibleProvider:
    """Базовый адаптер ``/chat/completions`` с JSON-ответом и строгой проверкой."""

    name = "openai_compatible"

    def __init__(
        self,
        *,
        model: str,
        fallback_models: Sequence[str] = (),
        headers: dict[str, str],
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 10.0,
        max_output_tokens: int = 1024,
        retries: int = 1,
        retry_delay: float = 0.25,
        extra_body: dict[str, Any] | None = None,
    ) -> None:
        models = normalize_model_names(model, fallback_models)
        if not models:
            raise ValueError(f"{self.name}: модель не задана")
        self._models = models
        self._active_model = models[0]
        self._headers = {"Content-Type": "application/json", **headers}
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout)
        self._max_output_tokens = max_output_tokens
        self._retries = max(0, retries)
        self._retry_delay = max(0.0, retry_delay)
        self._extra_body = dict(extra_body or {})
        self._last_usage: tuple[int | None, int | None] = (None, None)

    @property
    def model(self) -> str:
        """Модель последней попытки (основная до первого вызова)."""
        return self._active_model

    @property
    def models(self) -> tuple[str, ...]:
        """Все модели провайдера в порядке fallback."""
        return self._models

    @property
    def last_usage(self) -> tuple[int | None, int | None]:
        """Токены последнего ответа ``(input, output)``, если API их вернул."""
        return self._last_usage

    async def close(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    def _url(self) -> str:
        raise NotImplementedError

    async def _post_with_retry(self, body: dict[str, Any]) -> httpx.Response:
        attempts = self._retries + 1
        response: httpx.Response | None = None
        for attempt in range(attempts):
            try:
                response = await self._http.post(
                    self._url(), headers=self._headers, json=body
                )
            except httpx.TimeoutException as exc:
                raise OpenAICompatibleError(self.name, "timeout") from exc
            except httpx.HTTPError as exc:
                raise OpenAICompatibleError(self.name, "transport_error") from exc
            if (
                response.status_code in RETRYABLE_STATUS_CODES
                and attempt + 1 < attempts
            ):
                # Одна повторная попытка при кратковременной ошибке 5xx;
                # 429 и дневная квота не ретраятся.
                if self._retry_delay > 0:
                    await asyncio.sleep(self._retry_delay)
                continue
            return response
        assert response is not None  # pragma: no cover - цикл выполняется хотя бы раз
        return response

    async def _chat_json(
        self, system_prompt: str, payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        self._last_usage = (None, None)
        last_error: OpenAICompatibleError | None = None
        for model in self._models:
            self._active_model = model
            try:
                data = await self._chat_json_for_model(model, system_prompt, payload)
            except OpenAICompatibleError as exc:
                # Ошибка/таймаут/429 текущей модели: пробуем резервную модель
                # того же провайдера (это не повтор одного и того же запроса).
                last_error = exc
                continue
            if data is not None:
                return data
        if last_error is not None:
            raise last_error
        return None

    async def _chat_json_for_model(
        self, model: str, system_prompt: str, payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        self._last_usage = (None, None)
        body = {
            **self._extra_body,
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(payload, ensure_ascii=False),
                },
            ],
            "temperature": 0.0,
            "max_tokens": self._max_output_tokens,
            "response_format": {"type": "json_object"},
        }
        response = await self._post_with_retry(body)

        if response.status_code == 429:
            raise OpenAICompatibleError(self.name, "rate_limited", status_code=429)
        if response.status_code >= 500:
            raise OpenAICompatibleError(
                self.name, "unavailable", status_code=response.status_code
            )
        if response.status_code != 200:
            raise OpenAICompatibleError(
                self.name, "invalid_request", status_code=response.status_code
            )

        try:
            data = response.json()
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None

        usage = data.get("usage")
        if isinstance(usage, dict):
            prompt_tokens = usage.get("prompt_tokens")
            completion_tokens = usage.get("completion_tokens")
            self._last_usage = (
                prompt_tokens
                if isinstance(prompt_tokens, int) and prompt_tokens >= 0
                else None,
                completion_tokens
                if isinstance(completion_tokens, int) and completion_tokens >= 0
                else None,
            )

        raw_text = _extract_message_text(data)
        if raw_text is None:
            return None
        return parse_json_object(raw_text)

    async def extract(
        self,
        text: str,
        locale: str,
        allowed_intents: Sequence[str],
        catalog_hints: Sequence[CatalogHint],
    ) -> ExtractionResult | None:
        payload = {
            "locale": locale,
            "text": text,
            "allowed_intents": list(allowed_intents),
            "catalog": [
                {
                    "product_id": hint.product_id,
                    "sku": hint.sku,
                    "name": hint.name,
                    "pack_size": hint.pack_size,
                }
                for hint in catalog_hints
            ],
        }
        data = await self._chat_json(EXTRACT_SYSTEM_PROMPT, payload)
        if data is None:
            return None
        try:
            return ExtractionResult.model_validate(data)
        except ValidationError as exc:
            # Структурно невалидный ответ (лишние поля, цена, неверные типы)
            # отклоняется цепочкой без переспроса других провайдеров.
            raise AIResponseInvalidError("extraction_schema") from exc

    async def match_faq(
        self,
        question: str,
        locale: str,
        verified_faq_snippets: Sequence[FaqSnippet],
    ) -> FaqMatchResult | None:
        payload = {
            "locale": locale,
            "question": question,
            "faq": [
                {
                    "knowledge_entry_id": snippet.knowledge_entry_id,
                    "question": snippet.question,
                    "answer": snippet.answer,
                }
                for snippet in verified_faq_snippets
            ],
        }
        data = await self._chat_json(FAQ_SYSTEM_PROMPT, payload)
        if data is None:
            return None
        try:
            return FaqMatchResult.model_validate(data)
        except ValidationError as exc:
            raise AIResponseInvalidError("faq_schema") from exc


def _extract_message_text(data: dict[str, Any]) -> str | None:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, dict):
        return None
    message = first.get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if not isinstance(part, dict):
                continue
            part_type = part.get("type")
            if part_type not in (None, "text", "output_text"):
                # Служебные части (reasoning/thinking и т.п.) не склеиваем с JSON.
                continue
            part_text = part.get("text")
            if isinstance(part_text, str):
                parts.append(part_text)
        text = "".join(parts)
    else:
        return None
    stripped = text.strip()
    return stripped or None
