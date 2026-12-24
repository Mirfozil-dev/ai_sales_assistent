from __future__ import annotations

import asyncio
import uuid
from collections.abc import Sequence
from typing import Any

from app.ai.base import (
    AIRequestContext,
    AIResponseInvalidError,
    CatalogHint,
    ExtractionResult,
    FaqMatchResult,
    FaqSnippet,
)
from app.ai.chain import AIChain
from app.ai.disabled import DisabledProvider

HINT = CatalogHint(
    product_id="samosa-beef",
    sku="samosa_beef",
    name="Самса с говядиной",
    pack_size=4,
)
SNIPPET = FaqSnippet(
    knowledge_entry_id="faq-1",
    question="Где самовывоз?",
    answer="Детали подтвердит администратор.",
)
VALID_EXTRACTION = ExtractionResult(
    intent="cart_add",
    confidence=0.9,
    product_id="samosa-beef",
    quantity=1,
    fulfillment_mode="delivery",
    language="ru",
)
VALID_FAQ = FaqMatchResult(knowledge_entry_id="faq-1", confidence=0.8)


class FakeProvider:
    def __init__(
        self,
        name: str,
        *,
        extraction: ExtractionResult | None = None,
        faq: FaqMatchResult | None = None,
        extraction_error: Exception | None = None,
        faq_error: Exception | None = None,
        delay: float = 0.0,
        last_usage: tuple[int | None, int | None] = (None, None),
    ) -> None:
        self.name = name
        self.model = f"{name}-model"
        self.last_usage = last_usage
        self.extraction = extraction
        self.faq = faq
        self.extraction_error = extraction_error
        self.faq_error = faq_error
        self.delay = delay
        self.extract_calls = 0
        self.faq_calls = 0

    async def extract(
        self,
        text: str,
        locale: str,
        allowed_intents: Sequence[str],
        catalog_hints: Sequence[CatalogHint],
    ) -> ExtractionResult | None:
        self.extract_calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.extraction_error is not None:
            raise self.extraction_error
        return self.extraction

    async def match_faq(
        self,
        question: str,
        locale: str,
        verified_faq_snippets: Sequence[FaqSnippet],
    ) -> FaqMatchResult | None:
        self.faq_calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.faq_error is not None:
            raise self.faq_error
        return self.faq


async def test_chain_uses_first_successful_provider() -> None:
    first = FakeProvider("gemini", extraction=VALID_EXTRACTION)
    second = FakeProvider("groq", extraction=VALID_EXTRACTION)
    chain = AIChain([first, second])

    result = await chain.extract("добавь самсу", "ru", ["cart_add"], [HINT])

    assert result == VALID_EXTRACTION
    assert first.extract_calls == 1
    assert second.extract_calls == 0
    assert chain.active_provider_names == ("gemini", "groq")


async def test_chain_falls_back_on_error_empty_and_timeout() -> None:
    failing = FakeProvider("gemini", extraction_error=RuntimeError("boom"))
    empty = FakeProvider("cloudflare", extraction=None)
    slow = FakeProvider("slow", extraction=VALID_EXTRACTION, delay=0.2)
    good = FakeProvider("groq", extraction=VALID_EXTRACTION)
    chain = AIChain(
        [failing, empty, slow, good],
        per_provider_timeout_ms=20,
        total_timeout_ms=1000,
    )

    result = await chain.extract("добавь самсу", "ru", ["cart_add"], [HINT])

    assert result == VALID_EXTRACTION
    assert [p.extract_calls for p in (failing, empty, slow, good)] == [1, 1, 1, 1]


async def test_chain_respects_total_budget() -> None:
    first = FakeProvider("gemini", extraction=VALID_EXTRACTION, delay=0.2)
    second = FakeProvider("groq", extraction=VALID_EXTRACTION)
    fallback = DisabledProvider()
    chain = AIChain(
        [first, second],
        per_provider_timeout_ms=60,
        total_timeout_ms=30,
        fallback=fallback,
    )

    result = await chain.extract("добавь самсу", "ru", ["cart_add"], [HINT])

    assert result is None
    assert first.extract_calls == 1
    assert second.extract_calls == 0


