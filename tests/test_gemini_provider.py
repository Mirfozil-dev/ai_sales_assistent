from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.ai.base import (
    AIProvider,
    AIResponseInvalidError,
    CatalogHint,
    ExtractionResult,
    FaqMatchResult,
    FaqSnippet,
)
from app.ai.factory import build_ai_chain
from app.ai.gemini import GeminiProvider, GeminiProviderError
from app.config import Settings

TOKEN = "AQ.test-secret-key"
MODEL = "gemini-3.5-flash-lite"
HINT = CatalogHint(product_id="beef", sku="samosa_beef", name="Beef samosa", pack_size=4)
SNIPPET = FaqSnippet(
    knowledge_entry_id="faq-payment",
    question="Как оплатить?",
    answer="Оплата наличными при получении.",
)
EXTRACTION_JSON = {
    "intent": "cart_add",
    "confidence": 0.9,
    "product_id": "beef",
    "quantity": 2,
    "fulfillment_mode": "pickup",
    "requested_date": "2026-12-25",
    "language": "ru",
}
FAQ_JSON = {"knowledge_entry_id": "faq-payment", "confidence": 0.8}


def _gemini_response(
    payload: Any,
    *,
    status_code: int = 200,
    usage: dict[str, Any] | None = None,
) -> httpx.Response:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    body: dict[str, Any] = {
        "candidates": [
            {
                "content": {"role": "model", "parts": [{"text": text}]},
                "finishReason": "STOP",
            }
        ]
    }
    if usage is not None:
        body["usageMetadata"] = usage
    return httpx.Response(status_code, json=body)


def _provider(handler: Any, **kwargs: Any) -> GeminiProvider:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GeminiProvider(TOKEN, MODEL, http_client=http, retry_delay=0.0, **kwargs)


async def test_provider_extract_sends_key_header_and_validates_result() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        # Мыслящие части ответа не должны попадать в JSON.
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "internal thoughts", "thought": True},
                                {"text": json.dumps(EXTRACTION_JSON)},
                            ]
                        },
                        "finishReason": "STOP",
                    }
                ]
            },
        )

    provider = _provider(handler)
    try:
        result = await provider.extract(
            "Две упаковки говядины", "ru", ["cart_add", "other"], [HINT]
        )
    finally:
        await provider.close()

    assert result == ExtractionResult.model_validate(EXTRACTION_JSON)
    assert isinstance(provider, AIProvider)
    assert seen["url"] == (
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    )
    assert seen["headers"]["x-goog-api-key"] == TOKEN
    assert "authorization" not in seen["headers"]
    body = seen["body"]
    assert "systemInstruction" in body
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["temperature"] == 0.0
    assert TOKEN not in json.dumps(body)
    user_payload = json.loads(body["contents"][0]["parts"][0]["text"])
    assert user_payload["text"] == "Две упаковки говядины"
    assert user_payload["locale"] == "ru"
    assert user_payload["allowed_intents"] == ["cart_add", "other"]
    assert user_payload["catalog"] == [
        {"product_id": "beef", "sku": "samosa_beef", "name": "Beef samosa", "pack_size": 4}
    ]


async def test_provider_accepts_code_fenced_json_and_faq_match() -> None:
    faq = json.dumps(FAQ_JSON)

    def handler(request: httpx.Request) -> httpx.Response:
        return _gemini_response(f"```json\n{faq}\n```")

    provider = _provider(handler)
    try:
        result = await provider.match_faq("Можно оплатить картой?", "ru", [SNIPPET])
    finally:
        await provider.close()
    assert result == FaqMatchResult(knowledge_entry_id="faq-payment", confidence=0.8)


@pytest.mark.parametrize("payload", ["not json at all", "[]"])
async def test_provider_returns_none_for_non_object_json(payload: str) -> None:
    provider = _provider(lambda request: _gemini_response(payload))
    try:
        result = await provider.extract("текст", "ru", ["cart_add"], [HINT])
    finally:
        await provider.close()
    assert result is None


@pytest.mark.parametrize(
    "payload",
    [
        json.dumps({**EXTRACTION_JSON, "extra_field": "boom"}),
        json.dumps({**EXTRACTION_JSON, "price": "110 EGP"}),
        json.dumps({**EXTRACTION_JSON, "confidence": 2.0}),
        json.dumps({**EXTRACTION_JSON, "quantity": 0}),
        json.dumps({key: value for key, value in EXTRACTION_JSON.items() if key != "intent"}),
    ],
)
async def test_provider_rejects_structurally_invalid_extraction(payload: str) -> None:
    provider = _provider(lambda request: _gemini_response(payload))
    try:
        with pytest.raises(AIResponseInvalidError) as exc_info:
            await provider.extract("текст", "ru", ["cart_add"], [HINT])
    finally:
        await provider.close()
    assert exc_info.value.code == "invalid_result"


