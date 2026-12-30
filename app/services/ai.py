"""Сервис AI: готовит публичные подсказки, вызывает цепочку и проверяет результат.

Все внешние вызовы идут вне транзакции обработчика. Цены, наличие, даты и
статусы AI не определяет: результат — только намерение/товар/ID FAQ, который
backend перепроверяет по БД перед показом кнопок или ответа.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.base import AIRequestContext, CatalogHint
from app.ai.policy import AI_ALLOWED_INTENTS
from app.db.repositories.ai import KnowledgeRepository
from app.db.repositories.catalog import ProductRepository
from app.domain.common.timeutils import utc_now

logger = logging.getLogger(__name__)

DECISION_CATALOG = "catalog"
DECISION_ORDER = "order"
DECISION_CART_ADD = "cart_add"
DECISION_FAQ = "faq"
# Простые социальные интенты: AI только распознаёт намерение, а текст ответа —
# локализованный шаблон backend (AI не генерирует свободные ответы).
DECISION_GREETING = "greeting"
DECISION_THANKS = "thanks"
DECISION_GOODBYE = "goodbye"
DECISION_OPERATOR = "operator"
# Вопрос распознан как FAQ, но в проверенной базе знаний нет подходящей записи
# (или база пуста). Это не «непонятое сообщение» — отвечаем честно, что
# проверенного ответа пока нет, и предлагаем связаться с оператором.
DECISION_FAQ_NOT_FOUND = "faq_not_found"
# AI не смог уверенно отнести текст ни к одному интенту: честно говорим, что
# не знаем ответа, и предлагаем связаться с оператором.
DECISION_NOT_UNDERSTOOD = "not_understood"
DECISION_UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class AiPendingRequest:
    """Отложенный запрос: phase 1 webhook зафиксировала факт, AI — вне транзакции."""

    text: str
    locale: str
    consent_id: uuid.UUID
    customer_id: uuid.UUID
    conversation_id: uuid.UUID
    bot_id: int
    update_id: int


# Допустимые способы получения, которые AI может вернуть в extraction.
# Значение не является источником истины: backend сам проверяет его и
# строит сценарий (самовывоз сразу ведёт к телефону и предпросмотру заказа).
AI_FULFILLMENT_MODES: frozenset[str] = frozenset({"delivery", "pickup"})


@dataclass(frozen=True, slots=True)
class AiDecision:
    kind: str
    product_id: str | None = None
    quantity: int | None = None
    knowledge_entry_id: str | None = None
    fulfillment_mode: str | None = None
    requested_date: date | None = None


class AiService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        chain: object,
        *,
        clock: Callable[[], datetime] = utc_now,
        min_confidence: float = 0.5,
    ) -> None:
        self._session_factory = session_factory
        self._chain = chain
        self._clock = clock
        self._min_confidence = min_confidence

    async def decide(self, request: AiPendingRequest) -> AiDecision:
        active = getattr(self._chain, "active_provider_names", ())
        if not active:
            return AiDecision(kind=DECISION_UNAVAILABLE)

        try:
            async with self._session_factory() as session:
                views = await ProductRepository(session).list_active(request.locale)
                snippets = await KnowledgeRepository(session).list_snippets(
                    request.locale
                )
        except Exception as exc:  # noqa: BLE001 - деградация без раскрытия деталей
            logger.warning(
                "ai_prepare_failed", extra={"error_type": type(exc).__name__}
            )
            return AiDecision(kind=DECISION_UNAVAILABLE)

        hints = [
            CatalogHint(
                product_id=str(view.id),
                sku=view.sku,
                name=view.name,
                pack_size=view.pack_size,
            )
            for view in views
        ]
        context = AIRequestContext(
            consent_id=request.consent_id,
            customer_id=request.customer_id,
            conversation_id=request.conversation_id,
        )
        try:
            extraction = await self._chain.extract(  # type: ignore[attr-defined]
                request.text,
                request.locale,
                AI_ALLOWED_INTENTS,
                hints,
                context=context,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "ai_extract_failed", extra={"error_type": type(exc).__name__}
            )
            return AiDecision(kind=DECISION_UNAVAILABLE)

        if extraction is None:
            return AiDecision(kind=DECISION_UNAVAILABLE)
        if extraction.confidence < self._min_confidence:
            return AiDecision(kind=DECISION_NOT_UNDERSTOOD)

        intent = extraction.intent
        if intent == "greeting":
            return AiDecision(kind=DECISION_GREETING)
        if intent == "thanks":
            return AiDecision(kind=DECISION_THANKS)
        if intent == "goodbye":
            return AiDecision(kind=DECISION_GOODBYE)
        if intent == "operator":
            return AiDecision(kind=DECISION_OPERATOR)
        if intent == "catalog":
            return AiDecision(kind=DECISION_CATALOG)
        if intent == "order":
            return AiDecision(kind=DECISION_ORDER)
        if intent == "cart_add":
            if extraction.product_id is None:
                return AiDecision(kind=DECISION_NOT_UNDERSTOOD)
            fulfillment_mode = (
                extraction.fulfillment_mode
                if extraction.fulfillment_mode in AI_FULFILLMENT_MODES
                else None
            )
            return AiDecision(
                kind=DECISION_CART_ADD,
                product_id=extraction.product_id,
                quantity=extraction.quantity,
                fulfillment_mode=fulfillment_mode,
                requested_date=extraction.requested_date,
            )
        if intent == "faq":
            if not snippets:
                # База знаний пуста: match_faq нечего выбирать, но вопрос
                # распознан — клиент получит отдельный ответ про отсутствие
                # проверенной записи, а не «не удалось разобрать».
                return AiDecision(
                    kind=DECISION_FAQ_NOT_FOUND,
                    product_id=extraction.product_id,
                )
            try:
                match = await self._chain.match_faq(  # type: ignore[attr-defined]
                    request.text,
                    request.locale,
                    snippets,
                    context=context,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "ai_faq_failed", extra={"error_type": type(exc).__name__}
                )
                return AiDecision(kind=DECISION_UNAVAILABLE)
            if match is None or match.confidence < self._min_confidence:
                return AiDecision(
                    kind=DECISION_FAQ_NOT_FOUND,
                    product_id=extraction.product_id,
                )
            return AiDecision(
                kind=DECISION_FAQ,
                knowledge_entry_id=match.knowledge_entry_id,
                product_id=extraction.product_id,
            )
        return AiDecision(kind=DECISION_NOT_UNDERSTOOD)