async def test_chain_returns_none_when_all_fail() -> None:
    first = FakeProvider("gemini", extraction_error=TimeoutError())
    second = FakeProvider("groq", extraction=None)
    chain = AIChain([first, second])

    assert await chain.extract("x", "ru", ["cart_add"], [HINT]) is None
    assert first.extract_calls == 1
    assert second.extract_calls == 1


async def test_chain_rejects_unknown_intent_without_asking_others() -> None:
    bad = FakeProvider(
        "gemini",
        extraction=ExtractionResult(intent="give_discount", confidence=0.9),
    )
    next_provider = FakeProvider("groq", extraction=VALID_EXTRACTION)
    chain = AIChain([bad, next_provider])

    result = await chain.extract("скидка?", "ru", ["cart_add"], [HINT])

    assert result is None
    assert bad.extract_calls == 1
    assert next_provider.extract_calls == 0


async def test_chain_rejects_unknown_product_and_bad_fulfillment() -> None:
    unknown_product = FakeProvider(
        "gemini",
        extraction=ExtractionResult(
            intent="cart_add", confidence=0.9, product_id="not-in-catalog"
        ),
    )
    chain = AIChain([unknown_product])
    assert await chain.extract("x", "ru", ["cart_add"], [HINT]) is None

    bad_mode = FakeProvider(
        "gemini",
        extraction=ExtractionResult(
            intent="cart_add", confidence=0.9, fulfillment_mode="drone"
        ),
    )
    chain = AIChain([bad_mode])
    assert await chain.extract("x", "ru", ["cart_add"], [HINT]) is None

    bad_locale = FakeProvider(
        "gemini",
        extraction=ExtractionResult(intent="cart_add", confidence=0.9, language="de"),
    )
    chain = AIChain([bad_locale])
    assert await chain.extract("x", "ru", ["cart_add"], [HINT]) is None


async def test_chain_faq_validates_knowledge_entry() -> None:
    good = FakeProvider("gemini", faq=VALID_FAQ)
    chain = AIChain([good])
    assert await chain.match_faq("где?", "ru", [SNIPPET]) == VALID_FAQ
    assert good.faq_calls == 1

    bad = FakeProvider("gemini", faq=FaqMatchResult(knowledge_entry_id="faq-x", confidence=0.9))
    next_provider = FakeProvider("groq", faq=VALID_FAQ)
    chain = AIChain([bad, next_provider])
    assert await chain.match_faq("где?", "ru", [SNIPPET]) is None
    assert bad.faq_calls == 1
    assert next_provider.faq_calls == 0


async def test_empty_chain_calls_disabled_fallback() -> None:
    fallback = FakeProvider("custom-disabled")
    chain = AIChain([], fallback=fallback)

    assert await chain.extract("x", "ru", ["cart_add"], [HINT]) is None
    assert await chain.match_faq("x", "ru", [SNIPPET]) is None
    assert fallback.extract_calls == 1
    assert fallback.faq_calls == 1


def test_chain_rejects_non_positive_timeouts() -> None:
    for kwargs in ({"total_timeout_ms": 0}, {"per_provider_timeout_ms": -1}):
        try:
            AIChain([], **kwargs)  # type: ignore[arg-type]
        except ValueError:
            pass
        else:  # pragma: no cover
            raise AssertionError("Ожидалась ValueError для неположительного таймаута")


CONTEXT = AIRequestContext(
    consent_id=uuid.uuid4(),
    customer_id=uuid.uuid4(),
    conversation_id=uuid.uuid4(),
)


class RecordingGuard:
    def __init__(self, *, skip: frozenset[str] = frozenset()) -> None:
        self.skip = skip
        self.before_calls: list[tuple[str, str]] = []
        self.after_calls: list[dict[str, Any]] = []

    async def before(
        self, provider: str, operation: str, context: AIRequestContext
    ) -> bool:
        assert context == CONTEXT
        self.before_calls.append((provider, operation))
        return provider not in self.skip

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
    ) -> None:
        assert context == CONTEXT
        self.after_calls.append(
            {
                "provider": provider,
                "operation": operation,
                "model": model,
                "status": status,
                "error_code": error_code,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "latency_ms": latency_ms,
            }
        )


