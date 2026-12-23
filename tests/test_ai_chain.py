from __future__ import annotations

import asyncio
from collections.abc import Sequence

from app.ai.base import (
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
    ) -> None:
        self.name = name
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
