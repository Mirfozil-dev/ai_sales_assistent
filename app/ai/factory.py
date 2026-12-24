"""Сборка AI-цепочки из настроек приложения.

Провайдеры подключаются только если включён ``AI_ENABLED``, имя есть в
``AI_PROVIDER_CHAIN`` и задан его ключ (не заглушка). Неизвестные/нереализованные
провайдеры просто пропускаются; при пустом списке работает ``DisabledProvider``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx

from app.ai.chain import AIChain
from app.ai.gemini import GeminiProvider
from app.config import Settings, is_placeholder

if TYPE_CHECKING:
    from app.ai.base import AIProvider, AttemptGuard


def build_ai_chain(
    settings: Settings,
    *,
    http_client: httpx.AsyncClient | None = None,
    guard: AttemptGuard | None = None,
) -> AIChain:
    providers: list[AIProvider] = []
    if settings.ai_enabled:
        for provider_name in settings.ai_providers:
            if provider_name == "gemini" and not is_placeholder(settings.gemini_api_key):
                providers.append(
                    GeminiProvider(
                        api_key=settings.gemini_api_key,
                        model=settings.gemini_model,
                        http_client=http_client,
                    )
                )
            # Cloudflare Workers AI и Groq подключаются на следующих этапах;
            # пока они пропускаются, и цепочка уходит в DisabledProvider.
    return AIChain(
        providers,
        total_timeout_ms=settings.ai_total_timeout_ms,
        guard=guard,
    )
