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
from app.ai.cloudflare import CloudflareProvider
from app.ai.factory import build_ai_chain
from app.ai.groq import GroqProvider
from app.ai.openai_compat import OpenAICompatibleError
from app.config import Settings

CF_ACCOUNT = "acc-123"
CF_TOKEN = "cf-secret-token"
CF_MODEL = "@cf/meta/llama-3.1-8b-instruct"
GROQ_KEY = "gsk-secret-key"
GROQ_MODEL = "openai/gpt-oss-20b"
GEMINI_KEY = "AIz-test-gemini-key"
GEMINI_MODEL = "gemini-3.5-flash-lite"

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


def _chat_response(
    payload: Any,
    *,
    status_code: int = 200,
    usage: dict[str, Any] | None = None,
) -> httpx.Response:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    body: dict[str, Any] = {
        "choices": [
            {
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ]
    }
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(status_code, json=body)


async def test_cloudflare_provider_sends_bearer_header_and_payload() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return _chat_response(EXTRACTION_JSON)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CloudflareProvider(
        CF_ACCOUNT, CF_TOKEN, CF_MODEL, http_client=http, retry_delay=0.0
    )
    try:
        result = await provider.extract(
            "Две упаковки говядины", "ru", ["cart_add", "other"], [HINT]
        )
    finally:
        await provider.close()
        await http.aclose()

    assert isinstance(provider, AIProvider)
    assert result == ExtractionResult.model_validate(EXTRACTION_JSON)
    assert seen["url"] == (
        "https://api.cloudflare.com/client/v4/accounts/acc-123/ai/v1/chat/completions"
    )
    assert seen["headers"]["authorization"] == f"Bearer {CF_TOKEN}"
    assert seen["headers"]["content-type"] == "application/json"
    body = seen["body"]
    assert body["model"] == CF_MODEL
    assert body["response_format"] == {"type": "json_object"}
    assert body["temperature"] == 0.0
    assert body["max_tokens"] == 1024
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert CF_TOKEN not in json.dumps(body)
    assert CF_TOKEN not in body["messages"][0]["content"]
    user_payload = json.loads(body["messages"][1]["content"])
    assert user_payload["text"] == "Две упаковки говядины"
    assert user_payload["locale"] == "ru"
    assert user_payload["allowed_intents"] == ["cart_add", "other"]
    assert user_payload["catalog"] == [
        {"product_id": "beef", "sku": "samosa_beef", "name": "Beef samosa", "pack_size": 4}
    ]


async def test_groq_provider_request_faq_and_usage() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return _chat_response(
            FAQ_JSON, usage={"prompt_tokens": 21, "completion_tokens": 6}
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = GroqProvider(
        GROQ_KEY, GROQ_MODEL, http_client=http, retry_delay=0.0
    )
    try:
        result = await provider.match_faq("Можно оплатить картой?", "ru", [SNIPPET])
        usage = provider.last_usage
    finally:
        await provider.close()
        await http.aclose()

    assert result == FaqMatchResult(knowledge_entry_id="faq-payment", confidence=0.8)
    assert usage == (21, 6)
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["headers"]["authorization"] == f"Bearer {GROQ_KEY}"
    body = seen["body"]
    assert body["model"] == GROQ_MODEL
    assert body["response_format"] == {"type": "json_object"}
    assert GROQ_KEY not in json.dumps(body)
    user_payload = json.loads(body["messages"][1]["content"])
    assert user_payload["question"] == "Можно оплатить картой?"
    assert user_payload["faq"][0]["knowledge_entry_id"] == "faq-payment"


async def test_provider_accepts_content_parts_and_code_fence() -> None:
    fenced = f"```json\n{json.dumps(EXTRACTION_JSON)}\n```"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": [
                                {"type": "reasoning", "text": "thinking"},
                                {"type": "text", "text": fenced},
                            ],
                        }
                    }
                ]
            },
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = GroqProvider(GROQ_KEY, GROQ_MODEL, http_client=http, retry_delay=0.0)
    try:
        result = await provider.extract("x", "ru", ["cart_add"], [HINT])
    finally:
        await provider.close()
        await http.aclose()
    assert result == ExtractionResult.model_validate(EXTRACTION_JSON)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": ""}}]}),
        httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
        _chat_response("not json at all"),
        _chat_response("[]"),
    ],
)
async def test_provider_returns_none_for_empty_or_broken_content(
    response: httpx.Response,
) -> None:
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: response))
    provider = CloudflareProvider(
        CF_ACCOUNT, CF_TOKEN, CF_MODEL, http_client=http, retry_delay=0.0
    )
    try:
        assert await provider.extract("x", "ru", ["cart_add"], [HINT]) is None
    finally:
        await provider.close()
        await http.aclose()


