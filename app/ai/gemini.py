"""Gemini Developer API: извлечение намерения и подбор FAQ по structured output.

Провайдер только отправляет очищенный текст и публичные подсказки (SKU, названия,
упаковка без цен) и возвращает провалидированную Pydantic-модель. Все цены,
наличие, даты, лимиты и переходы статусов проверяет backend/домен.

Ключ передаётся только в заголовке ``x-goog-api-key`` и никогда не попадает
в сообщения исключений и логи.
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
from app.ai.prompts import (
    EXTRACT_SYSTEM_PROMPT as _EXTRACT_SYSTEM_PROMPT,
)
from app.ai.prompts import (
    FAQ_SYSTEM_PROMPT as _FAQ_SYSTEM_PROMPT,
)

DEFAULT_GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
RETRYABLE_STATUS_CODES = frozenset({500, 502, 503, 504})


class GeminiProviderError(RuntimeError):
    """Ошибка вызова Gemini API (без ключа и текста запроса в сообщении)."""

    def __init__(self, code: str, *, status_code: int | None = None) -> None:
        super().__init__(f"Gemini request failed: {code}")
        self.code = code
        self.status_code = status_code


class GeminiProvider:
    """Адаптер Gemini ``generateContent`` с JSON-ответом и строгой проверкой."""

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        fallback_models: Sequence[str] = (),
        base_url: str = DEFAULT_GEMINI_API_BASE,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 10.0,
        max_output_tokens: int = 1024,
        retries: int = 1,
        retry_delay: float = 0.25,
    ) -> None:
        cleaned_key = api_key.strip()
        models = normalize_model_names(model, fallback_models)
        if not cleaned_key:
            raise ValueError("Gemini API key не задан")
        if not models:
            raise ValueError("Gemini model не задан")
        self._api_key = cleaned_key
        self._models = models
        self._active_model = models[0]
        self._base_url = base_url.rstrip("/")
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout)
        self._max_output_tokens = max_output_tokens
        self._retries = max(0, retries)
        self._retry_delay = max(0.0, retry_delay)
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

    def _url(self, model: str | None = None) -> str:
        return f"{self._base_url}/models/{model or self._active_model}:generateContent"

    async def _generate_json(
        self, system_prompt: str, payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        self._last_usage = (None, None)
        last_error: GeminiProviderError | None = None
        for model in self._models:
            self._active_model = model
            try:
                data = await self._generate_json_for_model(
                    model, system_prompt, payload
                )
            except GeminiProviderError as exc:
                # Ошибка/таймаут/429 текущей модели: пробуем резервную модель
                # Gemini (это не повтор того же самого запроса).
                last_error = exc
                continue
            if data is not None:
                return data
        if last_error is not None:
            raise last_error
        return None

    async def _generate_json_for_model(
        self, model: str, system_prompt: str, payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        self._last_usage = (None, None)
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": json.dumps(payload, ensure_ascii=False)}],
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.0,
                "maxOutputTokens": self._max_output_tokens,
            },
        }
        attempts = self._retries + 1
        response: httpx.Response | None = None
        for attempt in range(attempts):
            try:
                response = await self._http.post(
                    self._url(model),
                    headers={
                        "x-goog-api-key": self._api_key,
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
            except httpx.TimeoutException as exc:
                raise GeminiProviderError("timeout") from exc
            except httpx.HTTPError as exc:
                raise GeminiProviderError("transport_error") from exc
            if (
                response.status_code in RETRYABLE_STATUS_CODES
                and attempt + 1 < attempts
            ):
                # Одна повторная попытка при кратковременной ошибке 5xx;
                # 429 и дневная квота не ретраятся.
                if self._retry_delay > 0:
                    await asyncio.sleep(self._retry_delay)
                continue
            break
        assert response is not None  # pragma: no cover - цикл выполняется хотя бы раз

        if response.status_code == 429:
            raise GeminiProviderError("rate_limited", status_code=429)
        if response.status_code >= 500:
            raise GeminiProviderError("unavailable", status_code=response.status_code)
        if response.status_code != 200:
            raise GeminiProviderError("invalid_request", status_code=response.status_code)

        try:
            data = response.json()
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None

        usage = data.get("usageMetadata")
        if isinstance(usage, dict):
            prompt_tokens = usage.get("promptTokenCount")
            candidate_tokens = usage.get("candidatesTokenCount")
            self._last_usage = (
                prompt_tokens
                if isinstance(prompt_tokens, int) and prompt_tokens >= 0
                else None,
                candidate_tokens
                if isinstance(candidate_tokens, int) and candidate_tokens >= 0
                else None,
            )

        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            return None
        candidate = candidates[0]
        if not isinstance(candidate, dict):
            return None
        content = candidate.get("content")
        if not isinstance(content, dict):
            return None
        parts = content.get("parts")
        if not isinstance(parts, list):
            return None
        texts: list[str] = []
        for part in parts:
            if not isinstance(part, dict) or part.get("thought") is True:
                continue
            text = part.get("text")
            if isinstance(text, str):
                texts.append(text)
        raw_text = "".join(texts).strip()
        if not raw_text:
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
        data = await self._generate_json(_EXTRACT_SYSTEM_PROMPT, payload)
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
        data = await self._generate_json(_FAQ_SYSTEM_PROMPT, payload)
        if data is None:
            return None
        try:
            return FaqMatchResult.model_validate(data)
        except ValidationError as exc:
            raise AIResponseInvalidError("faq_schema") from exc