async def test_chain_reports_usage_and_status_to_guard() -> None:
    guard = RecordingGuard()
    provider = FakeProvider(
        "gemini", extraction=VALID_EXTRACTION, last_usage=(15, 4)
    )
    chain = AIChain([provider], guard=guard)

    result = await chain.extract(
        "добавь самсу", "ru", ["cart_add"], [HINT], context=CONTEXT
    )

    assert result == VALID_EXTRACTION
    assert guard.before_calls == [("gemini", "extract")]
    assert len(guard.after_calls) == 1
    record = guard.after_calls[0]
    assert record["provider"] == "gemini"
    assert record["model"] == "gemini-model"
    assert record["status"] == "ok"
    assert record["error_code"] is None
    assert record["input_tokens"] == 15
    assert record["output_tokens"] == 4
    assert record["latency_ms"] >= 0


async def test_chain_skips_provider_blocked_by_guard() -> None:
    guard = RecordingGuard(skip=frozenset({"gemini"}))
    blocked = FakeProvider("gemini", extraction=VALID_EXTRACTION)
    good = FakeProvider("groq", extraction=VALID_EXTRACTION, last_usage=(9, 2))
    chain = AIChain([blocked, good], guard=guard)

    result = await chain.extract(
        "добавь самсу", "ru", ["cart_add"], [HINT], context=CONTEXT
    )

    assert result == VALID_EXTRACTION
    assert blocked.extract_calls == 0
    assert good.extract_calls == 1
    assert guard.before_calls == [("gemini", "extract"), ("groq", "extract")]
    assert [record["provider"] for record in guard.after_calls] == ["groq"]


async def test_chain_rejects_invalid_response_without_fallback_and_records_it() -> None:
    guard = RecordingGuard()
    invalid = FakeProvider(
        "gemini", extraction_error=AIResponseInvalidError("extraction_schema")
    )
    next_provider = FakeProvider("groq", extraction=VALID_EXTRACTION)
    chain = AIChain([invalid, next_provider], guard=guard)

    result = await chain.extract(
        "добавь самсу", "ru", ["cart_add"], [HINT], context=CONTEXT
    )

    assert result is None
    assert invalid.extract_calls == 1
    assert next_provider.extract_calls == 0
    assert len(guard.after_calls) == 1
    assert guard.after_calls[0]["status"] == "invalid"
    assert guard.after_calls[0]["error_code"] == "invalid_result"


async def test_chain_records_provider_errors_and_fallbacks() -> None:
    guard = RecordingGuard()
    failing = FakeProvider("gemini", extraction_error=RuntimeError("boom"))
    rate_limited = FakeProvider("cloudflare", extraction=None)
    good = FakeProvider("groq", extraction=VALID_EXTRACTION)
    chain = AIChain([failing, rate_limited, good], guard=guard)

    result = await chain.extract(
        "добавь самсу", "ru", ["cart_add"], [HINT], context=CONTEXT
    )

    assert result == VALID_EXTRACTION
    assert [(r["provider"], r["status"]) for r in guard.after_calls] == [
        ("gemini", "error"),
        ("cloudflare", "empty"),
        ("groq", "ok"),
    ]
    assert guard.after_calls[0]["error_code"] == "exception"
    assert guard.after_calls[1]["error_code"] is None


async def test_chain_records_typed_error_code() -> None:
    class TypedError(RuntimeError):
        code = "rate_limited"

    guard = RecordingGuard()
    failing = FakeProvider("gemini", extraction_error=TypedError())
    chain = AIChain([failing], guard=guard)

    assert (
        await chain.extract(
            "x", "ru", ["cart_add"], [HINT], context=CONTEXT
        )
        is None
    )
    assert guard.after_calls[0]["status"] == "error"
    assert guard.after_calls[0]["error_code"] == "rate_limited"


async def test_chain_call_without_context_does_not_touch_guard() -> None:
    guard = RecordingGuard()
    provider = FakeProvider("gemini", extraction=VALID_EXTRACTION)
    chain = AIChain([provider], guard=guard)

    assert await chain.extract("x", "ru", ["cart_add"], [HINT]) == VALID_EXTRACTION
    assert guard.before_calls == []
    assert guard.after_calls == []