async def test_provider_rejects_invalid_schema_without_retry() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _chat_response({**EXTRACTION_JSON, "price": "110 EGP"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = GroqProvider(GROQ_KEY, GROQ_MODEL, http_client=http, retry_delay=0.0)
    try:
        with pytest.raises(AIResponseInvalidError) as exc_info:
            await provider.extract("x", "ru", ["cart_add"], [HINT])
    finally:
        await provider.close()
        await http.aclose()
    assert exc_info.value.code == "invalid_result"
    assert calls == [1]


async def test_provider_error_mapping_and_single_retry() -> None:
    calls: list[int] = []

    def status_handler(status_code: int) -> Any:
        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(1)
            return httpx.Response(
                status_code,
                json={"error": {"code": status_code, "message": f"leak {GROQ_KEY}"}},
            )

        return handler

    for status_code, expected_code, expected_calls in (
        (429, "rate_limited", 1),
        (503, "unavailable", 2),
        (500, "unavailable", 2),
        (400, "invalid_request", 1),
    ):
        calls.clear()
        http = httpx.AsyncClient(
            transport=httpx.MockTransport(status_handler(status_code))
        )
        provider = GroqProvider(GROQ_KEY, GROQ_MODEL, http_client=http, retry_delay=0.0)
        try:
            with pytest.raises(OpenAICompatibleError) as exc_info:
                await provider.extract("x", "ru", ["cart_add"], [HINT])
        finally:
            await provider.close()
            await http.aclose()
        assert exc_info.value.provider == "groq"
        assert exc_info.value.code == expected_code
        assert exc_info.value.status_code == status_code
        assert len(calls) == expected_calls
        assert GROQ_KEY not in str(exc_info.value)

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler))
    provider = GroqProvider(GROQ_KEY, GROQ_MODEL, http_client=http, retry_delay=0.0)
    try:
        with pytest.raises(OpenAICompatibleError) as exc_info:
            await provider.extract("x", "ru", ["cart_add"], [HINT])
    finally:
        await provider.close()
        await http.aclose()
    assert exc_info.value.code == "timeout"

    def transport_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(transport_handler))
    provider = CloudflareProvider(
        CF_ACCOUNT, CF_TOKEN, CF_MODEL, http_client=http, retry_delay=0.0
    )
    try:
        with pytest.raises(OpenAICompatibleError) as exc_info:
            await provider.match_faq("вопрос", "ru", [SNIPPET])
    finally:
        await provider.close()
        await http.aclose()
    assert exc_info.value.provider == "cloudflare"
    assert exc_info.value.code == "transport_error"


async def test_provider_retries_once_then_succeeds() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(502, json={"error": {"code": 502, "message": "bad gw"}})
        return _chat_response(FAQ_JSON)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = CloudflareProvider(
        CF_ACCOUNT, CF_TOKEN, CF_MODEL, http_client=http, retry_delay=0.0
    )
    try:
        result = await provider.match_faq("вопрос", "ru", [SNIPPET])
    finally:
        await provider.close()
        await http.aclose()
    assert result == FaqMatchResult(knowledge_entry_id="faq-payment", confidence=0.8)
    assert len(calls) == 2


def test_providers_reject_empty_credentials_or_model() -> None:
    with pytest.raises(ValueError):
        CloudflareProvider(" ", CF_TOKEN, CF_MODEL)
    with pytest.raises(ValueError):
        CloudflareProvider(CF_ACCOUNT, "  ", CF_MODEL)
    with pytest.raises(ValueError):
        CloudflareProvider(CF_ACCOUNT, CF_TOKEN, " ")
    with pytest.raises(ValueError):
        GroqProvider(" ", GROQ_MODEL)
    with pytest.raises(ValueError):
        GroqProvider(GROQ_KEY, " ")


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "ai_enabled": True,
        "ai_provider_chain": "gemini,cloudflare,groq",
        "gemini_api_key": GEMINI_KEY,
        "gemini_model": GEMINI_MODEL,
        "cloudflare_account_id": CF_ACCOUNT,
        "cloudflare_api_token": CF_TOKEN,
        "cloudflare_model": CF_MODEL,
        "groq_api_key": GROQ_KEY,
        "groq_model": GROQ_MODEL,
    }
    values.update(overrides)
    return Settings(**values)


def test_factory_builds_all_providers_in_chain_order() -> None:
    chain = build_ai_chain(_settings())
    assert chain.active_provider_names == ("gemini", "cloudflare", "groq")
    assert chain.providers[0].name == "gemini"
    assert chain.providers[1].name == "cloudflare"
    assert chain.providers[2].name == "groq"

    # Неполные данные Cloudflare или Groq — провайдер пропускается.
    partial_cf = build_ai_chain(_settings(cloudflare_model="replace-with-cloudflare-model"))
    assert partial_cf.active_provider_names == ("gemini", "groq")
    no_groq = build_ai_chain(_settings(groq_api_key="replace-with-groq-api-key"))
    assert no_groq.active_provider_names == ("gemini", "cloudflare")
    reordered = build_ai_chain(_settings(ai_provider_chain="groq,cloudflare"))
    assert reordered.active_provider_names == ("groq", "cloudflare")


async def test_factory_falls_back_from_gemini_to_cloudflare_and_groq() -> None:
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        hosts.append(host)
        if host == "generativelanguage.googleapis.com":
            return httpx.Response(503, json={"error": {"code": 503, "message": "busy"}})
        if host == "api.cloudflare.com":
            return httpx.Response(429, json={"error": {"code": 429, "message": "quota"}})
        return _chat_response(EXTRACTION_JSON)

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
    # Gemini: 503 + повтор; Cloudflare: 429 без повтора; Groq: успех.
    assert hosts == [
        "generativelanguage.googleapis.com",
        "generativelanguage.googleapis.com",
        "api.cloudflare.com",
        "api.groq.com",
    ]


async def test_factory_falls_back_to_cloudflare_when_gemini_fails() -> None:
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        hosts.append(host)
        if host == "generativelanguage.googleapis.com":
            return httpx.Response(503, json={"error": {"code": 503, "message": "busy"}})
        return _chat_response(EXTRACTION_JSON)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    chain = build_ai_chain(_settings(), http_client=http)
    try:
        result = await chain.extract("Две упаковки", "ru", ["cart_add"], [HINT])
    finally:
        await chain.aclose()
        await http.aclose()
    assert result is not None
    assert hosts == [
        "generativelanguage.googleapis.com",
        "generativelanguage.googleapis.com",
        "api.cloudflare.com",
    ]