async def test_provider_captures_usage_metadata_tokens() -> None:
    provider = _provider(
        lambda request: _gemini_response(
            json.dumps(EXTRACTION_JSON),
            usage={"promptTokenCount": 12, "candidatesTokenCount": 7},
        )
    )
    try:
        assert provider.last_usage == (None, None)
        result = await provider.extract("Две упаковки", "ru", ["cart_add"], [HINT])
        assert result is not None
        assert provider.last_usage == (12, 7)
    finally:
        await provider.close()


async def test_provider_returns_none_for_empty_or_blocked_candidates() -> None:
    responses = [
        httpx.Response(200, json={"candidates": []}),
        httpx.Response(200, json={"candidates": [{"finishReason": "SAFETY"}]}),
        _gemini_response("   "),
    ]
    for response in responses:
        provider = _provider(lambda request, item=response: item)
        try:
            assert await provider.extract("текст", "ru", ["cart_add"], [HINT]) is None
        finally:
            await provider.close()


@pytest.mark.parametrize(
    ("status_code", "expected_code"),
    [(429, "rate_limited"), (500, "unavailable"), (503, "unavailable"), (400, "invalid_request")],
)
async def test_provider_raises_typed_error_without_secret(
    status_code: int, expected_code: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code,
            json={"error": {"code": status_code, "message": f"bad key {TOKEN}"}},
        )

    provider = _provider(handler)
    try:
        with pytest.raises(GeminiProviderError) as exc_info:
            await provider.extract("текст", "ru", ["cart_add"], [HINT])
    finally:
        await provider.close()
    assert exc_info.value.code == expected_code
    assert exc_info.value.status_code == status_code
    assert TOKEN not in str(exc_info.value)


async def test_provider_retries_once_on_transient_5xx_only() -> None:
    statuses: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        statuses.append(503 if len(statuses) == 0 else 200)
        if len(statuses) == 1:
            return httpx.Response(503, json={"error": {"code": 503, "message": "busy"}})
        return _gemini_response(json.dumps(EXTRACTION_JSON))

    provider = _provider(handler)
    try:
        result = await provider.extract("Две упаковки", "ru", ["cart_add"], [HINT])
    finally:
        await provider.close()
    assert result is not None
    assert result.quantity == 2
    assert statuses == [503, 200]

    # 429 (квота) не ретраится — сразу следующий провайдер цепочки.
    rate_calls: list[int] = []

    def rate_handler(request: httpx.Request) -> httpx.Response:
        rate_calls.append(1)
        return httpx.Response(429, json={"error": {"code": 429, "message": "quota"}})

    provider = _provider(rate_handler)
    try:
        with pytest.raises(GeminiProviderError) as exc_info:
            await provider.extract("Две упаковки", "ru", ["cart_add"], [HINT])
    finally:
        await provider.close()
    assert exc_info.value.code == "rate_limited"
    assert len(rate_calls) == 1

    # Повторная попытка только одна: при двух 5xx подряд — ошибка unavailable.
    persistent_calls: list[int] = []

    def persistent_handler(request: httpx.Request) -> httpx.Response:
        persistent_calls.append(1)
        return httpx.Response(500, json={"error": {"code": 500, "message": "boom"}})

    provider = _provider(persistent_handler)
    try:
        with pytest.raises(GeminiProviderError) as exc_info:
            await provider.extract("Две упаковки", "ru", ["cart_add"], [HINT])
    finally:
        await provider.close()
    assert exc_info.value.code == "unavailable"
    assert exc_info.value.status_code == 500
    assert len(persistent_calls) == 2


async def test_provider_timeout_and_transport_errors_are_typed() -> None:
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    provider = _provider(timeout_handler)
    try:
        with pytest.raises(GeminiProviderError) as exc_info:
            await provider.extract("текст", "ru", ["cart_add"], [HINT])
    finally:
        await provider.close()
    assert exc_info.value.code == "timeout"

    def transport_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    provider = _provider(transport_handler)
    try:
        with pytest.raises(GeminiProviderError) as exc_info:
            await provider.match_faq("вопрос", "ru", [SNIPPET])
    finally:
        await provider.close()
    assert exc_info.value.code == "transport_error"


def test_provider_rejects_empty_key_or_model() -> None:
    with pytest.raises(ValueError):
        GeminiProvider("   ", MODEL)
    with pytest.raises(ValueError):
        GeminiProvider(TOKEN, " ")


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "ai_enabled": True,
        "ai_provider_chain": "gemini,cloudflare,groq",
        "gemini_api_key": TOKEN,
        "gemini_model": MODEL,
        "gemini_fallback_models": "gemini-fallback",
    }
    values.update(overrides)
    return Settings(**values)


def test_factory_builds_gemini_chain_only_when_key_configured() -> None:
    chain = build_ai_chain(_settings())
    assert chain.active_provider_names == ("gemini",)
    assert isinstance(chain.providers[0], GeminiProvider)

    disabled = build_ai_chain(_settings(ai_enabled=False))
    assert disabled.active_provider_names == ()

    no_key = build_ai_chain(_settings(gemini_api_key="replace-with-gemini-api-key"))
    assert no_key.active_provider_names == ()

    not_in_chain = build_ai_chain(_settings(ai_provider_chain="cloudflare,groq"))
    assert not_in_chain.active_provider_names == ()


async def test_factory_chain_extracts_through_gemini_mock() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _gemini_response(json.dumps(EXTRACTION_JSON))

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    chain = build_ai_chain(_settings(), http_client=http)
    try:
        result = await chain.extract("Две упаковки", "ru", ["cart_add"], [HINT])
    finally:
        await chain.aclose()
        await http.aclose()
    assert result is not None
    assert result.product_id == "beef"
    assert result.quantity == 2


async def test_factory_chain_returns_none_when_provider_fails() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(503, json={"error": {"code": 503, "message": "high demand"}})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    chain = build_ai_chain(_settings(), http_client=http)
    try:
        result = await chain.extract("Две упаковки", "ru", ["cart_add"], [HINT])
        faq = await chain.match_faq("вопрос", "ru", [SNIPPET])
    finally:
        await chain.aclose()
        await http.aclose()
    assert result is None
    assert faq is None
    # Каждая операция: основная модель (попытка + повтор при 5xx) и резервная
    # модель Gemini (попытка + повтор при 5xx): 4 вызова × 2 операции.
    assert len(calls) == 8
    assert sum(MODEL in url for url in calls) == 4
    assert sum("gemini-fallback" in url for url in calls) == 4
    assert chain.active_provider_names == ("gemini",)


async def test_provider_falls_back_to_next_model_on_429_and_empty() -> None:
    urls: list[str] = []

    def quota_handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        if MODEL in str(request.url):
            return httpx.Response(429, json={"error": {"code": 429, "message": "quota"}})
        return _gemini_response(json.dumps(EXTRACTION_JSON))

    provider = _provider(quota_handler, fallback_models=["gemini-fallback"])
    try:
        result = await provider.extract("Две упаковки", "ru", ["cart_add"], [HINT])
        assert result == ExtractionResult.model_validate(EXTRACTION_JSON)
        assert provider.model == "gemini-fallback"
        assert provider.models == (MODEL, "gemini-fallback")
    finally:
        await provider.close()
    # 429 не ретраится: сразу одна попытка резервной модели.
    assert len(urls) == 2
    assert MODEL in urls[0] and "gemini-fallback" in urls[1]

    empty_urls: list[str] = []

    def empty_handler(request: httpx.Request) -> httpx.Response:
        empty_urls.append(str(request.url))
        if MODEL in str(request.url):
            return _gemini_response("   ")
        return _gemini_response(json.dumps(EXTRACTION_JSON))

    provider = _provider(empty_handler, fallback_models=["gemini-fallback"])
    try:
        result = await provider.extract("Две упаковки", "ru", ["cart_add"], [HINT])
        assert result is not None
        assert provider.model == "gemini-fallback"
    finally:
        await provider.close()
    assert len(empty_urls) == 2


async def test_provider_model_fallback_does_not_bypass_invalid_schema() -> None:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return _gemini_response(json.dumps({**EXTRACTION_JSON, "price": "110 EGP"}))

    provider = _provider(handler, fallback_models=["gemini-fallback"])
    try:
        with pytest.raises(AIResponseInvalidError):
            await provider.extract("Две упаковки", "ru", ["cart_add"], [HINT])
    finally:
        await provider.close()
    # Структурно невалидная схема отклоняется сразу, без резервной модели.
    assert len(urls) == 1
    assert MODEL in urls[0]


async def test_provider_handles_valid_faq_result_and_rejects_bad_shape() -> None:
    valid = json.dumps({"knowledge_entry_id": "faq-payment", "confidence": 0.8})
    provider = _provider(lambda request: _gemini_response(valid))
    try:
        assert await provider.match_faq("вопрос", "ru", [SNIPPET]) == FaqMatchResult(
            knowledge_entry_id="faq-payment", confidence=0.8
        )
    finally:
        await provider.close()

    for payload in (
        json.dumps({"knowledge_entry_id": "faq-payment"}),
        json.dumps({"knowledge_entry_id": "faq-payment", "confidence": "high"}),
        json.dumps({"knowledge_entry_id": "faq-payment", "confidence": 0.8, "price": "50"}),
    ):
        provider = _provider(lambda request, value=payload: _gemini_response(value))
        try:
            with pytest.raises(AIResponseInvalidError):
                await provider.match_faq("вопрос", "ru", [SNIPPET])
        finally:
            await provider.close()

    provider = _provider(lambda request: _gemini_response("[]"))
    try:
        assert await provider.match_faq("вопрос", "ru", [SNIPPET]) is None
    finally:
        await provider.close()
